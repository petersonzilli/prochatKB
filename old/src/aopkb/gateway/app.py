"""O servico HTTP do gateway (docs/specs/integracoes.md, "Gateway", D-22).

Rota: `POST /v1/integracoes/<nome>`. O gateway confere o escopo recebido, aplica
o prazo e registra cada requisicao em arquivo proprio. Nao conhece AOPs,
execucoes nem a trilha.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from aopkb.browser import ChromeProcess, Secrets
from aopkb.catalog.loader import Catalog, CatalogError, load_catalog

from . import integrations
from .controlado import ControlledSite, Switches

H = "x-aopkb-"


@dataclass
class GatewayConfig:
    home: Path
    port: int
    catalog_dir: Path | None = None
    controlled_dir: Path | None = None
    headless: bool | None = None  # None: com janela, a menos que AOPKB_CUA_HEADLESS=1

    def __post_init__(self) -> None:
        self.home = Path(self.home)
        self.catalog_dir = Path(self.catalog_dir or self.home / "base" / "catalogos")
        self.controlled_dir = Path(self.controlled_dir or self.home / "controlado")

    @property
    def controlled_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/controlado"

    @property
    def switches(self) -> Switches:
        return Switches(self.home / "controlado_falhas.json")


class Gateway:
    def __init__(self, config: GatewayConfig) -> None:
        self.config = config
        self.catalog: Catalog = load_catalog(config.catalog_dir)  # type: ignore[arg-type]
        self._site: tuple[float, ControlledSite] | None = None
        headless = config.headless if config.headless is not None else os.environ.get("AOPKB_CUA_HEADLESS") == "1"
        self.browser = integrations.Browser(ChromeProcess(config.home / "perfis" / "cua", headless=headless))
        self.document = integrations.Document(config.home / "cache")
        self.app = Starlette(
            routes=[
                Route("/v1/estado", self.state),
                Route("/v1/integracoes/{name:path}", self.invoke, methods=["POST"]),
                Route("/controlado/{resource}/{path:path}", self.controlled),
            ],
            lifespan=self._lifespan,
        )

    @asynccontextmanager
    async def _lifespan(self, _app: Starlette) -> AsyncIterator[None]:
        yield
        await self.close()

    @property
    def site(self) -> ControlledSite | None:
        """O conjunto controlado, relido quando o arquivo de dados muda."""
        data = self.config.controlled_dir / "dados.yaml"  # type: ignore[operator]
        if not data.exists():
            return None
        changed = data.stat().st_mtime
        if self._site is None or self._site[0] != changed:
            self._site = (changed, ControlledSite(self.config.controlled_dir))  # type: ignore[arg-type]
        return self._site[1]

    async def close(self) -> None:
        await self.browser.close()

    def _log(self, **entry: Any) -> None:
        entry["em"] = datetime.now(UTC).isoformat(timespec="seconds")
        with (self.config.home / "gateway.log").open("a", encoding="utf-8") as file:
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")

    async def state(self, _request: Request) -> JSONResponse:
        names = sorted(name for name, spec in self.catalog.contracts.integrations.items() if spec.via == "gateway")
        return JSONResponse(
            {
                "servico": "aopkb-gateway",
                "pid": os.getpid(),
                "integracoes": names,
                "falhas_ligadas": sorted(k for k, v in self.config.switches.read().items() if v),
            }
        )

    async def invoke(self, request: Request) -> JSONResponse:
        name = request.path_params["name"]
        headers = request.headers
        meta = {
            "execucao": headers.get(H + "execucao"),
            "chamada": headers.get(H + "chamada"),
            "usuario": headers.get(H + "usuario"),
            "papel": headers.get(H + "papel"),
        }
        mode = headers.get(H + "modo", "controlado")
        spec = self.catalog.contracts.integrations.get(name)

        def refuse(status: int, reason: str) -> JSONResponse:
            self._log(integracao=name, status=status, motivo=reason, **meta)
            return JSONResponse({"resultado": "falha", "motivo": reason}, status_code=status)

        if spec is None or spec.via != "gateway":
            return refuse(404, f"integracao desconhecida no gateway: {name}")
        # Segunda conferencia de escopo, alem da do executor (INT-29).
        in_scope = {item.strip() for item in headers.get(H + "recursos", "").split(",") if item.strip()}
        if spec.resource not in in_scope:
            return refuse(403, f"recurso `{spec.resource}` fora do escopo recebido")
        try:
            body = await request.json()
            inputs = body["entradas"]
        except (ValueError, KeyError, TypeError):
            return refuse(400, "esperado um JSON com `entradas`")
        problems = self.catalog.contracts.check_record(inputs, spec.inputs, name)
        if problems:
            return refuse(422, "; ".join(problems))
        if mode == "controlado" and self.config.switches.is_on(spec.resource or ""):
            return refuse(503, f"recurso `{spec.resource}` sem resposta (interruptor de falha do modo controlado)")
        try:
            timeout = float(headers.get(H + "prazo", "30"))
            reply = await asyncio.wait_for(self._run(name, inputs, mode, headers.get(H + "chave", ""), meta), timeout)
        except TimeoutError:
            return refuse(504, "prazo estourado no gateway")
        except CatalogError as error:
            return refuse(500, str(error))
        except Exception as error:
            return refuse(502, f"falha na integracao: {error!r}")
        self._log(integracao=name, status=200, resultado=reply.resultado, motivo=reply.motivo, origem=reply.origem, **meta)
        return JSONResponse(
            {
                "resultado": reply.resultado,
                "motivo": reply.motivo,
                "saida": reply.saida,
                "origem": reply.origem,
                "consultado_em": datetime.now(UTC).isoformat(timespec="seconds"),
                "evidencias": [
                    {"tipo": kind, "media_type": media, "rotulo": label, "conteudo_base64": base64.b64encode(content).decode()}
                    for kind, media, label, content in reply.evidencias
                ],
            }
        )

    async def _run(self, name: str, inputs: dict[str, Any], mode: str, key: str, meta: dict[str, Any]) -> integrations.Reply:
        spec = self.catalog.contracts.integration(name)
        if name == "cadastro.consultar_cnpj":
            base = self.catalog.base_url(spec.resource or "", mode, self.config.controlled_url)  # type: ignore[arg-type]
            return await integrations.consultar_cnpj(
                inputs,
                base,
                self.browser,
                entry=self.catalog.entry(spec.resource or ""),
                secrets=Secrets(self.config.home / "segredos.yaml"),
            )
        if name == "bombeiros_rs.buscar_nome":
            url = self.catalog.base_url(spec.resource or "", mode, self.config.controlled_url)  # type: ignore[arg-type]
            return await integrations.buscar_nome(inputs, url, self.document)
        if name == "manual.entregar_caso":
            return integrations.entregar_caso(inputs, self.config.home / "manual", key, meta)
        raise CatalogError(f"a integracao `{name}` nao tem implementacao no gateway")

    async def controlled(self, request: Request) -> Response:
        """O site e o documento ficticios do modo controlado."""
        resource, path = request.path_params["resource"], request.path_params["path"]
        site = self.site
        if site is None:
            return Response("conjunto controlado ausente", status_code=404)
        if self.config.switches.is_on("cnpjota" if resource == "cnpjota" else "bombeiros_rs.documento"):
            return Response("recurso sem resposta (interruptor de falha)", status_code=503)
        if resource == "bombeiros_rs" and path == "documento.pdf":
            return Response(site.document(), media_type="application/pdf")
        if resource == "cnpjota":
            query = dict(request.query_params)
            # Interruptor `verificacao:<inicio do caminho>`: a pagina passa a pedir verificacao de acesso.
            if any(
                key.startswith("verificacao:") and path.startswith(key.split(":", 1)[1])
                for key, on in self.config.switches.read().items()
                if on
            ):
                query["verificacao"] = "1"
            # Interruptor `aviso:<inicio do caminho>`: uma pagina de aviso aparece no lugar, ate o visitante seguir pelo link dela.
            seen = query.pop("visto", None) == "1" or request.cookies.get("aviso_visto") == "1"
            if not seen and any(
                key.startswith("aviso:") and path.startswith(key.split(":", 1)[1]) for key, on in self.config.switches.read().items() if on
            ):
                return HTMLResponse(site.notice(query))
            status, html = site.page(path, query)
            response = HTMLResponse(html, status_code=status)
            if seen:
                response.set_cookie("aviso_visto", "1")
            return response
        return Response("nao encontrado", status_code=404)


def create_app(config: GatewayConfig) -> Starlette:
    return Gateway(config).app
