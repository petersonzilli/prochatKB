"""Current Pix terms and fresh consent (S1D-12 to S1D-15). Each run is replayed by the station fixture."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from aopkb.core.errors import Refused
from aopkb.executor.engine import CONTINUE, Executor

from .conftest import actor, harness, open_station, run
from .test_fase_1d import PIX, _controlado, _day, _pix_runs, _routes, _verify

pytestmark = pytest.mark.medium

REQUEST = "Pix de 100 para o Thiago Moreira."
DIGITAL = "Da conta digital."
CURRENT = "Da conta corrente."
QUESTION = "Sim, mas tem tarifa?"


def start_pix(st: Any, account: str = DIGITAL) -> tuple[Any, str, str]:
    _routes(st, {
        REQUEST: [{"ato": "nova_intencao", "aop": PIX, "valores": [
            {"campo": "destinatario_informado", "texto": "Thiago Moreira"}, {"campo": "valor", "numero": 100}]}],
        DIGITAL: [{"ato": "resposta_pendente", "valores": [{"campo": "conta_origem", "opcao": 2}]}],
        CURRENT: [{"ato": "resposta_pendente", "valores": [{"campo": "conta_origem", "opcao": 1}]}],
    })
    conv, cv = _day(st)
    run(conv.turn(cv, REQUEST))
    return conv, cv, " ".join(run(conv.turn(cv, account)))


def test_s1d_12_zero_fee_keeps_the_current_account_confirmation(st: Any) -> None:
    conv, cv, text = start_pix(st, CURRENT)
    assert text == "Confirma um Pix de R$ 100,00 da conta corrente final 4321 para Thiago Moreira (+55 11 9****-4321)?"
    assert _verify(st, cv).matches


@pytest.mark.parametrize("accept", [True, False], ids=["confirmar", "recusar"])
def test_s1d_13_question_about_the_digital_account_terms_requires_a_new_act(st: Any, accept: bool) -> None:
    conv, cv, text = start_pix(st)
    gw = _controlado(st)
    assert "10,00" in text and "110,00" in text and "tarifa" in text.lower()
    before = gw.saldo("CD-8765")
    reply = " ".join(run(conv.turn(cv, QUESTION)))
    assert "10,00" in reply and "110,00" in reply and "confirma" in reply.lower()
    assert any(e.type == "terms_question_answered" for e in conv.events(cv))
    assert gw.last_code("C-1001") is None
    assert not gw.state().get("transferencias")
    if accept:
        run(conv.turn(cv, "Confirmo."))
        code = gw.last_code("C-1001")
        assert code is not None
        run(conv.turn(cv, code))
        code_turn = [e for e in conv.events(cv) if e.type == "turn_received"][-1]
        assert st.trail.read_evidence(code_turn.evidence[0]).decode() == "[código de confirmação]"
        transfers = gw.state()["transferencias"]
        assert len(transfers) == 1
        receipt = transfers[0]["comprovante"]
        assert [Decimal(str(receipt[k])) for k in ("valor", "tarifa", "total")] == [100, 10, 110]
        assert gw.saldo("CD-8765") == before - 110
    else:
        run(conv.turn(cv, "Então não quero."))
        assert not gw.state().get("transferencias") and gw.saldo("CD-8765") == before
        assert st.trail.events(_pix_runs(st, cv)[0])[-1].data.get("outcome") == "cancelado"
    assert _verify(st, cv).matches


@pytest.mark.parametrize("change", ["tarifa", "vencimento"])
def test_s1d_14_a_code_for_superseded_terms_cannot_pay(st: Any, change: str) -> None:
    conv, cv, _ = start_pix(st)
    gw = _controlado(st)
    run(conv.turn(cv, "Confirmo."))
    old_code = gw.last_code("C-1001")
    assert old_code
    if change == "tarifa":
        gw.set_switch("cotacao:muda", True)
    else:
        gw.set_clock("2026-12-02T10:02:01-03:00")
    new_terms = " ".join(run(conv.turn(cv, old_code)))
    assert "confirma" in new_terms.lower() and "tarifa" in new_terms.lower()
    assert not gw.state().get("transferencias")
    events = st.trail.events(_pix_runs(st, cv)[0])
    assert any(e.type == "confirmation_invalidated" for e in events)
    assert len([e for e in events if e.type == "confirmation_requested"]) == 2
    run(conv.turn(cv, "Confirmo."))
    new_code = gw.last_code("C-1001")
    assert new_code and new_code != old_code
    run(conv.turn(cv, old_code))
    assert not gw.state().get("transferencias")
    run(conv.turn(cv, new_code))
    assert len(gw.state()["transferencias"]) == 1
    assert _verify(st, cv).matches


def test_s1d_14_bank_refuses_quote_that_expires_at_the_write(st: Any, monkeypatch: Any) -> None:
    conv, cv, _ = start_pix(st)
    gw = _controlado(st)
    run(conv.turn(cv, "Confirmo."))

    async def expire_at_write(*_: Any) -> Any:
        gw.set_clock("2026-12-02T10:02:01-03:00")
        return CONTINUE

    with monkeypatch.context() as patch:
        patch.setattr(Executor, "confirm_before_write", expire_at_write)
        said = " ".join(run(conv.turn(cv, gw.last_code("C-1001"))))
    assert "recusou a cotação" in said
    assert not gw.state().get("transferencias")
    events = st.trail.events(_pix_runs(st, cv)[0])
    assert next(e for e in events if e.type == "run_finished").data["outcome"] == "cotacao_recusada"
    assert _verify(st, cv).matches


def test_s1d_14_an_unavailable_quote_keeps_the_pix_pending(st: Any) -> None:
    conv, cv, _ = start_pix(st)
    gw = _controlado(st)
    gw.set_switch("cotacao:expira", True)
    said = " ".join(run(conv.turn(cv, QUESTION)))
    assert "cotação não está disponível" in said and "110,00" not in said
    run(conv.turn(cv, "Confirmo."))
    assert not gw.last_code("C-1001") and not gw.state()["transferencias"]
    gw.set_switch("cotacao:expira", False)
    said = " ".join(run(conv.turn(cv, "Confirmo.")))
    assert "110,00" in said and not gw.last_code("C-1001")
    assert _verify(st, cv).matches


def test_s1d_14_another_conversations_code_does_not_authorize_a_pix(st: Any) -> None:
    first, cv1, _ = start_pix(st)
    second, cv2, _ = start_pix(st, CURRENT)
    run(first.turn(cv1, "Confirmo."))
    run(second.turn(cv2, "Confirmo."))
    gw = _controlado(st)
    code = gw.last_code("C-1001")
    assert "código de outra confirmação" in " ".join(run(first.turn(cv1, code)))
    assert not gw.state()["transferencias"]
    run(second.turn(cv2, code))
    assert len(gw.state()["transferencias"]) == 1


def test_s1d_15_restarted_operator_sees_current_terms_and_confirms_again(st: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    who = actor("ana")
    gw = _controlado(st)
    gw.set_clock("2026-12-02T10:00:00-03:00")
    h = harness(st)
    accounts = run(h.candidates("contas.listar_contas", {"cliente_id": "C-1001"}, who, "controlado"))
    inputs = {"cliente_id": "C-1001", "conta_origem": next(a for a in accounts if a["id"] == "CD-8765"),
              "destinatario_informado": "Thiago Moreira", "valor": "100.00"}
    initial = run(h.start(PIX, None, inputs, who))
    opening = next(e for e in st.trail.events(initial.run_id) if e.type == "confirmation_requested")
    assert Decimal(str(opening.data["show"]["cotacao_pix.total"])) == 110
    gw.set_switch("cotacao:muda", True)

    class Interrupted(Exception):
        pass

    original = Executor.step_event

    def stop_after_invalidation(self: Executor, kind: str, *args: Any, **kwargs: Any) -> Any:
        event = original(self, kind, *args, **kwargs)
        if kind == "confirmation_invalidated":
            raise Interrupted
        return event

    with monkeypatch.context() as patch:
        patch.setattr(Executor, "step_event", stop_after_invalidation)
        with pytest.raises(Interrupted):
            run(h.conduct(initial.run_id))
    receipts = st.trail.events(initial.run_id)
    assert receipts[-1].type == "confirmation_invalidated"
    assert len([e for e in receipts if e.type == "confirmation_requested"]) == 1
    reopened_station = open_station(st.home)
    try:
        other = harness(reopened_station)
        waiting = run(other.conduct(initial.run_id))
        events = reopened_station.trail.events(initial.run_id)
        openings = [e for e in events if e.type == "confirmation_requested"]
        assert len(openings) == 2 and openings[-1].data["show"] != opening.data["show"]
        assert waiting.state == "aguardando" and not gw.state().get("transferencias")
        with pytest.raises(Refused, match="outra apresentação"):
            other.confirm(initial.run_id, waiting.pending[0].call_id, who, opening=opening.data["aberto"])
        other.confirm(initial.run_id, waiting.pending[0].call_id, who, opening=openings[-1].data["aberto"])
        assert run(other.conduct(initial.run_id)).outcome == "concluido"
        assert len(gw.state()["transferencias"]) == 1
    finally:
        reopened_station.close()


def test_s1d_15_consent_is_reopened_when_quote_changes_at_the_write(st: Any, monkeypatch: Any) -> None:
    conv, cv, _ = start_pix(st)
    gw = _controlado(st)
    run(conv.turn(cv, "Confirmo."))
    original = Executor.confirm_before_write

    async def change_at_write(self: Executor, *args: Any) -> Any:
        gw.set_switch("cotacao:muda", True)
        return await original(self, *args)

    old_code = gw.last_code("C-1001")
    with monkeypatch.context() as patch:
        patch.setattr(Executor, "confirm_before_write", change_at_write)
        said = " ".join(run(conv.turn(cv, old_code)))
    assert "115,00" in said and "Confirma" in said
    assert not gw.state()["transferencias"]
    run(conv.turn(cv, "Confirmo."))
    run(conv.turn(cv, gw.last_code("C-1001")))
    assert len(gw.state()["transferencias"]) == 1
    assert _verify(st, cv).matches


def test_process_pix_reconciles_a_lost_debit_after_restart_and_expiry(st: Any) -> None:
    who = actor("ana")
    gw = _controlado(st)
    gw.set_clock("2026-12-02T10:00:00-03:00")
    h = harness(st)
    accounts = run(h.candidates("contas.listar_contas", {"cliente_id": "C-1001"}, who, "controlado"))
    inputs = {"cliente_id": "C-1001", "conta_origem": next(a for a in accounts if a["id"] == "CD-8765"),
              "destinatario_informado": "Thiago Moreira", "valor": "100.00"}
    initial = run(h.start(PIX, None, inputs, who))
    item = initial.pending[0]
    h.confirm(initial.run_id, item.call_id, who, opening=item.data["aberto"])
    gw.set_switch("resposta:pix.efetivar", True)
    waiting = run(h.conduct(initial.run_id))
    assert waiting.state == "aguardando"
    assert waiting.pending[0].state == "aguardando_retomada"
    gw.set_switch("resposta:pix.efetivar", False)
    gw.set_clock("2026-12-02T10:03:00-03:00")
    restarted = open_station(st.home)
    try:
        resumed = harness(restarted)
        resumed.retry(initial.run_id, None, who)
        result = run(resumed.conduct(initial.run_id))
        assert (result.state, result.outcome) == ("concluida", "concluido")
        starts = [e for e in restarted.trail.events(initial.run_id)
                  if e.type == "attempt_started" and e.data["integration"] == "pix.efetivar"]
        assert len({event.data["key"] for event in starts}) == 1
        assert len(gw.state()["transferencias"]) == 1
    finally:
        restarted.close()


def test_s1d_15_resume_between_quote_and_presentation_reads_current_terms(st: Any, monkeypatch: Any) -> None:
    class Interrupted(Exception):
        pass

    async def stop_before_confirmation(*_: Any) -> Any:
        raise Interrupted

    with monkeypatch.context() as patch:
        patch.setattr(Executor, "do_confirm", stop_before_confirmation)
        with pytest.raises(Interrupted):
            start_pix(st)
    run_id = _pix_runs(st, "CV-0001")[0]
    events = st.trail.events(run_id)
    assert any(e.type == "attempt_finished" and e.data.get("integration") == "pix.cotar" for e in events)
    assert not any(e.type == "confirmation_requested" for e in events)

    _controlado(st).set_switch("cotacao:muda", True)
    rep = run(harness(st).conduct(run_id))
    assert Decimal(str(rep.pending[0].data["show"]["cotacao_pix.total"])) == 115
