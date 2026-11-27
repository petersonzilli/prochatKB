"""O servidor do painel: so em 127.0.0.1, com sessao por cookie, papel ativo e protecao contra formulario forjado (D-87, D-88).

As telas usam as mesmas rotinas da linha de comando (`resumo`, `station`, `backup`, `executor`, `studio`, `learning`) e o
mesmo cadastro de usuarios (D-86). As telas de cada papel ficam em arquivos proprios: `base`, `operador`, `auditoria`, `arquiteto`,
`engenharia` e `epoca`.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse, Response
from starlette.routing import Route

from aopkb.station import backup

from . import arquiteto, auditoria, base, engenharia, epoca, operador
from .conducao import Conductor
from .nucleo import CSRF_COOKIE, HERE, Panel, Redirect

ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
log = logging.getLogger("aopkb.painel")
AUTO_BACKUP_CHECK_SECONDS = 600  # de quanto em quanto tempo o painel confere se o backup automatico venceu (PL-07)


async def _auto_backup(home: Path) -> None:
    """Enquanto o painel esta aberto, faz o backup automatico quando ele vence (D-99). Uma falha fica no estado, na tela
    e no registro de operacao."""
    while True:
        try:
            state = await run_in_threadpool(backup.run_auto_if_due, home, datetime.now().astimezone())
        except Exception:  # o laco nao pode morrer: a proxima volta tenta de novo
            log.exception("backup automatico: erro inesperado")
        else:
            if state is not None:
                level = logging.WARNING if state["resultado"] == "falhou" else logging.INFO
                log.log(level, "backup automatico: %s%s", state["resultado"], f" ({state['motivo']})" if state.get("motivo") else "")
        await asyncio.sleep(AUTO_BACKUP_CHECK_SECONDS)


def create_app(home: Path) -> Starlette:
    panel = Panel(home)
    panel.conductor = Conductor(home)

    async def asset(request: Request) -> Response:
        name = request.path_params["name"]
        if name not in ("painel.css", "painel.js"):
            return PlainTextResponse("nao encontrado", status_code=404)
        media = "text/css" if name.endswith(".css") else "text/javascript"
        return Response((HERE / "static" / name).read_text(encoding="utf-8"), media_type=media)

    async def redirect(_: Request, exc: Exception) -> Response:
        return RedirectResponse(exc.url, status_code=303)  # type: ignore[attr-defined]

    async def headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        token = panel.open_request()
        try:
            response = await call_next(request)
        finally:
            panel.close_request(token)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
        )
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        if CSRF_COOKIE not in request.cookies:
            response.set_cookie(CSRF_COOKIE, panel.csrf_of(request), httponly=True, samesite="strict", path="/")
        return response

    routes = [
        *base.routes(panel),
        *operador.routes(panel),
        *auditoria.routes(panel),
        *arquiteto.routes(panel),
        *engenharia.routes(panel),
        *epoca.routes(panel),
        Route("/static/{name}", asset),
    ]
    # O cabecalho Host so pode ser o da propria maquina: barra paginas de fora que apontem um nome para 127.0.0.1.
    middleware = [Middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS), Middleware(BaseHTTPMiddleware, dispatch=headers)]

    @contextlib.asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        task = asyncio.create_task(_auto_backup(home))
        try:
            yield
        finally:
            task.cancel()

    app = Starlette(routes=routes, middleware=middleware, exception_handlers={Redirect: redirect}, lifespan=lifespan)
    app.state.panel = panel
    return app
