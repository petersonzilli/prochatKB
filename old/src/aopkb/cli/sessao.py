"""Usuarios e sessao na linha de comando (D-85, D-86, INT-64 a INT-67, docs/users-experiences.md, secao 10).

Todo comando, salvo os de `EXEMPT`, pede uma sessao aberta com `aopkb entrar`. O usuario vem da sessao, e o papel
ativo de cada ato vem de `--papel`, entre os papeis do usuario.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import typer

from aopkb.core.records import Actor
from aopkb.station.station import home_dir
from aopkb.users import ROLES, SessionError, User, UserError, UserStore

from .comum import BEFORE_COMMAND, EXIT_REFUSED, EXIT_USAGE, fail

CHANNEL = "cli"
USERS_FILE = "usuarios.sqlite"
SESSION_FILE = "sessao.json"
# Comandos que nao pedem sessao: abrem ou encerram a sessao, criam a estacao ou a restauram numa pasta vazia,
# a recuperacao local da senha, feita por quem e dono da pasta da estacao (D-86), e o painel, que tem a propria entrada.
EXEMPT = {("iniciar",), ("entrar",), ("sair",), ("painel",), ("estacao", "restaurar"), ("usuario", "recuperar")}
INITIAL_ALLOWED = {("senha",), ("sair",), ("quem",)}  # com a senha inicial, so isto ate troca-la

_current: User | None = None


def store(home: Path | None = None) -> UserStore:
    return UserStore((home or home_dir()) / USERS_FILE)


def gate(command: tuple[str, ...]) -> None:
    """Confere a sessao antes do comando. Guarda o usuario para os atos do comando."""
    global _current
    _current = None
    if command[:1] in EXEMPT or command[:2] in EXEMPT:
        return
    home = home_dir()
    if (home / "arquivo.yaml").exists():
        return  # estacao arquivada: so auditoria, pelo codigo da epoca (D-83, D-86)
    if not (home / USERS_FILE).exists():
        if any((home / part).exists() for part in ("trilha.sqlite", "base")):
            raise fail(f"a estacao em {home} ainda nao tem usuarios. Crie o primeiro, de engenharia, com: aopkb iniciar", EXIT_USAGE)
        return  # nao ha estacao: o comando diz o que falta
    user, _ = current_session(home)
    if user.trocar_senha and command[:1] not in INITIAL_ALLOWED:
        raise fail("troque a senha inicial antes de continuar: aopkb senha", EXIT_USAGE)
    _current = user


def current_session(home: Path | None = None, *, touch: bool = True) -> tuple[User, datetime]:
    home = home or home_dir()
    path = home / SESSION_FILE
    if not path.exists():
        raise fail("sem sessao: entre com aopkb entrar", EXIT_USAGE)
    try:
        token = json.loads(path.read_text(encoding="utf-8"))["token"]
        users = store(home)
        try:
            return users.session_user(token, CHANNEL, touch=touch)
        finally:
            users.close()
    except SessionError as error:
        path.unlink(missing_ok=True)
        raise fail(f"{error}: entre com aopkb entrar", EXIT_USAGE) from error
    except (OSError, ValueError, KeyError) as error:
        raise fail(f"sessao ilegivel em {path}: entre de novo com aopkb entrar", EXIT_USAGE) from error


def acting(papel: str | None, *, allowed: tuple[str, ...] = ROLES) -> Actor:
    """O usuario da sessao com o papel ativo do ato. Recusa um papel que o usuario nao tem (INT-65)."""
    user = _current
    if user is None:
        if (home_dir() / "arquivo.yaml").exists():
            raise fail("estacao arquivada: so a auditoria e o replay, pelo codigo da epoca (D-83)", EXIT_REFUSED)
        user, _ = current_session()
    return role_of(user, papel, allowed=allowed)


def role_of(user: User, papel: str | None, *, allowed: tuple[str, ...] = ROLES) -> Actor:
    """O usuario com o papel ativo do ato, entre os papeis dele e os que o ato aceita."""
    if papel is None:
        if len(user.papeis) != 1:
            raise fail(f"informe o papel deste ato com --papel: {', '.join(user.papeis)}", EXIT_USAGE)
        papel = user.papeis[0]
    if papel not in ROLES:
        raise fail(f"papel desconhecido: {papel} (papeis: {', '.join(ROLES)})", EXIT_USAGE)
    if papel not in user.papeis:
        raise fail(
            f"ato recusado: o usuario {user.usuario} nao tem o papel `{papel}` (papeis dele: {', '.join(user.papeis)})", EXIT_REFUSED
        )
    if papel not in allowed:
        raise fail(f"ato recusado: o papel `{papel}` nao pode fazer isto (papeis: {', '.join(allowed)})", EXIT_REFUSED)
    return Actor(usuario=user.usuario, papel=papel)


def ask_password(label: str = "Senha", env: str = "AOPKB_SENHA") -> str:
    """A senha, sem eco. Para testes e automacao, de uma variavel de ambiente. Nunca vai para a saida (INT-67)."""
    return os.environ.get(env) or typer.prompt(label, hide_input=True)


def ask_new_password(label: str = "Senha nova", env: str = "AOPKB_SENHA_NOVA") -> str:
    return os.environ.get(env) or typer.prompt(label, hide_input=True, confirmation_prompt="Repita a senha")


def save_session(home: Path, token: str) -> None:
    path = home / SESSION_FILE
    path.touch(mode=0o600)
    path.chmod(0o600)
    path.write_text(json.dumps({"token": token}), encoding="utf-8")


def guarded[T](action: Callable[[], T]) -> T:
    """Converte a recusa do cadastro em saida de erro."""
    try:
        return action()
    except UserError as error:
        raise fail(str(error), EXIT_USAGE) from error


def _before_command(args: list[str]) -> None:
    """Chamado pelo grupo raiz com os argumentos do comando, antes de ele rodar."""
    if "--help" in args or "-h" in args:
        return
    words = [arg for arg in args if not arg.startswith("-")]
    gate(tuple(words[:2]))


BEFORE_COMMAND.append(_before_command)
