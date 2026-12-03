"""Users, roles, sessions and user history (governance §6). Imports only `core` (R13)."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from aopkb.core.errors import AopkbError, Refused
from aopkb.core.ids import NAME_RE

ROLES = ("operador", "gerente", "arquiteto", "engenharia", "politica", "canal", "atendente", "auditoria")
SCOPED_ROLES = ("arquiteto", "operador", "gerente", "engenharia")
SESSION_IDLE = timedelta(minutes=30)
MIN_PASSWORD = 8


class AuthError(AopkbError):
    pass


@dataclass
class User:
    username: str
    display_name: str
    roles: list[str]
    active: bool
    must_change: bool
    grants: list[str]

    def has_domain_role(self, role: str, domain: str) -> bool:
        return f"{role}@{domain}" in self.grants

    def can_operate_in(self, role: str, domain: str) -> bool:
        return role in self.grants or self.has_domain_role(role, domain)

    def domains_for(self, role: str) -> list[str]:
        prefix = f"{role}@"
        return sorted({grant.removeprefix(prefix) for grant in self.grants if grant.startswith(prefix)})


def _now() -> datetime:
    return datetime.now(UTC)


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
    except ValueError:
        return False
    test = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(test.hex(), digest)


class Users:
    def __init__(self, path: Path | None, *, failure_delay: float = 1.0) -> None:
        self.failure_delay = failure_delay
        self.db = sqlite3.connect(str(path) if path else ":memory:", isolation_level=None, check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY, display_name TEXT, password TEXT,
                           roles TEXT, active INTEGER, must_change INTEGER, created_at TEXT)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS user_history (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT,
                           actor TEXT, username TEXT, action TEXT, data TEXT)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, username TEXT, channel TEXT,
                           created_at TEXT, last_used TEXT, ended INTEGER DEFAULT 0)""")
        for op in ("UPDATE", "DELETE"):
            self.db.execute(f"CREATE TRIGGER IF NOT EXISTS user_history_no_{op.lower()} BEFORE {op} ON user_history "
                            "BEGIN SELECT RAISE(ABORT, 'o histórico de usuários é só de acréscimo'); END")
        self.db.execute("CREATE TRIGGER IF NOT EXISTS users_no_delete BEFORE DELETE ON users "
                        "BEGIN SELECT RAISE(ABORT, 'usuários nunca são apagados; desative'); END")

    def close(self) -> None:
        self.db.close()

    # -- queries -----------------------------------------------------------------------
    def _user(self, row: sqlite3.Row) -> User:
        grants = json.loads(row["roles"])
        roles = list(dict.fromkeys(grant.partition("@")[0] for grant in grants))
        return User(row["username"], row["display_name"], roles, bool(row["active"]), bool(row["must_change"]), grants)

    def get(self, username: str) -> User | None:
        row = self.db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        return self._user(row) if row else None

    def list(self) -> list[User]:
        return [self._user(r) for r in self.db.execute("SELECT * FROM users ORDER BY username")]

    def history(self, username: str | None = None) -> list[dict[str, Any]]:
        if username:
            rows = self.db.execute("SELECT * FROM user_history WHERE username=? ORDER BY id", (username,))
        else:
            rows = self.db.execute("SELECT * FROM user_history ORDER BY id")
        return [dict(r, data=json.loads(r["data"])) for r in rows]

    def count(self) -> int:
        return int(self.db.execute("SELECT COUNT(*) FROM users").fetchone()[0])

    def _log(self, actor: str, username: str, action: str, data: dict[str, Any] | None = None) -> None:
        self.db.execute("INSERT INTO user_history(at, actor, username, action, data) VALUES (?,?,?,?,?)",
                        (_now().isoformat(), actor, username, action, json.dumps(data or {}, ensure_ascii=False)))

    def _active_engineers(self, excluding: str | None = None) -> int:
        n = 0
        for u in self.list():
            if u.active and "engenharia" in u.grants and u.username != excluding:
                n += 1
        return n

    # -- administration --------------------------------------------------------------------
    def needs_architect_migration(self) -> bool:
        return self.db.execute("SELECT 1 FROM users, json_each(users.roles) WHERE value='arquiteto' LIMIT 1").fetchone() is not None

    def scope_legacy_architects(self, domains: Iterable[str]) -> None:
        """Keep existing architects' access to the domains already configured in the station."""
        scoped = [f"arquiteto@{domain}" for domain in sorted(domains)]
        if not scoped:
            return
        self.db.execute("BEGIN IMMEDIATE")
        try:
            for user in self.list():
                if "arquiteto" not in user.grants:
                    continue
                expanded: list[str] = []
                for grant in user.grants:
                    expanded.extend(scoped if grant == "arquiteto" else [grant])
                grants = list(dict.fromkeys(expanded))
                self.db.execute("UPDATE users SET roles=? WHERE username=?", (json.dumps(grants), user.username))
                self._log("estacao", user.username, "papeis", {"de": user.grants, "para": grants})
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    @staticmethod
    def _check_roles(roles: Sequence[str]) -> None:
        if "arquiteto" in roles:
            raise AuthError("informe o domínio do arquiteto com arquiteto@<dominio>")
        bad = []
        for grant in roles:
            role, _, domain = grant.partition("@")
            if grant not in ROLES and (role not in SCOPED_ROLES or not NAME_RE.fullmatch(domain)):
                bad.append(grant)
        if bad or not roles:
            raise AuthError(f"papéis desconhecidos: {', '.join(bad) or 'nenhum'}. Papéis: {', '.join(ROLES)}")

    def create(self, username: str, roles: list[str], password: str, *, by: str, display_name: str | None = None,
               must_change: bool = True) -> User:
        if not username or not username.replace("_", "").replace(".", "").isalnum():
            raise AuthError("nome de usuário inválido")
        if self.get(username):
            raise AuthError(f"usuário já existe: {username}")
        self._check_roles(roles)
        self._check_password(password)
        self.db.execute("INSERT INTO users VALUES (?,?,?,?,?,?,?)",
                        (username, display_name or username, hash_password(password), json.dumps(roles), 1,
                         1 if must_change else 0, _now().isoformat()))
        self._log(by, username, "criado", {"papeis": roles, "nome": display_name or username})
        return self.get(username)  # type: ignore[return-value]

    def set_roles(self, username: str, roles: list[str], *, by: str) -> None:
        user = self._require(username)
        self._check_roles(roles)
        if "engenharia" in user.grants and "engenharia" not in roles and user.active and self._active_engineers(username) == 0:
            raise Refused("a estação precisa de um usuário de engenharia ativo")
        self.db.execute("UPDATE users SET roles=? WHERE username=?", (json.dumps(roles), username))
        self._log(by, username, "papeis", {"de": user.grants, "para": roles})

    def set_active(self, username: str, active: bool, *, by: str) -> None:
        user = self._require(username)
        if not active and "engenharia" in user.grants and self._active_engineers(username) == 0:
            raise Refused("a estação precisa de um usuário de engenharia ativo")
        self.db.execute("UPDATE users SET active=? WHERE username=?", (1 if active else 0, username))
        self.db.execute("UPDATE sessions SET ended=1 WHERE username=?", (username,))
        self._log(by, username, "reativado" if active else "desativado")

    def reset_password(self, username: str, new_password: str, *, by: str, must_change: bool = True) -> None:
        self._require(username)
        self._check_password(new_password)
        self.db.execute("UPDATE users SET password=?, must_change=? WHERE username=?",
                        (hash_password(new_password), 1 if must_change else 0, username))
        self._log(by, username, "senha_redefinida")

    def change_password(self, username: str, old: str, new: str) -> None:
        self.authenticate(username, old, allow_must_change=True)
        if old == new:
            raise AuthError("a nova senha precisa ser diferente da atual")
        self._check_password(new)
        self.db.execute("UPDATE users SET password=?, must_change=0 WHERE username=?", (hash_password(new), username))
        self._log(username, username, "senha_trocada")

    def _check_password(self, password: str) -> None:
        if len(password) < MIN_PASSWORD:
            raise AuthError(f"a senha precisa de pelo menos {MIN_PASSWORD} caracteres")

    def _require(self, username: str) -> User:
        user = self.get(username)
        if user is None:
            raise AuthError(f"usuário desconhecido: {username}")
        return user

    # -- authentication and sessions -----------------------------------------------------------
    def authenticate(self, username: str, password: str, *, allow_must_change: bool = False) -> User:
        row = self.db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row is None or not row["active"] or not check_password(password, row["password"]):
            time.sleep(self.failure_delay)
            raise AuthError("usuário ou senha incorretos")
        user = self._user(row)
        if user.must_change and not allow_must_change:
            raise AuthError("troque a senha inicial antes de entrar")
        return user

    def open_session(self, username: str, channel: str = "cli") -> str:
        self.db.execute("UPDATE sessions SET ended=1 WHERE username=? AND channel=? AND ended=0", (username, channel))
        token = secrets.token_hex(24)
        now = _now().isoformat()
        self.db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,0)", (self._session_key(token, channel), username, channel, now, now))
        self._log(username, username, "entrou", {"canal": channel})
        return token

    @staticmethod
    def _session_key(token: str, channel: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest() if channel == "cockpit" else token

    def session(self, token: str, *, channel: str = "cli", touch: bool = True) -> User | None:
        token = self._session_key(token, channel)
        row = self.db.execute("SELECT * FROM sessions WHERE token=? AND channel=? AND ended=0", (token, channel)).fetchone()
        if row is None:
            return None
        if _now() - datetime.fromisoformat(row["last_used"]) > SESSION_IDLE:
            self.db.execute("UPDATE sessions SET ended=1 WHERE token=?", (token,))
            return None
        user = self.get(row["username"])
        if user is None or not user.active:
            return None
        if touch:
            self.db.execute("UPDATE sessions SET last_used=? WHERE token=?", (_now().isoformat(), token))
        return user

    def session_expiry(self, token: str) -> datetime | None:
        row = self.db.execute("SELECT * FROM sessions WHERE token=? AND ended=0", (token,)).fetchone()
        return datetime.fromisoformat(row["last_used"]) + SESSION_IDLE if row else None

    def end_session(self, token: str, *, channel: str = "cli") -> None:
        token = self._session_key(token, channel)
        row = self.db.execute("SELECT username FROM sessions WHERE token=? AND channel=?", (token, channel)).fetchone()
        if row:
            self.db.execute("UPDATE sessions SET ended=1 WHERE token=?", (token,))
            self._log(row["username"], row["username"], "saiu")

    def recover(self, username: str, new_password: str, *, by: str) -> None:
        user = self._require(username)
        if "engenharia" not in user.grants:
            raise Refused("a recuperação é só para usuários de engenharia")
        self._check_password(new_password)
        self.db.execute("UPDATE users SET password=?, must_change=1, active=1 WHERE username=?",
                        (hash_password(new_password), username))
        self._log(by, username, "recuperado")
