"""O cadastro de usuarios em `usuarios.sqlite` (D-86).

Os usuarios sao mutaveis: papeis, situacao e senha mudam. Cada mudanca vai para `user_history`, que e so de
acrescimo e nunca guarda a senha (INT-66). As sessoes ficam na mesma base, separadas por canal (`cli`, `painel`):
abrir uma sessao num canal encerra a anterior desse canal, e uma sessao termina com 30 minutos sem uso (INT-67).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from aopkb.core.errors import AopkbError

ROLES = ("operador", "arquiteto", "engenharia", "auditoria")
ADMIN_ROLE = "engenharia"
PASSWORD_MIN = 8
SESSION_IDLE = timedelta(minutes=30)
CHANNELS = ("cli", "painel")
FAILURE_DELAY = 1.0  # segundos de espera depois de uma senha errada (D-86)
SCHEMA_VERSION = 1
_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}

_SCHEMA = """
CREATE TABLE users (
    usuario TEXT PRIMARY KEY, nome TEXT NOT NULL, senha TEXT NOT NULL, papeis TEXT NOT NULL,
    ativo INTEGER NOT NULL, trocar_senha INTEGER NOT NULL, criado_em TEXT NOT NULL, ultima_entrada TEXT
);
CREATE TABLE user_history (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, usuario TEXT NOT NULL, ato TEXT NOT NULL, dados TEXT NOT NULL,
    por TEXT NOT NULL, em TEXT NOT NULL
);
CREATE TRIGGER user_history_no_update BEFORE UPDATE ON user_history
BEGIN SELECT RAISE(ABORT, 'o historico de usuarios e so de acrescimo'); END;
CREATE TRIGGER user_history_no_delete BEFORE DELETE ON user_history
BEGIN SELECT RAISE(ABORT, 'o historico de usuarios e so de acrescimo'); END;
CREATE TABLE sessions (
    token_sha256 TEXT PRIMARY KEY, usuario TEXT NOT NULL, canal TEXT NOT NULL, criada_em TEXT NOT NULL,
    ultimo_uso TEXT NOT NULL, encerrada INTEGER NOT NULL DEFAULT 0
);
"""


class UserError(AopkbError):
    """Um ato no cadastro foi recusado. A mensagem diz por que."""


class AuthError(UserError):
    """Usuario ou senha nao conferem. A mensagem nao diz qual dos dois."""


class SessionError(UserError):
    """Nao ha sessao, ou ela terminou."""


@dataclass(frozen=True)
class User:
    usuario: str
    nome: str
    papeis: tuple[str, ...]
    ativo: bool
    trocar_senha: bool
    criado_em: datetime
    ultima_entrada: datetime | None


@dataclass(frozen=True)
class Session:
    token: str  # so quem abriu a sessao o conhece: a base guarda o hash
    usuario: str
    canal: str


@dataclass(frozen=True)
class HistoryEntry:
    seq: int
    usuario: str
    ato: str
    dados: dict[str, Any]
    por: str
    em: datetime


def hash_password(senha: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(senha.encode("utf-8"), salt=salt, dklen=32, **_SCRYPT)
    encode = lambda value: base64.b64encode(value).decode("ascii")  # noqa: E731
    return f"scrypt${_SCRYPT['n']}${_SCRYPT['r']}${_SCRYPT['p']}${encode(salt)}${encode(digest)}"


def check_password(senha: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        found = hashlib.scrypt(senha.encode("utf-8"), salt=base64.b64decode(salt), dklen=32, n=int(n), r=int(r), p=int(p))
    except ValueError:
        return False
    return hmac.compare_digest(found, base64.b64decode(digest))


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


class UserStore:
    """O cadastro de uma estacao. Cria a base se ela nao existir."""

    def __init__(self, path: Path, *, clock: Callable[[], datetime] | None = None) -> None:
        self.path = Path(path)
        self._clock = clock or (lambda: datetime.now(UTC))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = not self.path.exists()
        self._db = sqlite3.connect(self.path, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        if new:
            self.path.chmod(0o600)  # tem os hashes das senhas
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            self._db.executescript(f"BEGIN IMMEDIATE;\n{_SCHEMA}\nPRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")
        elif version != SCHEMA_VERSION:
            raise UserError(f"versao de esquema desconhecida do cadastro de usuarios: {version}")

    def close(self) -> None:
        self._db.close()

    # --- leitura ---------------------------------------------------------------

    def users(self) -> list[User]:
        return [_user(row) for row in self._db.execute("SELECT * FROM users ORDER BY usuario")]

    def get(self, usuario: str) -> User:
        row = self._db.execute("SELECT * FROM users WHERE usuario = ?", (usuario,)).fetchone()
        if row is None:
            raise UserError(f"usuario nao encontrado: {usuario}")
        return _user(row)

    def history(self, usuario: str | None = None) -> list[HistoryEntry]:
        rows = self._db.execute(
            "SELECT * FROM user_history" + (" WHERE usuario = ?" if usuario else "") + " ORDER BY seq", (usuario,) if usuario else ()
        )
        return [
            HistoryEntry(row["seq"], row["usuario"], row["ato"], json.loads(row["dados"]), row["por"], datetime.fromisoformat(row["em"]))
            for row in rows
        ]

    # --- cadastro, so por Engenharia (a cli confere o papel) -------------------

    def create(self, usuario: str, nome: str, papeis: Iterable[str], senha: str, *, por: str, trocar_senha: bool = True) -> User:
        if not _NAME.match(usuario):
            raise UserError("o nome de usuario tem de 2 a 32 caracteres: letras minusculas, numeros, ponto, hifen e sublinhado")
        roles = _roles(papeis)
        _check_password(senha)
        if self._db.execute("SELECT 1 FROM users WHERE usuario = ?", (usuario,)).fetchone():
            raise UserError(f"o usuario {usuario} ja existe")
        now = self._now()
        with self._tx():
            self._db.execute(
                "INSERT INTO users VALUES (?, ?, ?, ?, 1, ?, ?, NULL)",
                (usuario, nome.strip() or usuario, hash_password(senha), json.dumps(roles), int(trocar_senha), now),
            )
            self._log(usuario, "criado", {"nome": nome.strip() or usuario, "papeis": list(roles)}, por, now)
        return self.get(usuario)

    def set_roles(self, usuario: str, papeis: Iterable[str], *, por: str) -> User:
        roles = _roles(papeis)
        current = self.get(usuario)
        self._keep_admin(usuario, roles, current.ativo)
        with self._tx():
            self._db.execute("UPDATE users SET papeis = ? WHERE usuario = ?", (json.dumps(roles), usuario))
            self._log(usuario, "papeis", {"antes": list(current.papeis), "depois": list(roles)}, por, self._now())
        return self.get(usuario)

    def reset_password(self, usuario: str, senha: str, *, por: str, ato: str = "senha_redefinida") -> User:
        self.get(usuario)
        _check_password(senha)
        with self._tx():
            self._db.execute("UPDATE users SET senha = ?, trocar_senha = 1 WHERE usuario = ?", (hash_password(senha), usuario))
            self._db.execute("UPDATE sessions SET encerrada = 1 WHERE usuario = ?", (usuario,))
            self._log(usuario, ato, {}, por, self._now())
        return self.get(usuario)

    def set_active(self, usuario: str, ativo: bool, *, por: str) -> User:
        current = self.get(usuario)
        if not ativo:
            self._keep_admin(usuario, current.papeis, False)
        with self._tx():
            self._db.execute("UPDATE users SET ativo = ? WHERE usuario = ?", (int(ativo), usuario))
            if not ativo:
                self._db.execute("UPDATE sessions SET encerrada = 1 WHERE usuario = ?", (usuario,))
            self._log(usuario, "reativado" if ativo else "desativado", {}, por, self._now())
        return self.get(usuario)

    # --- o proprio usuario -----------------------------------------------------

    def change_password(self, usuario: str, atual: str, nova: str) -> User:
        self.authenticate(usuario, atual)
        _check_password(nova)
        if atual == nova:
            raise UserError("a senha nova precisa ser diferente da atual")
        with self._tx():
            self._db.execute("UPDATE users SET senha = ?, trocar_senha = 0 WHERE usuario = ?", (hash_password(nova), usuario))
            self._log(usuario, "senha_trocada", {}, usuario, self._now())
        return self.get(usuario)

    def authenticate(self, usuario: str, senha: str) -> User:
        row = self._db.execute("SELECT * FROM users WHERE usuario = ?", (usuario,)).fetchone()
        if row is None or not row["ativo"] or not check_password(senha, row["senha"]):
            time.sleep(FAILURE_DELAY)
            raise AuthError("usuario ou senha nao conferem")
        return _user(row)

    # --- sessoes -------------------------------------------------------------

    def open_session(self, usuario: str, canal: str) -> Session:
        """Abre a sessao de um usuario ja autenticado. Encerra a anterior do mesmo canal: uma pessoa por vez."""
        if canal not in CHANNELS:
            raise UserError(f"canal desconhecido: {canal}")
        token = secrets.token_urlsafe(32)
        now = self._now()
        with self._tx():
            self._db.execute("UPDATE sessions SET encerrada = 1 WHERE canal = ? AND encerrada = 0", (canal,))
            self._db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?, 0)", (_token_hash(token), usuario, canal, now, now))
            self._db.execute("UPDATE users SET ultima_entrada = ? WHERE usuario = ?", (now, usuario))
        return Session(token, usuario, canal)

    def session_user(self, token: str, canal: str, *, touch: bool = True) -> tuple[User, datetime]:
        """O usuario da sessao e quando ela expira. Usar a sessao a renova (30 minutos a partir de agora)."""
        row = self._db.execute("SELECT * FROM sessions WHERE token_sha256 = ? AND canal = ?", (_token_hash(token), canal)).fetchone()
        if row is None or row["encerrada"]:
            raise SessionError("sem sessao")
        now = self._clock()
        if now - datetime.fromisoformat(row["ultimo_uso"]) > SESSION_IDLE:
            self._db.execute("UPDATE sessions SET encerrada = 1 WHERE token_sha256 = ?", (row["token_sha256"],))
            raise SessionError(f"a sessao terminou depois de {int(SESSION_IDLE.total_seconds() // 60)} minutos sem uso")
        user = self.get(row["usuario"])
        if not user.ativo:
            raise SessionError("o usuario foi desativado")
        last = now if touch else datetime.fromisoformat(row["ultimo_uso"])
        if touch:
            self._db.execute(
                "UPDATE sessions SET ultimo_uso = ? WHERE token_sha256 = ?", (now.isoformat(timespec="seconds"), row["token_sha256"])
            )
        return user, last + SESSION_IDLE

    def close_session(self, token: str) -> None:
        self._db.execute("UPDATE sessions SET encerrada = 1 WHERE token_sha256 = ?", (_token_hash(token),))

    # --- copia para o backup -------------------------------------------------

    def copy_to(self, target: Path) -> None:
        """Uma copia consistente do cadastro, sem as sessoes: elas sao da maquina e do momento."""
        copy = sqlite3.connect(target)
        with copy:
            self._db.backup(copy)
        copy.execute("DELETE FROM sessions")
        copy.commit()
        copy.execute("VACUUM")
        copy.close()
        Path(target).chmod(0o600)

    # --- partes internas -----------------------------------------------------

    def _now(self) -> str:
        return self._clock().isoformat(timespec="seconds")

    def _tx(self) -> Any:
        return _Transaction(self._db)

    def _log(self, usuario: str, ato: str, dados: dict[str, Any], por: str, em: str) -> None:
        self._db.execute(
            "INSERT INTO user_history (usuario, ato, dados, por, em) VALUES (?, ?, ?, ?, ?)",
            (usuario, ato, json.dumps(dados, ensure_ascii=False), por, em),
        )

    def _keep_admin(self, usuario: str, papeis: Iterable[str], ativo: bool) -> None:
        """A estacao sempre tem um usuario ativo de Engenharia (INT-66)."""
        if ativo and ADMIN_ROLE in papeis:
            return
        others = [user for user in self.users() if user.usuario != usuario and user.ativo and ADMIN_ROLE in user.papeis]
        if not others:
            raise UserError("a estacao precisa de ao menos um usuario ativo de engenharia")


class _Transaction:
    def __init__(self, db: sqlite3.Connection) -> None:
        self._db = db

    def __enter__(self) -> None:
        self._db.execute("BEGIN IMMEDIATE")

    def __exit__(self, kind: Any, *_: Any) -> None:
        self._db.execute("COMMIT" if kind is None else "ROLLBACK")


def _roles(papeis: Iterable[str]) -> tuple[str, ...]:
    roles = tuple(dict.fromkeys(papeis))
    unknown = [role for role in roles if role not in ROLES]
    if unknown:
        raise UserError(f"papel desconhecido: {', '.join(unknown)} (papeis: {', '.join(ROLES)})")
    if not roles:
        raise UserError("o usuario precisa de ao menos um papel")
    return tuple(role for role in ROLES if role in roles)


def _check_password(senha: str) -> None:
    if len(senha) < PASSWORD_MIN:
        raise UserError(f"a senha precisa de pelo menos {PASSWORD_MIN} caracteres")


def _user(row: sqlite3.Row) -> User:
    return User(
        usuario=row["usuario"],
        nome=row["nome"],
        papeis=tuple(json.loads(row["papeis"])),
        ativo=bool(row["ativo"]),
        trocar_senha=bool(row["trocar_senha"]),
        criado_em=datetime.fromisoformat(row["criado_em"]),
        ultima_entrada=datetime.fromisoformat(row["ultima_entrada"]) if row["ultima_entrada"] else None,
    )
