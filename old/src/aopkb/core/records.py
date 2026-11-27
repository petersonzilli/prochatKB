"""Registros da trilha, observacoes e evidencias. Formato: docs/specs/trilha.md."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict

from .blueprint import Blueprint, ScopeEntry
from .ids import sha256_hex

if TYPE_CHECKING:
    from .ports import ActionRecorder

DataMode = Literal["ao_vivo", "controlado"]
RevisionOrigin = Literal["publicada", "ajuste_local", "candidata"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Actor(Record):
    usuario: str
    papel: str


EXECUTOR = Actor(usuario="executor", papel="executor")


class Evidencia(Record):
    """Referencia a um arquivo de evidencia, pelo hash do conteudo."""

    sha256: str
    kind: str  # captura_de_tela, pagina, requisicao, resposta, saida_de_modelo, documento...
    media_type: str
    size: int
    label: str | None = None


class Observation(Record):
    """O resultado gravado de um contato com o mundo."""

    # `assistencia`: a acao de navegador pede o operador na janela (camada 3 do CUA).
    result: Literal["ok", "falha", "prazo", "assistencia"]
    output: dict[str, Any] = {}
    reason: str | None = None  # motivo de falha
    evidence: list[Evidencia] = []
    partial: bool = False
    resume_point: Any = None
    duration_ms: int = 0
    chars_sent: int = 0
    chars_received: int = 0
    meta: dict[str, Any] = {}  # origem, horario da consulta, versao de funcao local...


@dataclass(frozen=True)
class ActionRequest:
    """O pedido que o executor entrega a uma porta de integracao."""

    integration: str
    inputs: dict[str, Any]
    run_id: str
    call_id: str
    actor: Actor
    data_mode: DataMode
    timeout_seconds: int
    idempotency_key: str
    resources_in_scope: frozenset[str] = frozenset()
    instruction: str | None = None
    guardrails: tuple[ScopeEntry, ...] = ()
    assistance: dict[str, Any] | None = None  # o operador liberou a janela: de onde continuar
    recorder: ActionRecorder | None = field(default=None, compare=False)


class EventType(StrEnum):
    RUN_STARTED = "run_started"
    CALL_STARTED = "call_started"
    STEP_STARTED = "step_started"
    ATTEMPT_STARTED = "attempt_started"
    ATTEMPT_FINISHED = "attempt_finished"
    STEP_FINISHED = "step_finished"
    BRANCH_TAKEN = "branch_taken"
    CHECKPOINT = "checkpoint"
    INTERRUPT_OPENED = "interrupt_opened"
    ANSWER_SUBMITTED = "answer_submitted"
    ANSWER_REJECTED = "answer_rejected"
    ANSWER_ACCEPTED = "answer_accepted"
    INTERRUPT_EXPIRED = "interrupt_expired"
    STEP_PAUSED = "step_paused"
    RETRY_REQUESTED = "retry_requested"
    ASSISTANCE_REQUESTED = "assistance_requested"
    ASSISTANCE_FINISHED = "assistance_finished"
    CUA_ACTION = "cua_action"
    LOCAL_ADJUSTMENT = "local_adjustment"
    CALL_FINISHED = "call_finished"
    RUN_FINISHED = "run_finished"
    RUN_FAILED = "run_failed"


class NewEvent(Record):
    run_id: str
    type: EventType
    at: datetime
    actor: Actor = EXECUTOR
    call_id: str | None = None
    step_id: str | None = None
    iteration: str = ""  # caminho de iteracoes de `loop`: "", "2", "2.1"
    line: int | None = None  # linha do texto canonico da revisao (INT-62)
    revision_id: str | None = None
    data: dict[str, Any] = {}
    evidence: list[Evidencia] = []


class Event(NewEvent):
    event_id: int


class NewRun(Record):
    aop: str
    version: int
    inputs: dict[str, Any]
    actor: Actor
    data_mode: DataMode
    started_at: datetime
    test: bool = False  # execucao de teste de um candidato


class RunRecord(NewRun):
    run_id: str


class NewCall(Record):
    run_id: str
    aop: str
    version: int
    created_at: datetime
    parent_call_id: str | None = None
    step_id: str | None = None  # passo que criou a chamada
    iteration: str = ""
    item_index: int | None = None  # posicao na lista, em um `foreach`


class CallRecord(NewCall):
    call_id: str  # unico dentro da execucao: C-01, C-02...


class Revision(Record):
    """Revisao efetiva: o texto e o blueprint realmente usados em um passo."""

    revision_id: str
    aop: str
    version: int  # versao publicada de origem
    origin: RevisionOrigin
    aop_text: str  # portugues estruturado canonico
    blueprint_yaml: str
    commit: str | None = None
    parent_revision_id: str | None = None  # em um ajuste local, a revisao anterior
    created_at: datetime

    @classmethod
    def build(
        cls,
        *,
        blueprint_yaml: str,
        aop_text: str,
        origin: RevisionOrigin,
        created_at: datetime,
        commit: str | None = None,
        parent_revision_id: str | None = None,
    ) -> Revision:
        from . import blueprint_yaml as codec

        blueprint = codec.loads(blueprint_yaml)
        return cls(
            revision_id=sha256_hex(blueprint_yaml),
            aop=blueprint.aop,
            version=blueprint.version,
            origin=origin,
            aop_text=aop_text,
            blueprint_yaml=blueprint_yaml,
            commit=commit,
            parent_revision_id=parent_revision_id,
            created_at=created_at,
        )

    def blueprint(self) -> Blueprint:
        from . import blueprint_yaml as codec

        return codec.loads(self.blueprint_yaml)

    def line_text(self, line: int) -> str:
        """A linha do portugues estruturado, para acompanhamento e auditoria."""
        lines = self.aop_text.splitlines()
        if not 1 <= line <= len(lines):
            raise IndexError(line)
        return lines[line - 1]
