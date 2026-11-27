"""Contas e sessoes do CNPJota. A senha fica so como hash; a sessao conta as paginas vistas."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS contas (email TEXT PRIMARY KEY, sal BLOB, hash BLOB);
CREATE TABLE IF NOT EXISTS sessoes (token TEXT PRIMARY KEY, email TEXT, visitas INTEGER DEFAULT 0, em_verificacao INTEGER DEFAULT 0);
"""


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)


class Accounts:
    def __init__(self, path: Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def create(self, email: str, password: str) -> None:
        """Cria a conta ou troca a senha de uma conta que ja existe."""
        salt = secrets.token_bytes(16)
        self._db.execute("INSERT OR REPLACE INTO contas VALUES (?, ?, ?)", (email.strip().lower(), salt, _hash(password, salt)))

    def emails(self) -> list[str]:
        return [row[0] for row in self._db.execute("SELECT email FROM contas ORDER BY email")]

    def sign_in(self, email: str, password: str) -> str | None:
        """Confere a senha e abre uma sessao. Devolve o identificador da sessao."""
        email = email.strip().lower()
        row = self._db.execute("SELECT sal, hash FROM contas WHERE email=?", (email,)).fetchone()
        if row is None or not hmac.compare_digest(_hash(password, row[0]), row[1]):
            return None
        token = secrets.token_urlsafe(32)
        self._db.execute("INSERT INTO sessoes (token, email) VALUES (?, ?)", (token, email))
        return token

    def sign_out(self, token: str) -> None:
        self._db.execute("DELETE FROM sessoes WHERE token=?", (token,))

    def email_of(self, token: str | None) -> str | None:
        row = self._db.execute("SELECT email FROM sessoes WHERE token=?", (token or "",)).fetchone()
        return row[0] if row else None

    def visit(self, token: str, limit: int) -> bool:
        """Conta uma pagina vista. Devolve se a sessao esta em verificacao de acesso."""
        if self._db.execute("SELECT em_verificacao FROM sessoes WHERE token=?", (token,)).fetchone()[0]:
            return True
        self._db.execute("UPDATE sessoes SET visitas = visitas + 1 WHERE token=?", (token,))
        if limit > 0 and self._db.execute("SELECT visitas FROM sessoes WHERE token=?", (token,)).fetchone()[0] > limit:
            self._db.execute("UPDATE sessoes SET em_verificacao=1 WHERE token=?", (token,))
            return True
        return False

    def clear_check(self, token: str) -> None:
        """A pessoa passou a verificacao: a contagem recomeca."""
        self._db.execute("UPDATE sessoes SET em_verificacao=0, visitas=0 WHERE token=?", (token,))
