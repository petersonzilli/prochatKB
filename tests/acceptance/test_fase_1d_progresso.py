"""Phase 1d acceptance, delivery 2 (acknowledgement and progress, CNV-17), in controlled mode.
A long task is acknowledged at once and conducted in the background while the conversation stays open; progress
comes from recorded milestones; status and a repeated request address the open task; a revision stops it at a safe
point. At the end of every scenario every recorded execution replays and matches."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from aopkb.core import history

from .conftest import actor, harness, run

pytestmark = pytest.mark.medium

GASTOS = "contas.gastos/consultar_gastos"
PIX = "pagamentos.pix/enviar_pix"
ASK = "Quanto gastei com Uber nos últimos 12 meses?"
ACK = ("Certo: vou somar seus gastos com Uber nos últimos 12 meses (cartão de crédito e conta). "
       "Pode continuar falando comigo enquanto isso.")
HOLD = "segurar:contas.listar_lancamentos"


def _conversations(st: Any) -> Any:
    from aopkb.harness.conversation import ConversationalHarness

    return ConversationalHarness(st, poll_interval=0.02)


def _routes(st: Any, routes: dict[str, Any]) -> None:
    """Router answers by message: a list of commands, or the whole `Roteamento` (with its social message)."""
    import yaml

    path = st.home / "controlado" / "modelo.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    rules = [{"integracao": "agente.interpretar", "como": "Roteamento", "quando": {"assunto": text},
              "responde": {"valor": value if isinstance(value, dict) else {"comandos": value}}}
             for text, value in routes.items()]
    data["regras"] = rules + list(data.get("regras") or [])
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def _gateway(st: Any) -> Any:
    return st.gateway_transport.app.state.gateway.controlado


def _start(st: Any) -> tuple[Any, str]:
    from aopkb.gateway.controlado import Controlado

    Controlado(st.home / "controlado", st.home / "manual").set_clock("2026-12-02T10:00:00-03:00")
    _routes(st, {
        ASK: [{"ato": "nova_intencao", "aop": GASTOS, "valores": [
            {"campo": "estabelecimento", "texto": "Uber"}, {"campo": "ultimos_meses", "numero": 12}]}],
        "E aí?": [{"ato": "estado"}],
        "Só no cartão de crédito.": [{"ato": "correcao", "valores": [{"campo": "instrumento", "texto": "cartão de crédito"}]}],
    })
    conv = _conversations(st)
    return conv, conv.start("C-1001", "chat", actor("ana"), mode="controlado")


async def _until(conv: Any, cv: str, last: str, limit: float = 10.0) -> list[str]:
    """Background output until a line starts with `last`."""
    said: list[str] = []
    end = asyncio.get_running_loop().time() + limit
    while not any(s.startswith(last) for s in said):
        assert asyncio.get_running_loop().time() < end, f"sem '{last}' em {said}"
        said += await conv.background(cv)
        await asyncio.sleep(0.02)
    return said


def _runs(st: Any, cv: str) -> list[str]:
    return [r["run_id"] for r in st.trail.conversation_runs(cv) if r["aop"] == GASTOS]


def _verify(st: Any, cv: str) -> Any:
    from aopkb.replay.conversation import verify_conversation

    return run(verify_conversation(st.trail, cv, st.functions))


def test_s1d_07_a_long_query_is_acknowledged_runs_in_the_background_and_reports_its_milestones(st: Any) -> None:
    conv, cv = _start(st)
    gw = _gateway(st)

    async def scenario() -> list[list[str]]:
        gw.set_switch(HOLD, True)                         # the months take long: the channel keeps talking
        first = await conv.turn(cv, ASK)
        found = await _until(conv, cv, "Estou buscando")
        status = await conv.turn(cv, "E aí?")
        again = await conv.turn(cv, ASK)
        gw.set_switch(HOLD, False)
        result = await _until(conv, cv, "Você gastou")
        return [first, found, status, again, result]

    first, found, status, again, result = run(scenario())
    assert first == [ACK]                                 # at once, before any month loaded
    assert found == ["Estou buscando as transações de 01/01/2026 a 02/12/2026."]
    assert status == ["Ainda estou buscando suas transações: 0 de 12 meses carregados."]
    assert again == status                                # the same request reports the open task
    assert len(_runs(st, cv)) == 1
    assert result == ["Já carreguei as transações do período; agora estou somando.",
                      "Você gastou R$ 427,33 com Uber de 01/01/2026 a 02/12/2026, em 17 lançamentos (cartão de crédito e conta)."]
    events = conv.events(cv)
    reported = [e for e in events if e.type == "progress_reported"]
    assert [e.data["marco"] for e in reported] == ["periodo_definido", "transacoes_carregadas"]
    checkpoints = {e.event_id for e in st.trail.events(_runs(st, cv)[0]) if e.type == "checkpoint"}
    assert {e.data["evento"] for e in reported} == checkpoints        # each claim names the event that supports it
    assert [e.type for e in events if e.type in ("task_acknowledged", "status_reported")] == [
        "task_acknowledged", "status_reported", "status_reported"]
    assert _verify(st, cv).matches


def test_s1d_08_a_revision_stops_the_running_query_and_only_the_revised_total_is_presented(st: Any) -> None:
    conv, cv = _start(st)
    gw = _gateway(st)

    async def scenario() -> tuple[list[str], list[str]]:
        gw.set_switch(HOLD, True)
        await conv.turn(cv, ASK)
        await _until(conv, cv, "Estou buscando")
        revised = await conv.turn(cv, "Só no cartão de crédito.")
        gw.set_switch(HOLD, False)
        result = await _until(conv, cv, "Você gastou")
        for _ in range(50):                               # the old run reaches its safe point and closes
            if history.run_state(st.trail.events(_runs(st, cv)[0])) == "abandonada":
                break
            await asyncio.sleep(0.02)
        result += await conv.background(cv)
        return revised, result

    revised, result = run(scenario())
    old, new = _runs(st, cv)
    assert revised == ["Certo: vou somar seus gastos com Uber nos últimos 12 meses (cartão de crédito). "
                       "Pode continuar falando comigo enquanto isso."]
    assert history.run_state(st.trail.events(old)) == "abandonada"
    stopped = [e for e in st.trail.events(old) if e.type == "run_abandoned"]
    assert len(stopped) == 1 and stopped[0].data.get("ponto_seguro")
    assert not [e for e in st.trail.events(old) if e.type == "step_started" and e.data.get("kind") == "compute"]
    assert [s for s in result if s.startswith("Você gastou")] == [
        "Você gastou R$ 317,35 com Uber de 01/01/2026 a 02/12/2026, em 11 lançamentos (cartão de crédito)."]
    assert conv.state(cv).stack == []
    assert _verify(st, cv).matches                        # the stopped run replays to the same safe point


def test_s1d_09_a_month_that_does_not_load_is_named_and_left_out_of_the_total(st: Any) -> None:
    conv, cv = _start(st)
    _gateway(st).set_switch("extrato:2026-08", True)

    async def scenario() -> list[str]:
        await conv.turn(cv, ASK)
        return await _until(conv, cv, "Você gastou")

    result = run(scenario())
    assert result[-1] == ("Você gastou R$ 405,83 com Uber de 01/01/2026 a 02/12/2026, em 16 lançamentos (cartão de "
                          "crédito e conta). Não consegui carregar agosto de 2026: o total não inclui esse período.")
    assert _verify(st, cv).matches


def test_s1d_10_repeat_pause_and_status_keep_the_pending_confirmation(st: Any) -> None:
    _routes(st, {
        "Pix de 100 para o Thiago Moreira.": [{"ato": "nova_intencao", "aop": PIX, "valores": [
            {"campo": "destinatario_informado", "texto": "Thiago Moreira"}, {"campo": "valor", "numero": 100}]}],
        "Da conta corrente.": [{"ato": "resposta_pendente", "valores": [{"campo": "conta_origem", "opcao": 1}]}],
        "Repete os dados.": [{"ato": "repeticao"}],
        "Um momento.": {"comandos": [{"ato": "social"}], "social": "pausa"},
        "E aí?": [{"ato": "estado"}]})
    from aopkb.gateway.controlado import Controlado

    Controlado(st.home / "controlado", st.home / "manual").set_clock("2026-12-02T10:00:00-03:00")
    conv = _conversations(st)
    cv = conv.start("C-1001", "chat", actor("ana"), mode="controlado")

    async def scenario() -> list[list[str]]:
        out = [await conv.turn(cv, "Pix de 100 para o Thiago Moreira."), await conv.turn(cv, "Da conta corrente.")]
        for text in ("Repete os dados.", "Um momento.", "E aí?"):
            out.append(await conv.turn(cv, text))
        return out

    _, confirm, again, pause, status = run(scenario())
    assert again == confirm and status == confirm         # the same confirmation, under its own deadline
    assert pause[0] == "Sem pressa, fico aguardando." and pause[1:] == confirm
    pix = [r["run_id"] for r in st.trail.conversation_runs(cv) if r["aop"] == PIX][0]
    events = st.trail.events(pix)
    assert len([e for e in events if e.type == "confirmation_requested"]) == 1
    assert not [e for e in events if e.type in ("confirmation_given", "attempt_started")
                and (e.type == "confirmation_given" or "pix.efetivar" in str(e.data))]
    assert _verify(st, cv).matches


def test_s1d_11_the_process_harness_sums_the_same_period_with_the_default_instrument(st: Any) -> None:
    from aopkb.gateway.controlado import Controlado

    Controlado(st.home / "controlado", st.home / "manual").set_clock("2026-12-02T10:00:00-03:00")
    rep = run(harness(st).start(GASTOS, None, {"cliente_id": "C-1001", "estabelecimento": "Uber", "ultimos_meses": 12},
                                actor("ana")))
    assert rep.state == "concluida" and rep.outcome == "concluido"
    resumo = rep.outputs["resumo_gastos"]
    resumo = resumo.get("v", resumo)
    assert str(resumo["total"]) == "427.33" and resumo["instrumento"] == "todos" and resumo["meses_sem_dados"] == []
    started = next(e for e in st.trail.events(rep.run_id) if e.type == "call_started")
    assert started.data["inputs"]["instrumento"]["m"]["origin"] == {"kind": "padrao"}
