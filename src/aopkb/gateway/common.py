"""Replies of gateway backends."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

PROTOCOL = 2


@dataclass
class Reply:
    kind: str  # ok | falha | assistencia | indisponivel
    outputs: dict[str, Any] = field(default_factory=dict)
    status: int = 200
    reason: str | None = None
    error_kind: str | None = None
    origin: str | None = None
    observed_at: str | None = None
    partial: bool = False
    resume_point: dict[str, Any] | None = None
    evidence: list[dict[str, Any]] = field(default_factory=list)

    def to_obj(self) -> dict[str, Any]:
        return dict(self.__dict__)


def ok(outputs: dict[str, Any], *, origin: str | None = None, observed_at: str | None = None,
       partial: bool = False) -> Reply:
    return Reply("ok", outputs, origin=origin, observed_at=observed_at, partial=partial)


def fail(error_kind: str, reason: str) -> Reply:
    return Reply("falha", status=200, reason=reason, error_kind=error_kind)
