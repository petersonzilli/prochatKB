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

from .conftest import actor, harness, open_station, run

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


@pytest.mark.parametrize("contingencia", [False, True])
def test_cockpit_stops_before_each_boleta_instruction(st: Station, contingencia: bool) -> None:
    run(configure_case(st, PASSWORD))
    app = create_app(lambda: open_station(st.home))

    async def scenario() -> None:
        url = "http://127.0.0.1"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=url) as client:
            await client.get("/entrar")
            form = {"csrf": client.cookies[CSRF], "scope": "operador@transacional"}
            login = await client.post("/entrar", headers={"Origin": url}, data=form | {"usuario": "op_trans", "senha": PASSWORD})
            assert login.status_code == 303, login.text
            home = await client.get("/?caso=" + ("contingencia" if contingencia else "normal"))
            assert ("B-0457-01" if contingencia else "B-0458-01") in home.text

            async def post(path: str, **data: Any) -> httpx.Response:
                return await client.post(path, headers={"Origin": url}, data=form | data)

            async def settled(path: str) -> str:
                for _ in range(200):
                    response = await client.get(path + "/estado")
                    assert response.status_code == 200, response.text
                    if not response.json()["ativo"]:
                        return (await client.get(path)).text
                    await asyncio.sleep(.01)
                pytest.fail("a instrução não chegou à próxima pausa")

            filename = "boleta-cockpit.json" if contingencia else "boleta-cockpit-normal.json"
            response = await post("/execucoes", modo="controlado", conducao="instrucao",
                                  boleta=(st.home / "controlado" / filename).read_text())
            assert response.status_code == 303, response.text
            path = response.headers["location"]
            run_id = path.rsplit("/", 1)[1]
            page = await settled(path)
            assert "AOP em Português Estruturado" in page and "Entrada disponível" in page
            assert "Executar instrução" in page
            assert not any(e.type == "step_started" for e in st.trail.events(run_id))

            visited = set()
            authorized = False
            for _ in range(30):
                events = st.trail.events(run_id)
                if history.run_state(events) == "concluida":
                    break
                (opened, kind), = history.open_items(events)
                before = {e.address for e in events if e.type == "step_started"}
                if kind == "authorize":
                    assert contingencia and "Autorizar esta revisão" in page
                    response = await post(f"{path}/planos/{opened.call_id}", abertura=opened.event_id,
                                          decisao="autorizar", justificativa="Contingência confirmou a ficha.")
                    assert response.status_code == 303, response.text
                    page = await settled(path)
                    assert {e.address for e in st.trail.events(run_id) if e.type == "step_started"} == before
                    authorized = True
                    continue

                assert kind == "gate", (opened, kind)
                assert opened.address not in before
                data = {"abertura": opened.event_id, "chamada": opened.call_id}
                response = await post(path + "/avancar", **data)
                assert response.status_code == 303, response.text
                page = await settled(path)
                progressed = st.trail.events(run_id)
                just_started = [e for e in progressed if e.type == "step_started" and e.address not in before]
                assert [e.address for e in just_started] == [opened.address]
                step = just_started[0]
                rev = st.trail.get_revision(step.revision_id or "")
                assert rev is not None
                visited.add((rev.blueprint.aop, step.data["kind"]))
                assert ("source-current" in page or "source-next" in page) and step.call_id in page
                if len(visited) == 1:
                    assert "<code>cadastros.comum/validar_cliente_pj.v2 · C-02</code>" in page
                    duplicate = await post(path + "/avancar", **data)
                    assert duplicate.status_code == 403
                if step.data["kind"] == "if":
                    assert "falsa" in page or "verdadeira" in page
            else:
                pytest.fail("a boleta não concluiu dentro do número de instruções esperado")

            assert authorized == contingencia
            assert ("cadastros.comum/validar_cliente_pj", "return") in visited
            assert ("transacional.capital_giro/conferir_boleta", "return") in visited
            assert next(e for e in st.trail.events(run_id) if e.type == "run_finished").data["outcome"] == "concluido"
            assert "Verificar replay" in page
            verified = await post(path + "/replay")
            assert verified.status_code == 200 and "<strong>Confere</strong>" in verified.text, verified.text

    run(scenario())


def test_instruction_mode_stops_at_checkpoint_and_first_parallel_item(st: Station) -> None:
    h = harness(st)
    operator = actor("ana")
    run_id = run(h.admit("cadastros.pj/processar_fila_cadastro_pj", None, {"data_referencia": "2026-11-30"},
                         operator, supervision="passo_a_passo", every_instruction=True))
    for wanted in ("action", "checkpoint", "foreach"):
        report = run(h.conduct(run_id))
        [(gate, kind)] = history.open_items(st.trail.events(run_id))
        assert report.state == "aguardando" and kind == "gate"
        revision = st.trail.get_revision(gate.revision_id or "")
        assert revision is not None and revision.blueprint.step(gate.step_id or "").kind == wanted
        h.release(run_id, gate.call_id, operator, expected_event=gate.event_id)

    run(h.conduct(run_id))
    events = st.trail.events(run_id)
    [(gate, kind)] = history.open_items(events)
    assert kind == "gate"
    item = next(event for event in events if event.type == "call_started" and event.call_id == gate.call_id)
    assert item.data["item"] == 0
    assert all(event.call_id == "C-01" for event in events if event.type == "step_started")
