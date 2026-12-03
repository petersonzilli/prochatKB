"""The cockpit presents station operations and reads their recorded results."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from hmac import compare_digest
from pathlib import Path
from secrets import token_urlsafe
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.applications import Starlette
from starlette.datastructures import FormData
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from aopkb.core import history, jsonutil
from aopkb.core.errors import AopkbError, Refused
from aopkb.core.events import Actor
from aopkb.harness.process import ProcessHarness
from aopkb.replay.engine import replay
from aopkb.station.access import Access, run_domain
from aopkb.station.instructions import inspect
from aopkb.station.reading import audit_trail, run_view
from aopkb.station.station import Station
from aopkb.station.values import show_time
from aopkb.users.store import AuthError, User

BOLETA = "transacional.capital_giro/conferir_boleta"
HERE = Path(__file__).parent
LOG = logging.getLogger(__name__)
SESSION = "aopkb_cockpit"
CSRF = "aopkb_cockpit_form"
SCOPE = "aopkb_cockpit_scope"
CHANNEL = "cockpit"
FINISHED = {"concluida", "falhou", "abandonada"}
Endpoint = Callable[[Request, Station, Access, FormData], Awaitable[Response]]


def pretty(data: Any) -> str:
    return jsonutil.dumps(data, indent=2)


def clock(value: str | None) -> str:
    return show_time(value) if value else ""


def scopes(st: Station, user: User) -> dict[str, Actor]:
    out = {}
    for role in user.roles:
        domains = user.domains_for(role)
        if role in user.grants:
            out[role] = Actor("usuario", user=user.username, role=role, name=user.display_name)
            domains = sorted(st.catalog().domains)
        for domain in domains:
            out[f"{role}@{domain}"] = Actor("usuario", user=user.username, role=role, name=user.display_name, domain=domain)
    return out


def selected_scope(request: Request, options: dict[str, Actor]) -> str:
    selected = request.cookies.get(SCOPE)
    if selected is not None:
        if selected not in options:
            raise Refused("O papel da sessão mudou. Saia e entre para escolher uma concessão ativa.")
        return selected
    return "operador@transacional" if "operador@transacional" in options else next(iter(options))


def create_app(factory: Callable[[], Station] = Station) -> Starlette:
    templates = Environment(loader=FileSystemLoader(HERE), autoescape=select_autoescape())
    templates.filters.update(pretty=pretty, clock=clock)
    jobs: dict[str, asyncio.Task[None]] = {}
    again: set[str] = set()
    errors: dict[str, str] = {}

    def page(request: Request, *, status: int = 200, **data: Any) -> HTMLResponse:
        return HTMLResponse(templates.get_template("page.html").render(csrf=request.state.csrf, **data), status)

    async def problem(request: Request, exc: Exception) -> Response:
        if isinstance(exc, HTTPException):
            if exc.status_code == 401:
                if request.url.path.endswith("/estado"):
                    return JSONResponse({"sessao": "encerrada"}, 401)
                return RedirectResponse("/entrar", 303)
            return page(request, status=exc.status_code, error=exc.detail)
        return page(request, status=403 if isinstance(exc, Refused) else 400, error=str(exc))

    def get_form_token(request: Request) -> str:
        token = request.cookies.get(CSRF, "")
        return token if re.fullmatch(r"[A-Za-z0-9_-]{32}", token) else ""

    def form_value(form: FormData, name: str) -> str:
        value = form.get(name, "")
        return value if isinstance(value, str) else ""

    async def form_for(request: Request) -> FormData:
        if request.method != "POST":
            return FormData()
        origin = request.headers.get("origin")
        if origin is not None and origin != f"{request.url.scheme}://{request.url.netloc}":
            raise HTTPException(403, "Formulário de outra origem.")
        form = await request.form(max_files=0, max_fields=12)
        expected = get_form_token(request)
        supplied = form_value(form, "csrf")
        if not expected or not supplied.isascii() or not compare_digest(supplied, expected):
            raise HTTPException(403, "O formulário expirou. Atualize a página e tente novamente.")
        return form

    def authenticated(handler: Endpoint) -> Callable[[Request], Awaitable[Response]]:
        async def endpoint(request: Request) -> Response:
            form = await form_for(request)
            st = factory()
            try:
                token = request.cookies.get(SESSION, "")
                user = st.users.session(token, channel=CHANNEL, touch=not request.url.path.endswith("/estado")) if token else None
                if user is None:
                    raise HTTPException(401)
                options = scopes(st, user)
                scope = selected_scope(request, options)
                if request.method == "POST" and form_value(form, "scope") != scope:
                    raise Refused("O papel ativo mudou. Atualize a página antes de agir.")
                request.state.account = user.username
                request.state.options = options
                request.state.scope = scope
                return await handler(request, st, Access(st, user, options[scope]), form)
            finally:
                st.close()

        return endpoint

    def view(request: Request, **data: Any) -> HTMLResponse:
        return page(request, account=request.state.account, options=request.state.options, scope=request.state.scope, **data)

    def cookie(response: Response, name: str, value: str) -> None:
        response.set_cookie(name, value, httponly=True, samesite="strict")

    async def login(request: Request) -> Response:
        if request.method == "GET":
            return page(request, login=True)
        form = await form_for(request)
        st = factory()
        try:
            if not st.initialized():
                raise AopkbError("Estação não iniciada. Prepare uma estação antes de abrir o Cockpit.")
            try:
                user = await asyncio.to_thread(st.users.authenticate, form_value(form, "usuario"), form_value(form, "senha"))
            except AuthError as exc:
                return page(request, status=401, login=True, error=str(exc))
            old = request.cookies.get(SESSION)
            if old:
                st.users.end_session(old, channel=CHANNEL)
            response = RedirectResponse("/", 303)
            cookie(response, SESSION, st.users.open_session(user.username, CHANNEL))
            response.delete_cookie(SCOPE)
            return response
        finally:
            st.close()

    async def logout(request: Request) -> Response:
        await form_for(request)
        st = factory()
        try:
            st.users.end_session(request.cookies.get(SESSION, ""), channel=CHANNEL)
        finally:
            st.close()
        response = RedirectResponse("/entrar", 303)
        response.delete_cookie(SESSION)
        response.delete_cookie(SCOPE)
        return response

    async def scope_change(request: Request, st: Station, access: Access, form: FormData) -> Response:
        selected = form_value(form, "selecionado")
        if selected not in request.state.options:
            raise access.refuse("selecionar papel", "A concessão solicitada não está disponível.")
        response = RedirectResponse("/", 303)
        cookie(response, SCOPE, selected)
        return response

    def conduct(run_id: str) -> None:
        st = factory()
        try:
            asyncio.run(ProcessHarness(st).conduct(run_id))
        finally:
            st.close()

    def resume(run_id: str) -> None:
        if run_id in jobs:
            again.add(run_id)
            return

        async def worker() -> None:
            errors.pop(run_id, None)
            try:
                while True:
                    await asyncio.to_thread(conduct, run_id)
                    if run_id not in again:
                        break
                    again.discard(run_id)
            except AopkbError as exc:
                errors[run_id] = str(exc)
            except Exception:
                errors[run_id] = "A condução encontrou um erro. Consulte o log do Cockpit."
                LOG.exception("Falha ao conduzir %s", run_id)
            finally:
                jobs.pop(run_id, None)
                again.discard(run_id)

        jobs[run_id] = asyncio.create_task(worker())

    async def home(request: Request, st: Station, access: Access, form: FormData) -> Response:
        rows = [row for row in reversed(access.runs()) if row["aop"] == BOLETA and not row["test"]]
        for row in rows:
            row["estado"] = history.run_state(st.trail.events(row["run_id"]), st.trail.is_conducted(row["run_id"]))
        can_start = access.actor.role == "operador" and access.in_domain("transacional") and st.registry.latest(BOLETA) is not None
        standard = st.home / "controlado" / "boleta-cockpit-normal.json"
        normal = request.query_params.get("caso") == "normal" and standard.is_file()
        sample = standard if normal else st.home / "controlado" / "boleta-cockpit.json"
        return view(request, home=True, rows=rows, can_start=can_start,
                    normal=normal, sample_choices=can_start and standard.is_file(),
                    sample=sample.read_text(encoding="utf-8") if can_start and sample.is_file() else "")

    async def start(request: Request, st: Station, access: Access, form: FormData) -> Response:
        if access.actor.role != "operador":
            raise access.refuse("executar", "A abertura da boleta pede o papel operador.")
        actor = access.acting_in("transacional", "executar")
        mode = form_value(form, "modo")
        if mode not in {"controlado", "ao_vivo"}:
            raise AopkbError("Selecione o modo de execução.")
        try:
            boleta = jsonutil.loads(form_value(form, "boleta"))
        except ValueError:
            raise AopkbError("A boleta precisa estar em JSON válido.") from None
        if not isinstance(boleta, dict):
            raise AopkbError("Informe a boleta como um objeto JSON.")
        conduction = form_value(form, "conducao") or "pendencia"
        if conduction not in {"instrucao", "pendencia"}:
            raise AopkbError("Selecione a forma de condução.")
        guided = conduction == "instrucao"
        run_id = await ProcessHarness(st).admit(BOLETA, None, {"boleta": boleta}, actor, mode=mode,
                                                supervision="passo_a_passo" if guided else None, every_instruction=guided)
        resume(run_id)
        return RedirectResponse(f"/execucoes/{run_id}", 303)

    def permitted_run(request: Request, access: Access, act: str) -> str:
        run_id = request.path_params["run_id"]
        row = access.run(run_id, act)
        if row["aop"] != BOLETA:
            raise HTTPException(404, "Esta tela acompanha execuções da conferência de boleta.")
        return run_id

    def active(st: Station, run_id: str) -> bool:
        return run_id in jobs or st.trail.is_conducted(run_id)

    async def execution(request: Request, st: Station, access: Access, form: FormData) -> Response:
        run_id = permitted_run(request, access, "consultar execução")
        return execution_page(request, st, access, run_id)

    def execution_page(request: Request, st: Station, access: Access, run_id: str, **data: Any) -> HTMLResponse:
        running = active(st, run_id)
        run = run_view(st, run_id)
        events = st.trail.events(run_id)
        selected = request.query_params.get("instrucao", "")
        selected_id = int(selected) if selected.isascii() and selected.isdecimal() and len(selected) <= 20 else None
        inspection = inspect(st, events, selected_id)
        pending = []
        for item, detail in zip(history.open_items(events), history.pending(events), strict=True):
            opened, kind = item
            revision_id = opened.data.get("revision_id")
            revision = st.trail.get_revision(revision_id) if kind == "authorize" and revision_id else None
            gap = opened.data.get("gap")
            diagnosis = next((e.data.get("diagnostico") for e in reversed(events)
                              if e.type == "diagnosis_finished" and list(e.address) == gap), None) if gap else None
            already_signed = any(e.type == "authorization_granted" and e.address == opened.address
                                 and (e.event_id or 0) > (opened.event_id or 0)
                                 and (e.actor or {}).get("user") == access.user.username for e in events)
            pending.append(dict(detail=detail, opened=opened.event_id, diagnosis=diagnosis, kind=kind,
                                plan=enumerate(revision.text.splitlines(), 1) if revision else None,
                                can_authorize=bool(revision) and not already_signed
                                and access.actor.role in opened.data.get("roles", [])))
        return view(request, run=run, running=running, pending=pending, trail=audit_trail(st, run_id), inspection=inspection,
                    recover=not running and run["estado"] not in FINISHED and not pending,
                    active_role=access.actor.role, error=errors.get(run_id), **data)

    async def status(request: Request, st: Station, access: Access, form: FormData) -> Response:
        run_id = permitted_run(request, access, "acompanhar execução")
        events = st.trail.events(run_id)
        return JSONResponse({"ativo": active(st, run_id), "evento": events[-1].event_id if events else None})

    async def advance(request: Request, st: Station, access: Access, form: FormData) -> Response:
        run_id = permitted_run(request, access, "avançar")
        if access.actor.role != "operador":
            raise access.refuse("avançar", "O avanço pede o papel operador.", run_id)
        if active(st, run_id):
            raise HTTPException(409, "A execução está em andamento. Aguarde a próxima pausa.")
        try:
            opened = int(form_value(form, "abertura"))
        except ValueError:
            raise AopkbError("A instrução exibida é obrigatória.") from None
        actor = access.acting_in("transacional", "avançar")
        ProcessHarness(st).release(run_id, form_value(form, "chamada"), actor, expected_event=opened)
        resume(run_id)
        return RedirectResponse(f"/execucoes/{run_id}", 303)

    async def authorize(request: Request, st: Station, access: Access, form: FormData) -> Response:
        run_id = permitted_run(request, access, "decidir plano")
        if form_value(form, "decisao") not in {"autorizar", "recusar"}:
            raise AopkbError("Selecione uma decisão.")
        try:
            opened = int(form_value(form, "abertura"))
        except ValueError:
            raise AopkbError("A revisão exibida é obrigatória.") from None
        actor = access.acting_in(run_domain(access.run(run_id, "decidir plano")), "decidir plano")
        ProcessHarness(st).authorize(run_id, request.path_params["call_id"], actor, form_value(form, "justificativa"),
                                     refuse=form_value(form, "decisao") == "recusar", expected_event=opened)
        resume(run_id)
        return RedirectResponse(f"/execucoes/{run_id}", 303)

    async def retry(request: Request, st: Station, access: Access, form: FormData) -> Response:
        run_id = permitted_run(request, access, "retomar")
        if access.actor.role != "operador":
            raise access.refuse("retomar", "A retomada pede o papel operador.", run_id)
        row = access.run(run_id, "retomar")
        actor = access.acting_in(run_domain(row), "retomar")
        call = form_value(form, "chamada")
        if call:
            ProcessHarness(st).retry(run_id, call, actor)
        resume(run_id)
        return RedirectResponse(f"/execucoes/{run_id}", 303)

    async def verify(request: Request, st: Station, access: Access, form: FormData) -> Response:
        run_id = permitted_run(request, access, "reproduzir execução")
        result = await replay(st.trail, run_id, st.functions)
        return execution_page(request, st, access, run_id, replay=result)

    async def evidence(request: Request, st: Station, access: Access, form: FormData) -> Response:
        run_id = permitted_run(request, access, "ler evidência")
        digest = request.path_params["digest"]
        access.run_evidence(run_id, digest)
        row = st.trail.evidence_row(digest)
        if row is None:
            raise HTTPException(404, "Evidência indisponível.")
        content = st.trail.read_evidence(digest)
        if row["media_type"] in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
            return Response(content, media_type=row["media_type"])
        return view(request, evidence=content.decode("utf-8", "replace"), evidence_run=run_id, digest=digest)

    routes = [
        Route("/", authenticated(home)), Route("/entrar", login, methods=["GET", "POST"]), Route("/sair", logout, methods=["POST"]),
        Route("/escopo", authenticated(scope_change), methods=["POST"]),
        Route("/execucoes", authenticated(start), methods=["POST"]),
        Route("/execucoes/{run_id}", authenticated(execution)),
        Route("/execucoes/{run_id}/estado", authenticated(status)),
        Route("/execucoes/{run_id}/avancar", authenticated(advance), methods=["POST"]),
        Route("/execucoes/{run_id}/planos/{call_id}", authenticated(authorize), methods=["POST"]),
        Route("/execucoes/{run_id}/retomar", authenticated(retry), methods=["POST"]),
        Route("/execucoes/{run_id}/replay", authenticated(verify), methods=["POST"]),
        Route("/execucoes/{run_id}/evidencias/{digest}", authenticated(evidence)),
        Route("/estilo.css", lambda request: FileResponse(HERE / "style.css", media_type="text/css")),
        Route("/acompanhar.js", lambda request: FileResponse(HERE / "poll.js", media_type="text/javascript")),
    ]
    app = Starlette(routes=routes, exception_handlers={AopkbError: problem, HTTPException: problem},
                    middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])])

    async def protect(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        token = get_form_token(request)
        request.state.csrf = token or token_urlsafe(24)
        response = await call_next(request)
        if not token:
            cookie(response, CSRF, request.state.csrf)
        response.headers.update({
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; form-action 'self'; object-src 'none'; base-uri 'none'",
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            # Keep Origin on the browser's same-origin form submissions.
            "Referrer-Policy": "same-origin",
            "Cache-Control": "no-store",
        })
        return response

    app.add_middleware(BaseHTTPMiddleware, dispatch=protect)
    return app
