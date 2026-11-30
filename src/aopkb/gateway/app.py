"""The gateway HTTP application (integrations §3)."""

from __future__ import annotations

import asyncio
import json
import os
import signal
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from aopkb.catalog.loader import Catalog, load
from aopkb.core.errors import ContractError
from aopkb.core.types import validate

from . import pages
from .common import Reply
from .controlado import Controlado, cnpj_plain
from .live import AoVivo


class GatewayState:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.catalog: Catalog | None = None
        self.mtime = 0.0
        self.controlado = Controlado(home / "controlado", home / "manual")
        self.live: AoVivo | None = None
        self.started = datetime.now(UTC).isoformat()

    def cat(self) -> Catalog:
        root = self.home / "base" / "catalogos"
        mtime = max((p.stat().st_mtime for p in root.rglob("*.yaml")), default=0.0)
        if self.catalog is None or mtime != self.mtime:
            self.catalog = load(root)
            self.mtime = mtime
            self.live = None
        return self.catalog

    def resources(self) -> dict[str, dict[str, Any]]:
        out = {}
        for name, r in self.cat().resources.items():
            d = dict(r.__dict__)
            for k in ("ao_vivo", "controlado"):
                if d.get(k):
                    d[k] = d[k].replace("{estacao}", str(self.home))
            out[name] = d
        return out

    def secrets(self) -> dict[str, dict[str, Any]]:
        path = self.home / "segredos.yaml"
        if not path.exists():
            return {}
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    def ao_vivo(self) -> AoVivo:
        if self.live is None:
            self.live = AoVivo(self.resources(), self.secrets(), self.home / "manual")
        return self.live

    def log(self, entry: dict[str, Any]) -> None:
        with open(self.home / "gateway.log", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(entry, em=datetime.now(UTC).isoformat()), ensure_ascii=False, default=str) + "\n")


def reply_json(reply: Reply) -> JSONResponse:
    return JSONResponse(reply.to_obj(), status_code=reply.status if reply.kind != "ok" else 200)


def create_app(home: Path) -> Starlette:
    st = GatewayState(home)

    async def integracao(request: Request) -> Response:
        name = request.path_params["nome"]
        body = await request.json()
        cat = st.cat()
        spec = cat.integrations.get(name)
        entry = {"integracao": name, "execucao": request.headers.get("x-aopkb-execucao"),
                 "chamada": request.headers.get("x-aopkb-chamada"), "usuario": request.headers.get("x-aopkb-usuario")}
        if spec is None:
            st.log({**entry, "status": 404})
            return JSONResponse({"kind": "indisponivel", "reason": f"integração desconhecida: {name}"}, status_code=404)
        scope = [s for s in (request.headers.get("x-aopkb-recursos") or "").split(",") if s]
        if spec.recurso not in scope:
            st.log({**entry, "status": 403})
            return JSONResponse({"kind": "falha", "reason": f"recurso {spec.recurso} fora do escopo da chamada",
                                 "error_kind": "escopo"}, status_code=403)
        inputs = dict(body.get("entradas") or {})
        try:
            for k, ref in spec.entradas.items():
                if k in inputs or not ref.optional:
                    inputs[k] = validate(inputs.get(k), ref, cat.vocab, k)
        except ContractError as exc:
            st.log({**entry, "status": 422})
            return JSONResponse({"kind": "falha", "reason": str(exc), "error_kind": "contrato"}, status_code=422)
        mode = body.get("modo", "controlado")
        key = body.get("chave", "")
        timeout = float(body.get("prazo") or 30)
        if mode == "controlado":
            while st.controlado.switches().get(f"segurar:{name}"):   # a test holds the answer while the channel talks
                await asyncio.sleep(0.02)
            reply = st.controlado.handle(name, spec.recurso, spec.writes, json.loads(json.dumps(inputs, default=_enc)), key)
        else:
            try:
                reply = await asyncio.wait_for(
                    st.ao_vivo().handle(name, spec.recurso, json.loads(json.dumps(inputs, default=_enc)), key, timeout),
                    timeout=timeout)
            except TimeoutError:
                reply = Reply("indisponivel", status=504, reason="tempo esgotado no gateway")
        st.log({**entry, "status": reply.status, "kind": reply.kind, "modo": mode})
        return reply_json(reply)

    async def saude(request: Request) -> Response:
        return JSONResponse({"servico": "aopkb-gateway", "pid": os.getpid(), "estacao": str(home), "desde": st.started})

    async def falha(request: Request) -> Response:
        body = await request.json()
        st.controlado.set_switch(body["nome"], bool(body.get("ligar")))
        return JSONResponse({"falhas": st.controlado.switches()})

    async def relogio(request: Request) -> Response:
        body = await request.json()
        st.controlado.set_clock(body.get("agora"))
        return JSONResponse({"relogio": st.controlado.now().isoformat(), "fixo": bool(body.get("agora"))})

    async def codigo(request: Request) -> Response:
        cliente = request.query_params.get("cliente", "")
        code = st.controlado.last_code(cliente)
        if code is None:
            return JSONResponse({"motivo": f"nenhum código emitido para {cliente}"}, status_code=404)
        return JSONResponse({"cliente": cliente, "codigo": code})

    async def falhas(request: Request) -> Response:
        return JSONResponse({"falhas": st.controlado.switches(), "saidas": st.controlado.outbox()})

    async def parar(request: Request) -> Response:
        loop = asyncio.get_running_loop()
        loop.call_later(0.2, lambda: os.kill(os.getpid(), signal.SIGTERM))
        return JSONResponse({"parando": True})

    async def site(request: Request) -> Response:
        path = "/" + request.path_params.get("rest", "")
        switches = st.controlado.switches()
        for sw, on in switches.items():
            if not on:
                continue
            if sw.startswith("verificacao:") and path.startswith(sw.split(":", 1)[1]):
                if request.method == "POST" and request.query_params.get("verificado"):
                    resp = RedirectResponse(f"/controlado/cnpjota{path}", status_code=303)
                    resp.set_cookie("verificado", "1")
                    return resp
                if request.cookies.get("verificado") != "1":
                    return HTMLResponse(pages.access_check(f"/controlado/cnpjota{path}"), status_code=403)
            if sw.startswith("aviso:") and path.startswith(sw.split(":", 1)[1]):
                if request.query_params.get("aviso") != "ok" and request.cookies.get("aviso_visto") != "1":
                    return HTMLResponse(pages.notices(f"/controlado/cnpjota{path}"))
        parts = [p for p in path.split("/") if p]
        resp: Response
        if len(parts) == 2 and parts[0] == "comprovante":
            e = st.controlado.empresa(parts[1])
            resp = HTMLResponse(pages.comprovante(e, st.controlado.now().isoformat()) if e else pages.not_found(parts[1]),
                                status_code=200 if e else 404)
        elif len(parts) == 1 and parts[0] == "pesquisar":
            termo = cnpj_plain(request.query_params.get("termo", ""))
            found = [e for e in st.controlado.data.get("empresas", []) if termo and termo in e["cnpj"]]
            items = "".join(f"<li><a href='/controlado/cnpjota/{e['cnpj']}'>{pages.fmt_cnpj(e['cnpj'])}</a> "
                            f"{e['razao_social']}</li>" for e in found)
            resp = HTMLResponse(pages.page("Pesquisa de CNPJ", f"<ul>{items}</ul>"))
        elif len(parts) == 1:
            e = st.controlado.empresa(parts[0])
            resp = HTMLResponse(pages.record(e) if e else pages.not_found(parts[0]), status_code=200 if e else 404)
        else:
            resp = HTMLResponse(pages.page("CNPJota controlado", "<p>Pesquise um CNPJ.</p>"))
        if request.query_params.get("aviso") == "ok":
            resp.set_cookie("aviso_visto", "1")
        return resp

    routes = [
        Route("/v1/integracoes/{nome}", integracao, methods=["POST"]),
        Route("/saude", saude),
        Route("/v1/controlado/falha", falha, methods=["POST"]),
        Route("/v1/controlado/relogio", relogio, methods=["POST"]),
        Route("/v1/controlado/codigo", codigo),
        Route("/v1/controlado", falhas),
        Route("/v1/parar", parar, methods=["POST"]),
        Route("/controlado/cnpjota/{rest:path}", site, methods=["GET", "POST"]),
        Route("/controlado/cnpjota", site),
    ]
    app = Starlette(routes=routes)
    app.state.gateway = st
    return app


def _enc(o: Any) -> Any:
    from decimal import Decimal
    if isinstance(o, Decimal):
        return float(o)
    return str(o)
