"""A site that redirects to its sign-in page: the script layer signs in and returns to the
address it opened, without the agent layer (found in the live run against CNPJota)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import yaml

from aopkb.adapters.browser import BrowserPort
from aopkb.browser import HttpPage
from aopkb.core.errors import AopkbError
from aopkb.core.events import Actor
from aopkb.core.ports import ActionRequest
from aopkb.gateway.live import AoVivo
from aopkb.gateway.server import ensure
from cnpjota.site import Store, create_app

from .helpers import SEED, load_catalog

pytestmark = pytest.mark.medium


def test_script_signs_in_and_returns_to_the_opened_address(tmp_path: Path) -> None:
    home = tmp_path / "cnpjota"
    store = Store(home)
    store.add_companies(yaml.safe_load((SEED / "cnpjota" / "complemento.yaml").read_text())["empresas"])
    store.add_account("demo@cnpjota.localhost", "senha-de-teste")
    app = create_app(home, port=8790)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), follow_redirects=True,
                               base_url="http://cnpjota.localhost:8790")
    cat = load_catalog(tmp_path)
    agent_calls: list[dict] = []

    def proposer(req: ActionRequest):  # noqa: ANN202
        async def give_up(ctx: dict) -> dict:
            agent_calls.append(ctx)
            return {"acao": "desistir", "motivo": "teste: só o roteiro"}
        return give_up

    async def page_factory(req: ActionRequest) -> HttpPage:
        return HttpPage(client)

    port = BrowserPort(catalog=cat, page_factory=page_factory, base_for=lambda r, m: "http://cnpjota.localhost:8790",
                       secret=lambda n, d: {"conta": "demo@cnpjota.localhost", "valor": "senha-de-teste"}, proposer=proposer)
    spec = cat.integrations["receita.emitir_comprovante"]
    req = ActionRequest(integration=spec, inputs={"cnpj": "31415926000171"}, timeout=30, idempotency_key="t",
                        data_mode="ao_vivo", actor=Actor("operador", name="ana"))
    obs = asyncio.run(port.invoke(req))
    assert obs.result == "ok", obs.reason
    assert obs.output and obs.output["comprovante"]["cnpj"] == "31415926000171"
    assert agent_calls == []


def test_gateway_keeps_portal_cookies_and_credentials_in_the_integration_domain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path)
    store.add_companies(yaml.safe_load((SEED / "cnpjota" / "complemento.yaml").read_text())["empresas"])
    store.add_account("demo@cnpjota.localhost", "senha-de-teste")
    app = create_app(tmp_path, port=8790)
    base = "http://cnpjota.localhost:8790"
    secrets = {"cadastros": {"portal": {"conta": "demo@cnpjota.localhost", "valor": "senha-de-teste"}}}

    def site_client(*, base_url: str, follow_redirects: bool) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base_url, follow_redirects=follow_redirects)

    monkeypatch.setattr("aopkb.gateway.live.httpx", SimpleNamespace(AsyncClient=site_client))
    live = AoVivo({"portal": {"ao_vivo": base, "entrada": {"segredo": "portal"}}},
                  lambda domain: secrets.get(domain, {}), tmp_path / "manual")

    async def check() -> None:
        args = ("receita.consultar_cnpj", "portal", {"cnpj": "31415926000171"}, "teste", 5)
        try:
            assert (await live.handle(*args, "cadastros")).kind == "ok"
            assert (await live.handle(*args, "transacional")).kind == "assistencia"
            assert (await live.handle(*args, "cadastros")).kind == "ok"
        finally:
            for client in live.site_clients.values():
                await client.aclose()

    asyncio.run(check())


def test_gateway_requires_an_upgrade_before_reusing_pre_domain_sessions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "gateway.json").write_text('{"pid": 123, "porta": 8765}')
    monkeypatch.setattr("aopkb.gateway.server.httpx.get", lambda *args, **kwargs: httpx.Response(
        200, json={"estacao": str(tmp_path)})
    )
    with pytest.raises(AopkbError, match="gateway de outra versão"):
        ensure(tmp_path)
