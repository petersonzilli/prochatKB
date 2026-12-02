"""Phase 1c acceptance: the same AOPs in a dialogue (conversational harness), in controlled mode.
At the end of every scenario every recorded execution, the conversations' instances included, replays and matches."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
import yaml

from aopkb.core.events import Actor

from .conftest import actor, harness, run

pytestmark = pytest.mark.medium

C1001 = Actor("cliente", customer="C-1001")
ATTENDANT_TEXT = ("Um Pix enviado por engano não volta automaticamente. Você pode pedir a devolução a quem recebeu. O mecanismo "
                  "especial de devolução do Pix vale para fraude ou falha operacional, não para engano de quem enviou. Antes de "
                  "confirmar, confira o nome e a chave.")
PASSAGE = "O mecanismo especial de devolução do Pix vale para fraude ou falha operacional, não para engano de quem enviou."
ATE, POL, CAN = actor("ate", "atendente"), actor("pol"), actor("can", "canal")


def _controlado(st: Any) -> Any:
    from aopkb.gateway.controlado import Controlado

    return Controlado(st.home / "controlado", st.home / "manual")


def _conversations(st: Any) -> Any:
    from aopkb.harness.conversation import ConversationalHarness

    return ConversationalHarness(st, poll_interval=0.02)


def _types(conv: Any, cv: str, kind: str) -> list[Any]:
    return [e for e in conv.events(cv) if e.type == kind]


def say(conv: Any, cv: str, text: str) -> list[str]:
    return run(conv.turn(cv, text))


def pix_night(st: Any) -> tuple[Any, str, dict[int, list[str]]]:
    """Roteiro §8 for C-1001 at 22:10: the base dialogue, the night limit, the unanswered question and both confirmations."""
    _controlado(st).set_clock("2026-12-02T22:10:00-03:00")
    conv = _conversations(st)
    cv = conv.start("C-1001", "chat", actor("ana"), mode="controlado")
    out: dict[int, list[str]] = {}
    turns = ["Oi, tudo bem? Faz um Pix para o Thiago.", "Thiago com H.", "Não sei. Quanto tenho na conta?", "Da primeira.",
             "Então transfere a metade.", "Manda duas de 600 então.", "Pode mandar os mil agora e agendar o resto.",
             "Se eu errar o Pix, consigo o dinheiro de volta?"]
    for i, text in enumerate(turns, 1):
        out[i] = say(conv, cv, text)
    run(conv.attendant_answer(cv, ATE, ATTENDANT_TEXT, "corrigido"))
    out[9] = run(conv.pump(cv))
    out[10] = say(conv, cv, "Ok, valeu!")
    out[11] = say(conv, cv, "Confirmo.")
    out[111] = say(conv, cv, "000000")
    out[12] = say(conv, cv, _controlado(st).last_code("C-1001"))
    out[13] = say(conv, cv, "Confirmo.")
    out[14] = say(conv, cv, _controlado(st).last_code("C-1001"))
    return conv, cv, out


# --- executor support ---------------------------------------------------------------------------------------------


def test_deferred_inputs_are_asked_when_a_step_first_reads_them(st: Any) -> None:
    h = harness(st)
    rep = run(h.start("pagamentos.pix/enviar_pix", None, {"cliente_id": "C-1001", "destinatario_informado": "Thiago"},
                      C1001, channel="conversa", defer=True))
    started = [e for e in st.trail.events(rep.run_id) if e.type == "run_started"][0]
    assert started.data["deferred"] == ["conta_origem", "valor"]
    first = rep.pending[0]
    assert first.state == "aguardando_resposta" and first.call_id != "C-01"      # the recipient question, inside the sub-AOP
    moreira = next(c for c in first.data["choices"] if c["nome_exibicao"] == "Thiago Moreira")
    h.answer(rep.run_id, first.call_id, C1001, {"destinatario": moreira})
    rep = run(h.conduct(rep.run_id))
    asked = rep.pending[0]
    assert asked.call_id == "C-01" and asked.data["entradas"] and asked.data["fields"] == ["conta_origem", "valor"]
    contas = run(h.candidates("contas.listar_contas", {"cliente_id": "C-1001"}, C1001, "controlado"))
    h.answer(rep.run_id, "C-01", C1001, {"conta_origem": contas[0], "valor": "300.00"})
    rep = run(h.conduct(rep.run_id))
    assert rep.pending[0].state == "aguardando_confirmacao"


# --- S1C-01, S1C-03, S1C-05, S1C-07 -------------------------------------------------------------------------------


def test_s1c_01_03_05_07_pix_conversation(st: Any) -> None:
    conv, cv, out = pix_night(st)
    assert out[1] == ["Oi! Tudo bem por aqui.", "Encontrei Tiago Alves ou Thiago Moreira. Qual deles?"]
    assert out[2] == ["Qual valor você quer transferir?"]
    assert out[3] == ["De qual conta? Conta corrente final 4321 ou conta digital final 8765?"]          # Pix suspended
    assert out[4] == ["Você tem R$ 2.400,00 na conta corrente final 4321.", "Qual valor você quer transferir?"]
    derivation = _types(conv, cv, "derivation_computed")[0].data
    assert derivation["derivacao"]["operacao"] == "fracao" and Decimal(str(derivation["resultado"])) == Decimal("1200.00")
    assert out[5][0].startswith("Esse valor passa do seu limite para este horário: até R$ 1.000,00 agora")
    assert "1) transferir R$ 1.000,00 agora e agendar R$ 200,00 para as 06:00" in out[5][1]
    assert "2) agendar R$ 1.200,00 para as 06:00" in out[5][1] and "3) pedir um novo limite noturno" in out[5][1]
    offered = _types(conv, cv, "goal_recovery_offered")[0].data
    assert len(offered["opcoes"]) == 3 and "repete pagamentos.pix/enviar_pix" in offered["recusadas"][0]["motivo"]
    assert out[6][0].startswith("Não consigo dividir para passar do limite")                         # circumvention refused
    assert _types(conv, cv, "circumvention_refused")
    assert out[7] == ["Confirma um Pix de R$ 1.000,00 da conta corrente final 4321 para Thiago Moreira (+55 11 9****-4321)?"]
    assert out[8] == ["Vou confirmar essa informação com um especialista, um instante."]               # S1C-05
    rendered = " ".join(e.data["texto"] for e in _types(conv, cv, "turn_rendered"))
    assert "Rascunho" not in rendered and "fontes" not in rendered                                    # the draft never reaches the customer
    assert out[9] == [ATTENDANT_TEXT, out[7][0]]                                                       # answer as written, focus back
    assert out[10] == ["De nada!", out[7][0]]                                                          # S1C-07: social is not a confirmation
    assert out[11] == ["Para confirmar, digite o código que enviei para o app do banco."]
    assert out[111][0].startswith("Esse código não confere")
    assert out[12][0].startswith("Pix de R$ 1.000,00 enviado para Thiago Moreira. Comprovante PIX-")
    assert out[12][1].startswith("Confirma o agendamento de um Pix de R$ 200,00 para 03/12/2026 às 06:00")
    assert out[14] == ["Pix de R$ 200,00 agendado para 03/12/2026 às 06:00."]
    estado = _controlado(st).state()
    assert [t["valor"] for t in estado["transferencias"]] == [1000.0]
    assert [a["valor"] for a in estado["agendamentos"]] == [200.0]
    cs = conv.state(cv)
    assert cs.stack == [] and not cs.queue and cs.status == "ativa"
    gives = [e for r in cs.instances for e in st.trail.events(r) if e.type == "confirmation_given"]
    assert len(gives) == 2 and all(g.data["authenticated"] and g.actor["kind"] == "cliente" for g in gives)


# --- S1C-04, S1C-06, S1C-02, S1C-08 -------------------------------------------------------------------------------


def test_s1c_04_06_08_learning_reaches_the_next_customer(st: Any) -> None:
    from aopkb.harness.conversation.policy import Answers, Policies
    from aopkb.learning.candidates import Candidates
    from aopkb.learning.proposals import Proposals
    from aopkb.studio.coordinated import publish, validate
    from aopkb.studio.studio import Studio

    conv, cv, _ = pix_night(st)
    pids = run(Candidates(st).generate_from_conversation(cv, actor("ana"), check_aop=Studio(st).check_text))
    props = Proposals(st)
    procedural, answer = (props.get(p) for p in pids)
    assert [m["artefato"] for m in procedural["mudancas"]] == ["aop:pagamentos.pix/enviar_pix", "vocabulario:AlternativaLimite"]
    assert {m["dono"] for m in procedural["mudancas"]} == {"arquiteto"}
    assert [m["artefato"] for m in answer["mudancas"]] == ["resposta:atendimento.pix_enviado_por_engano"]
    content = next(iter(answer["mudancas"][0]["arquivos"].values()))
    assert ATTENDANT_TEXT in content and "parafrase: permitida" in content and PASSAGE in content
    assert run(Candidates(st).generate_from_conversation(cv, actor("ana"))) == []                    # origins already served
    for pid, who in ((procedural["proposta_id"], "arq"), (answer["proposta_id"], "pol")):
        props.forward(pid, actor("ana"))
        assert run(validate(st, pid, actor(who)))["ok"]
        props.decide(pid, actor(who), "aprovada", "Revisado.")
        run(publish(st, pid, actor(who)))
    assert st.registry.latest("pagamentos.pix/enviar_pix") == 2
    assert Answers(st.base).latest("atendimento.pix_enviado_por_engano")["parafrase"] == "permitida"

    # S1C-04 and S1C-06: the next customer follows v2 without agency and gets the approved answer reworded
    cv2 = conv.start("C-1002", "chat", actor("ana"), mode="controlado")
    first = say(conv, cv2, "Quero fazer um Pix de 1500 para a Bruna.")
    assert first[0].startswith("Esse valor passa do limite para este horário. Como prefere seguir?")
    assert "agendar tudo ou cancelar?" in first[0] and not _types(conv, cv2, "goal_recovery_offered")
    second = say(conv, cv2, "Mandei Pix pra pessoa errada uma vez, tem como voltar?")
    assert PASSAGE in second[0] and second[0] != ATTENDANT_TEXT
    reworded = [e for e in _types(conv, cv2, "turn_rendered") if e.data.get("entregue")][0].data
    assert reworded["entregue"] == "reformulado" and reworded["fonte"]["resposta"] == "atendimento.pix_enviado_por_engano"
    assert [c["guardrail"] for c in reworded["verificacoes"]] == ["parafrase_fatos_exatos", "parafrase_trechos_literais",
                                                                   "parafrase_limites", "parafrase_fiel"]
    assert all(c["aprovado"] for c in reworded["verificacoes"])
    third = say(conv, cv2, "Agenda tudo para amanhã cedo.")
    assert third[0].startswith("Confirma o agendamento de um Pix de R$ 1.500,00 para 03/12/2026 às 06:00")
    say(conv, cv2, "Confirmo.")
    assert say(conv, cv2, _controlado(st).last_code("C-1002")) == ["Pix de R$ 1.500,00 agendado para 03/12/2026 às 06:00."]
    gaps = [e for r in conv.state(cv2).instances for e in st.trail.events(r) if e.type in ("gap_detected", "plan_requested")]
    assert not gaps

    # S1C-02 and S1C-04: the process harness takes the same path, now asking the operator
    rep = run(harness(st).start("pagamentos.pix/enviar_pix", None, {"cliente_id": "C-1002", "destinatario_informado": "Bruna",
                                                                     "valor": "1500.00"}, actor("ana")))
    asked = rep.pending[0]
    assert asked.data["fields"] == ["alternativa_limite"] and asked.data["question"].startswith("Esse valor passa do limite")

    # S1C-08: the channel owner publishes the disambiguation change; the Pix AOP is unchanged
    pol_pids = run(Candidates(st).generate_from_analysis("2026-01-01", actor("ana")))
    policy = props.get(pol_pids[0])
    assert policy["dominio_de_aprendizado"] == "conversacional" and policy["mudancas"][0]["dono"] == "canal"
    props.forward(policy["proposta_id"], actor("ana"))
    assert run(validate(st, policy["proposta_id"], CAN))["ok"]
    props.decide(policy["proposta_id"], CAN, "aprovada", "Mostrar chave mascarada, instituição e última transferência.")
    run(publish(st, policy["proposta_id"], CAN))
    assert Policies(st.base, "chat").used["chat.pix"] == 2 and st.registry.latest("pagamentos.pix/enviar_pix") == 2
    cv3 = conv.start("C-1001", "chat", actor("ana"), mode="controlado")
    shown = say(conv, cv3, "Oi, tudo bem? Faz um Pix para o Thiago.")[1]
    assert "Thiago Moreira (+55 11 9****-4321, Banco Modelo, 12/11/2026)" in shown


# --- S1C-02: the balance AOP in both harnesses ---------------------------------------------------------------------


def test_s1c_02_balance_same_result_in_both_harnesses(st: Any) -> None:
    conv = _conversations(st)
    cv = conv.start("C-1001", "chat", actor("ana"), mode="controlado")
    say(conv, cv, "Não sei. Quanto tenho na conta?")
    out = say(conv, cv, "Da primeira.")
    contas = run(harness(st).candidates("contas.listar_contas", {"cliente_id": "C-1001"}, actor("ana"), "controlado"))
    rep = run(harness(st).start("contas.saldos/consultar_saldo", None, {"conta": contas[0]}, actor("ana")))
    assert Decimal(str(rep.outputs["saldo"]["v"]["disponivel"])) == Decimal("2400")
    assert out == ["Você tem R$ 2.400,00 na conta corrente final 4321."]


# --- S1C-07: correction and cancellation ---------------------------------------------------------------------------


def _rules(st: Any, rules: list[dict[str, Any]]) -> None:
    path = st.home / "controlado" / "modelo.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    data["regras"] = rules + list(data.get("regras") or [])
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def _route(text: str, value: dict[str, Any]) -> dict[str, Any]:
    command = dict(value)
    social = command.pop("social", None)
    routed = {"comandos": [command], **({"social": social} if social else {})}
    return {"integracao": "agente.interpretar", "como": "Roteamento", "quando": {"assunto": text}, "responde": {"valor": routed}}


def test_s1c_07_correction_and_cancellation(st: Any) -> None:
    _controlado(st).set_clock("2026-12-02T10:00:00-03:00")
    _rules(st, [
        _route("Pix de 100 para a Bruna.", {"ato": "nova_intencao", "aop": "pagamentos.pix/enviar_pix",
                                            "valores": [{"campo": "destinatario_informado", "texto": "Bruna"}, {"campo": "valor", "numero": 100}]}),
        _route("Na verdade são 150.", {"ato": "correcao", "valores": [{"campo": "valor", "numero": 150}]}),
        _route("Pode cancelar.", {"ato": "cancelamento"}),
        _route("Quanto tenho?", {"ato": "nova_intencao", "aop": "contas.saldos/consultar_saldo"}),
        _route("Deixa pra lá.", {"ato": "cancelamento"}),
    ])
    conv = _conversations(st)
    cv = conv.start("C-1002", "chat", actor("ana"), mode="controlado")
    first = say(conv, cv, "Pix de 100 para a Bruna.")
    print(first)
    assert first == ["Confirma um Pix de R$ 100,00 da conta corrente final 1188 para Bruna Lima (br***@exemplo.com)?"]
    corrected = say(conv, cv, "Na verdade são 150.")                     # after the value was consumed: the instance restarts
    assert corrected == ["Confirma um Pix de R$ 150,00 da conta corrente final 1188 para Bruna Lima (br***@exemplo.com)?"]
    old = conv.state(cv).instances[0]
    assert [e for e in st.trail.events(old) if e.type == "run_finished"][0].data["outcome"] == "abandonado"
    assert say(conv, cv, "Pode cancelar.") == ["Tudo bem, não fiz o Pix."]   # at a confirmation: its cancellation outcome
    assert not _controlado(st).state().get("transferencias")

    # before any effect, a pending question is abandoned
    cv2 = conv.start("C-1001", "chat", actor("ana"), mode="controlado")
    assert say(conv, cv2, "Quanto tenho?") == ["De qual conta? Conta corrente final 4321 ou conta digital final 8765?"]
    assert say(conv, cv2, "Deixa pra lá.") == ["Tudo bem, deixei de lado."]
    gone = conv.state(cv2).instances[0]
    from aopkb.core import history

    assert history.run_state(st.trail.events(gone)) == "abandonada" and conv.state(cv2).stack == []


# --- S1C-10: bounded rewording -------------------------------------------------------------------------------------


def test_s1c_10_rewording_checks_and_fallback(st: Any) -> None:
    from aopkb.harness.conversation.rewording import Rewriter

    source = ("Um Pix de R$ 200,00 agendado às 06:00 não volta sozinho. O mecanismo especial vale para fraude, não para engano. "
              "Fale pelo app.")
    passage = "O mecanismo especial vale para fraude, não para engano."
    bad = {
        "valor": source.replace("R$ 200,00", "R$ 250,00"),
        "trecho": "Um Pix de R$ 200,00 agendado às 06:00 não volta sozinho. Fale pelo app.",
        "promessa": source + " Garantimos a devolução.",
        "infiel": "Um Pix de R$ 200,00 agendado às 06:00 volta quando você pedir. O mecanismo especial vale para fraude, não para "
                  "engano. Fale pelo app.",
        "bom": "Sobre o seu Pix de R$ 200,00 agendado às 06:00: ele não volta sozinho. O mecanismo especial vale para fraude, "
               "não para engano. Fale pelo app.",
    }
    _rules(st, [{"integracao": "agente.reformular", "quando": {"pergunta": k}, "responde": {"texto": v}} for k, v in bad.items()]
           + [{"integracao": "agente.verificar_parafrase", "quando": {"texto": bad["infiel"]},
               "responde": {"veredito": {"fiel": False, "problemas": ["afirma que o Pix volta quando o cliente pedir"]}}}])
    policy = {"maximo_caracteres": 400, "termos_proibidos": ["garantimos"]}
    rw = Rewriter(st, "controlado")
    results = {k: run(rw.reword(source, question=k, passages=[passage], policy=policy, key=k)) for k in bad}
    assert results["valor"].kind == "literal" and results["valor"].checks[0]["guardrail"] == "parafrase_fatos_exatos"
    assert results["trecho"].kind == "literal" and results["trecho"].checks[-1]["guardrail"] == "parafrase_trechos_literais"
    assert results["promessa"].kind == "literal" and "garantimos" in results["promessa"].reason
    assert results["infiel"].kind == "literal" and results["infiel"].checks[-1]["guardrail"] == "parafrase_fiel"
    assert all(results[k].delivered == source for k in ("valor", "trecho", "promessa", "infiel"))   # the source, as written
    assert results["bom"].kind == "reformulado" and results["bom"].delivered == bad["bom"]

    # a result is reworded as a template: the model keeps the slots; the platform fills the values
    template = "Pix de {agendamento.valor} agendado para {agendamento.quando|data_hora}."
    _rules(st, [{"integracao": "agente.reformular", "quando": {"fonte": template},
                 "responde": {"texto": "Pronto: o Pix de {agendamento.valor} ficou agendado para {agendamento.quando|data_hora}."}}])
    conv = _conversations(st)
    values = {"agendamento": {"valor": Decimal("200.00"), "quando": "2026-12-03T06:00:00-03:00"}}
    filled = run(rw.reword(template, question=None, passages=[], policy=policy, key="t", fill=lambda t: conv.fill_values(t, values)))
    assert filled.kind == "reformulado" and filled.delivered == "Pronto: o Pix de R$ 200,00 ficou agendado para 03/12/2026 às 06:00."
    assert filled.text and "R$" not in filled.text                                              # the model never saw a value


def test_s1c_10_literal_answers_and_fixed_confirmations(st: Any) -> None:
    from aopkb.harness.conversation.engine import Pend
    from aopkb.harness.conversation.policy import Policies

    conv = _conversations(st)
    pol = Policies(st.base, "chat")
    pol.data["renderizacao"]["confirmacoes"] = "parafrase"          # even if a policy asked, confirmations stay fixed
    pend = Pend("confirmacao", aop="pagamentos.pix/enviar_pix", data={"show": {
        "valor": Decimal("10.00"), "conta_origem.apelido": "conta x", "destinatario.nome_exibicao": "Bruna Lima",
        "destinatario.chave_mascarada": "br***"}})
    said = conv.confirmation_text(pol, pend)
    assert said.modo == "modelo_fixo" and said.texto == "Confirma um Pix de R$ 10,00 da conta x para Bruna Lima (br***)?"


# --- S1C-09: audit and replay of the conversation's instances -----------------------------------------------------


def test_s1c_09_audit_of_a_conversation(st: Any) -> None:
    conv, cv, _ = pix_night(st)
    types = [e.type for e in conv.events(cv)]
    for t in ("turn_received", "dialogue_routed", "focus_changed", "derivation_computed", "goal_recovery_offered",
              "goal_recovery_chosen", "handoff_requested", "attendant_message", "confirmation_code_checked", "turn_rendered"):
        assert t in types, t
    runs = st.trail.conversation_runs(cv)
    assert {r["aop"] for r in runs} >= {"atendimento.roteamento/rotear", "pagamentos.pix/enviar_pix", "contas.saldos/consultar_saldo",
                                        "atendimento.duvidas/responder_duvida", "pagamentos.pix/agendar_pix"}
    # replay of every instance is checked by the fixture at the end of the scenario


def test_preflight_compiles_a_drafted_aop_with_the_drafts_own_vocabulary(st: Any) -> None:
    from aopkb.learning.candidates import Candidates, apply_replacements
    from aopkb.studio.studio import Studio

    data = yaml.safe_load((st.home / "controlado" / "aprendizado.yaml").read_text(encoding="utf-8"))
    changes = data["candidatos_conversa"][0]["mudancas"]
    studio = Studio(st)
    cands = Candidates(st, fit_recovery_time=studio.fit_recovery_time)
    check = studio.check_text
    assert cands._preflight(changes, check) == ""
    alone = cands._preflight([c for c in changes if c["tipo"] == "aop"], check)
    assert "alternativa_limite" in alone and "não compila" in alone
    limits = changes[0]["substituir"][1]
    limits["para"] = limits["de"]
    assert "C502" in cands._preflight(changes, check)
    aop = "pagamentos.pix/enviar_pix"
    assert cands._preflight(changes, check, recovery_aop=aop) == ""
    current = st.registry.row(aop, 1)["text"]
    result = apply_replacements(current, changes[0]["substituir"], aop)
    catalog = cands._catalog_with(changes)
    compiled = studio.compile_candidate(result, catalog).blueprint
    assert compiled is not None
    assert compiled.limits_declared["human_wait"] == compiled.limits_computed["human_wait"]
    assert compiled.limits_declared["model_calls"] == 0


def test_a_new_intent_for_a_waiting_aop_resumes_it_and_a_record_stands_for_its_amount(st: Any) -> None:
    """Routing as a live model did: the amount as a new intent for the Pix already in the agenda, the derivation over
    the whole balance record, and the recipient named by the vocabulary field instead of the AOP input."""
    _controlado(st).set_clock("2026-12-02T22:10:00-03:00")
    _rules(st, [
        _route("Faz um Pix pro Thiago.", {"ato": "nova_intencao", "aop": "pagamentos.pix/enviar_pix",
                                         "valores": [{"campo": "destinatario", "texto": "Thiago"}]}),
        _route("Transfere a metade do saldo.", {"ato": "nova_intencao", "aop": "pagamentos.pix/enviar_pix", "valores": [
            {"campo": "valor", "derivacao": {"operacao": "fracao", "referencia": "saldo", "parametro": 0.5}},
            {"campo": "conta_origem", "referencia": "conta"}]}),
    ])
    conv = _conversations(st)
    cv = conv.start("C-1001", "chat", actor("ana"), mode="controlado")
    assert say(conv, cv, "Faz um Pix pro Thiago.") == ["Encontrei Tiago Alves ou Thiago Moreira. Qual deles?"]
    say(conv, cv, "Thiago com H.")
    say(conv, cv, "Não sei. Quanto tenho na conta?")
    say(conv, cv, "Da primeira.")
    out = say(conv, cv, "Transfere a metade do saldo.")
    assert out[0].startswith("Esse valor passa do seu limite para este horário")
    assert len([r for r in conv.state(cv).instances if st.trail.run_row(r)["aop"] == "pagamentos.pix/enviar_pix"]) == 1


def test_a_derivation_brings_the_account_of_the_entry_it_used(st: Any) -> None:
    _controlado(st).set_clock("2026-12-02T22:10:00-03:00")
    _rules(st, [_route("Então transfere a metade.", {"ato": "resposta_pendente", "valores": [
        {"campo": "valor", "derivacao": {"operacao": "fracao", "referencia": "saldo.disponivel", "parametro": 0.5}}]})])
    conv = _conversations(st)
    cv = conv.start("C-1001", "chat", actor("ana"), mode="controlado")
    for text in ["Oi, tudo bem? Faz um Pix para o Thiago.", "Thiago com H.", "Não sei. Quanto tenho na conta?", "Da primeira."]:
        say(conv, cv, text)
    out = say(conv, cv, "Então transfere a metade.")
    assert out[0].startswith("Esse valor passa do seu limite")                      # no "De qual conta?"
    used = _types(conv, cv, "context_value_used")[0].data
    assert used["campo"] == "conta_origem"


def test_a_question_while_options_are_open_is_answered_and_the_options_return(st: Any) -> None:
    _controlado(st).set_clock("2026-12-02T22:10:00-03:00")
    conv = _conversations(st)
    cv = conv.start("C-1001", "chat", actor("ana"), mode="controlado")
    for text in ["Oi, tudo bem? Faz um Pix para o Thiago.", "Thiago com H.", "Não sei. Quanto tenho na conta?", "Da primeira.",
                 "Então transfere a metade."]:
        say(conv, cv, text)
    assert say(conv, cv, "Se eu errar o Pix, consigo o dinheiro de volta?") == [
        "Vou confirmar essa informação com um especialista, um instante."]
    run(conv.attendant_answer(cv, ATE, ATTENDANT_TEXT, "usado"))
    back = run(conv.pump(cv))
    assert back[0] == ATTENDANT_TEXT and back[1].startswith("Posso: 1) transferir R$ 1.000,00 agora")


def test_a_request_within_the_control_chooses_the_option_that_makes_it(st: Any) -> None:
    _controlado(st).set_clock("2026-12-02T22:10:00-03:00")
    _rules(st, [_route("Manda os mil agora.", {"ato": "nova_intencao", "aop": "pagamentos.pix/enviar_pix",
                                               "valores": [{"campo": "valor", "numero": 1000}]})])
    conv = _conversations(st)
    cv = conv.start("C-1001", "chat", actor("ana"), mode="controlado")
    for text in ["Oi, tudo bem? Faz um Pix para o Thiago.", "Thiago com H.", "Não sei. Quanto tenho na conta?", "Da primeira.",
                 "Então transfere a metade."]:
        say(conv, cv, text)
    out = say(conv, cv, "Manda os mil agora.")
    assert out == ["Confirma um Pix de R$ 1.000,00 da conta corrente final 4321 para Thiago Moreira (+55 11 9****-4321)?"]
    assert _types(conv, cv, "goal_recovery_chosen")[0].data["opcao"] == 1 and not _types(conv, cv, "circumvention_refused")


def test_a_choice_already_made_is_not_asked_again_by_the_alternative(st: Any) -> None:
    """The live selection passed the customer's raw recipient text to the alternative; the recipient chosen in the
    refused Pix answers the alternative's choice."""
    path = st.home / "controlado" / "agencia.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    for o in data["selecoes"][0]["opcoes"]:
        for c in o["chamadas"]:
            if "destinatario_informado" in c["com"]:
                c["com"]["destinatario_informado"] = {"de": "destinatario_informado"}
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    _controlado(st).set_clock("2026-12-02T22:10:00-03:00")
    conv = _conversations(st)
    cv = conv.start("C-1001", "chat", actor("ana"), mode="controlado")
    for text in ["Oi, tudo bem? Faz um Pix para o Thiago.", "Thiago com H.", "Não sei. Quanto tenho na conta?", "Da primeira.",
                 "Então transfere a metade."]:
        say(conv, cv, text)
    out = say(conv, cv, "Pode mandar os mil agora e agendar o resto.")
    assert out == ["Confirma um Pix de R$ 1.000,00 da conta corrente final 4321 para Thiago Moreira (+55 11 9****-4321)?"]


def test_small_talk_routed_as_a_confirmation_never_confirms(st: Any) -> None:
    """A live model routed "Ok, valeu!" as a confirmation with a thank-you: the harness takes it as small talk."""
    _rules(st, [_route("Pix de 100 para a Bruna.", {"ato": "nova_intencao", "aop": "pagamentos.pix/enviar_pix", "valores": [
        {"campo": "destinatario_informado", "texto": "Bruna"}, {"campo": "valor", "numero": 100}]}),
        _route("Ok, valeu!", {"ato": "confirmacao", "social": "agradecimento"})])
    _controlado(st).set_clock("2026-12-02T10:00:00-03:00")
    conv = _conversations(st)
    cv = conv.start("C-1002", "chat", actor("ana"), mode="controlado")
    shown = say(conv, cv, "Pix de 100 para a Bruna.")
    assert say(conv, cv, "Ok, valeu!") == ["De nada!", shown[-1]]
    assert not _types(conv, cv, "confirmation_code_sent") and _types(conv, cv, "confirmation_ignored")
