"""Trail events (spec trail.md §3)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Acts recorded by people (or the channel) that the conductor picks up.
ACTS = (
    "answer_submitted", "confirmation_given", "confirmation_refused", "gate_released", "retry_requested",
    "assistance_finished", "supervision_changed", "local_adjustment", "authorization_granted",
    "authorization_refused", "plan_revision_requested", "gap_diagnosis_requested",
)


@dataclass
class Actor:
    kind: str  # usuario | cliente | executor | agente
    user: str | None = None
    role: str | None = None
    customer: str | None = None
    name: str | None = None
    domain: str | None = None

    def to_obj(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v is not None}

    @staticmethod
    def from_obj(obj: dict[str, Any] | None) -> Actor | None:
        if not obj:
            return None
        return Actor(obj["kind"], user=obj.get("user"), role=obj.get("role"), customer=obj.get("customer"),
                     name=obj.get("name"), domain=obj.get("domain"))

    @property
    def label(self) -> str:
        if self.kind == "usuario":
            return f"{self.user} ({self.role})"
        if self.kind == "cliente":
            return f"cliente {self.customer}"
        return self.kind


EXECUTOR = Actor("executor")


@dataclass
class Event:
    type: str
    run_id: str | None = None
    call_id: str | None = None
    step_id: str | None = None
    iteration: str = ""
    line: int | None = None
    revision_id: str | None = None
    actor: dict[str, Any] | None = None
    data: dict[str, Any] = field(default_factory=dict)
    evidence: list[str] = field(default_factory=list)
    conversation_id: str | None = None
    event_id: int | None = None
    at: str | None = None

    @property
    def address(self) -> tuple[str | None, str | None, str]:
        return (self.call_id, self.step_id, self.iteration)
