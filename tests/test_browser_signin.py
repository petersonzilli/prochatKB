"""A site that redirects to its sign-in page: the script layer signs in and returns to the
address it opened, without the agent layer (found in the live run against CNPJota)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
import yaml

from aopkb.adapters.browser import BrowserPort
from aopkb.browser import HttpPage
from aopkb.core.events import Actor
from aopkb.core.ports import ActionRequest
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
                       secret=lambda n: {"conta": "demo@cnpjota.localhost", "valor": "senha-de-teste"}, proposer=proposer)
    spec = cat.integrations["receita.emitir_comprovante"]
    req = ActionRequest(integration=spec, inputs={"cnpj": "31415926000171"}, timeout=30, idempotency_key="t",
                        data_mode="ao_vivo", actor=Actor("operador", name="ana"))
    obs = asyncio.run(port.invoke(req))
    assert obs.result == "ok", obs.reason
    assert obs.output["comprovante"]["cnpj"] == "31415926000171"
    assert agent_calls == []
