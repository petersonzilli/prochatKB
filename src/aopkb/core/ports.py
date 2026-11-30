"""Ports (architecture §5). Implementations live in other modules."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from .blueprint import Blueprint
from .contracts import IntegrationSpec
from .events import Actor, Event


@dataclass
class Evidence:
    sha256: str
    kind: str
    media_type: str
    size: int
    label: str | None = None
    classe: str = "interno"

    def to_obj(self) -> dict[str, Any]:
        return dict(self.__dict__)


class ActionRecorder(Protocol):
    def evidence(self, content: bytes, *, kind: str, media_type: str, label: str | None = None) -> Evidence: ...

    def cua_action(self, **data: Any) -> None: ...


@dataclass
class ActionRequest:
    integration: IntegrationSpec
    inputs: dict[str, Any]
    timeout: float
    idempotency_key: str
    data_mode: str
    actor: Actor
    run_id: str = ""
    call_id: str = ""
    step_id: str = ""
    instruction: str | None = None
    objective: str | None = None
    output_schema: dict[str, str] = field(default_factory=dict)
    json_schema: dict[str, Any] | None = None  # strict schema when output_schema cannot express the answer
    guardrails: list[dict[str, Any]] = field(default_factory=list)
    recorder: ActionRecorder | None = None
    resume_point: dict[str, Any] | None = None
    agentic: dict[str, Any] = field(default_factory=dict)  # kind, subject, criteria, decisions, output_type
    channel: str = "processo"
    scope: list[str] = field(default_factory=list)  # resources in scope of the call (second check at the gateway)


@dataclass
class Observation:
    result: str  # ok | falha | prazo | assistencia
    output: dict[str, Any] | None = None
    evidence: list[Evidence] = field(default_factory=list)
    partial: bool = False
    resume_point: dict[str, Any] | None = None
    reason: str | None = None
    error_kind: str | None = None  # declared error, nao_declarado, permissao, indisponivel, verificacao_de_acesso ...
    measures: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)
    observed_at: str | None = None

    def to_obj(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["evidence"] = [e.sha256 for e in self.evidence]
        return d

    @staticmethod
    def from_obj(d: dict[str, Any]) -> Observation:
        d = dict(d)
        d["evidence"] = [Evidence(sha256=e, kind="", media_type="", size=0) if isinstance(e, str) else Evidence(**e)
                         for e in d.get("evidence", [])]
        return Observation(**{k: d.get(k) for k in Observation.__dataclass_fields__ if k in d})


class IntegrationPort(Protocol):
    async def invoke(self, request: ActionRequest) -> Observation: ...


class Functions(Protocol):
    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]: ...

    def version(self, name: str) -> str: ...


class Clock(Protocol):
    def now(self) -> datetime: ...

    async def sleep(self, seconds: float) -> None: ...


class RealClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep(self, seconds: float) -> None:
        import asyncio

        await asyncio.sleep(seconds)


@dataclass
class Revision:
    revision_id: str
    blueprint: Blueprint
    text: str
    origin: str = "publicada"  # publicada | ajuste_local | extensao | candidata
    base: str | None = None
    commit: str | None = None


class RuntimeSource(Protocol):
    """BlueprintSource for the executor: revisions by AOP version or by id."""

    def revision_for(self, aop: str, version: int) -> Revision: ...

    def revision(self, revision_id: str) -> Revision: ...


@dataclass
class StepView:
    run_id: str
    call_id: str
    aop: str
    version: int
    step_id: str
    line: int
    kind: str
    klass: str  # api, navegador, arquivo, modelo, busca, agente, calculo, pergunta, confirmacao, chamada, decisao, laco, controle
    text: str
    reads: dict[str, Any]
    does: str
    effect: str | None = None
    writes_external: bool = False
    irreversible: bool = False
    other_domain_call: bool = False
    iteration: str = ""


class StepObserver(Protocol):
    async def before_step(self, view: StepView) -> None: ...


class GatePolicy(Protocol):
    def opens(self, view: StepView, mode: str) -> bool: ...


class TrailPort(Protocol):
    def new_run(self, data: dict[str, Any]) -> str: ...

    def new_call(self, run_id: str, data: dict[str, Any]) -> str: ...

    def append(self, event: Event) -> Event: ...

    def events(self, run_id: str, after: int = 0) -> list[Event]: ...

    def put_evidence(self, content: bytes, *, kind: str, media_type: str, label: str | None = None,
                     classe: str = "interno") -> Evidence: ...

    def read_evidence(self, sha256: str) -> bytes: ...

    def put_revision(self, rev: Revision, instance: dict[str, Any] | None = None) -> str: ...

    def get_revision(self, revision_id: str) -> Revision | None: ...

    def run_row(self, run_id: str) -> dict[str, Any] | None: ...

    def call_rows(self, run_id: str) -> list[dict[str, Any]]: ...


Notifier = Callable[[str], Awaitable[None] | None]
