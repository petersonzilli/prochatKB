"""Os eventos de uma execucao, em memoria, com indices por chamada e por passo.

A trilha e a memoria do executor. Este objeto so a espelha durante um comando.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from aopkb.core.ports import Clock, TrailPort
from aopkb.core.records import (
    EXECUTOR,
    Actor,
    CallRecord,
    Event,
    EventType,
    Evidencia,
    NewCall,
    NewEvent,
)

Address = tuple[str | None, str | None, str]

# Atos de outro terminal que liberam uma chamada que aguarda.
WAKE_UP = frozenset({EventType.ANSWER_SUBMITTED, EventType.RETRY_REQUESTED, EventType.ASSISTANCE_FINISHED, EventType.LOCAL_ADJUSTMENT})


class Journal:
    def __init__(self, trail: TrailPort, run_id: str, clock: Clock) -> None:
        self.trail = trail
        self.run_id = run_id
        self.clock = clock
        self.events: list[Event] = []
        self._by_address: dict[Address, list[Event]] = {}
        self._by_call: dict[str | None, list[Event]] = {}
        self.calls: list[CallRecord] = trail.calls(run_id)
        self._external: list[Event] = []
        self.wakes = 0  # quantos atos de outro terminal ja foram vistos
        self._index(trail.events(run_id))

    def _index(self, events: Iterable[Event]) -> None:
        for event in events:
            self.events.append(event)
            self._by_address.setdefault((event.call_id, event.step_id, event.iteration), []).append(event)
            self._by_call.setdefault(event.call_id, []).append(event)

    @property
    def last_id(self) -> int:
        return self.events[-1].event_id if self.events else 0

    def refresh(self) -> list[Event]:
        """Le o que outros terminais gravaram desde a ultima leitura."""
        new = self.trail.events(self.run_id, after_event_id=self.last_id)
        if new:
            self._index(new)
            self._external.extend(new)
            self.wakes += sum(1 for event in new if event.type in WAKE_UP)
        return new

    def drain_external(self) -> list[Event]:
        """Eventos de outros terminais vistos desde a ultima consulta."""
        self.refresh()
        seen, self._external = self._external, []
        return seen

    def append(
        self,
        type_: EventType,
        *,
        call_id: str | None = None,
        step_id: str | None = None,
        iteration: str = "",
        line: int | None = None,
        revision_id: str | None = None,
        actor: Actor = EXECUTOR,
        data: dict[str, Any] | None = None,
        evidence: Iterable[Evidencia] = (),
    ) -> Event:
        self.refresh()  # mantem a ordem dos eventos igual a da trilha
        event = self.trail.append(
            NewEvent(
                run_id=self.run_id,
                type=type_,
                at=self.clock.now(),
                actor=actor,
                call_id=call_id,
                step_id=step_id,
                iteration=iteration,
                line=line,
                revision_id=revision_id,
                data=data or {},
                evidence=list(evidence),
            )
        )
        self._index([event])
        return event

    def at(self, call_id: str, step_id: str, iteration: str = "") -> list[Event]:
        return self._by_address.get((call_id, step_id, iteration), [])

    def of_call(self, call_id: str | None, type_: EventType) -> list[Event]:
        return [event for event in self._by_call.get(call_id, []) if event.type is type_]

    def finished(self, call_id: str, step_id: str, iteration: str = "") -> Event | None:
        for event in reversed(self.at(call_id, step_id, iteration)):
            if event.type is EventType.STEP_FINISHED:
                return event
        return None

    def has(self, call_id: str, step_id: str, iteration: str, type_: EventType) -> bool:
        return any(event.type is type_ for event in self.at(call_id, step_id, iteration))

    def find_call(self, parent_call_id: str | None, step_id: str | None, iteration: str, item_index: int | None) -> CallRecord | None:
        for call in self.calls:
            if (call.parent_call_id, call.step_id, call.iteration, call.item_index) == (
                parent_call_id,
                step_id,
                iteration,
                item_index,
            ):
                return call
        return None

    def new_call(self, call: NewCall) -> CallRecord:
        record = self.trail.put_call(call)
        self.calls.append(record)
        return record
