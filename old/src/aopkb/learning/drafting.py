"""Da trilha para o rascunho de uma proposta (docs/specs/aprendizado.md, "Como nasce").

O aplicativo preenche onde a situacao ocorreu, as origens e uma mudanca sugerida
inicial. O operador completa o texto. Nada aqui grava: so le a trilha.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from aopkb.core import history
from aopkb.core.ports import TrailPort
from aopkb.core.records import Event, EventType

from .proposals import Draft, Origin, ProposalError

T = EventType


def decision_before(events: list[Event], event: Event) -> Event | None:
    """A escolha que caiu em `outro` e levou a pergunta: e ela que diz qual valor ficou sem caso."""
    for candidate in reversed(events):
        if (
            candidate.event_id < event.event_id
            and candidate.call_id == event.call_id
            and candidate.iteration == event.iteration
            and candidate.type is T.BRANCH_TAKEN
            and "by" in candidate.data
        ):
            return candidate if candidate.data.get("case") is None else None
    return None


def _shown(opened: Event | None) -> str:
    shown = (opened.data.get("show") if opened else None) or {}
    return "; ".join(f"{path}: {value}" for path, value in shown.items())


def _fields(trail: TrailPort, event: Event) -> list[str]:
    """Os campos da pergunta, na ordem declarada na AOP."""
    if event.revision_id is None:
        return list(event.data.get("values", {}))
    from aopkb.core.blueprint import walk

    step = next((step for step in walk(trail.get_revision(event.revision_id).blueprint().body) if step.id == event.step_id), None)
    return list(getattr(step, "fields", None) or event.data.get("values", {}))


def chosen_value(trail: TrailPort, event: Event) -> Any:
    """O valor decidido em uma resposta: o do primeiro campo da pergunta, na ordem da AOP."""
    values = event.data.get("values", {})
    return next((values[name] for name in _fields(trail, event) if name in values), None)


@dataclass
class _Story:
    """O que uma intervencao conta para a proposta: o ocorrido, a solucao, a mudanca e a que casos se aplica."""

    ocorrido: str
    solucao: str
    change: dict[str, Any]
    aplica: str
    alvo: str = "etapa"
    kind: str = "intervencao"
    evidence: list[str] = field(default_factory=list)


def from_intervention(trail: TrailPort, run_id: str, call_id: str, step_id: str | None = None) -> Draft:
    """Rascunho a partir da ultima intervencao da chamada: decisao do caso, retomada, assistencia ou ajuste local."""
    call = trail.get_call(run_id, call_id)
    events = trail.events(run_id)
    # Uma recuperacao pela camada de agente tambem serve de origem, mesmo sem ato de pessoa (INT-53).
    recovered = [
        event
        for event in events
        if event.type is T.CUA_ACTION and event.data.get("layer") == "agente" and event.data.get("roteiro_superado")
    ]
    found = sorted(
        (event for event in [*history.interventions(events), *recovered] if event.call_id == call_id and step_id in (None, event.step_id)),
        key=lambda event: event.event_id,
    )
    if not found:
        where = f"no passo {step_id} " if step_id else ""
        raise ProposalError(f"a chamada {call_id} da execucao {run_id} nao tem intervencao {where}de que partir.")
    event = found[-1]
    same_step = [e for e in events if e.call_id == call_id and e.step_id == event.step_id and e.iteration == event.iteration]
    if event.type is T.CUA_ACTION:
        story = _from_recovery(event)
    elif event.type is T.ANSWER_ACCEPTED:
        story = _from_answer(trail, events, same_step, event)
    elif event.type is T.ASSISTANCE_FINISHED:
        story = _from_assistance(same_step, event)
    elif event.type is T.RETRY_REQUESTED:
        story = _from_retry(same_step, event)
    else:
        story = _from_adjustment(event)
    evidence = [item.sha256 for item in event.evidence] + story.evidence
    return Draft(
        alvo=story.alvo,
        aop=call.aop,
        versao=call.version,
        passo=event.step_id,
        linha=event.line,
        ocorrido=story.ocorrido,
        solucao=story.solucao,
        aplica_se_a=story.aplica,
        mudanca_sugerida=story.change,
        origens=(Origin(story.kind, run_id, call_id, event.event_id, tuple(dict.fromkeys(evidence))),),
    )


def _from_recovery(event: Event) -> _Story:
    """A camada de agente levou a pagina de volta ao roteiro: a proposta e revisar o roteiro (INT-53)."""
    superseded = event.data["roteiro_superado"]
    done = "; ".join(f"{item['acao']} `{item['alvo']}`" if item.get("alvo") else item["acao"] for item in superseded["acoes"])
    return _Story(
        ocorrido=f"O roteiro `{superseded['roteiro']}` parou na etapa {superseded['etapa']}: {superseded['motivo']}.",
        solucao=f"A camada de agente levou a pagina de volta ao roteiro: {done}.",
        change={"tipo": "roteiro", **superseded},
        aplica="Acoes do mesmo roteiro que encontrarem a mesma pagina.",
        alvo="roteiro",
        kind="roteiro_superado",
    )


def _from_answer(trail: TrailPort, events: list[Event], same_step: list[Event], event: Event) -> _Story:
    """A resposta a uma pergunta. Se ela decidiu um caso que a escolha nao tinha, a mudanca e levar o valor ao caso."""
    values: dict[str, Any] = event.data.get("values", {})
    opened = next((e for e in reversed(same_step) if e.type is T.INTERRUPT_OPENED and e.event_id < event.event_id), None)
    question = (opened.data.get("question") if opened else None) or "A execucao pediu uma decisao."
    story = _Story(
        ocorrido=f"{question} Dados mostrados: {_shown(opened)}." if _shown(opened) else question,
        solucao="O operador respondeu: " + "; ".join(f"{name} = {value}" for name, value in values.items()) + ".",
        change={"tipo": "resposta", "valores": values},
        aplica="Casos em que a mesma pergunta aparece com os mesmos dados.",
    )
    decision = decision_before(events, event)
    chosen = chosen_value(trail, event)
    if decision is not None and chosen is not None:
        on, key = decision.data["by"], decision.data["key"]
        story.alvo = "escolha"
        story.change = {
            "tipo": "caso_de_escolha",
            "passo": decision.step_id,
            "conforme": on,
            "quando": key,
            "entao": chosen,
            "texto": f'"{key}" -> {chosen}',
        }
        story.aplica = f'Casos em que a escolha conforme {on} recebe "{key}".'
    return story


def _from_assistance(same_step: list[Event], event: Event) -> _Story:
    """O operador agiu na janela. Se o roteiro nao resolveu e o operador resolveu, a proposta e revisar o roteiro (INT-53)."""
    superseded = next(
        (e for e in same_step if e.type is T.CUA_ACTION and e.event_id > event.event_id and e.data.get("roteiro_superado")), None
    )
    requested = next((e for e in reversed(same_step) if e.type is T.ASSISTANCE_REQUESTED and e.event_id < event.event_id), None)
    reason = (requested.data.get("reason") if requested else None) or "motivo nao registrado"
    story = _Story(
        ocorrido=f"A acao precisou do operador na janela do navegador: {reason}.",
        solucao="O operador agiu na janela e liberou a acao.",
        change={"tipo": "assistencia", "motivo": reason},
        aplica="Acoes da mesma integracao que encontrarem a mesma situacao.",
    )
    if superseded is not None:
        story.kind, story.alvo = "roteiro_superado", "roteiro"
        story.change = {"tipo": "roteiro", **superseded.data["roteiro_superado"]}
        story.evidence = [item.sha256 for item in superseded.evidence]
    return story


def _from_retry(same_step: list[Event], event: Event) -> _Story:
    paused = next((e for e in reversed(same_step) if e.type is T.STEP_PAUSED and e.event_id < event.event_id), None)
    reason = (paused.data.get("reason") if paused else None) or "motivo nao registrado"
    return _Story(
        ocorrido=f"O passo ficou pausado: {reason}.",
        solucao="O operador pediu nova tentativa.",
        change={"tipo": "retomada", "motivo": reason},
        aplica="Passos da mesma integracao que esgotarem as tentativas.",
    )


def _from_adjustment(event: Event) -> _Story:
    before, after = event.data.get("instruction_before"), event.data.get("instruction_after")
    return _Story(
        ocorrido=f'A instrucao da linha {event.line} foi ajustada so para esta chamada. Antes: "{before}".',
        solucao=f"Ajuste local: {(event.data.get('justificativa') or 'sem justificativa registrada').rstrip('.')}.",
        change={
            "tipo": "ajuste_local",
            "revisao": event.data.get("new_revision"),
            "linha": event.line,
            "instrucao": after,
            "texto": f'Linha {event.line}: instrucao "{after}"',
        },
        aplica="Casos em que o mesmo ajuste seria necessario.",
    )


def from_manual_case(trail: TrailPort, run_id: str) -> Draft:
    """Rascunho a partir de um caso concluido manualmente. O operador descreve o desfecho (INT-51)."""
    run = trail.get_run(run_id)
    events = trail.events(run_id)
    # O primeiro passo que encerrou como encaminhado: o da AOP que entregou o caso, antes de o desfecho subir a quem a chamou.
    handed = next((e for e in events if e.type is T.STEP_FINISHED and e.data.get("ended") == "encaminhado_ao_manual"), None)
    call = trail.get_call(run_id, handed.call_id) if handed and handed.call_id else None
    return Draft(
        alvo="etapa",
        aop=call.aop if call else run.aop,
        versao=call.version if call else run.version,
        passo=handed.step_id if handed else None,
        linha=handed.line if handed else None,
        ocorrido="",
        solucao="",
        aplica_se_a="",
        mudanca_sugerida={"tipo": "caso_manual"},
        origens=(
            Origin(
                "caso_manual",
                run_id,
                handed.call_id if handed else None,
                handed.event_id if handed else None,
                tuple(item.sha256 for item in handed.evidence) if handed else (),
            ),
        ),
    )
