"""Replay: o mesmo interpretador do executor, sobre o que a trilha gravou (docs/specs/trilha.md).

Tres substituicoes: as revisoes vem da trilha, toda acao externa devolve a
observacao gravada e as respostas vem dos atos registrados. Calculos locais,
condicoes e escolhas sao refeitos e comparados com o gravado (INT-60). Nada
aqui contata sistemas, sites ou modelos, nem le o repositorio `base/`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from aopkb.core import history
from aopkb.core.blueprint import step_kind
from aopkb.core.contracts import Contracts
from aopkb.core.errors import AopkbError, NotFoundError
from aopkb.core.ids import AopRef
from aopkb.core.ports import IntegrationPort, TrailPort
from aopkb.core.records import (
    ActionRequest,
    CallRecord,
    Event,
    EventType,
    Observation,
    Revision,
)
from aopkb.executor import Executor, Refused
from aopkb.trail.memory import MemoryTrail

T = EventType
Address = tuple[str, str, str]  # chamada, passo e iteracao, na execucao gravada
ACTS = (T.ANSWER_SUBMITTED, T.RETRY_REQUESTED, T.ASSISTANCE_FINISHED)
CONFERE, DIVERGE, EM_ABERTO = "confere", "diverge", "em_aberto"
# O calculo local mudou de versao desde a execucao: o replay nao tem a funcao da epoca e usa o valor gravado (D-98).
OUTRA_VERSAO = "outra_versao"


class ReplayError(AopkbError):
    """O replay nao pode ser montado com o que a trilha tem."""


def _plain(value: Any) -> Any:
    """O valor como a trilha o guarda: so o que cabe em JSON."""
    return json.loads(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str))


def _difference(label: str, recorded: Any, redone: Any) -> str:
    if isinstance(recorded, dict) and isinstance(redone, dict):
        keys = sorted(key for key in recorded.keys() | redone.keys() if recorded.get(key) != redone.get(key))
        parts = [
            f"{key}: gravado {json.dumps(recorded.get(key), ensure_ascii=False)}, refeito {json.dumps(redone.get(key), ensure_ascii=False)}"
            for key in keys
        ]
        return f"{label}: " + "; ".join(parts)
    return f"{label}: gravado {json.dumps(recorded, ensure_ascii=False)}, refeito {json.dumps(redone, ensure_ascii=False)}"


@dataclass(frozen=True)
class StepReplay:
    """Um passo da execucao gravada, com o que o auditor ve ao avancar."""

    call_id: str
    aop: str
    version: int
    revision_id: str | None
    revision_origin: str | None
    step_id: str
    iteration: str
    line: int | None
    line_text: str | None
    context: tuple[tuple[int, str], ...]  # a linha e as vizinhas
    reads: dict[str, Any]
    writes: dict[str, Any]
    ended: str | None
    decision: dict[str, Any] | None
    attempts: tuple[dict[str, Any], ...]
    interventions: tuple[dict[str, Any], ...]
    status: str
    difference: str | None = None
    kind: str = "controle"  # `core.blueprint.step_kind`: o que o auditor escolhe ver em detalhe ou de passagem


@dataclass(frozen=True)
class ReplayReport:
    run_id: str
    recorded_status: str
    replayed_status: str
    steps: tuple[StepReplay, ...]
    problems: tuple[str, ...] = ()  # diferencas que nao pertencem a um passo gravado
    revisions: dict[str, Revision] = field(default_factory=dict)

    @property
    def divergences(self) -> list[str]:
        found = [
            f"{step.call_id} passo {step.step_id} (linha {step.line}): {step.difference}" for step in self.steps if step.status == DIVERGE
        ]
        return found + list(self.problems)

    @property
    def ok(self) -> bool:
        return not self.divergences

    @property
    def other_versions(self) -> list[str]:
        """Os passos que o replay nao pode conferir porque o calculo local mudou de versao (D-98)."""
        return [
            f"{step.call_id} passo {step.step_id} (linha {step.line}): {step.difference}"
            for step in self.steps
            if step.status == OUTRA_VERSAO
        ]


class _FixedClock:
    """O replay nao le o relogio da estacao: o horario e o do inicio da execucao gravada."""

    def __init__(self, at: datetime) -> None:
        self._at = at

    def now(self) -> datetime:
        return self._at

    async def sleep(self, seconds: float) -> None:
        return None


class _Recorded:
    """Porta de integracao do replay: devolve, para cada tentativa, a observacao gravada."""

    def __init__(self, replayer: _Replayer) -> None:
        self._replayer = replayer
        self._served: dict[Address, int] = {}

    async def invoke(self, request: ActionRequest) -> Observation:
        _, call_id, step_id, iteration = request.idempotency_key.split("/", 3)
        replayer = self._replayer
        original = replayer.original_call(call_id)
        address = (original or "", step_id, iteration)
        finished = [event for event in replayer.at(address) if event.type is T.ATTEMPT_FINISHED]
        index = self._served.get(address, 0)
        self._served[address] = index + 1
        if index >= len(finished):
            replayer.problems.append(f"{original or call_id} passo {step_id}: o replay pediu a tentativa {index + 1}, que a trilha nao tem")
            return Observation(result="falha", reason="replay: tentativa sem observacao gravada")
        event = finished[index]
        observation = Observation.model_validate(event.data["observation"])
        return observation.model_copy(update={"duration_ms": event.data.get("duration_ms") or 0})


class _Replayer(Executor):
    def __init__(self, original: TrailPort, run_id: str, local: Callable[[str], IntegrationPort], contracts: Contracts | None) -> None:
        self.original = original
        self.run = original.get_run(run_id)
        self.events = original.events(run_id)
        self.calls = original.calls(run_id)
        self._by_address: dict[Address, list[Event]] = {}
        for event in self.events:
            if event.call_id and event.step_id:
                self._by_address.setdefault((event.call_id, event.step_id, event.iteration), []).append(event)
        self.shadow = MemoryTrail()
        self.shadow_run_id = ""
        self.checks: dict[tuple[Address, str], str | None] = {}  # (endereco, "passo" ou "decisao") -> diferenca
        self.version_changes: dict[Address, str] = {}  # passos de calculo local refeitos com outra versao (D-98)
        self.problems: list[str] = []
        self._to_original: dict[str, str | None] = {}
        self._next_revision: Revision | None = None
        self._local_port = local
        snapshot = self._contracts_of_run() or contracts
        if snapshot is None:
            raise ReplayError(f"a execucao {run_id} nao guardou os contratos do catalogo, e nenhum catalogo foi informado")
        self._catalog = snapshot
        recorded = _Recorded(self)
        super().__init__(
            source=self,
            trail=self.shadow,
            integrations=self._port_of,
            contracts=snapshot,
            clock=_FixedClock(self.run.started_at),
            poll_seconds=0.01,
            answer_wait_seconds=0,
        )
        self._recorded = recorded

    # --- o que vem da trilha gravada -------------------------------------------

    def _contracts_of_run(self) -> Contracts | None:
        started = next((event for event in self.events if event.type is T.RUN_STARTED), None)
        digest = started.data.get("contracts") if started else None
        if not digest:
            return None
        return Contracts.model_validate(json.loads(self.original.read_evidence(digest)))

    def _port_of(self, name: str) -> IntegrationPort:
        """Calculos locais e verificadores sao refeitos. O resto devolve a observacao gravada."""
        return self._local_port(name) if self._catalog.integration(name).effect == "none" else self._recorded

    def at(self, address: Address) -> list[Event]:
        return self._by_address.get(address, [])

    def get(self, ref: AopRef) -> Revision:
        """Fonte de blueprints do replay: a revisao com que a chamada gravada comecou."""
        if self._next_revision is None:
            raise NotFoundError(f"a trilha nao tem a revisao de {ref}")
        return self._next_revision

    def original_call(self, shadow_call_id: str) -> str | None:
        """A chamada gravada que ocupa o mesmo lugar: mesma chamada-mae, passo, iteracao e item."""
        if shadow_call_id not in self._to_original:
            record = self.shadow.get_call(self.shadow_run_id, shadow_call_id)
            parent = self.original_call(record.parent_call_id) if record.parent_call_id else None
            found = None
            if record.parent_call_id is None or parent is not None:
                found = next(
                    (
                        call.call_id
                        for call in self.calls
                        if (call.parent_call_id, call.step_id, call.iteration, call.item_index)
                        == (parent, record.step_id, record.iteration, record.item_index)
                    ),
                    None,
                )
            self._to_original[shadow_call_id] = found
        return self._to_original[shadow_call_id]

    def shadow_call(self, original_call_id: str) -> str | None:
        for call in self.shadow.calls(self.shadow_run_id):
            if self.original_call(call.call_id) == original_call_id:
                return call.call_id
        return None

    # --- pontos em que o replay troca o que o executor faria -------------------

    def _open_call(self, ctx: Any, record: CallRecord, inputs: dict[str, Any], partial: set[str], parent: Any) -> Any:
        self.shadow_run_id = ctx.run.run_id
        original = self.original_call(record.call_id)
        started = [event for event in self.events if event.call_id == original and event.type is T.CALL_STARTED]
        # A chamada recusada na conferencia das entradas nao tem `call_started`: a revisao fica em `run_failed`.
        refused = [event for event in self.events if event.type is T.RUN_FAILED and event.data.get("call") == original]
        revision_id = (started or refused)[0].revision_id if started or refused else None
        self._next_revision = self.original.get_revision(revision_id) if revision_id else None
        return super()._open_call(ctx, record, inputs, partial, parent)

    def _adjustments(self, ctx: Any, frame: Any) -> list[Event]:
        original = self.original_call(frame.call_id)
        found = [event for event in self.events if event.call_id == original and event.type is T.LOCAL_ADJUSTMENT]
        for event in found:
            self.shadow.put_revision(self.original.get_revision(event.data["new_revision"]))
        return found

    def _deadline_passed(self, ctx: Any, frame: Any, step: Any, iteration: str, opened: Event) -> bool:
        """O prazo venceu no replay quando venceu na trilha, depois das mesmas respostas."""
        recorded = self.at((self.original_call(frame.call_id) or "", step.id, iteration))
        mine = ctx.journal.at(frame.call_id, step.id, iteration)
        already = sum(1 for event in mine if event.type is T.INTERRUPT_EXPIRED)
        answers = 0
        expirations = 0
        for event in recorded:
            if event.type is T.ANSWER_SUBMITTED:
                answers += 1
            elif event.type is T.INTERRUPT_EXPIRED:
                expirations += 1
                if expirations > already:
                    return sum(1 for item in mine if item.type is T.ANSWER_SUBMITTED) >= answers
        return False

    def _emit(
        self, ctx: Any, frame: Any, step: Any, iteration: str, type_: EventType, data: dict[str, Any] | None = None, **kwargs: Any
    ) -> Event:
        event = super()._emit(ctx, frame, step, iteration, type_, data, **kwargs)
        if type_ is T.BRANCH_TAKEN:
            address = (self.original_call(frame.call_id) or "", step.id, iteration)
            recorded = next((item for item in self.at(address) if item.type is T.BRANCH_TAKEN), None)
            if recorded is None:
                self.problems.append(f"{address[0] or frame.call_id} passo {step.id}: decisao que a trilha nao tem")
            else:
                same = recorded.data == event.data
                self.checks[(address, "decisao")] = None if same else _difference("decisao", recorded.data, event.data)
        return event

    def _finish(self, ctx: Any, frame: Any, step: Any, iteration: str, writes: dict[str, Any], **kwargs: Any) -> Any:
        address = (self.original_call(frame.call_id) or "", step.id, iteration)
        recorded = next((item for item in reversed(self.at(address)) if item.type is T.STEP_FINISHED), None)
        if recorded is None:
            self.problems.append(
                f"{address[0] or frame.call_id} passo {step.id} (linha {step.line}): o replay concluiu um passo que a trilha nao tem"
            )
            return super()._finish(ctx, frame, step, iteration, writes, **kwargs)
        redone = _plain(writes)
        difference = None
        if redone != recorded.data.get("writes", {}):
            extra = kwargs.get("extra") or {}
            version, recorded_version = extra.get("function_version"), recorded.data.get("function_version")
            if version != recorded_version:
                # Nao e divergencia: a funcao refeita nao e a que rodou (D-98).
                self.version_changes[address] = (
                    f"o calculo `{extra.get('function')}` rodou na versao {recorded_version} "
                    f"e esta na versao {version} na estacao; vale o valor gravado"
                )
            else:
                difference = _difference("campos gravados", recorded.data.get("writes", {}), redone)
            # A diferenca fica anotada, e o replay segue com o valor gravado.
            writes, kwargs = recorded.data.get("writes", {}), {**kwargs, "validate": False}
        flow = super()._finish(ctx, frame, step, iteration, writes, **kwargs)
        mine = ctx.journal.finished(frame.call_id, step.id, iteration)
        for key, label in (("partial", "campos parciais"), ("ended", "desfecho")):
            if difference is None and mine is not None and mine.data.get(key) != recorded.data.get(key):
                difference = _difference(label, recorded.data.get(key), mine.data.get(key))
        self.checks[(address, "passo")] = difference
        return flow

    # --- conducao --------------------------------------------------------------

    async def replay(self) -> ReplayReport:
        run = self.run
        report = await self.start(AopRef(run.aop, run.version), dict(run.inputs), run.actor, data_mode=run.data_mode, test=run.test)
        self.shadow_run_id = report.run.run_id
        pending = [event for event in self.events if event.type in ACTS]
        while pending and report.status == "aguardando":
            applied = None
            for act in pending:
                target = self.shadow_call(act.call_id or "")
                if target is None:
                    continue
                before = len(self.shadow.events(self.shadow_run_id))
                try:
                    if act.type is T.ANSWER_SUBMITTED:
                        report = await self.answer(self.shadow_run_id, target, act.actor, act.data.get("values", {}))
                    elif act.type is T.RETRY_REQUESTED:
                        report = await self.retry(self.shadow_run_id, target, act.actor)
                    else:
                        report = await self.assist(self.shadow_run_id, target, act.actor)
                except Refused:
                    # Uma resposta recusada na trilha e recusada de novo. Sem evento novo, o ato ainda nao cabia.
                    if len(self.shadow.events(self.shadow_run_id)) == before:
                        continue
                    report = self.report(self.shadow_run_id)
                applied = act
                break
            if applied is None:
                break
            pending.remove(applied)
        for act in pending:
            self.problems.append(
                f"{act.call_id} passo {act.step_id}: o ato `{act.type.value}` de {act.actor.usuario} nao pode ser reaplicado"
            )
        return self._compare(report.status)

    def _kind(self, revision: Any, step_id: str) -> str:
        if revision is None:
            return "controle"
        cache = self.__dict__.setdefault("_blueprints", {})
        if revision.revision_id not in cache:
            cache[revision.revision_id] = revision.blueprint()
        blueprint = cache[revision.revision_id]
        try:
            return step_kind(blueprint.step(step_id))
        except KeyError:
            return "controle"

    def _compare(self, replayed_status: str) -> ReplayReport:
        self._compare_ends(self.shadow.events(self.shadow_run_id))
        recorded_status = history.run_status(self.events, self.calls)

        calls = {call.call_id: call for call in self.calls}
        revisions: dict[str, Revision] = {}
        steps: list[StepReplay] = []
        for address, events in self._by_address.items():
            step = self._step_replay(address, events, calls, revisions)
            if step is not None:
                steps.append(step)
        return ReplayReport(
            run_id=self.run.run_id,
            recorded_status=recorded_status,
            replayed_status=replayed_status,
            steps=tuple(steps),
            problems=tuple(self.problems),
            revisions=revisions,
        )

    def _compare_ends(self, shadow: list[Event]) -> None:
        """O fim de cada chamada e o da execucao: o que nao bate vira problema do replay."""
        ends = {self.original_call(event.call_id or ""): event for event in shadow if event.type is T.CALL_FINISHED}
        for event in self.events:
            if event.type is T.CALL_FINISHED:
                mine = ends.get(event.call_id)
                if mine is None:
                    self.problems.append(f"{event.call_id}: a chamada terminou na trilha e nao terminou no replay")
                elif mine.data != event.data:
                    self.problems.append(f"{event.call_id}: " + _difference("fim da chamada", event.data, mine.data))
        for type_, label in ((T.RUN_FINISHED, "fim da execucao"), (T.RUN_FAILED, "falha da execucao")):
            recorded = next((event.data for event in self.events if event.type is type_), None)
            mine_data = next((event.data for event in shadow if event.type is type_), None)
            keys = ("outcome", "outputs", "partial") if type_ is T.RUN_FINISHED else ("error", "message")
            left = {key: (recorded or {}).get(key) for key in keys} if recorded is not None else None
            right = {key: (mine_data or {}).get(key) for key in keys} if mine_data is not None else None
            if left != right:
                self.problems.append(_difference(label, left, right))

    def _verdict(self, address: Address, branch: Event | None, finished: Event | None) -> tuple[str, str | None]:
        """Se o passo confere, diverge, e de outra versao do calculo ou ainda esta em aberto, e a diferenca."""
        differences = []
        unchecked = False
        for kind, present in (("decisao", branch), ("passo", finished)):
            if present is None:
                continue
            if (address, kind) not in self.checks:
                unchecked = True
            elif self.checks[(address, kind)]:
                differences.append(self.checks[(address, kind)])
        if differences:
            return DIVERGE, "; ".join(item for item in differences if item)
        if address in self.version_changes:
            return OUTRA_VERSAO, self.version_changes[address]
        if unchecked:
            return DIVERGE, "o replay nao refez este passo"
        if finished is None and branch is None:
            return EM_ABERTO, None
        return CONFERE, None

    def _step_replay(
        self, address: Address, events: list[Event], calls: dict[str, Any], revisions: dict[str, Revision]
    ) -> StepReplay | None:
        """Um passo gravado, com o que o replay refez e se confere. `None` para um endereco que nao e passo."""
        types = {event.type for event in events}
        if not types & {T.STEP_STARTED, T.STEP_FINISHED, T.BRANCH_TAKEN, T.INTERRUPT_OPENED, T.STEP_PAUSED, T.CHECKPOINT}:
            return None
        call_id, step_id, iteration = address
        revision_id = next((event.revision_id for event in reversed(events) if event.revision_id), None)
        revision = None
        if revision_id:
            revision = revisions.setdefault(revision_id, self.original.get_revision(revision_id))
        line = next((event.line for event in reversed(events) if event.line), None)
        lines = revision.aop_text.splitlines() if revision else []
        context = tuple(
            (number, lines[number - 1]) for number in range((line or 0) - 1, (line or 0) + 2) if line and 1 <= number <= len(lines)
        )
        finished = next((event for event in reversed(events) if event.type is T.STEP_FINISHED), None)
        branch = next((event for event in events if event.type is T.BRANCH_TAKEN), None)
        started = next((event for event in events if event.type is T.STEP_STARTED), None)
        status, difference = self._verdict(address, branch, finished)
        call = calls[call_id]
        return StepReplay(
            call_id=call_id,
            aop=call.aop,
            version=call.version,
            revision_id=revision_id,
            revision_origin=revision.origin if revision else None,
            step_id=step_id,
            iteration=iteration,
            line=line,
            line_text=lines[line - 1].strip() if line and 1 <= line <= len(lines) else None,
            context=context,
            reads=(started.data.get("reads", {}) if started else (branch.data.get("reads", {}) if branch else {})),
            writes=finished.data.get("writes", {}) if finished else {},
            ended=finished.data.get("ended") if finished else None,
            decision=branch.data if branch else None,
            attempts=tuple(
                {
                    "attempt": event.data.get("attempt"),
                    "result": event.data.get("result"),
                    "reason": event.data.get("reason"),
                    "evidence": [item.sha256 for item in event.evidence],
                }
                for event in events
                if event.type is T.ATTEMPT_FINISHED
            ),
            interventions=tuple(
                {
                    "type": event.type.value,
                    "usuario": event.actor.usuario,
                    "papel": event.actor.papel,
                    "at": event.at.isoformat(timespec="seconds"),
                    **{key: event.data[key] for key in ("values", "justificativa", "alcada") if key in event.data},
                }
                for event in events
                if event.type in history.INTERVENTION_TYPES
            ),
            status=status,
            difference=difference,
            kind=self._kind(revision, step_id),
        )


async def replay(
    original: TrailPort, run_id: str, *, local: Callable[[str], IntegrationPort], contracts: Contracts | None = None
) -> ReplayReport:
    """Reaplica a logica da execucao sobre o que a trilha gravou e compara passo a passo.

    `local` entrega as funcoes de calculo local, que sao refeitas. `contracts` so e usado
    quando a execucao e anterior ao registro dos contratos na trilha.
    """
    return await _Replayer(original, run_id, local, contracts).replay()
