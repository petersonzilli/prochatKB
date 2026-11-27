"""Leituras calculadas a partir dos eventos. Funcoes puras.

Os estados de execucao e de chamada nao sao gravados: sao calculados aqui
(docs/specs/trilha.md e docs/specs/executor.md, secao "Estados").
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from .records import CallRecord, Event, EventType

CallStatus = Literal["em_andamento", "aguardando_resposta", "aguardando_retomada", "aguardando_assistencia", "concluida"]
RunStatus = Literal["em_andamento", "aguardando", "concluida", "falhou"]

_OPENS: dict[EventType, CallStatus] = {
    EventType.INTERRUPT_OPENED: "aguardando_resposta",
    EventType.STEP_PAUSED: "aguardando_retomada",
    EventType.ASSISTANCE_REQUESTED: "aguardando_assistencia",
}
_CLOSES: dict[EventType, CallStatus] = {
    EventType.ANSWER_ACCEPTED: "aguardando_resposta",
    EventType.INTERRUPT_EXPIRED: "aguardando_resposta",
    EventType.RETRY_REQUESTED: "aguardando_retomada",
    EventType.ASSISTANCE_FINISHED: "aguardando_assistencia",
}

INTERVENTION_TYPES = frozenset(
    {
        EventType.ANSWER_ACCEPTED,
        EventType.RETRY_REQUESTED,
        EventType.ASSISTANCE_FINISHED,
        EventType.LOCAL_ADJUSTMENT,
    }
)


@dataclass(frozen=True)
class Pending:
    """Uma pausa em aberto: o que a chamada aguarda, e desde qual evento."""

    call_id: str
    status: CallStatus
    opened_by: Event


def _of_call(events: Iterable[Event], call_id: str) -> list[Event]:
    return [event for event in events if event.call_id == call_id]


def pending_of_call(events: Sequence[Event], call_id: str) -> Pending | None:
    open_: dict[tuple[str | None, str, CallStatus], Event] = {}
    for event in _of_call(events, call_id):
        if event.type in _OPENS:
            open_[(event.step_id, event.iteration, _OPENS[event.type])] = event
        elif event.type in _CLOSES:
            open_.pop((event.step_id, event.iteration, _CLOSES[event.type]), None)
    if not open_:
        return None
    (_, _, status), opened_by = next(reversed(open_.items()))
    return Pending(call_id, status, opened_by)


def call_status(events: Sequence[Event], call_id: str) -> CallStatus:
    if any(event.type is EventType.CALL_FINISHED for event in _of_call(events, call_id)):
        return "concluida"
    pending = pending_of_call(events, call_id)
    return pending.status if pending else "em_andamento"


def call_outcome(events: Sequence[Event], call_id: str) -> str | None:
    for event in _of_call(events, call_id):
        if event.type is EventType.CALL_FINISHED:
            return event.data.get("outcome")
    return None


def waiting(events: Sequence[Event], calls: Sequence[CallRecord]) -> list[Pending]:
    """Chamadas aguardando, com o motivo."""
    found = []
    for call in calls:
        if call_status(events, call.call_id) != "concluida":
            pending = pending_of_call(events, call.call_id)
            if pending:
                found.append(pending)
    return found


def run_status(events: Sequence[Event], calls: Sequence[CallRecord]) -> RunStatus:
    """`aguardando` quando nada avanca: toda chamada aberta espera algo, ou
    espera uma chamada filha que espera algo."""
    types = {event.type for event in events}
    if EventType.RUN_FAILED in types:
        return "falhou"
    if EventType.RUN_FINISHED in types:
        return "concluida"
    status = {call.call_id: call_status(events, call.call_id) for call in calls}
    open_children: dict[str, int] = {}
    for call in calls:
        if call.parent_call_id and status[call.call_id] != "concluida":
            open_children[call.parent_call_id] = open_children.get(call.parent_call_id, 0) + 1
    advancing = any(state == "em_andamento" and not open_children.get(call_id) for call_id, state in status.items())
    if not advancing and any(state.startswith("aguardando") for state in status.values()):
        return "aguardando"
    return "em_andamento"


def run_outcome(events: Sequence[Event]) -> str | None:
    for event in events:
        if event.type is EventType.RUN_FINISHED:
            return event.data.get("outcome")
    return None


def step_result(events: Sequence[Event], call_id: str, step_id: str, iteration: str = "") -> Event | None:
    """O `step_finished` gravado de um passo, por (chamada, passo, iteracao)."""
    for event in reversed(_of_call(events, call_id)):
        if event.type is EventType.STEP_FINISHED and event.step_id == step_id and event.iteration == iteration:
            return event
    return None


def interventions(events: Sequence[Event]) -> list[Event]:
    return [event for event in events if event.type in INTERVENTION_TYPES]


def revisions_used(events: Sequence[Event]) -> dict[str, list[Event]]:
    """Revisoes efetivas de uma execucao e os passos concluidos com cada uma (MVP-F5)."""
    used: dict[str, list[Event]] = {}
    for event in events:
        if event.revision_id is None:
            continue
        steps = used.setdefault(event.revision_id, [])
        if event.type is EventType.STEP_FINISHED:
            steps.append(event)
    return used
