"""Read channel delivery and run receipt records from the trail."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from .events import Event

PRESENTATION_ENDS = ("presentation_delivered", "presentation_interrupted")
PRESENTATION_EVENTS = ("presentation_started", *PRESENTATION_ENDS)
RECEIPT_EVENTS = ("presentation_required", "presentation_receipt")


def presentation_id(rendered: Event) -> str:
    return f"P-{rendered.event_id}"


@dataclass
class Presentations:
    queued: dict[str, Event] = field(default_factory=dict)
    started: set[str] = field(default_factory=set)
    closed: set[str] = field(default_factory=set)
    delivered: dict[str, Event] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)

    def pending(self) -> list[Event]:
        return [event for identity, event in self.queued.items() if identity not in self.closed]


def presentations(events: Iterable[Event]) -> Presentations:
    result = Presentations()
    for event in events:
        data = event.data
        if event.type == "turn_rendered" and data.get("apresentar"):
            result.queued[presentation_id(event)] = event
        if event.type not in PRESENTATION_EVENTS:
            continue
        identity = data["id"]
        rendered = result.queued.get(identity)
        if rendered is None or identity in result.closed:
            result.problems.append(f"apresentação fora de ordem: {identity}")
            continue
        if event.type == "presentation_started":
            if identity in result.started:
                result.problems.append(f"apresentação iniciada duas vezes: {identity}")
            result.started.add(identity)
            continue
        started = identity in result.started
        if not started and not data.get("descartada"):
            result.problems.append(f"apresentação encerrada sem início: {identity}")
        if event.type == "presentation_delivered":
            if data.get("texto_entregue") != rendered.data["texto"]:
                result.problems.append(f"apresentação completa com texto diferente: {identity}")
            elif (data.get("confirmacao") or {}) != (rendered.data.get("confirmacao") or {}):
                result.problems.append(f"entrega associada a outra confirmação: {identity}")
            elif started and not data.get("descartada"):
                result.delivered[identity] = event
        result.closed.add(identity)
    return result


def confirmation_delivery(
    events: Iterable[Event], opening: str, *, through: str | None = None
) -> tuple[str | None, bool]:
    """The latest receipt for this opening and whether its presentation was required.

    Replay inserts receipts ahead of the acts, so the recorded times bound what an act could use.
    """
    required = None
    received = None
    for event in events:
        if event.type not in RECEIPT_EVENTS or event.data.get("aberto") != opening:
            continue
        if through is not None and (event.at or "") > through:
            continue
        if event.type == "presentation_required":
            required = event.data["id"]
            received = None
        elif event.data["id"] == required:
            received = required
    return received, required is not None
