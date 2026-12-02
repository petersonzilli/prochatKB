"""Phase 1d acceptance, delivery 1 (command pipeline), in controlled mode.
At the end of every scenario every recorded execution replays and matches."""

from __future__ import annotations

from typing import Any

import pytest

from aopkb.core import history
from aopkb.core.events import Actor

from .conftest import actor, harness, run

pytestmark = pytest.mark.medium

C1001 = Actor("cliente", customer="C-1001")
PIX = "pagamentos.pix/enviar_pix"
ROUTER = "atendimento.roteamento/rotear"


def _conversations(st: Any) -> Any:
    from aopkb.harness.conversation import ConversationalHarness

    return ConversationalHarness(st, poll_interval=0.02)


def _pix_runs(st: Any, cv: str) -> list[str]:
    return [r["run_id"] for r in st.trail.conversation_runs(cv) if r["aop"] == PIX]


# --- run admission and conduction (executor §3.1) ----------------------------------------------------------------


def test_admission_runs_no_step_and_conduction_reaches_the_first_wait(st: Any) -> None:
    h = harness(st)
    run_id = run(h.admit(PIX, None, {"cliente_id": "C-1001", "destinatario_informado": "Thiago"}, C1001,
                         channel="conversa", defer=True))
    events = st.trail.events(run_id)
    assert {e.type for e in events} == {"run_started", "call_started"}
    assert history.run_state(events) == "admitida"
    rep = run(h.conduct(run_id))
    assert rep.state == "aguardando" and rep.pending


def test_a_repeated_admission_of_the_same_command_returns_the_first_run(st: Any) -> None:
    h = harness(st)
    conv = _conversations(st)
    cv = conv.start("C-1001", "chat", actor("ana"), mode="controlado")
    adm = {"turno": 1, "comando": 1}
    inputs = {"cliente_id": "C-1001", "destinatario_informado": "Thiago"}
    first = run(h.admit(PIX, None, inputs, C1001, channel="conversa", defer=True, conversation_id=cv, admission=adm))
    again = run(h.admit(PIX, None, inputs, C1001, channel="conversa", defer=True, conversation_id=cv, admission=adm))
    other = run(h.admit(PIX, None, inputs, C1001, channel="conversa", defer=True, conversation_id=cv,
                        admission={"turno": 1, "comando": 2}))
    assert first == again != other


def test_the_process_start_still_returns_the_first_wait(st: Any) -> None:
    rep = run(harness(st).start(PIX, None, {"cliente_id": "C-1001", "destinatario_informado": "Thiago"}, C1001,
                                channel="conversa", defer=True))
    assert rep.state == "aguardando" and rep.pending[0].state == "aguardando_resposta"


# --- recovery between admission and agenda linkage (S1D-05, first part) ------------------------------------------


def test_a_restart_between_admission_and_linkage_recovers_the_admitted_run(st: Any, monkeypatch: Any) -> None:
    conv = _conversations(st)
    cv = conv.start("C-1001", "chat", actor("ana"), mode="controlado")

    class Crash(Exception):
        pass

    def crash(*_: Any, **__: Any) -> None:
        raise Crash

    monkeypatch.setattr(type(conv), "link", crash)
    with pytest.raises(Crash):
        run(conv.turn(cv, "Oi, tudo bem? Faz um Pix para o Thiago."))
    monkeypatch.undo()
    admitted = _pix_runs(st, cv)
    assert len(admitted) == 1 and history.run_state(st.trail.events(admitted[0])) == "admitida"
    assert conv.state(cv).instances == []

    after = _conversations(st)                        # a new process picks the conversation up
    said = run(after.pump(cv))
    cs = after.state(cv)
    assert cs.instances == admitted and cs.focus == admitted[0]
    assert _pix_runs(st, cv) == admitted               # no second run
    assert any("Tiago Alves" in s and "Thiago Moreira" in s for s in said)
    relinked = [e for e in after.events(cv) if e.type == "focus_changed" and e.data.get("execucao") == admitted[0]]
    assert [e.data["acao"] for e in relinked] == ["empilhada"]


# --- the command pipeline: interpret, validate, record, conduct (S1D-01 to S1D-03) --------------------------------


def _controlado(st: Any) -> Any:
    from aopkb.gateway.controlado import Controlado

    return Controlado(st.home / "controlado", st.home / "manual")


def _routes(st: Any, routes: dict[str, list[dict[str, Any]]], social: str | None = None) -> None:
    import yaml

    path = st.home / "controlado" / "modelo.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    rules = [{"integracao": "agente.interpretar", "como": "Roteamento", "quando": {"assunto": text},
              "responde": {"valor": {"comandos": commands, **({"social": social} if social else {})}}}
             for text, commands in routes.items()]
    data["regras"] = rules + list(data.get("regras") or [])
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def _day(st: Any) -> Any:
    _controlado(st).set_clock("2026-12-02T10:00:00-03:00")
    conv = _conversations(st)
    return conv, conv.start("C-1001", "chat", actor("ana"), mode="controlado")


def _routed(conv: Any, cv: str) -> list[Any]:
    return [e for e in conv.events(cv) if e.type == "dialogue_routed"]


def test_s1d_01_one_turn_starts_a_pix_with_amount_and_recipient(st: Any) -> None:
    _routes(st, {"Faz um Pix de R$ 55 para o Thiago.": [
        {"ato": "nova_intencao", "aop": PIX, "valores": [{"campo": "destinatario_informado", "texto": "Thiago"},
                                                        {"campo": "valor", "numero": 55}]}],
                 "Da conta corrente.": [{"ato": "resposta_pendente", "valores": [{"campo": "conta_origem", "opcao": 1}]}]})
    conv, cv = _day(st)
    assert run(conv.turn(cv, "Faz um Pix de R$ 55 para o Thiago.")) == ["Encontrei Tiago Alves ou Thiago Moreira. Qual deles?"]
    routed = _routed(conv, cv)[-1].data
    assert routed["validacao"] == {"aceita": True, "motivo": None} and routed["aceitos"] == ["T1.1"]
    assert run(conv.turn(cv, "Thiago com H.")) == ["De qual conta? Conta corrente final 4321 ou conta digital final 8765?"]
    confirm = run(conv.turn(cv, "Da conta corrente."))  # the amount given in the first turn is kept, never asked
    assert confirm == ["Confirma um Pix de R$ 55,00 da conta corrente final 4321 para Thiago Moreira (+55 11 9****-4321)?"]
    choice = _routed(conv, cv)[-1].data
    assert choice["origem"] == "escolha_local" and choice["execucao"] is None
    assert choice["validacao"]["aceita"]
    assert not _controlado(st).state().get("transferencias")          # the transfer still needs its confirmation
    started = [e for e in st.trail.events(_pix_runs(st, cv)[0]) if e.type == "run_started"][0]
    assert started.data["admission"]["comando"] == "T1.1"


@pytest.mark.parametrize("second_current", [False, True])
def test_local_account_choice_rechecks_current_options(st: Any, monkeypatch: pytest.MonkeyPatch,
                                                       second_current: bool) -> None:
    from aopkb.replay.conversation import verify_conversation

    request = "Pix de 100 para o Thiago Moreira."
    _routes(st, {request: [{"ato": "nova_intencao", "aop": PIX, "valores": [
        {"campo": "destinatario_informado", "texto": "Thiago Moreira"}, {"campo": "valor", "numero": 100}]}]})
    conv, cv = _day(st)
    assert run(conv.turn(cv, request)) == ["De qual conta? Conta corrente final 4321 ou conta digital final 8765?"]
    # Recover from the recorded question in a new harness and read the accounts again.
    conv = _conversations(st)
    candidates = conv.candidates_async

    async def changed(cs: Any, pend: Any, field: str) -> list[Any]:
        items = await candidates(cs, pend, field)
        if field == "conta_origem":
            if second_current:
                items.append(dict(items[0], id="CC-2468", final="2468", apelido="conta corrente final 2468"))
            return list(reversed(items))
        return items

    monkeypatch.setattr(conv, "candidates_async", changed)
    result = run(conv.turn(cv, "Da conta corrente.", turn_id="conta-1"))
    if second_current:
        assert any("as opções de conta mudaram" in item for item in result)
        assert conv.pending(conv.state(cv)).kind == "entradas"
        assert "conta_origem" not in conv.given_inputs(_pix_runs(st, cv)[0])
    else:
        assert result[0].startswith("Confirma um Pix de R$ 100,00 da conta corrente final 4321")
        run(conv.turn(cv, "Da conta corrente.", turn_id="conta-1"))
        submitted = [e for e in st.trail.events(_pix_runs(st, cv)[0]) if e.type == "answer_submitted"]
        assert len(submitted) == 1 and submitted[0].data["values"]["conta_origem"]["id"] == "CC-4321"
    assert _routed(conv, cv)[-1].data["origem"] == "escolha_local"
    assert not _controlado(st).state().get("transferencias")
    assert run(verify_conversation(st.trail, cv, st.functions)).matches


def test_local_account_choice_defers_compound_turns_to_the_router(st: Any) -> None:
    request = "Pix de 100 para o Thiago Moreira."
    turn = "Da conta corrente e repita o que está pendente."
    _routes(st, {
        request: [{"ato": "nova_intencao", "aop": PIX, "valores": [
            {"campo": "destinatario_informado", "texto": "Thiago Moreira"}, {"campo": "valor", "numero": 100}]}],
        turn: [{"ato": "resposta_pendente", "valores": [{"campo": "conta_origem", "opcao": 1}]},
               {"ato": "repeticao"}],
    })
    conv, cv = _day(st)
    run(conv.turn(cv, request))
    run(conv.turn(cv, turn))
    route = _routed(conv, cv)[-1].data
    assert route["execucao"] and route.get("origem") is None
    assert [c["ato"] for c in route["comandos"]] == ["resposta_pendente", "repeticao"]
    assert not _controlado(st).state().get("transferencias")


def test_s1d_01_a_sequence_with_an_ineligible_aop_applies_no_command(st: Any) -> None:
    _routes(st, {"Faz um Pix de 55 e cadastra a empresa.": [
        {"ato": "nova_intencao", "aop": PIX, "valores": [{"campo": "valor", "numero": 55}]},
        {"ato": "nova_intencao", "aop": "cadastros.pj/cadastrar_cliente_pj"}]})
    conv, cv = _day(st)
    assert run(conv.turn(cv, "Faz um Pix de 55 e cadastra a empresa.")) == ["Não entendi. Pode dizer de outro jeito?"]
    routed = _routed(conv, cv)[-1].data
    assert routed["validacao"]["aceita"] is False and "cadastrar_cliente_pj" in routed["validacao"]["motivo"]
    assert routed["aceitos"] == [] and _pix_runs(st, cv) == []


def test_s1d_02_an_ambiguous_task_is_clarified_before_any_run(st: Any) -> None:
    _routes(st, {
        "Quero fazer um Pix.": [{"ato": "nova_intencao", "candidatos": [PIX, "pagamentos.pix/agendar_pix"]}],
        "Agenda para amanhã às nove.": [{"ato": "nova_intencao", "aop": "pagamentos.pix/agendar_pix",
                                         "valores": [{"campo": "quando", "texto": "amanhã às nove"}]}]})
    conv, cv = _day(st)
    asked = run(conv.turn(cv, "Quero fazer um Pix."))
    assert asked == ["Você quer enviar Pix ou agendar Pix?"]
    assert st.trail.conversation_runs(cv) == [r for r in st.trail.conversation_runs(cv) if r["aop"] == ROUTER]
    said = run(conv.turn(cv, "Agenda para amanhã às nove."))
    cs = conv.state(cv)
    assert cs.clarify is None and st.trail.run_row(cs.focus)["aop"] == "pagamentos.pix/agendar_pix"
    assert "quando" not in conv.given_inputs(cs.focus)              # a relative date is never guessed
    assert said[0] == "Para isso preciso da data e da hora exatas, como 03/12/2026 às 09:00."


def test_s1d_02_choosing_a_recipient_answers_the_active_task(st: Any) -> None:
    conv, cv = _day(st)
    run(conv.turn(cv, "Oi, tudo bem? Faz um Pix para o Thiago."))
    run(conv.turn(cv, "Thiago com H."))
    routed = _routed(conv, cv)[-1].data
    assert [c["ato"] for c in routed["comandos"]] == ["resposta_pendente"]
    assert len(_pix_runs(st, cv)) == 1


def test_s1d_03_a_correction_and_a_new_request_in_one_turn(st: Any) -> None:
    _routes(st, {
        "Pix de 100 para o Thiago Moreira.": [{"ato": "nova_intencao", "aop": PIX, "valores": [
            {"campo": "destinatario_informado", "texto": "Thiago Moreira"}, {"campo": "valor", "numero": 100}]}],
        "Na verdade, são R$ 150. Quanto tenho na conta?": [
            {"ato": "correcao", "valores": [{"campo": "valor", "numero": 150}]},
            {"ato": "nova_intencao", "aop": "contas.saldos/consultar_saldo"}],
        "Da conta corrente.": [{"ato": "resposta_pendente", "valores": [{"campo": "conta_origem", "opcao": 1}]}],
        "Da primeira, e confirmo.": [{"ato": "resposta_pendente", "valores": [{"campo": "conta", "opcao": 1}]},
                                     {"ato": "confirmacao"}]})
    conv, cv = _day(st)
    assert run(conv.turn(cv, "Pix de 100 para o Thiago Moreira.")) == [
        "De qual conta? Conta corrente final 4321 ou conta digital final 8765?"]
    run(conv.turn(cv, "Da conta corrente."))           # the R$ 100 Pix is presented for confirmation
    first = _pix_runs(st, cv)[0]
    both = run(conv.turn(cv, "Na verdade, são R$ 150. Quanto tenho na conta?"))
    assert both == ["De qual conta? Conta corrente final 4321 ou conta digital final 8765?"]
    assert history.run_state(st.trail.events(first)) == "abandonada"   # consumed: the Pix restarts with R$ 150
    routed = _routed(conv, cv)[-1].data
    assert routed["aceitos"] == ["T3.1", "T3.2"]
    back = run(conv.turn(cv, "Da primeira, e confirmo."))     # a confirmation combined with another command is not one
    assert back == ["Você tem R$ 2.400,00 na conta corrente final 4321.",
                    "Confirma um Pix de R$ 150,00 da conta corrente final 4321 para Thiago Moreira (+55 11 9****-4321)?"]
    assert [e.data["motivo"] for e in conv.events(cv) if e.type == "confirmation_ignored"] == ["combinada com outro comando"]
    assert not _controlado(st).state().get("transferencias")


# --- S1D-04: entries told apart by origin, expiry, and a targeted cancellation ------------------------------------


BALANCE = "contas.saldos/consultar_saldo"


def _two_balances(st: Any) -> tuple[Any, str]:
    _routes(st, {
        "Faz um Pix para o Thiago Moreira.": [{"ato": "nova_intencao", "aop": PIX, "valores": [
            {"campo": "destinatario_informado", "texto": "Thiago Moreira"}]}],
        "E na conta digital?": [{"ato": "nova_intencao", "aop": BALANCE}],
        "Da segunda.": [{"ato": "resposta_pendente", "valores": [{"campo": "conta", "opcao": 2}]}],
        "Manda metade.": [{"ato": "resposta_pendente", "valores": [
            {"campo": "valor", "derivacao": {"operacao": "fracao", "referencia": "saldo.disponivel", "parametro": 0.5}}]}],
        "Da conta digital.": [{"ato": "resposta_pendente", "valores": [{"campo": "saldo", "texto": "conta digital"}]}]})
    conv, cv = _day(st)
    run(conv.turn(cv, "Faz um Pix para o Thiago Moreira."))
    run(conv.turn(cv, "Não sei. Quanto tenho na conta?"))
    assert run(conv.turn(cv, "Da primeira.")) [0] == "Você tem R$ 2.400,00 na conta corrente final 4321."
    run(conv.turn(cv, "E na conta digital?"))
    assert run(conv.turn(cv, "Da segunda."))[0] == "Você tem R$ 310,00 na conta digital final 8765."
    return conv, cv


def test_s1d_04_half_of_which_balance_is_asked_and_derived_from_the_chosen_entry(st: Any) -> None:
    conv, cv = _two_balances(st)
    view = [e for e in conv.events(cv) if e.type == "dialogue_routed"][-1]
    assert view.data["comandos"][0]["valores"][0]["opcao"] == 2
    asked = run(conv.turn(cv, "Manda metade."))
    assert asked == ["De qual saldo? Conta corrente final 4321 ou conta digital final 8765?"]
    said = run(conv.turn(cv, "Da conta digital."))
    assert said == ["Confirma um Pix de R$ 155,00 da conta digital final 8765 para Thiago Moreira (+55 11 9****-4321), "
                    "com tarifa de R$ 10,00 e total debitado de R$ 165,00?"]
    resolved = [e for e in conv.events(cv) if e.type == "clarification_resolved"][-1]
    digital = next(e for e in conv.state(cv).context if e.id == resolved.data["escolha"])
    derived = [e for e in conv.events(cv) if e.type == "derivation_computed"][-1]
    assert derived.data["entrada"] == digital.id and derived.data["derivacao"]["referencia"] == f"{digital.id}.disponivel"
    used = [e for e in conv.events(cv) if e.type == "context_value_used"][-1]
    assert used.data["campo"] == "conta_origem" and used.data["por"] == digital.id


def test_s1d_04_an_expired_balance_is_not_reused(st: Any) -> None:
    from datetime import UTC, datetime, timedelta

    conv, cv = _two_balances(st)
    run(conv.turn(cv, "Manda metade."))
    conv.now = lambda: datetime.now(UTC) + timedelta(minutes=2)       # past the balance's validity (1min)
    said = run(conv.turn(cv, "Da conta digital."))
    assert said[0].startswith("Esse valor de saldo da conta digital final 8765 é das ")
    assert said[0].endswith("e pode ter mudado. Peça uma nova consulta antes de usá-lo.")
    assert not [e for e in conv.events(cv) if e.type == "derivation_computed"]
    router_input = [e for e in st.trail.events_where("type='call_started' AND conversation_id=?", (cv,))
                    if e.data.get("aop") == ROUTER][-1].data["inputs"]["contexto"]["v"]
    assert all(not x["vigente"] for x in router_input if x["entrada"] == "saldo")


def test_s1d_04_cancel_only_the_lookup_restores_the_pix_and_its_question(st: Any) -> None:
    _routes(st, {"Faz um Pix para o Thiago Moreira.": [{"ato": "nova_intencao", "aop": PIX, "valores": [
        {"campo": "destinatario_informado", "texto": "Thiago Moreira"}]}]})
    conv, cv = _day(st)
    pix_question = run(conv.turn(cv, "Faz um Pix para o Thiago Moreira."))
    assert run(conv.turn(cv, "Não sei. Quanto tenho na conta?")) == [
        "De qual conta? Conta corrente final 4321 ou conta digital final 8765?"]
    pix, lookup = conv.state(cv).stack
    _routes(st, {"Cancela só a consulta.": [{"ato": "cancelamento", "alvo": lookup}],
                 "Cancela a outra.": [{"ato": "cancelamento", "alvo": "E-9999"}]})
    assert run(conv.turn(cv, "Cancela a outra.")) == ["Não entendi. Pode dizer de outro jeito?",   # not in the agenda
                                                     "De qual conta? Conta corrente final 4321 ou conta digital final 8765?"]
    said = run(conv.turn(cv, "Cancela só a consulta."))
    agenda = [e for e in st.trail.events_where("type='call_started' AND conversation_id=?", (cv,))
              if e.data.get("aop") == ROUTER][-1].data["inputs"]["agenda"]["v"]
    assert [(a["execucao"], a["foco"]) for a in agenda] == [(pix, False), (lookup, True)]   # what the router saw
    assert said == ["Tudo bem, deixei de lado.", *pix_question]
    assert history.run_state(st.trail.events(lookup)) == "abandonada"
    assert conv.state(cv).stack == [pix] and history.run_state(st.trail.events(pix)) == "aguardando"


def test_s1d_04_cancel_a_task_that_is_not_in_focus(st: Any) -> None:
    _routes(st, {"Faz um Pix para o Thiago Moreira.": [{"ato": "nova_intencao", "aop": PIX, "valores": [
        {"campo": "destinatario_informado", "texto": "Thiago Moreira"}]}]})
    conv, cv = _day(st)
    run(conv.turn(cv, "Faz um Pix para o Thiago Moreira."))
    run(conv.turn(cv, "Não sei. Quanto tenho na conta?"))
    pix, lookup = conv.state(cv).stack
    _routes(st, {"Esquece o Pix.": [{"ato": "cancelamento", "alvo": pix}]})
    assert run(conv.turn(cv, "Esquece o Pix.")) == ["Tudo bem, deixei de lado.",
                                                   "De qual conta? Conta corrente final 4321 ou conta digital final 8765?"]
    assert conv.state(cv).stack == [lookup] and history.run_state(st.trail.events(pix)) == "abandonada"


# --- S1D-05: recovery, redelivery and the conversation's replay ---------------------------------------------------


def _verify(st: Any, cv: str) -> Any:
    from aopkb.replay.conversation import verify_conversation

    return run(verify_conversation(st.trail, cv, st.functions))


def test_s1d_05_a_redelivered_turn_is_not_interpreted_twice(st: Any) -> None:
    conv, cv = _day(st)
    first = run(conv.turn(cv, "Oi, tudo bem? Faz um Pix para o Thiago.", turn_id="msg-1"))
    routers = [r for r in st.trail.conversation_runs(cv) if r["aop"] == ROUTER]
    again = run(conv.turn(cv, "Oi, tudo bem? Faz um Pix para o Thiago.", turn_id="msg-1"))
    assert again == first[-1:]                                    # what is pending, presented again
    assert len(_pix_runs(st, cv)) == 1
    assert [r for r in st.trail.conversation_runs(cv) if r["aop"] == ROUTER] == routers   # the router is not asked again
    assert conv.state(cv).turns == 1
    assert [e.data["id"] for e in conv.events(cv) if e.type == "turn_redelivered"] == ["msg-1"]
    assert _verify(st, cv).matches


def test_s1d_05_a_turn_stopped_between_commands_resumes_without_repeating_the_first(st: Any, monkeypatch: Any) -> None:
    _routes(st, {
        "Pix de 100 para o Thiago Moreira.": [{"ato": "nova_intencao", "aop": PIX, "valores": [
            {"campo": "destinatario_informado", "texto": "Thiago Moreira"}, {"campo": "valor", "numero": 100}]}],
        "Da conta corrente.": [{"ato": "resposta_pendente", "valores": [{"campo": "conta_origem", "opcao": 1}]}],
        "Na verdade, são R$ 150. Quanto tenho na conta?": [
            {"ato": "correcao", "valores": [{"campo": "valor", "numero": 150}]},
            {"ato": "nova_intencao", "aop": BALANCE}]})
    conv, cv = _day(st)
    run(conv.turn(cv, "Pix de 100 para o Thiago Moreira."))
    run(conv.turn(cv, "Da conta corrente."))

    class Crash(Exception):
        pass

    real = type(conv).new_intent

    async def crash(*_: Any, **__: Any) -> Any:
        raise Crash

    monkeypatch.setattr(type(conv), "new_intent", crash)
    with pytest.raises(Crash):
        run(conv.turn(cv, "Na verdade, são R$ 150. Quanto tenho na conta?", turn_id="msg-3"))
    monkeypatch.setattr(type(conv), "new_intent", real)
    assert len(_pix_runs(st, cv)) == 2                             # the correction applied: the Pix restarted

    after = _conversations(st)
    said = run(after.turn(cv, "Na verdade, são R$ 150. Quanto tenho na conta?", turn_id="msg-3"))
    assert said == ["De qual conta? Conta corrente final 4321 ou conta digital final 8765?"]
    assert len(_pix_runs(st, cv)) == 2                             # not corrected twice
    assert len([r for r in st.trail.conversation_runs(cv) if r["aop"] == BALANCE]) == 1
    applied = [e.data["comando"] for e in after.events(cv) if e.type == "command_applied"]
    assert applied.count("T3.1") == 1 and applied.count("T3.2") == 1
    assert _verify(st, cv).matches


def test_s1d_05_a_correction_stopped_after_its_abandon_starts_the_new_pix_once(st: Any, monkeypatch: Any) -> None:
    _routes(st, {
        "Pix de 100 para o Thiago Moreira.": [{"ato": "nova_intencao", "aop": PIX, "valores": [
            {"campo": "destinatario_informado", "texto": "Thiago Moreira"}, {"campo": "valor", "numero": 100}]}],
        "Da conta corrente.": [{"ato": "resposta_pendente", "valores": [{"campo": "conta_origem", "opcao": 1}]}],
        "Na verdade, são R$ 150.": [{"ato": "correcao", "valores": [{"campo": "valor", "numero": 150}]}]})
    conv, cv = _day(st)
    run(conv.turn(cv, "Pix de 100 para o Thiago Moreira."))
    run(conv.turn(cv, "Da conta corrente."))
    first = _pix_runs(st, cv)

    class Crash(Exception):
        pass

    async def crash(*_: Any, **__: Any) -> Any:
        raise Crash

    monkeypatch.setattr(type(conv), "start_instance", crash)     # the old Pix is abandoned, the new one never admitted
    with pytest.raises(Crash):
        run(conv.turn(cv, "Na verdade, são R$ 150.", turn_id="msg-3"))
    monkeypatch.undo()
    assert history.run_state(st.trail.events(first[0])) == "abandonada" and _pix_runs(st, cv) == first

    after = _conversations(st)
    said = run(after.turn(cv, "Na verdade, são R$ 150.", turn_id="msg-3"))
    runs = _pix_runs(st, cv)
    assert len(runs) == 2 and runs[0] == first[0] and said      # the correction finishes: the new Pix starts and asks
    assert after.given_inputs(runs[1])["valor"] == 150
    assert after.state(cv).stack == [runs[1]]
    assert len([e for e in st.trail.events(first[0]) if e.type == "run_abandoned"]) == 1
    withdrawn = [e for e in after.events(cv) if e.type == "focus_changed" and e.data.get("acao") == "retirada"]
    assert [e.data["execucao"] for e in withdrawn] == [first[0]]
    assert [e.data["comando"] for e in after.events(cv) if e.type == "command_applied"].count("T3.1") == 1
    assert _verify(st, cv).matches


def test_s1d_05_a_restart_after_a_side_task_ends_returns_to_the_pix_once(st: Any, monkeypatch: Any) -> None:
    _routes(st, {"Faz um Pix para o Thiago Moreira.": [{"ato": "nova_intencao", "aop": PIX, "valores": [
        {"campo": "destinatario_informado", "texto": "Thiago Moreira"}]}]})
    conv, cv = _day(st)
    pix_question = run(conv.turn(cv, "Faz um Pix para o Thiago Moreira."))
    run(conv.turn(cv, "Não sei. Quanto tenho na conta?"))

    class Crash(Exception):
        pass

    real = type(conv).add_context

    def crash_after(self: Any, *a: Any, **k: Any) -> None:
        real(self, *a, **k)
        raise Crash

    monkeypatch.setattr(type(conv), "add_context", crash_after)
    with pytest.raises(Crash):
        run(conv.turn(cv, "Da primeira."))
    monkeypatch.undo()
    after = _conversations(st)
    said = run(after.pump(cv))
    assert said == ["Você tem R$ 2.400,00 na conta corrente final 4321.", *pix_question]
    cs = after.state(cv)
    assert [e.campo for e in cs.context].count("saldo") == 1      # the finished task added its entries once
    assert cs.stack == _pix_runs(st, cv)
    assert _verify(st, cv).matches


def test_s1d_05_an_uncertain_pix_is_reconciled_by_its_original_attempt(st: Any) -> None:
    _routes(st, {
        "Pix de 100 para o Thiago Moreira.": [{"ato": "nova_intencao", "aop": PIX, "valores": [
            {"campo": "destinatario_informado", "texto": "Thiago Moreira"}, {"campo": "valor", "numero": 100}]}],
        "Da conta corrente.": [{"ato": "resposta_pendente", "valores": [{"campo": "conta_origem", "opcao": 1}]}]})
    conv, cv = _day(st)
    run(conv.turn(cv, "Pix de 100 para o Thiago Moreira."))
    run(conv.turn(cv, "Da conta corrente."))
    run(conv.turn(cv, "Confirmo."))
    gw = st.gateway_transport.app.state.gateway.controlado
    gw.set_switch("resposta:pix.efetivar", True)       # the write is accepted and its answer lost
    code = _controlado(st).last_code("C-1001")
    assert run(conv.turn(cv, code, turn_id="code-1")) == ["Um instante: essa operação precisa de uma pessoa da equipe."]
    gw.set_switch("resposta:pix.efetivar", False)
    gw.set_clock("2026-12-02T10:03:00-03:00")         # reconciliation returns the debit even after quote expiry
    pix = _pix_runs(st, cv)[0]
    after = _conversations(st)
    assert run(after.turn(cv, code, turn_id="code-1")) == []         # the code is not checked twice; the Pix still waits
    harness(st).retry(pix, None, actor("ana"))                         # the operator releases the paused write
    done = run(after.pump(cv))
    assert done and done[0].startswith("Pix de R$ 100,00 enviado para Thiago Moreira.")
    starts = [e for e in st.trail.events(pix) if e.type == "attempt_started" and e.data["integration"] == "pix.efetivar"]
    assert len({e.data["key"] for e in starts}) == 1
    assert len([x for x in _controlado(st).state()["transferencias"] if x.get("tipo") == "pix"]) == 1
    assert _verify(st, cv).matches


# --- S1D-06: procedural parity -------------------------------------------------------------------------------------


def test_s1d_06_an_operator_act_on_a_call_with_several_open_items_names_one(st: Any) -> None:
    from aopkb.core.errors import Refused

    ana = actor("ana")
    rep = run(harness(st).start("cadastros.pj/processar_fila_cadastro_pj", None, {"data_referencia": "2026-11-30"}, ana,
                                supervision="excecao"))
    assert rep.state == "aguardando" and len(rep.pending) == 2
    with pytest.raises(Refused, match=r"há 2 itens abertos em C-01: C-\d+ \(linha \d+\), C-\d+ \(linha \d+\); indique a chamada"):
        harness(st).answer(rep.run_id, "C-01", ana, {"checklist_escolhido": "sociedade_anonima", "justificativa": "x"})
    refused = [e for e in st.trail.events(rep.run_id) if e.type == "act_refused"]
    assert refused and refused[-1].data["act"] == "responder"
    ev = harness(st).answer(rep.run_id, "C-04", ana, {"checklist_escolhido": "sociedade_anonima", "justificativa": "S.A."})
    assert ev.data["aberto"].split(":")[0] == ev.call_id              # the act cites the item it answers
    run(harness(st).conduct(rep.run_id))
    accepted = [e for e in st.trail.events(rep.run_id) if e.type == "answer_accepted" and e.call_id == ev.call_id]
    assert accepted


def test_s1d_06_procedural_and_studio_starts_still_return_the_first_wait_or_outcome(st: Any) -> None:
    ana = actor("ana")
    h = harness(st)
    contas = run(h.candidates("contas.listar_contas", {"cliente_id": "C-1002"}, ana, "controlado"))
    rows = run(h.batch(BALANCE, None, [{"conta": contas[0]}, {"conta": contas[0]}], ana, mode="controlado", supervision=None))
    assert [(r.state, r.outcome) for r in rows] == [("concluida", "concluido")] * 2
    waits = run(h.start(PIX, None, {"cliente_id": "C-1002", "destinatario_informado": "Bruna", "valor": "100.00"}, ana,
                        mode="controlado"))
    assert waits.state == "aguardando" and waits.pending[0].state == "aguardando_confirmacao"
    from aopkb.studio.studio import Studio

    test_run = run(Studio(st).test("consultar_saldo", {"conta": contas[0]}, actor("arq")))
    assert test_run.state == "concluida" and test_run.outcome == "concluido"


def test_s1d_06_the_same_pix_reaches_the_same_outcome_in_both_harnesses(st: Any) -> None:
    _controlado(st).set_clock("2026-12-02T10:00:00-03:00")
    ana = actor("ana")
    h = harness(st)
    rep = run(h.start(PIX, None, {"cliente_id": "C-1002", "destinatario_informado": "Bruna", "valor": "100.00"}, ana,
                      mode="controlado"))
    confirm = next(p for p in rep.pending if p.state == "aguardando_confirmacao")
    h.confirm(rep.run_id, confirm.call_id, ana)
    proc = run(h.conduct(rep.run_id))

    _routes(st, {"Pix de 100 para a Bruna.": [{"ato": "nova_intencao", "aop": PIX, "valores": [
        {"campo": "destinatario_informado", "texto": "Bruna"}, {"campo": "valor", "numero": 100}]}]})
    conv = _conversations(st)
    cv = conv.start("C-1002", "chat", actor("ana"), mode="controlado")
    run(conv.turn(cv, "Pix de 100 para a Bruna."))
    run(conv.turn(cv, "Confirmo."))
    run(conv.turn(cv, _controlado(st).last_code("C-1002")))
    talk = st.trail.events(_pix_runs(st, cv)[0])

    def path(events: list[Any]) -> list[tuple[Any, ...]]:
        return [(e.call_id, e.step_id) for e in events if e.type == "step_finished" and not str(e.step_id).endswith("~entradas")]

    def controls(events: list[Any]) -> list[str]:
        return [e.data["integration"] for e in events if e.type == "attempt_started"]

    assert proc.outcome == "concluido" and history.run_state(talk) == "concluida"
    assert [e for e in talk if e.type == "run_finished"][0].data["outcome"] == "concluido"
    assert path(st.trail.events(rep.run_id)) == path(talk)            # the same steps, in the same order
    assert controls(st.trail.events(rep.run_id)) == controls(talk)    # the same reads and the one write


def test_a_phase_1c_trail_is_refused_by_current_code(tmp_path: Any) -> None:
    import sqlite3

    from aopkb.trail.store import Trail, TrailError

    path = tmp_path / "trilha.sqlite"
    Trail(path).close()
    db = sqlite3.connect(path)
    db.execute("UPDATE meta SET value='1' WHERE key='schema'")      # a station recorded in the phase 1c format
    db.commit()
    db.close()
    with pytest.raises(TrailError, match="formato 1; este código lê só o formato 2"):
        Trail(path)


# --- guards found in the live check -------------------------------------------------------------------------------


def _router_inputs(st: Any, cv: str) -> list[dict[str, Any]]:
    return [{k: v["v"] for k, v in e.data["inputs"].items()}
            for e in st.trail.events_where("type='call_started' AND conversation_id=?", (cv,)) if e.data.get("aop") == ROUTER]


def test_the_router_sees_the_likely_aops_and_the_options_with_their_labels(st: Any) -> None:
    _routes(st, {"Thiago com H, por favor.": [{"ato": "resposta_pendente", "valores": [{"campo": "destinatario", "opcao": 2}]}]})
    conv, cv = _day(st)
    run(conv.turn(cv, "Oi, tudo bem? Faz um Pix para o Thiago."))
    run(conv.turn(cv, "Thiago com H, por favor."))
    first, second = _router_inputs(st, cv)[:2]
    names = [c["aop"] for c in first["aops_candidatas"]]
    assert PIX in names and len(names) <= 5                          # retrieved for the message, with descriptions
    assert all(c["descricao"] and "entradas" in c for c in first["aops_candidatas"])
    opcoes = second["pendencia"]["opcoes"]
    assert [o["n"] for o in opcoes] == [1, 2] and opcoes[1]["rotulo"].startswith("Thiago Moreira")
    assert opcoes[1]["valor"]["nome_exibicao"] == "Thiago Moreira"   # the labels and values the customer was shown
    chosen = [e for e in st.trail.events(_pix_runs(st, cv)[0]) if e.type == "answer_submitted"][-1]
    assert chosen.data["values"]["destinatario"]["nome_exibicao"] == "Thiago Moreira"



def test_an_enumerated_question_reaches_the_router_as_labelled_options(st: Any) -> None:
    from aopkb.harness.conversation.engine import Pend

    conv, cv = _day(st)
    pend = Pend("pergunta", data={"fields": ["uso_do_rascunho"], "question": "O que fez com o rascunho?"})
    view = conv.router_view(conv.state(cv), pend)
    values = list(st.catalog().vocab.types[st.catalog().vocab.fields["uso_do_rascunho"].tipo.name].values)
    assert view["opcoes"]["uso_do_rascunho"] == [{"n": i, "rotulo": v.replace("_", " "), "valor": v}
                                                 for i, v in enumerate(values, 1)]

def test_retrieval_ranks_the_aops_the_message_names_first_and_fills_up_to_five() -> None:
    from aopkb.knowledge.aops import AopDoc, AopIndex

    index = AopIndex([AopDoc(f"x.y/a{i}", f"Tarefa {i}", "Faz outra coisa.") for i in range(6)]
                     + [AopDoc("pagamentos.pix/agendar_pix", "Agendar Pix", "Agenda um Pix para uma data futura."),
                        AopDoc("contas.saldos/consultar_saldo", "Consultar saldo", "Informa o saldo de uma conta.")])
    assert index.rank("Agende um Pix para sexta", 5)[0] == "pagamentos.pix/agendar_pix"    # "agende" meets "agenda"
    assert index.rank("Quanto tenho de saldo?", 5)[0] == "contas.saldos/consultar_saldo"
    assert len(index.rank("Oi, tudo bem?", 5)) == 5 and index.rank("Oi", 0) == []


def test_a_new_intent_the_chosen_option_already_makes_is_dropped(st: Any) -> None:
    conv, cv = (lambda c: (c, c.start("C-1001", "chat", actor("ana"), mode="controlado")))(_conversations(st))
    _controlado(st).set_clock("2026-12-02T22:10:00-03:00")
    for text in ["Oi, tudo bem? Faz um Pix para o Thiago.", "Thiago com H.", "Não sei. Quanto tenho na conta?", "Da primeira.",
                 "Então transfere a metade."]:
        run(conv.turn(cv, text))
    assert conv.state(cv).recovery is not None
    _routes(st, {"Os mil agora e o resto amanhã.": [
        {"ato": "resposta_pendente", "valores": [{"campo": "opcao", "opcao": 1}]},
        {"ato": "nova_intencao", "aop": PIX, "valores": [{"campo": "valor", "numero": 1000}]},
        {"ato": "nova_intencao", "aop": "pagamentos.pix/agendar_pix", "valores": [{"campo": "valor", "numero": 200}]}]})
    said = run(conv.turn(cv, "Os mil agora e o resto amanhã."))
    assert said[-1].startswith("Confirma um Pix de R$ 1.000,00")
    dropped = [e.data for e in conv.events(cv) if e.type == "command_ignored"]
    assert [d["comando"]["aop"] for d in dropped] == [PIX, "pagamentos.pix/agendar_pix"]
    assert len(_pix_runs(st, cv)) == 2                               # the refused Pix and the option's Pix, nothing more


def test_values_given_while_a_task_is_unclear_are_kept_for_the_chosen_task(st: Any) -> None:
    _routes(st, {
        "Faz um Pix.": [{"ato": "nova_intencao", "candidatos": [PIX, "pagamentos.pix/agendar_pix"]}],
        "Para o Thiago Moreira.": [{"ato": "resposta_pendente", "valores": [
            {"campo": "destinatario_informado", "texto": "Thiago Moreira"}]}],
        "Enviar agora.": [{"ato": "nova_intencao", "aop": PIX}]})
    conv, cv = _day(st)
    run(conv.turn(cv, "Faz um Pix."))
    assert run(conv.turn(cv, "Para o Thiago Moreira.")) == ["Você quer enviar Pix ou agendar Pix?"]
    run(conv.turn(cv, "Enviar agora."))
    assert conv.given_inputs(_pix_runs(st, cv)[0])["destinatario_informado"] == "Thiago Moreira"


def test_an_option_named_by_its_position_in_words(st: Any) -> None:
    _routes(st, {"Da primeira.": [{"ato": "resposta_pendente", "valores": [{"campo": "conta", "texto": "primeira"}]}],
                 "A última.": [{"ato": "resposta_pendente", "valores": [{"campo": "conta", "texto": "a última"}]}]})
    conv, cv = _day(st)
    run(conv.turn(cv, "Não sei. Quanto tenho na conta?"))
    assert run(conv.turn(cv, "Da primeira.")) == ["Você tem R$ 2.400,00 na conta corrente final 4321."]
    run(conv.turn(cv, "Não sei. Quanto tenho na conta?"))
    assert run(conv.turn(cv, "A última.")) == ["Você tem R$ 310,00 na conta digital final 8765."]


def test_the_turns_social_message_and_a_repeated_reply_are_said_once(st: Any) -> None:
    _routes(st, {"Oi! Pix pro Thiago.": [{"ato": "social"}, {"ato": "nova_intencao", "aop": PIX, "valores": [
        {"campo": "destinatario_informado", "texto": "Thiago"}]}]}, social="saudacao")
    conv, cv = _day(st)
    said = run(conv.turn(cv, "Oi! Pix pro Thiago."))
    assert said == ["Oi! Tudo bem por aqui.", "Encontrei Tiago Alves ou Thiago Moreira. Qual deles?"]
    assert _routed(conv, cv)[-1].data["aceitos"] == ["T1.1"]
