"""Scoped retrieval and evidence in the charge investigation."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any

import pytest

from aopkb.core.ports import ActionRequest
from aopkb.harness.conversation import ConversationalHarness
from aopkb.replay.conversation import verify_conversation

from .conftest import actor, harness, run
from .test_fase_1d import _controlado

pytestmark = pytest.mark.medium
AOP = "contas.cobrancas/investigar_cobranca"


async def until_idle(conv: ConversationalHarness, cv: str) -> list[str]:
    out: list[str] = []
    async with asyncio.timeout(5):
        while conv.has_background(cv):
            await asyncio.sleep(0.02)
            out += await conv.background(cv)
    return out


@pytest.mark.parametrize(("merchant", "answer", "outcome"), [
    ("Spotify", "Sim, lembro do teste em abril.", "concluido"),
    ("Spotify", "Não fiz esse teste.", "encaminhado"),
    ("Lumo", None, "evidencias_insuficientes"),
])
def test_s1d_16_to_19_charge_investigation(st: Any, merchant: str, answer: str | None, outcome: str) -> None:
    _controlado(st).set_clock("2026-11-30T10:00:00-03:00")
    conv = ConversationalHarness(st, poll_interval=0.02)
    cv = conv.start("C-1001" if merchant == "Spotify" else "C-1002", "chat", actor("ana"), mode="controlado")

    async def scenario() -> None:
        question = ("O que é essa cobrança do Spotify? Nunca assinei." if merchant == "Spotify" else
                    "O que é essa cobrança da Lumo?")
        assert any("investigar" in line for line in await conv.turn(cv, question))
        shown = await until_idle(conv, cv)
        if answer:
            assert any("Total de lançamentos: 3" in line and "10/09/2026 — R$ 21,90" in line for line in shown)
            assert any("10/05/2026" in line for line in shown)
            assert any("10/04/2026" in line for line in shown)
            shown = await conv.turn(cv, answer)
            shown += await until_idle(conv, cv)
        if outcome == "concluido":
            assert any("Guarde o comprovante" in line for line in shown)
        else:
            item = conv.attendant_items()[0]
            assert "achados" in item["mostrar"]
            await conv.attendant_answer(cv, actor("ate", "atendente"), "Vou revisar a contestação.", None)
            shown = await conv.pump(cv)
            shown += await until_idle(conv, cv)
            assert any("Vou revisar" in line for line in shown)
    run(scenario())
    charge_run = next(row for row in st.trail.conversation_runs(cv) if row["aop"] == AOP)
    events = st.trail.events(charge_run["run_id"])
    assert next(event for event in events if event.type == "run_finished").data["outcome"] == outcome
    assert any(e.type == "checkpoint" and e.data.get("name") == "fontes_consultadas" for e in events)
    final = conv.final_state(charge_run["run_id"])
    if answer:
        assert final["testemunho"]["origem"] == "relato_cliente"
        assert any(row["origem"] == "documento" and row["versao"] == "2" for row in final["achados"])
    assert run(verify_conversation(st.trail, cv, st.functions)).matches


def test_scope_and_process_provenance(st: Any) -> None:
    _controlado(st).set_clock("2026-11-30T10:00:00-03:00")
    spec = st.catalog().integrations["conhecimento.ofertas_cartao"]
    denied = run(st.knowledge_port().invoke(ActionRequest(spec, {"consulta": "Spotify"}, 1, "",
                 "controlado", actor("gil", "gerente"), channel="processo")))
    assert denied.output == {"ofertas": []} and denied.meta["fontes_recusadas"] == {"cartoes.ofertas": "ator"}
    h = harness(st)
    who = actor("ana")
    rep = run(h.start(AOP, None, {"cliente_id": "C-1001", "estabelecimento": "Spotify",
                                 "relato_inicial": "Nunca assinei."}, who))
    assert rep.pending[0].data["fields"] == ["relato_cobranca"]
    h.answer(rep.run_id, rep.pending[0].call_id, who, {"relato_cobranca": "Sim, lembro do teste em abril."})
    rep = run(h.conduct(rep.run_id))
    assert rep.outcome == "concluido" and rep.outputs["testemunho"]["v"]["origem"] == "relato_cliente"


def test_scoped_search_excludes_sources_before_indexing(st: Any) -> None:
    port = st.knowledge_port()
    spec = port.catalog.integrations["conhecimento.ofertas_cartao"]
    allowed = port.catalog.sources["cartoes.ofertas"]
    restricted = {
        "outro_papel": ({"papeis": ["gerente"]}, "ator"),
        "outro_canal": ({"canais": ["conversa"]}, "canal"),
        "outro_uso": ({"finalidades": ["outro"]}, "finalidade"),
        "outra_classe": ({"classificacao": "pessoal"}, "classe não aceita pelo modelo destinatário"),
    }
    port.catalog.model_resource_for(spec.modelo_destino).classes = ["publico"]
    # An unrelated malformed answer and denied source would fail if scoped retrieval tried to index them.
    (st.base / "respostas" / "invalida.yaml").write_text("[")
    folder = st.base / "privado"
    folder.mkdir()
    (folder / "oferta.md").write_text("---\n[\n---\nSpotify")
    for name, (overrides, _) in restricted.items():
        port.catalog.sources[name] = dict(allowed, local="privado", **overrides)
    req = ActionRequest(replace(spec, fontes=[*restricted, "cartoes.ofertas"]), {"consulta": "Spotify"}, 1, "",
                        "ao_vivo", actor("ana"), channel="processo")
    result = run(port.invoke(req))
    assert result.meta["fontes_recusadas"] == {name: reason for name, (_, reason) in restricted.items()}
    assert [item["id"] for item in result.output["ofertas"]] == ["cartoes.ofertas:DOC-CAR-021.v2"]
