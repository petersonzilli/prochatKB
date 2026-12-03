"""CLI conventions (cli §1): session, active role, exit codes, output formatting."""

from __future__ import annotations

import getpass
import json
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import typer

from aopkb.core import jsonutil
from aopkb.core.errors import AopkbError, ContractError, Refused
from aopkb.core.events import Actor
from aopkb.station.access import Access, run_domain
from aopkb.station.station import Station
from aopkb.station.values import money, show_time
from aopkb.users.store import AuthError, User

OK, USAGE, COMPILE, REFUSED, WAITING, FAILED = 0, 1, 2, 3, 4, 5
_active_domain: ContextVar[str | None] = ContextVar("aopkb_active_domain", default=None)


@dataclass
class Ctx:
    st: Station
    user: User | None
    actor: Actor | None

    @property
    def access(self) -> Access:
        assert self.user is not None and self.actor is not None
        return Access(self.st, self.user, self.actor)

    def acting_on(self, run_id: str, act: str) -> Actor:
        self.actor = self.access.acting_in(run_domain(self.access.run(run_id, act)), act)
        return self.actor


@contextmanager
def select_domain(domain: str | None) -> Iterator[None]:
    token = _active_domain.set(domain)
    try:
        yield
    finally:
        _active_domain.reset(token)


def station() -> Station:
    return Station()


def session_file(st: Station) -> Path:
    return st.home / "sessao.json"


def require_station(st: Station) -> None:
    if not st.initialized():
        fail(f"estação não iniciada em {st.home}. Use: aopkb iniciar --primeiro-usuario <u>", USAGE)


def ctx(papel: str | None = None, *, roles: tuple[str, ...] | None = None, act: str = "", station_wide: bool = False) -> Ctx:
    st = station()
    require_station(st)
    path = session_file(st)
    token = json.loads(path.read_text())["token"] if path.exists() else None
    user = st.users.session(token) if token else None
    if user is None:
        fail("sem sessão aberta ou sessão expirada. Use: aopkb entrar <usuario>", USAGE)
    assert user is not None
    domain = _active_domain.get()
    if domain not in (None, "comum") and domain not in st.catalog().domains:
        fail(f"domínio desconhecido: {domain}")
    eligible = [r for r in user.roles if domain is None or user.can_operate_in(r, domain)]
    role = papel
    if role is None:
        if roles:
            mine = [r for r in eligible if r in roles]
            role = mine[0] if len(mine) == 1 else (eligible[0] if len(eligible) == 1 else None)
        elif len(eligible) == 1:
            role = eligible[0]
    if domain is not None and (not eligible or (role is not None and role not in eligible)):
        actor = Actor("usuario", user=user.username, role=role, name=user.display_name, domain=domain)
        reason = (f"{act or 'comando'} pede o papel {role} no domínio {domain}" if role else
                  f"o usuário {user.username} não tem papel no domínio {domain}")
        raise Access(st, user, actor).refuse(act or "comando", reason)
    if role is None:
        fail(f"escolha o papel ativo com --papel ({', '.join(eligible)})", USAGE)
    if role not in user.roles:
        refuse(st, user.username, role or "", act or "comando", f"o usuário {user.username} não tem o papel {role}")
    actor = Actor("usuario", user=user.username, role=role, name=user.display_name, domain=domain)
    if roles and role not in roles:
        refuse(st, user.username, role or "", act, f"{act} pede o papel {' ou '.join(roles)}; o papel ativo é {role}")
    current = Ctx(st, user, actor)
    if station_wide:
        current.access.require_station_wide(act or "comando")
    return current


def refuse(st: Station, user: str, role: str, act: str, reason: str, run_id: str | None = None) -> None:
    from aopkb.core.events import Event
    st.trail.append(Event("act_refused", run_id=run_id, actor={"kind": "usuario", "user": user, "role": role},
                          data={"act": act, "reason": reason}))
    fail(f"recusado: {reason}", REFUSED)


def fail(message: str, code: int = USAGE) -> None:
    typer.echo(message, err=True)
    raise typer.Exit(code)


def guard(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Maps domain errors to exit codes."""
    import functools

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except typer.Exit:
            raise
        except Refused as exc:
            fail(f"recusado: {exc}", REFUSED)
        except AuthError as exc:
            fail(str(exc), USAGE)
        except ContractError as exc:
            fail(str(exc), USAGE)
        except AopkbError as exc:
            fail(str(exc), USAGE)
        except KeyError as exc:
            fail(f"não encontrado: {exc}", USAGE)
    return wrapper


def password(env: str, prompt: str, confirm: bool = False) -> str:
    value = os.environ.get(env)
    if value:
        return value
    if not sys.stdin.isatty():
        fail(f"informe a senha em {env} ou num terminal interativo", USAGE)
    first = getpass.getpass(prompt)
    if confirm and getpass.getpass("Repita: ") != first:
        fail("as senhas não conferem", USAGE)
    return first


def out_json(obj: Any) -> None:
    typer.echo(jsonutil.dumps(obj, indent=2))


def fmt_value(v: Any, depth: int = 0) -> str:
    if isinstance(v, dict):
        if "v" in v and "m" in v:
            return fmt_value(v["v"], depth)
        if set(v) == {"desfecho"}:
            return f"desfecho {v['desfecho']}"
        inner = ", ".join(f"{k}: {fmt_value(x, depth + 1)}" for k, x in v.items())
        return "{" + inner + "}" if depth else inner
    if isinstance(v, list):
        return "[" + "; ".join(fmt_value(x, depth + 1) for x in v) + "]"
    return str(v)


__all__ = ["COMPILE", "FAILED", "OK", "REFUSED", "USAGE", "WAITING", "Ctx", "ctx", "fail", "fmt_value", "guard", "money",
           "out_json", "password", "refuse", "show_time", "station"]
