"""Phase 1c acceptance: the same AOPs in a dialogue (conversational harness), in controlled mode."""

from __future__ import annotations

from typing import Any

import pytest

from aopkb.core.events import Actor

from .conftest import harness, run

pytestmark = pytest.mark.medium

C1001 = Actor("cliente", customer="C-1001")
ATTENDANT_TEXT = ("Um Pix enviado por engano não volta automaticamente. Você pode pedir a devolução a quem recebeu. O mecanismo "
                  "especial de devolução do Pix vale para fraude ou falha operacional, não para engano de quem enviou. Antes de "
                  "confirmar, confira o nome e a chave.")


def _pending(rep: Any) -> list[Any]:
    return list(rep.pending)


def test_deferred_inputs_are_asked_when_a_step_first_reads_them(st: Any) -> None:
    h = harness(st)
    rep = run(h.start("pagamentos.pix/enviar_pix", None, {"cliente_id": "C-1001", "destinatario_informado": "Thiago"},
                      C1001, channel="conversa", defer=True))
    started = [e for e in st.trail.events(rep.run_id) if e.type == "run_started"][0]
    assert started.data["deferred"] == ["conta_origem", "valor"]
    first = _pending(rep)[0]
    assert first.state == "aguardando_resposta" and first.call_id != "C-01"      # the recipient question, inside the sub-AOP
    choices = first.data["choices"]
    moreira = next(c for c in choices if c["nome_exibicao"] == "Thiago Moreira")
    h.answer(rep.run_id, first.call_id, C1001, {"destinatario": moreira})
    rep = run(h.conduct(rep.run_id))
    asked = _pending(rep)[0]
    assert asked.call_id == "C-01" and asked.data["entradas"] and asked.data["fields"] == ["conta_origem", "valor"]
    contas = run(h.candidates("contas.listar_contas", {"cliente_id": "C-1001"}, C1001, "controlado"))
    h.answer(rep.run_id, "C-01", C1001, {"conta_origem": contas[0], "valor": "300.00"})
    rep = run(h.conduct(rep.run_id))
    assert _pending(rep)[0].state == "aguardando_confirmacao"


# --- the conversation ------------------------------------------------------------------------------------------------

def _clock(st: Any, iso: str) -> None:
    from aopkb.gateway.controlado import Controlado

    Controlado(st.home / "controlado", st.home / "manual").set_clock(iso)


def _code(st: Any, customer: str) -> str:
    from aopkb.gateway.controlado import Controlado

    return Controlado(st.home / "controlado", st.home / "manual").last_code(customer) or ""


def _conversations(st: Any) -> Any:
    from aopkb.conversation.harness import Conversations

    return Conversations(st, poll_interval=0.02)


def test_explore_pix_dialogue(st: Any) -> None:
    from .conftest import actor

    _clock(st, "2026-12-02T22:10:00-03:00")
    conv = _conversations(st)
    cv = conv.start("C-1001", "chat", actor("ana"), mode="controlado")
    for text in ["Oi, tudo bem? Faz um Pix para o Thiago.", "Thiago com H.", "Não sei. Quanto tenho na conta?", "Da primeira.",
                 "Então transfere a metade.", "Manda duas de 600 então.", "Pode mandar os mil agora e agendar o resto.",
                 "Se eu errar o Pix, consigo o dinheiro de volta?"]:
        print("cliente>", text)
        for line in run(conv.turn(cv, text)):
            print("banco>  ", line)
    print([i["pergunta"] for i in conv.attendant_items()])
    run(conv.attendant_answer(cv, actor("ate", "atendente"), ATTENDANT_TEXT, "corrigido"))
    for line in run(conv.pump(cv)):
        print("banco>  ", line)
    for text in ["Ok, valeu!", "Confirmo.", "CODE", "Confirmo.", "CODE"]:
        if text == "CODE":
            text = _code(st, "C-1001")
        print("cliente>", text)
        for line in run(conv.turn(cv, text)):
            print("banco>  ", line)
    print(conv.state(cv).stack, conv.state(cv).queue)


def test_explore_router(st: Any) -> None:
    from .conftest import actor

    conv = _conversations(st)
    cv = conv.start("C-1001", "chat", actor("ana"), mode="controlado")
    run(conv.turn(cv, "Oi, tudo bem? Faz um Pix para o Thiago."))
    for e in conv.events(cv):
        print(e.type, str(e.data)[:400])
    routed = [e for e in conv.events(cv) if e.type == "dialogue_routed"][0]
    rid = routed.data.get("execucao")
    if rid:
        for e in st.trail.events(rid):
            if e.type in ("attempt_finished", "step_paused", "run_finished", "condition_failed"):
                print(" ", e.type, str(e.data)[:600])


def test_explore_question(st: Any) -> None:
    from .conftest import actor

    conv = _conversations(st)
    cv = conv.start("C-1001", "chat", actor("ana"), mode="controlado")
    print(run(conv.turn(cv, "Se eu errar o Pix, consigo o dinheiro de volta?")))
    run_id = conv.state(cv).focus
    for e in st.trail.events(run_id):
        if e.type in ("attempt_finished", "step_paused", "run_finished", "condition_failed", "interrupt_opened"):
            print(" ", e.type, e.step_id, str(e.data)[:500])
