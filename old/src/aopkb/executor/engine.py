"""O interpretador do blueprint (docs/specs/executor.md).

Um comando roda a execucao ate ela concluir, aguardar ou falhar. Continuar e
percorrer o blueprint de novo, usando os resultados gravados na trilha para os
passos ja concluidos (INT-31). Nada aqui conhece uma integracao concreta: toda
acao passa por uma `IntegrationPort` (INT-27).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from aopkb.core import history
from aopkb.core.blueprint import (
    OTHERWISE,
    OUTCOME_CONCLUIDO,
    ActionStep,
    Blueprint,
    CallStep,
    CheckpointStep,
    ContinueWith,
    EndStep,
    EndWith,
    ForeachStep,
    IfStep,
    InterruptStep,
    LoopStep,
    ReturnStep,
    ScopeEntry,
    StepBase,
    SwitchStep,
    step_kind,
    walk,
)
from aopkb.core.contracts import Contracts, IntegrationSpec
from aopkb.core.durations import to_seconds
from aopkb.core.errors import AopkbError, NotFoundError
from aopkb.core.ids import AopRef
from aopkb.core.ports import (
    BlueprintSource,
    Clock,
    IntegrationPort,
    StepObserver,
    StepView,
    TrailPort,
)
from aopkb.core.records import (
    ActionRequest,
    Actor,
    CallRecord,
    DataMode,
    Event,
    EventType,
    Evidencia,
    NewCall,
    NewRun,
    Observation,
    Revision,
    RunRecord,
)

from .expressions import ExpressionError, argument, condition, evaluate, roots
from .journal import WAKE_UP, Journal


class ExecutionFailure(AopkbError):
    """Erro que encerra a execucao como `falhou`. Nao e desfecho de negocio."""

    kind = "erro_interno"
    # A chamada recusada antes de `call_started` e a revisao dela: vao para `run_failed`, para o replay (INT-60).
    refused_call: tuple[str, str] | None = None


class ScopeFailure(ExecutionFailure):
    kind = "erro_de_escopo"


class ContractFailure(ExecutionFailure):
    kind = "erro_de_contrato"


class Refused(AopkbError):
    """Ato recusado: nao ha o que responder ou retomar, ou a resposta e invalida."""


@dataclass(frozen=True)
class Ended:
    """Um bloco terminou a chamada com um desfecho."""

    outcome: str


@dataclass(frozen=True)
class CallEnd:
    outcome: str
    outputs: dict[str, Any]
    partial: frozenset[str]


class _Waiting:
    def __repr__(self) -> str:
        return "WAITING"


WAITING = _Waiting()
Flow = Ended | _Waiting | None


@dataclass
class Frame:
    """Uma chamada em curso: revisao, estado proprio e guardrails da rota."""

    record: CallRecord
    revision: Revision
    blueprint: Blueprint
    state: dict[str, Any]
    partial: set[str]
    guardrails: tuple[ScopeEntry, ...]
    route: tuple[str, ...]
    adjusted: int = 0  # evento do ultimo ajuste local aplicado a esta chamada
    steps: dict[str, Any] | None = None  # passos da revisao ajustada, pelo id

    @property
    def call_id(self) -> str:
        return self.record.call_id


@dataclass(frozen=True)
class WaitingItem:
    call_id: str
    aop: str
    status: str
    step_id: str | None
    line: int | None
    line_text: str | None
    since: datetime
    data: dict[str, Any]


@dataclass(frozen=True)
class RunReport:
    run: RunRecord
    status: history.RunStatus
    outcome: str | None = None
    outputs: dict[str, Any] = field(default_factory=dict)
    partial: tuple[str, ...] = ()
    waiting: tuple[WaitingItem, ...] = ()
    failure: dict[str, Any] | None = None
    driven_elsewhere: bool = False  # outro comando conduz a execucao neste momento


@dataclass
class _Ctx:
    run: RunRecord
    journal: Journal
    semaphores: dict[str, asyncio.Semaphore] = field(default_factory=dict)
    limits: Any = None


class _Recorder:
    """Canal entregue ao adaptador durante uma acao (porta `ActionRecorder`)."""

    def __init__(self, emit: Callable[..., Event], trail: TrailPort) -> None:
        self._emit = emit
        self._trail = trail

    def put_evidence(self, content: bytes, *, kind: str, media_type: str, label: str | None = None) -> Evidencia:
        return self._trail.put_evidence(content, kind=kind, media_type=media_type, label=label)

    def cua_action(
        self,
        *,
        layer: str,
        action: str,
        target: str | None,
        url: str | None,
        evidence: Iterable[Evidencia] = (),
        data: dict[str, Any] | None = None,
    ) -> None:
        payload = {"layer": layer, "action": action, "target": target, "url": url, **(data or {})}
        self._emit(EventType.CUA_ACTION, data=payload, evidence=evidence)


class _Pool:
    """As iteracoes de um laco paralelo: quantas ainda trabalham e o aviso de mudanca."""

    def __init__(self, active: int) -> None:
        self.active = active
        self._changed = asyncio.Event()

    def changed(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    async def wait(self) -> None:
        await self._changed.wait()


@dataclass
class _Attempts:
    """O que a trilha ja tem das tentativas de um passo, desde a ultima retomada ou liberacao da janela."""

    done: int = 0
    open_attempt: Event | None = None  # inicio gravado sem resultado: o processo caiu no meio do contato
    last: Observation | None = None
    last_ok: bool = False
    paused: Event | None = None
    asked: Event | None = None  # pedido de assistencia em aberto
    assistance: dict[str, Any] | None = None  # a liberacao da janela, entregue a proxima tentativa
    limit_released: bool = False  # a retomada liberou um limite de custo

    @property
    def waiting(self) -> bool:
        return bool(self.paused or self.asked)

    @classmethod
    def read(cls, events: list[Event]) -> _Attempts:
        found = cls()
        for event in events:
            if event.type is EventType.ASSISTANCE_REQUESTED:
                found.asked = event
            elif event.type is EventType.ASSISTANCE_FINISHED:
                # O operador agiu na janela: novo ciclo de tentativas, a partir de onde o roteiro parou.
                found.assistance = {**(found.asked.data if found.asked else {}), "liberado_por": event.actor.usuario}
                found.asked, found.done, found.open_attempt, found.last_ok = None, 0, None, False
            elif event.type is EventType.STEP_PAUSED:
                found.paused = event
            elif event.type is EventType.RETRY_REQUESTED:
                found.limit_released = bool(found.paused and str(found.paused.data.get("reason", "")).startswith("limite"))
                found.paused, found.done, found.open_attempt, found.last_ok = None, 0, None, False
            elif event.type is EventType.ATTEMPT_STARTED:
                found.done, found.open_attempt = found.done + 1, event
            elif event.type is EventType.ATTEMPT_FINISHED:
                found.open_attempt = None
                found.last = Observation.model_validate(event.data["observation"])
                found.last_ok = event.data["result"] == "ok"
        return found


class Executor:
    def __init__(
        self,
        *,
        source: BlueprintSource,
        trail: TrailPort,
        integrations: Mapping[str, IntegrationPort] | Callable[[str], IntegrationPort],
        contracts: Contracts,
        clock: Clock,
        poll_seconds: float = 0.5,
        answer_wait_seconds: float = 15.0,
        observer: StepObserver | None = None,
        code: Mapping[str, Any] | None = None,
    ) -> None:
        self._observer = observer  # passo a passo: so le, nada vai para a trilha (D-78)
        self._code = dict(code) if code else None  # a versao do codigo que grava a execucao (D-82)
        self._poll_seconds = poll_seconds
        self._answer_wait_seconds = answer_wait_seconds
        self._source = source
        self._trail = trail
        self._integrations = integrations
        self._contracts = contracts
        self._clock = clock

    # --- comandos ------------------------------------------------------------

    async def start(
        self, ref: AopRef, inputs: dict[str, Any], actor: Actor, *, data_mode: DataMode = "controlado", test: bool = False
    ) -> RunReport:
        run = self._trail.put_run(
            NewRun(
                aop=ref.aop, version=ref.version, inputs=inputs, actor=actor, data_mode=data_mode, started_at=self._clock.now(), test=test
            )
        )
        journal = Journal(self._trail, run.run_id, self._clock)
        journal.new_call(NewCall(run_id=run.run_id, aop=ref.aop, version=ref.version, created_at=self._clock.now()))
        # Os contratos do catalogo em uso ficam na trilha: o replay nao depende de `base/` (D-62).
        # A ordem das chaves fica como esta: a ordem das saidas de uma integracao faz parte do contrato.
        snapshot = json.dumps(self._contracts.model_dump(mode="json", by_alias=True), ensure_ascii=False)
        contracts = self._trail.put_evidence(
            snapshot.encode("utf-8"), kind="catalogo", media_type="application/json", label="contratos do catalogo"
        )
        data = {"inputs": inputs, "data_mode": data_mode, "test": test, "contracts": contracts.sha256}
        if self._code is not None:
            data["code"] = self._code
        journal.append(EventType.RUN_STARTED, actor=actor, evidence=[contracts], data=data)
        return await self._drive(run, journal)

    async def resume(self, run_id: str) -> RunReport:
        """Continua a execucao do ponto salvo, depois de uma pausa ou de um reinicio."""
        run = self._trail.get_run(run_id)
        return await self._drive(run, Journal(self._trail, run_id, self._clock))

    async def answer(self, run_id: str, call_id: str, actor: Actor, values: dict[str, Any]) -> RunReport:
        """Grava a resposta a uma interrupcao e continua. A validacao e do interpretador (INT-45)."""
        run = self._trail.get_run(run_id)
        journal = Journal(self._trail, run_id, self._clock)
        pending = self._pending(journal, call_id, "aguardando_resposta", "nao ha interrupcao aberta")
        opened = pending.opened_by
        submitted = journal.append(
            EventType.ANSWER_SUBMITTED,
            call_id=call_id,
            step_id=opened.step_id,
            iteration=opened.iteration,
            line=opened.line,
            revision_id=opened.revision_id,
            actor=actor,
            data={"values": values},
        )
        report = await self._drive(run, journal)
        judged = self._judgement(run_id, call_id, submitted.event_id)
        if report.driven_elsewhere and judged is None:
            # Quem conduz a execucao avalia a resposta. Este comando espera o veredito por um tempo curto.
            waited = 0.0
            while judged is None and waited < self._answer_wait_seconds:
                await asyncio.sleep(self._poll_seconds)
                waited += self._poll_seconds
                judged = self._judgement(run_id, call_id, submitted.event_id)
            report = self._report(run, Journal(self._trail, run_id, self._clock), driven_elsewhere=True)
        if judged is not None and judged.type is EventType.ANSWER_REJECTED:
            raise Refused(judged.data["reason"])
        return report

    def _judgement(self, run_id: str, call_id: str, answer_event_id: int) -> Event | None:
        types = [EventType.ANSWER_ACCEPTED, EventType.ANSWER_REJECTED]
        for event in self._trail.events(run_id, call_id=call_id, types=types):
            if event.data.get("answer_event_id") == answer_event_id:
                return event
        return None

    async def retry(self, run_id: str, call_id: str, actor: Actor) -> RunReport:
        """Tenta de novo um passo pausado, com a contagem de tentativas reiniciada (MVP-D2)."""
        run = self._trail.get_run(run_id)
        journal = Journal(self._trail, run_id, self._clock)
        paused = self._pending(journal, call_id, "aguardando_retomada", "nao ha passo pausado").opened_by
        journal.append(
            EventType.RETRY_REQUESTED,
            call_id=call_id,
            step_id=paused.step_id,
            iteration=paused.iteration,
            line=paused.line,
            revision_id=paused.revision_id,
            actor=actor,
        )
        return await self._drive(run, journal)

    async def assist(self, run_id: str, call_id: str, actor: Actor) -> RunReport:
        """O operador terminou de agir na janela do navegador: a acao continua de onde parou."""
        run = self._trail.get_run(run_id)
        journal = Journal(self._trail, run_id, self._clock)
        asked = self._pending(journal, call_id, "aguardando_assistencia", "nao ha pedido de assistencia").opened_by
        journal.append(
            EventType.ASSISTANCE_FINISHED,
            call_id=call_id,
            step_id=asked.step_id,
            iteration=asked.iteration,
            line=asked.line,
            revision_id=asked.revision_id,
            actor=actor,
        )
        return await self._drive(run, journal)

    def report(self, run_id: str) -> RunReport:
        return self._report(self._trail.get_run(run_id), Journal(self._trail, run_id, self._clock))

    def _pending(self, journal: Journal, call_id: str, status: str, message: str) -> history.Pending:
        if history.run_status(journal.events, journal.calls) in ("concluida", "falhou"):
            raise Refused("a execucao ja terminou")
        if not any(call.call_id == call_id for call in journal.calls):
            raise Refused(f"chamada nao encontrada: {call_id}")
        pending = history.pending_of_call(journal.events, call_id)
        if pending is None or pending.status != status or history.call_status(journal.events, call_id) == "concluida":
            raise Refused(f"{message} na chamada {call_id}")
        return pending

    # --- rodar ate onde der --------------------------------------------------

    async def _drive(self, run: RunRecord, journal: Journal) -> RunReport:
        if history.run_status(journal.events, journal.calls) in ("concluida", "falhou"):
            return self._report(run, journal)
        if not self._trail.hold_run(run.run_id):
            # Outro comando conduz a execucao. O ato ja gravado na trilha chega a ele (INT-34).
            return self._report(run, journal, driven_elsewhere=True)
        try:
            ctx = _Ctx(run=run, journal=journal)
            journal.drain_external()
            while True:
                try:
                    end = await self._run_root(ctx)
                except ExecutionFailure as error:
                    data: dict[str, Any] = {"error": error.kind, "message": str(error)}
                    revision_id = None
                    if error.refused_call:
                        data["call"], revision_id = error.refused_call
                    journal.append(EventType.RUN_FAILED, revision_id=revision_id, data=data)
                    break
                if isinstance(end, _Waiting):
                    # Uma resposta gravada por outro terminal libera a chamada que a esperava.
                    if any(event.type in WAKE_UP for event in journal.drain_external()):
                        continue
                    break
                journal.append(
                    EventType.RUN_FINISHED,
                    data={"outcome": end.outcome, "outputs": end.outputs, "partial": sorted(end.partial), **self._totals(journal)},
                )
                break
            return self._report(run, journal)
        finally:
            self._trail.release_run(run.run_id)

    async def _run_root(self, ctx: _Ctx) -> CallEnd | _Waiting:
        root = next(call for call in ctx.journal.calls if call.parent_call_id is None)
        frame = self._open_call(ctx, root, dict(ctx.run.inputs), set(), parent=None)
        ctx.limits = frame.blueprint.limits.declared
        return await self._run_call(ctx, frame)

    def _report(self, run: RunRecord, journal: Journal, *, driven_elsewhere: bool = False) -> RunReport:
        events, calls = journal.events, journal.calls
        status = history.run_status(events, calls)
        waiting = []
        for pending in history.waiting(events, calls):
            opened = pending.opened_by
            call = next(call for call in calls if call.call_id == pending.call_id)
            text = None
            if opened.revision_id and opened.line:
                try:
                    text = self._trail.get_revision(opened.revision_id).line_text(opened.line).strip()
                except (NotFoundError, IndexError):
                    text = None
            waiting.append(
                WaitingItem(
                    pending.call_id,
                    f"{call.aop}.v{call.version}",
                    pending.status,
                    opened.step_id,
                    opened.line,
                    text,
                    opened.at,
                    opened.data,
                )
            )
        finished = journal.of_call(None, EventType.RUN_FINISHED)
        failed = journal.of_call(None, EventType.RUN_FAILED)
        data = finished[0].data if finished else {}
        return RunReport(
            run=run,
            status=status,
            outcome=data.get("outcome"),
            outputs=data.get("outputs", {}),
            partial=tuple(data.get("partial", ())),
            waiting=tuple(waiting),
            failure=failed[0].data if failed else None,
            driven_elsewhere=driven_elsewhere,
        )

    @staticmethod
    def _totals(journal: Journal) -> dict[str, int]:
        attempts = [event for event in journal.events if event.type is EventType.ATTEMPT_STARTED]
        finished = [event for event in journal.events if event.type is EventType.ATTEMPT_FINISHED]
        return {
            "attempts": len(attempts),
            "model_calls": sum(1 for event in attempts if event.data.get("effect") == "model"),
            "machine_ms": sum(event.data.get("duration_ms", 0) for event in finished),
        }

    # --- chamadas ------------------------------------------------------------

    def _open_call(self, ctx: _Ctx, record: CallRecord, inputs: dict[str, Any], partial: set[str], parent: Frame | None) -> Frame:
        journal = ctx.journal
        started = journal.of_call(record.call_id, EventType.CALL_STARTED)
        ref = AopRef(record.aop, record.version)
        if started:
            # A trilha basta para continuar: a revisao vem dela, nao do registro (INT-59).
            revision = self._trail.get_revision(started[0].revision_id or "")
        else:
            try:
                revision = self._source.get(ref)
            except NotFoundError as error:
                raise ContractFailure(f"AOP nao encontrada: {ref}") from error
            self._trail.put_revision(revision)
        blueprint = revision.blueprint()
        if parent is not None:
            missing = blueprint.scope.resource_names() - parent.blueprint.scope.resource_names()
            if missing:
                raise ScopeFailure(f"{ref} usa recursos fora do escopo de {parent.blueprint.ref}: {', '.join(sorted(missing))}")
        errors = [f"entrada ausente: {name}" for name in blueprint.contract.inputs if name not in inputs]
        errors += [f"entrada fora do contrato: {name}" for name in inputs if name not in blueprint.contract.inputs]
        for name in blueprint.contract.inputs:
            if name in inputs:
                errors += self._contracts.check_field(name, inputs[name])
        if errors:
            failure = ContractFailure(f"{ref}: " + "; ".join(errors))
            if not started:
                failure.refused_call = (record.call_id, revision.revision_id)
            raise failure
        inherited = parent.guardrails if parent else ()
        guardrails = inherited + tuple(g for g in blueprint.scope.guardrails if g not in inherited)
        route = (parent.route if parent else ()) + (str(ref),)
        frame = Frame(record, revision, blueprint, dict(inputs), set(partial), guardrails, route)
        if not started:
            journal.append(
                EventType.CALL_STARTED,
                call_id=record.call_id,
                revision_id=revision.revision_id,
                data={
                    "inputs": inputs,
                    "route": list(route),
                    "partial": sorted(partial),
                    "guardrails": [g.model_dump(by_alias=True) for g in guardrails],
                },
            )
        return frame

    async def _run_call(self, ctx: _Ctx, frame: Frame) -> CallEnd | _Waiting:
        recorded = self._recorded_end(ctx, frame.call_id)
        if recorded:
            return recorded
        flow = await self._block(ctx, frame, frame.blueprint.body, "")
        if isinstance(flow, _Waiting):
            return WAITING
        if flow is None:
            raise ContractFailure(f"{frame.blueprint.ref}: o corpo terminou sem `return` nem `end`")
        contract = frame.blueprint.contract
        outputs: dict[str, Any] = {}
        if flow.outcome == OUTCOME_CONCLUIDO:
            missing = [name for name in contract.outputs if name not in frame.state]
            if missing:
                raise ContractFailure(f"{frame.blueprint.ref}: saida obrigatoria ausente: {', '.join(missing)}")
            names = contract.outputs + [name for name in contract.optional_outputs if name in frame.state]
            outputs = {name: frame.state[name] for name in names}
        return self._finish_call(ctx, frame, flow.outcome, outputs, frame.partial & outputs.keys())

    @staticmethod
    def _recorded_end(ctx: _Ctx, call_id: str) -> CallEnd | None:
        finished = ctx.journal.of_call(call_id, EventType.CALL_FINISHED)
        if not finished:
            return None
        data = finished[0].data
        return CallEnd(data["outcome"], data["outputs"], frozenset(data["partial"]))

    @staticmethod
    def _finish_call(ctx: _Ctx, frame: Frame, outcome: str, outputs: dict[str, Any], partial: Iterable[str]) -> CallEnd:
        end = CallEnd(outcome, outputs, frozenset(partial))
        ctx.journal.append(
            EventType.CALL_FINISHED,
            call_id=frame.call_id,
            revision_id=frame.revision.revision_id,
            data={"outcome": outcome, "outputs": outputs, "partial": sorted(end.partial)},
        )
        return end

    def _child_record(self, ctx: _Ctx, frame: Frame, step: StepBase, iteration: str, ref: AopRef, item_index: int | None) -> CallRecord:
        found = ctx.journal.find_call(frame.call_id, step.id, iteration, item_index)
        if found:
            return found
        return ctx.journal.new_call(
            NewCall(
                run_id=ctx.run.run_id,
                aop=ref.aop,
                version=ref.version,
                created_at=self._clock.now(),
                parent_call_id=frame.call_id,
                step_id=step.id,
                iteration=iteration,
                item_index=item_index,
            )
        )

    # --- blocos e passos -----------------------------------------------------

    async def _block(self, ctx: _Ctx, frame: Frame, steps: list[Any], iteration: str) -> Flow:
        for step in steps:
            flow = await self._step(ctx, frame, step, iteration)
            if flow is not None:
                return flow
        return None

    async def _step(self, ctx: _Ctx, frame: Frame, step: Any, iteration: str) -> Flow:
        try:
            step = self._effective(ctx, frame, step)
            if self._observer is not None and not ctx.journal.at(frame.call_id, step.id, iteration):
                await self._observer.before_step(self._view(ctx, frame, step, iteration))
            if isinstance(step, IfStep):
                return await self._if(ctx, frame, step, iteration)
            if isinstance(step, SwitchStep):
                return await self._switch(ctx, frame, step, iteration)
            if isinstance(step, LoopStep):
                return await self._loop(ctx, frame, step, iteration)
            done = ctx.journal.finished(frame.call_id, step.id, iteration)
            if done:
                return self._apply(frame, done)  # passo ja concluido: usa o resultado gravado
            if isinstance(step, ActionStep):
                if step.op == "invoke":
                    return await self._invoke(ctx, frame, step, iteration)
                return await self._local(ctx, frame, step, iteration)
            if isinstance(step, InterruptStep):
                return self._interrupt(ctx, frame, step, iteration)
            if isinstance(step, CallStep):
                return await self._call(ctx, frame, step, iteration)
            if isinstance(step, ForeachStep):
                return await self._foreach(ctx, frame, step, iteration)
            if isinstance(step, CheckpointStep):
                if not ctx.journal.has(frame.call_id, step.id, iteration, EventType.CHECKPOINT):
                    self._emit(
                        ctx,
                        frame,
                        step,
                        iteration,
                        EventType.CHECKPOINT,
                        {"name": step.name, "state": frame.state, "partial": sorted(frame.partial)},
                    )
                return self._finish(ctx, frame, step, iteration, {})
            if isinstance(step, ReturnStep):
                return self._finish(ctx, frame, step, iteration, {}, ended=OUTCOME_CONCLUIDO)
            if isinstance(step, EndStep):
                return self._finish(ctx, frame, step, iteration, {}, ended=step.outcome)
        except ExpressionError as error:
            raise ContractFailure(f"{frame.blueprint.ref} passo {step.id} (linha {step.line}): {error}") from error
        raise ContractFailure(f"tipo de passo desconhecido: {type(step).__name__}")

    @staticmethod
    def _view(ctx: _Ctx, frame: Frame, step: Any, iteration: str) -> StepView:
        try:
            text = frame.revision.line_text(step.line).strip()
        except IndexError:
            text = ""
        return StepView(
            run_id=ctx.run.run_id,
            call_id=frame.call_id,
            aop=frame.blueprint.aop,
            version=frame.blueprint.version,
            step_id=step.id,
            iteration=iteration,
            line=step.line,
            line_text=text,
            kind=step_kind(step),
            reads={name: frame.state.get(name) for name in step.reads},
        )

    def _adjustments(self, ctx: _Ctx, frame: Frame) -> list[Event]:
        """Os ajustes locais registrados para a chamada, em ordem."""
        return ctx.journal.of_call(frame.call_id, EventType.LOCAL_ADJUSTMENT)

    def _effective(self, ctx: _Ctx, frame: Frame, step: Any) -> Any:
        """Aplica um ajuste local ja validado pelo `studio`: vale so nesta chamada, deste passo em diante.
        Os passos ja concluidos mantem a revisao que usaram (INT-48, INT-49)."""
        due = [
            event for event in self._adjustments(ctx, frame) if event.data.get("from_step") == step.id and event.event_id > frame.adjusted
        ]
        if due:
            frame.revision = self._trail.get_revision(due[-1].data["new_revision"])
            frame.blueprint = frame.revision.blueprint()
            frame.steps = {item.id: item for item in walk(frame.blueprint.body)}
            frame.adjusted = due[-1].event_id
        return frame.steps.get(step.id, step) if frame.steps else step

    def _emit(
        self,
        ctx: _Ctx,
        frame: Frame,
        step: StepBase,
        iteration: str,
        type_: EventType,
        data: dict[str, Any] | None = None,
        *,
        actor: Actor | None = None,
        evidence: Iterable[Evidencia] = (),
    ) -> Event:
        extra = {"actor": actor} if actor else {}
        return ctx.journal.append(
            type_,
            call_id=frame.call_id,
            step_id=step.id,
            iteration=iteration,
            line=step.line,
            revision_id=frame.revision.revision_id,
            data=data,
            evidence=evidence,
            **extra,
        )

    def _begin(self, ctx: _Ctx, frame: Frame, step: StepBase, iteration: str) -> None:
        if not ctx.journal.has(frame.call_id, step.id, iteration, EventType.STEP_STARTED):
            reads = {name: frame.state.get(name) for name in step.reads}
            self._emit(ctx, frame, step, iteration, EventType.STEP_STARTED, {"reads": reads})

    @staticmethod
    def _apply(frame: Frame, done: Event) -> Flow:
        writes = done.data.get("writes", {})
        frame.state.update(writes)
        frame.partial -= writes.keys()
        frame.partial |= set(done.data.get("partial", ()))
        ended = done.data.get("ended")
        return Ended(ended) if ended else None

    def _finish(
        self,
        ctx: _Ctx,
        frame: Frame,
        step: StepBase,
        iteration: str,
        writes: dict[str, Any],
        *,
        partial: bool | Iterable[str] = False,
        ended: str | None = None,
        extra: dict[str, Any] | None = None,
        validate: bool = True,
        propagated: bool = False,
    ) -> Flow:
        """Valida as saidas do passo, grava o resultado e o aplica ao estado (INT-28)."""
        errors = [error for name, value in writes.items() for error in self._contracts.check_field(name, value)]
        if errors and validate:
            raise ContractFailure(f"{frame.blueprint.ref} passo {step.id} (linha {step.line}): " + "; ".join(errors))
        # A marca de parcial acompanha o valor e tudo o que e calculado a partir dele (INT-35).
        derived = bool(frame.partial.intersection(step.reads))
        if partial is True or (partial is False and derived):
            marked = sorted(writes)
        elif partial is False:
            marked = []
        else:
            marked = sorted(writes) if derived else sorted(set(partial) & writes.keys())
        data: dict[str, Any] = {"writes": writes, "partial": marked, **(extra or {})}
        if ended:
            # Um desfecho que sobe de uma chamada filha foi declarado por ela. Em um laco, encerra so o item.
            if ended != OUTCOME_CONCLUIDO and not propagated and ended not in frame.blueprint.contract.outcomes:
                raise ContractFailure(f"{frame.blueprint.ref} passo {step.id}: desfecho nao declarado `{ended}`")
            data["ended"] = ended
        return self._apply(frame, self._emit(ctx, frame, step, iteration, EventType.STEP_FINISHED, data))

    def _pause(self, ctx: _Ctx, frame: Frame, step: StepBase, iteration: str, reason: str, **data: Any) -> _Waiting:
        self._emit(ctx, frame, step, iteration, EventType.STEP_PAUSED, {"reason": reason, **data})
        return WAITING

    def _arguments(self, frame: Frame, step: StepBase, args: dict[str, Any]) -> dict[str, Any]:
        return {name: argument(value, frame.state, step.reads) for name, value in args.items()}

    def _one_argument(self, frame: Frame, step: ActionStep, name: str) -> Any:
        if name not in step.args:
            raise ContractFailure(f"passo {step.id}: `op: {step.op}` exige o argumento `{name}`")
        return argument(step.args[name], frame.state, step.reads)

    def _port(self, name: str) -> IntegrationPort:
        try:
            return self._integrations(name) if callable(self._integrations) else self._integrations[name]
        except KeyError:
            raise ContractFailure(f"nenhuma porta de integracao para `{name}`") from None

    def _spec(self, name: str) -> IntegrationSpec:
        try:
            return self._contracts.integration(name)
        except KeyError as error:
            raise ContractFailure(str(error.args[0])) from None

    def _request(
        self,
        ctx: _Ctx,
        frame: Frame,
        step: StepBase,
        iteration: str,
        name: str,
        inputs: dict[str, Any],
        timeout_seconds: int,
        *,
        instruction: str | None = None,
        guardrails: tuple[ScopeEntry, ...] = (),
        assistance: dict[str, Any] | None = None,
    ) -> ActionRequest:
        return ActionRequest(
            integration=name,
            inputs=inputs,
            run_id=ctx.run.run_id,
            call_id=frame.call_id,
            actor=ctx.run.actor,
            data_mode=ctx.run.data_mode,
            timeout_seconds=timeout_seconds,
            idempotency_key=f"{ctx.run.run_id}/{frame.call_id}/{step.id}/{iteration}",
            resources_in_scope=frame.blueprint.scope.resource_names(),
            instruction=instruction,
            guardrails=guardrails,
            assistance=assistance,
            recorder=_Recorder(lambda type_, **kw: self._emit(ctx, frame, step, iteration, type_, **kw), self._trail),
        )

    @staticmethod
    def _outputs_to_writes(step: StepBase, spec: IntegrationSpec, output: dict[str, Any]) -> dict[str, Any]:
        names = list(spec.outputs)
        if len(names) != len(step.writes):
            raise ContractFailure(f"passo {step.id}: {len(step.writes)} alvos para {len(names)} saidas")
        return {target: output.get(name) for target, name in zip(step.writes, names, strict=True)}

    # --- acoes locais --------------------------------------------------------

    async def _local(self, ctx: _Ctx, frame: Frame, step: ActionStep, iteration: str) -> Flow:
        self._begin(ctx, frame, step, iteration)
        if len(step.writes) < 1:
            raise ContractFailure(f"passo {step.id}: acao sem alvo")
        if step.op == "assign":
            return self._finish(ctx, frame, step, iteration, {step.writes[0]: self._one_argument(frame, step, "value")})
        name = step.function or ""
        spec = self._spec(name)
        if spec.effect != "none":
            raise ContractFailure(f"passo {step.id}: `{name}` tem efeito externo e nao pode ser calculo local")
        inputs = self._arguments(frame, step, step.args)
        errors = self._contracts.check_record(inputs, spec.inputs, name)
        if errors:
            raise ContractFailure(f"passo {step.id} (linha {step.line}): " + "; ".join(errors))
        try:
            observation = await self._port(name).invoke(self._request(ctx, frame, step, iteration, name, inputs, 0))
        except ExecutionFailure:
            raise
        except Exception as error:
            raise ExecutionFailure(f"calculo local `{name}` falhou: {error!r}") from error
        if observation.result != "ok":
            raise ExecutionFailure(f"calculo local `{name}` falhou: {observation.reason}")
        errors = self._contracts.check_record(observation.output, spec.outputs, name)
        if errors:
            raise ContractFailure(f"passo {step.id} (linha {step.line}): " + "; ".join(errors))
        return self._finish(
            ctx,
            frame,
            step,
            iteration,
            self._outputs_to_writes(step, spec, observation.output),
            partial=observation.partial,
            extra={"function": name, "function_version": observation.meta.get("version")},
        )

    # --- acoes externas ------------------------------------------------------

    async def _invoke(self, ctx: _Ctx, frame: Frame, step: ActionStep, iteration: str) -> Flow:
        name = step.integration or ""
        spec = self._spec(name)
        # 1. Escopo: o recurso precisa estar no blueprint da chamada em curso (INT-29).
        if spec.resource and spec.resource not in frame.blueprint.scope.resource_names():
            raise ScopeFailure(
                f"{frame.blueprint.ref} passo {step.id} (linha {step.line}): recurso `{spec.resource}` "
                f"da integracao `{name}` fora do escopo"
            )
        if spec.effect != step.effect:
            raise ContractFailure(f"passo {step.id}: efeito `{step.effect}` difere do catalogo (`{spec.effect}`)")
        # 2. Entradas contra o contrato (INT-28).
        inputs = self._arguments(frame, step, step.args)
        errors = self._contracts.check_record(inputs, spec.inputs, name)
        if errors:
            raise ContractFailure(f"passo {step.id} (linha {step.line}): " + "; ".join(errors))
        self._begin(ctx, frame, step, iteration)

        so_far = _Attempts.read(ctx.journal.at(frame.call_id, step.id, iteration))
        if so_far.waiting:
            return WAITING
        if so_far.last is not None and so_far.last_ok:
            # O resultado ja estava gravado quando o processo parou: nao ha novo contato.
            recorded = so_far.last
            extra = {"resume_point": recorded.resume_point} if recorded.partial else None
            return self._finish(
                ctx, frame, step, iteration, self._outputs_to_writes(step, spec, recorded.output), partial=recorded.partial, extra=extra
            )
        if so_far.open_attempt:
            # Tentativa com inicio gravado e sem resultado: conta, e segue o tratamento do catalogo (INT-32).
            lost = Observation(result="falha", reason="tentativa_perdida")
            self._emit(
                ctx,
                frame,
                step,
                iteration,
                EventType.ATTEMPT_FINISHED,
                {
                    "attempt": so_far.open_attempt.data["attempt"],
                    "result": "falha",
                    "reason": lost.reason,
                    "observation": lost.model_dump(mode="json"),
                    "duration_ms": 0,
                },
            )
            if spec.uncertain_result in ("conferir", "pedir_conferencia"):
                return self._pause(ctx, frame, step, iteration, "resultado_incerto", treatment=spec.uncertain_result)

        done, last, assistance = so_far.done, so_far.last, so_far.assistance
        attempts = step.attempts or spec.attempts
        guardrails = frame.guardrails if spec.effect == "model" else ()
        # Cada integracao tem um teto de chamadas simultaneas. A tentativa so comeca com a vaga na mao.
        semaphore = ctx.semaphores.setdefault(name, asyncio.Semaphore(spec.concurrency))
        while done < attempts:
            async with semaphore:
                if not so_far.limit_released:
                    limit = self._limit_reached(ctx, spec)
                    if limit:
                        return self._pause(ctx, frame, step, iteration, limit)
                done += 1
                observation, elapsed = await self._attempt(ctx, frame, step, iteration, spec, inputs, done, guardrails, assistance)
                assistance = None
            # 6. Saida contra o contrato, pos-condicao e guardrails.
            writes, checks, problems = await self._judge(ctx, frame, step, iteration, spec, observation, guardrails, inputs)
            result, reason = ("reprovada", "; ".join(problems)) if problems else (observation.result, observation.reason)
            last = observation
            # 5. Resultado gravado, com observacao e evidencias.
            self._emit(
                ctx,
                frame,
                step,
                iteration,
                EventType.ATTEMPT_FINISHED,
                {
                    "attempt": done,
                    "result": result,
                    "reason": reason,
                    "observation": observation.model_dump(mode="json"),
                    "duration_ms": observation.duration_ms or elapsed,
                    "chars_sent": observation.chars_sent,
                    "chars_received": observation.chars_received,
                    "guardrails": checks,
                },
                evidence=observation.evidence,
            )
            if result == "ok":
                extra = {"resume_point": observation.resume_point} if observation.partial else None
                return self._finish(ctx, frame, step, iteration, writes, partial=observation.partial, extra=extra)
            if result == "assistencia":
                # Camada 3 do CUA: a chamada aguarda o operador na janela aberta. Nada e contornado (INT-40).
                self._emit(
                    ctx,
                    frame,
                    step,
                    iteration,
                    EventType.ASSISTANCE_REQUESTED,
                    {"reason": reason, "url": observation.meta.get("url"), "resume_point": observation.resume_point},
                )
                return WAITING

        # 7. Tentativas esgotadas: o tratamento que a AOP declarou. Nunca ha repeticao sem teto.
        treatment = step.on_exhausted or "pause"
        if isinstance(treatment, EndWith):
            return self._finish(ctx, frame, step, iteration, {}, ended=treatment.end, extra={"exhausted": True})
        return self._pause(
            ctx,
            frame,
            step,
            iteration,
            "tentativas_esgotadas",
            attempts=done,
            last_result=last.result if last else None,
            last_reason=last.reason if last else None,
        )

    async def _attempt(
        self,
        ctx: _Ctx,
        frame: Frame,
        step: ActionStep,
        iteration: str,
        spec: IntegrationSpec,
        inputs: dict[str, Any],
        number: int,
        guardrails: tuple[Any, ...],
        assistance: dict[str, Any] | None,
    ) -> tuple[Observation, int]:
        """Uma tentativa: grava o inicio, aciona a porta com prazo e devolve a observacao e o tempo gasto."""
        name = step.integration or ""
        timeout = to_seconds(step.timeout or spec.timeout)
        # 3. Inicio gravado antes do contato (INT-32).
        request = self._request(
            ctx, frame, step, iteration, name, inputs, timeout, instruction=step.instruction, guardrails=guardrails, assistance=assistance
        )
        self._emit(
            ctx,
            frame,
            step,
            iteration,
            EventType.ATTEMPT_STARTED,
            {
                "attempt": number,
                "integration": name,
                "resource": spec.resource,
                "effect": spec.effect,
                "inputs": inputs,
                "instruction": step.instruction,
                "timeout": timeout,
                "idempotency_key": request.idempotency_key,
                "guardrails": [g.model_dump(by_alias=True) for g in guardrails],
            },
        )
        # 4. Porta, com prazo (INT-33).
        began = self._clock.now()
        try:
            observation = await asyncio.wait_for(self._port(name).invoke(request), timeout)
        except TimeoutError:
            observation = Observation(result="prazo", reason=f"prazo de {timeout}s estourado")
        except ExecutionFailure:
            raise
        except Exception as error:
            observation = Observation(result="falha", reason=f"erro do adaptador: {error!r}")
        return observation, int((self._clock.now() - began) / timedelta(milliseconds=1))

    async def _judge(
        self,
        ctx: _Ctx,
        frame: Frame,
        step: ActionStep,
        iteration: str,
        spec: IntegrationSpec,
        observation: Observation,
        guardrails: tuple[Any, ...],
        inputs: dict[str, Any],
    ) -> tuple[dict[str, Any], list[Any], list[str]]:
        """Confere uma observacao `ok`: contrato da saida, pos-condicao e guardrails. Devolve o que gravar e os problemas."""
        if observation.result != "ok":
            return {}, [], []
        name = step.integration or ""
        problems = self._contracts.check_record(observation.output, spec.outputs, name)
        writes: dict[str, Any] = {}
        if not problems:
            writes = self._outputs_to_writes(step, spec, observation.output)
            problems = [e for field_, value in writes.items() for e in self._contracts.check_field(field_, value)]
        if not problems and step.postcondition:
            fields = set(step.reads) | set(step.writes)
            if not condition(step.postcondition, {**frame.state, **writes}, fields):
                problems = [f"pos-condicao nao atendida: {step.postcondition}"]
        checks: list[Any] = []
        if not problems:
            checks, problems = await self._verify_guardrails(ctx, frame, step, iteration, guardrails, observation, inputs)
        return writes, checks, problems

    def _limit_reached(self, ctx: _Ctx, spec: IntegrationSpec) -> str | None:
        limits = ctx.limits
        if limits is None:
            return None
        totals = self._totals(ctx.journal)
        if spec.effect == "model" and limits.model_calls is not None and totals["model_calls"] >= limits.model_calls:
            return "limite_de_chamadas_de_modelo"
        if limits.machine_time is not None and totals["machine_ms"] >= to_seconds(limits.machine_time) * 1000:
            return "limite_de_tempo_de_maquina"
        return None

    async def _verify_guardrails(
        self,
        ctx: _Ctx,
        frame: Frame,
        step: ActionStep,
        iteration: str,
        guardrails: tuple[ScopeEntry, ...],
        observation: Observation,
        inputs: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], list[str]]:
        checks: list[dict[str, Any]] = []
        problems: list[str] = []
        for guardrail in guardrails:
            spec = self._contracts.guardrails.get(guardrail.name)
            check: dict[str, Any] = {"name": guardrail.name, "from": guardrail.origin, "verified": False}
            if spec and spec.verifier:
                # O verificador recebe a saida e o que foi enviado ao modelo, para conferir uma contra o outro.
                request = self._request(ctx, frame, step, iteration, spec.verifier, {"saida": observation.output, "entrada": inputs}, 0)
                verdict = await self._port(spec.verifier).invoke(request)
                approved = verdict.result == "ok" and bool(verdict.output.get("aprovado"))
                check.update(verified=True, approved=approved, reason=verdict.output.get("motivo"))
                if not approved:
                    problems.append(f"guardrail `{guardrail.name}` reprovou: {verdict.output.get('motivo') or verdict.reason}")
            checks.append(check)  # sem verificador: declarado e nao verificado
        return checks, problems

    # --- interrupcao ---------------------------------------------------------

    def _interrupt(self, ctx: _Ctx, frame: Frame, step: InterruptStep, iteration: str) -> Flow:
        opened: Event | None = None
        paused = False
        judged: set[int] = set()
        submitted: list[Event] = []
        accepted: Event | None = None
        expired = False
        for event in ctx.journal.at(frame.call_id, step.id, iteration):
            if event.type is EventType.INTERRUPT_OPENED:
                opened, submitted = event, []
            elif event.type is EventType.INTERRUPT_EXPIRED:
                opened, expired = None, True
            elif event.type is EventType.STEP_PAUSED:
                paused, expired = True, False
            elif event.type is EventType.RETRY_REQUESTED:
                paused = False
            elif event.type is EventType.ANSWER_SUBMITTED:
                submitted.append(event)
            elif event.type in (EventType.ANSWER_ACCEPTED, EventType.ANSWER_REJECTED):
                judged.add(event.data.get("answer_event_id", 0))
                if event.type is EventType.ANSWER_ACCEPTED:
                    accepted = event
        if paused:
            return WAITING
        if accepted:
            # A resposta ja estava aceita quando o processo parou.
            return self._finish(ctx, frame, step, iteration, accepted.data["values"], extra={"answered_by": accepted.actor.model_dump()})
        if expired:
            return self._expire(ctx, frame, step, iteration)
        if opened is None:
            self._begin(ctx, frame, step, iteration)
            deadline = self._clock.now() + timedelta(seconds=to_seconds(step.timeout))
            opened = self._emit(
                ctx,
                frame,
                step,
                iteration,
                EventType.INTERRUPT_OPENED,
                {
                    "role": step.role,
                    "question": step.question,
                    "fields": step.fields,
                    "alcada": step.alcada,
                    "show": {path: evaluate(path, frame.state, roots(path)) for path in step.show},
                    "deadline": deadline.isoformat(),
                },
            )
        for answer in submitted:
            if answer.event_id in judged:
                continue
            values = answer.data.get("values", {})
            reason = self._answer_problem(frame, step, answer.actor, values)
            if reason:
                self._emit(
                    ctx,
                    frame,
                    step,
                    iteration,
                    EventType.ANSWER_REJECTED,
                    {"reason": reason, "answer_event_id": answer.event_id},
                    actor=answer.actor,
                )
                continue
            self._emit(
                ctx,
                frame,
                step,
                iteration,
                EventType.ANSWER_ACCEPTED,
                {"values": values, "answer_event_id": answer.event_id, "alcada": step.alcada},
                actor=answer.actor,
            )
            return self._finish(ctx, frame, step, iteration, values, extra={"answered_by": answer.actor.model_dump()})
        if not self._deadline_passed(ctx, frame, step, iteration, opened):
            return WAITING
        treatment = step.on_timeout
        shown = treatment if isinstance(treatment, str) else treatment.model_dump()
        self._emit(ctx, frame, step, iteration, EventType.INTERRUPT_EXPIRED, {"treatment": shown})
        return self._expire(ctx, frame, step, iteration)

    def _deadline_passed(self, ctx: _Ctx, frame: Frame, step: InterruptStep, iteration: str, opened: Event) -> bool:
        return self._clock.now() >= datetime.fromisoformat(opened.data["deadline"])

    def _expire(self, ctx: _Ctx, frame: Frame, step: InterruptStep, iteration: str) -> Flow:
        treatment = step.on_timeout
        if isinstance(treatment, ContinueWith):
            return self._finish(ctx, frame, step, iteration, dict(treatment.continue_with), extra={"expired": True})
        if isinstance(treatment, EndWith):
            return self._finish(ctx, frame, step, iteration, {}, ended=treatment.end, extra={"expired": True})
        return self._pause(ctx, frame, step, iteration, "prazo_da_interrupcao")

    def _answer_problem(self, frame: Frame, step: InterruptStep, actor: Actor, values: dict[str, Any]) -> str | None:
        allowed = frame.blueprint.alcadas.get(step.alcada, [])
        if actor.papel not in allowed:
            return f"o papel `{actor.papel}` nao tem a alcada `{step.alcada}` (papeis: {', '.join(allowed)})"
        errors = [f"{name}: fora dos campos esperados" for name in values if name not in step.fields]
        for name in step.fields:
            errors += self._contracts.check_field(name, values.get(name))
        return "; ".join(errors) or None

    # --- chamada a outra AOP -------------------------------------------------

    async def _call(self, ctx: _Ctx, frame: Frame, step: CallStep, iteration: str) -> Flow:
        self._begin(ctx, frame, step, iteration)
        inputs = self._arguments(frame, step, step.args)
        partial = {name for name, value in step.args.items() if isinstance(value, str) and roots(value) & frame.partial & set(step.reads)}
        record = self._child_record(ctx, frame, step, iteration, step.ref, None)
        end = self._recorded_end(ctx, record.call_id)
        if end is None:
            child = self._open_call(ctx, record, inputs, partial, parent=frame)
            ran = await self._run_call(ctx, child)
            if isinstance(ran, _Waiting):
                return WAITING
            end = ran
        if end.outcome != OUTCOME_CONCLUIDO:
            # O desfecho da chamada filha sobe para quem chamou.
            return self._finish(ctx, frame, step, iteration, {}, ended=end.outcome, propagated=True, extra={"child_call": record.call_id})
        # A ordem das saidas e a do contrato da AOP chamada.
        contract = self._call_blueprint(ctx, record.call_id).contract
        names = [name for name in contract.outputs + contract.optional_outputs if name in end.outputs]
        if len(names) < len(step.writes):
            raise ContractFailure(f"passo {step.id}: {len(step.writes)} alvos para {len(names)} saidas de {step.ref}")
        pairs = list(zip(step.writes, names, strict=False))
        writes = {target: end.outputs[name] for target, name in pairs}
        return self._finish(
            ctx,
            frame,
            step,
            iteration,
            writes,
            partial=[target for target, name in pairs if name in end.partial],
            extra={"child_call": record.call_id},
        )

    def _call_blueprint(self, ctx: _Ctx, call_id: str) -> Blueprint:
        started = ctx.journal.of_call(call_id, EventType.CALL_STARTED)
        return self._trail.get_revision(started[0].revision_id or "").blueprint()

    # --- lacos e condicoes ---------------------------------------------------

    async def _if(self, ctx: _Ctx, frame: Frame, step: IfStep, iteration: str) -> Flow:
        taken = None
        for index, branch in enumerate(step.branches, start=1):
            if branch.when == OTHERWISE or condition(branch.when, frame.state, branch.reads):
                taken = (index, branch)
                break
        if not ctx.journal.has(frame.call_id, step.id, iteration, EventType.BRANCH_TAKEN):
            reads = {name: frame.state.get(name) for branch in step.branches for name in branch.reads}
            self._emit(
                ctx,
                frame,
                step,
                iteration,
                EventType.BRANCH_TAKEN,
                {"branch": taken[0] if taken else None, "when": taken[1].when if taken else None, "reads": reads},
            )
        if taken is None:
            return None
        return await self._block(ctx, frame, taken[1].body, iteration)

    async def _switch(self, ctx: _Ctx, frame: Frame, step: SwitchStep, iteration: str) -> Flow:
        key = argument(step.by, frame.state, step.reads)
        position, case = step.case_of(key if isinstance(key, str) else str(key))
        if not ctx.journal.has(frame.call_id, step.id, iteration, EventType.BRANCH_TAKEN):
            # `case: None` diz que o valor caiu em `outro`: e o que o aprendizado procura (INT-12).
            self._emit(ctx, frame, step, iteration, EventType.BRANCH_TAKEN, {"by": step.by, "key": key, "case": position})
        return await self._block(ctx, frame, case.body, iteration)

    async def _loop(self, ctx: _Ctx, frame: Frame, step: LoopStep, iteration: str) -> Flow:
        events = ctx.journal.at(frame.call_id, step.id, iteration)
        done = next((event for event in reversed(events) if event.type is EventType.STEP_FINISHED), None)
        retries = sum(1 for event in events if event.type is EventType.RETRY_REQUESTED)
        allowed = step.max_iterations * (1 + retries)
        count = 0
        while True:
            count += 1
            inner = f"{iteration}.{count}" if iteration else str(count)
            flow = await self._block(ctx, frame, step.body, inner)
            if flow is not None:
                return flow
            if condition(step.until, frame.state, step.reads):
                return None
            if count >= allowed:
                break
        # Teto atingido: o tratamento declarado.
        if done:
            return self._apply(frame, done)
        treatment = step.on_exhausted
        if isinstance(treatment, EndWith):
            return self._finish(ctx, frame, step, iteration, {}, ended=treatment.end, extra={"exhausted": True})
        if events and events[-1].type is EventType.STEP_PAUSED:
            return WAITING
        return self._pause(ctx, frame, step, iteration, "iteracoes_esgotadas", iterations=count)

    async def _foreach(self, ctx: _Ctx, frame: Frame, step: ForeachStep, iteration: str) -> Flow:
        self._begin(ctx, frame, step, iteration)
        source = evaluate(step.source, frame.state, step.reads)
        if not isinstance(source, list):
            raise ContractFailure(f"passo {step.id} (linha {step.line}): `{step.source}` nao e uma lista")
        if len(step.writes) != 1:
            raise ContractFailure(f"passo {step.id}: `foreach` grava exatamente um campo")
        items = source[: step.max_items]
        source_partial = bool(roots(step.source) & frame.partial)
        if step.parallel and step.parallel > 1 and len(items) > 1:
            ends = await self._parallel(ctx, frame, step, iteration, items, source_partial)
        else:
            ends = [await self._iteration(ctx, frame, step, iteration, index, item, source_partial) for index, item in enumerate(items)]
        finished = [end for end in ends if isinstance(end, CallEnd)]
        if len(finished) < len(ends):
            return WAITING  # um item que aguarda nao detem os outros (INT-34), mas o laco so conclui com todos
        # A lista segue a ordem da origem, seja qual for a ordem de termino (MVP-C4).
        results = [end.outputs[step.collect] if end.outcome == OUTCOME_CONCLUIDO else {"desfecho": end.outcome} for end in finished]
        any_partial = any(end.partial for end in finished)
        # Cada item concluido e conferido contra o tipo do item. Um desfecho ocupa o lugar do item como registro.
        target = step.writes[0]
        try:
            list_type = self._contracts.field_type(target)
        except KeyError as error:
            raise ContractFailure(f"passo {step.id}: {error.args[0]}") from None
        if not (list_type.startswith("Lista[") and list_type.endswith("]")):
            raise ContractFailure(f"passo {step.id}: o campo `{target}` precisa ser uma lista no catalogo")
        errors = [
            error
            for index, value in enumerate(results)
            if not (isinstance(value, dict) and set(value) == {"desfecho"})
            for error in self._contracts.check(value, list_type[6:-1], f"{target}[{index}]")
        ]
        if errors:
            raise ContractFailure(f"passo {step.id} (linha {step.line}): " + "; ".join(errors))
        skipped = len(source) - len(items)  # itens alem do teto: nao processados, resultado parcial
        return self._finish(
            ctx,
            frame,
            step,
            iteration,
            {target: results},
            partial=source_partial or any_partial or skipped > 0,
            extra={"items": len(items), "skipped": skipped},
            validate=False,
        )

    async def _parallel(
        self, ctx: _Ctx, frame: Frame, step: ForeachStep, iteration: str, items: list[Any], source_partial: bool
    ) -> list[CallEnd | _Waiting]:
        """Roda as iteracoes ao mesmo tempo, com no maximo `parallel` trabalhando (INT-25, INT-34)."""
        journal = ctx.journal
        for index in range(len(items)):
            # As chamadas nascem na ordem da lista, para que os identificadores nao dependam da corrida.
            self._child_record(ctx, frame, step, iteration, frame.blueprint.ref, index)
        slots = asyncio.Semaphore(step.parallel or 1)
        pool = _Pool(len(items))

        async def run_item(index: int, item: Any) -> CallEnd | _Waiting:
            while True:
                seen = journal.wakes
                async with slots:
                    end = await self._iteration(ctx, frame, step, iteration, index, item, source_partial)
                # Quem aguarda devolve a vaga: as outras iteracoes seguem (MVP-C2).
                pool.active -= 1
                pool.changed()
                if not isinstance(end, _Waiting):
                    return end
                while journal.wakes == seen:
                    if pool.active == 0:
                        return WAITING
                    await pool.wait()
                pool.active += 1  # um ato de outro terminal chegou: a iteracao tenta seguir

        async def watch() -> None:
            # Enquanto alguma iteracao trabalha, a trilha e consultada para ver atos de outros terminais.
            while True:
                await asyncio.sleep(self._poll_seconds)
                journal.refresh()
                pool.changed()

        tasks = [asyncio.ensure_future(run_item(index, item)) for index, item in enumerate(items)]
        watcher = asyncio.ensure_future(watch())
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
        finally:
            for task in (*tasks, watcher):
                task.cancel()
            await asyncio.gather(*tasks, watcher, return_exceptions=True)
        for task in tasks:
            if not task.cancelled() and task.exception():
                raise task.exception()  # type: ignore[misc]  # uma falha encerra o laco e as outras iteracoes
        return [task.result() for task in tasks]

    async def _iteration(
        self, ctx: _Ctx, frame: Frame, step: ForeachStep, iteration: str, index: int, item: Any, item_partial: bool
    ) -> CallEnd | _Waiting:
        """Cada item tem chamada e estado proprios. Le os campos de fora, nao os altera."""
        record = self._child_record(ctx, frame, step, iteration, frame.blueprint.ref, index)
        recorded = self._recorded_end(ctx, record.call_id)
        if recorded:
            return recorded
        partial = set(frame.partial) | ({step.item} if item_partial else set())
        child = Frame(record, frame.revision, frame.blueprint, {**frame.state, step.item: item}, partial, frame.guardrails, frame.route)
        if not ctx.journal.of_call(record.call_id, EventType.CALL_STARTED):
            ctx.journal.append(
                EventType.CALL_STARTED,
                call_id=record.call_id,
                step_id=step.id,
                iteration=iteration,
                line=step.line,
                revision_id=frame.revision.revision_id,
                data={
                    "inputs": {step.item: item},
                    "route": list(frame.route),
                    "item_index": index,
                    "partial": sorted(partial),
                    "guardrails": [g.model_dump(by_alias=True) for g in frame.guardrails],
                },
            )
        flow = await self._block(ctx, child, step.body, "")
        if isinstance(flow, _Waiting):
            return WAITING
        outcome = flow.outcome if flow else OUTCOME_CONCLUIDO
        outputs: dict[str, Any] = {}
        if outcome == OUTCOME_CONCLUIDO:
            if step.collect not in child.state:
                raise ContractFailure(f"passo {step.id}: o bloco nao gravou o campo coletado `{step.collect}`")
            outputs = {step.collect: child.state[step.collect]}
        return self._finish_call(ctx, child, outcome, outputs, child.partial & outputs.keys())
