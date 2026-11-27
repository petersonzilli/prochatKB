"""Portas: as interfaces que permitem testar cada modulo isolado (docs/modules.md)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from .ids import AopRef
from .records import (
    ActionRequest,
    CallRecord,
    Event,
    EventType,
    Evidencia,
    NewCall,
    NewEvent,
    NewRun,
    Observation,
    Revision,
    RunRecord,
)


@runtime_checkable
class IntegrationPort(Protocol):
    """Executa uma acao de uma integracao e devolve uma observacao.

    Falha esperada nao vira excecao: vira observacao com `falha` e o motivo.
    """

    async def invoke(self, request: ActionRequest) -> Observation: ...


@runtime_checkable
class ActionRecorder(Protocol):
    """Canal que um adaptador usa, durante uma acao, para guardar evidencias
    e registrar cada acao elementar de navegador (INT-41)."""

    def put_evidence(self, content: bytes, *, kind: str, media_type: str, label: str | None = None) -> Evidencia: ...

    def cua_action(
        self,
        *,
        layer: str,
        action: str,
        target: str | None,
        url: str | None,
        evidence: Iterable[Evidencia] = (),
        data: dict[str, Any] | None = None,
    ) -> None: ...


@runtime_checkable
class BlueprintSource(Protocol):
    """Entrega a revisao (blueprint e texto canonico) de uma versao de AOP."""

    def get(self, ref: AopRef) -> Revision: ...


@runtime_checkable
class Clock(Protocol):
    def now(self) -> datetime: ...

    async def sleep(self, seconds: float) -> None: ...


@runtime_checkable
class TrailPort(Protocol):
    """Trilha so de acrescimo (INT-57). Nao ha metodo de alteracao ou remocao."""

    def put_run(self, run: NewRun) -> RunRecord: ...

    def put_call(self, call: NewCall) -> CallRecord: ...

    def put_revision(self, revision: Revision) -> None:
        """Guarda a revisao se ainda nao existir. O id e o hash do blueprint."""
        ...

    def put_evidence(self, content: bytes, *, kind: str, media_type: str, label: str | None = None) -> Evidencia: ...

    def append(self, event: NewEvent) -> Event: ...

    def get_run(self, run_id: str) -> RunRecord: ...

    def list_runs(self) -> list[RunRecord]: ...

    def get_call(self, run_id: str, call_id: str) -> CallRecord: ...

    def calls(self, run_id: str) -> list[CallRecord]: ...

    def get_revision(self, revision_id: str) -> Revision: ...

    def events(
        self,
        run_id: str,
        *,
        call_id: str | None = None,
        types: Iterable[EventType] | None = None,
        after_event_id: int = 0,
    ) -> list[Event]:
        """Eventos da execucao, em ordem de gravacao."""
        ...

    def read_evidence(self, sha256: str) -> bytes: ...

    def hold_run(self, run_id: str) -> bool:
        """Toma a conducao da execucao. Devolve False quando outro comando ja a conduz."""
        ...

    def release_run(self, run_id: str) -> None: ...


@dataclass(frozen=True)
class StepView:
    """O que o executor mostra de um passo antes de comeca-lo: onde ele esta e o que vai ler."""

    run_id: str
    call_id: str
    aop: str
    version: int
    step_id: str
    iteration: str
    line: int
    line_text: str
    kind: str  # `core.blueprint.step_kind`
    reads: dict[str, Any]


class StepObserver(Protocol):
    """Acompanha uma execucao passo a passo (D-78). Pode esperar uma pessoa antes de cada passo.

    O observador so le. Ele nao grava na trilha e nao muda o que o passo faz.
    """

    async def before_step(self, view: StepView) -> None: ...
