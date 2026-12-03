"""Guided boleta from the HTML form to the recorded replay."""

from __future__ import annotations

import asyncio
import hashlib
from typing import Any

import httpx
import pytest

from aopkb.cockpit.app import CSRF, SESSION, create_app
from aopkb.cockpit.demo import configure_case
from aopkb.core import history
from aopkb.station.station import Station

from .conftest import open_station, run

pytestmark = pytest.mark.medium
PASSWORD = "senha-inicial-1"


def test_guided_boleta_cockpit_contingency_and_replay(st: Station) -> None:
    run(configure_case(st, PASSWORD))
    st.users.create("op_cad", ["operador@cadastros"], PASSWORD, by="eng", must_change=False)
    app = create_app(lambda: open_station(st.home))

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            login = await client.get("/entrar")
            assert login.status_code == 200
            assert "frame-ancestors 'none'" in login.headers["content-security-policy"]
            assert login.headers["referrer-policy"] == "same-origin"
            assert "HttpOnly" in login.headers["set-cookie"] and "SameSite=strict" in login.headers["set-cookie"]
            assert (await client.get("/", headers={"Host": "outro.test"})).status_code == 400
            assert (await client.get("/")).headers["location"] == "/entrar"
            assert (await client.post("/entrar", data={"usuario": "op_trans", "senha": PASSWORD})).status_code == 403

            async def sign_in(user: str) -> None:
                response = await client.post("/entrar", headers={"Origin": "http://127.0.0.1"},
                                             data={"usuario": user, "senha": PASSWORD, "csrf": client.cookies[CSRF]})
                assert response.status_code == 303, response.text

            async def post(path: str, data: dict[str, Any]) -> httpx.Response:
                return await client.post(path, headers={"Origin": "http://127.0.0.1"},
                                         data={"csrf": client.cookies[CSRF], "scope": "operador@transacional", **data})

            async def completed(path: str) -> None:
                for _ in range(150):
                    response = await client.get(path + "/estado")
                    assert response.status_code == 200, response.text
                    if not response.json()["ativo"]:
                        return
                    await asyncio.sleep(.02)
                pytest.fail("a condução local não terminou")

            await sign_in("op_trans")
            token = client.cookies[SESSION]
            row = st.users.db.execute("SELECT token FROM sessions WHERE channel='cockpit' AND ended=0").fetchone()
            assert row["token"] == hashlib.sha256(token.encode()).hexdigest()
            assert st.users.session(token) is None
            home = await client.get("/")
            assert "B-0457-01" in home.text and "Iniciar conferência" in home.text

            boleta = (st.home / "controlado/boleta-cockpit.json").read_text()
            blocked = await client.post("/execucoes", headers={"Origin": "https://outro.test"},
                                        data={"csrf": client.cookies[CSRF], "scope": "operador@transacional",
                                              "boleta": boleta, "modo": "controlado"})
            assert blocked.status_code == 403
            started = await post("/execucoes", {"boleta": boleta, "modo": "controlado"})
            assert started.status_code == 303, started.text
            path = started.headers["location"]
            run_id = path.rsplit("/", 1)[1]
            await completed(path)
            pending = await client.get(path)
            assert pending.status_code == 200 and "Autorizar esta revisão" in pending.text, pending.text
            assert "Consulta primária".lower() in pending.text.lower()
            events = st.trail.events(run_id)
            opened = next(event for event, kind in history.open_items(events) if kind == "authorize")
            decision = {"abertura": opened.event_id, "justificativa": "A consulta alternativa confirmou a ficha.",
                        "decisao": "autorizar"}
            form = f"{path}/planos/{opened.call_id}"
            wrong = await post(form, {**decision, "abertura": 0})
            assert wrong.status_code == 403 and "plano exibido mudou" in wrong.text

            await sign_in("op_cad")
            assert (await client.get(path)).status_code == 403
            assert (await post(form, {**decision, "scope": "operador@cadastros"})).status_code == 403
            await sign_in("op_trans")
            approved = await post(form, decision)
            assert approved.status_code == 303, approved.text
            await completed(path)
            final = await client.get(path)
            assert "concluida" in final.text and "Verificar replay" in final.text, final.text
            verified = await post(path + "/replay", {})
            assert verified.status_code == 200 and "<strong>Confere</strong>" in verified.text

            trail = st.trail.events(run_id)
            assert any(e.type == "extension_applied" for e in trail)
            assert sum(e.type == "authorization_granted" for e in trail) == 1
            assert history.run_state(trail) == "concluida"
            evidence = next(digest for event in trail for digest in event.evidence)
            assert (await client.get(f"{path}/evidencias/{evidence}")).status_code == 200
            assert (await client.get(f"{path}/evidencias/{'0' * 64}")).status_code == 403

    run(scenario())
