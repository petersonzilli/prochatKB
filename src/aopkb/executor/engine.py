"""The executor: follows a blueprint from trigger to outcome (spec executor.md).

It imports only `core` (R2). Resume is replay over what was recorded: each pass
walks the blueprint from the start, reuses recorded results and executes for
real from the first step without one. Human acts arrive as events recorded by
other commands; the conductor picks them up.
"""

from __future__ import annotations

import asyncio
import copy
import dataclasses
import re
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from aopkb.core import expressions as ex
from aopkb.core import history, jsonutil
from aopkb.core.blueprint import Blueprint, Handling, Step
from aopkb.core.contracts import Contracts, IntegrationSpec
from aopkb.core.durations import to_seconds
from aopkb.core.errors import ContractError
from aopkb.core.events import EXECUTOR, Actor, Event
from aopkb.core.ports import (
    ActionRequest,
    Evidence,
    Functions,
    GatePolicy,
    IntegrationPort,
    Observation,
    Revision,
    RuntimeSource,
    StepObserver,
    StepView,
)
from aopkb.core.presentations import confirmation_delivery
from aopkb.core.types import TypeRef, Vocabulary, parse_type, validate

MODEL_EFFECTS = ("model", "interpret", "assess", "plan", "diagnose")
AGENTIC_INTEGRATION = {"interpret": "agente.interpretar", "assess": "agente.avaliar", "plan": "agente.planejar",
                       "diagnose": "agente.diagnosticar"}


class RunFailure(Exception):
    """Scope error, blueprint contract error or function error: the run fails."""


# --- flows -----------------------------------------------------------------------------


class _Continue:
    def __repr__(self) -> str:
        return "CONTINUE"


CONTINUE = _Continue()


@dataclass
class EndFlow:
    outcome: str


@dataclass
class ReturnFlow:
    outputs: dict[str, Any]


@dataclass
class Wait:
    reason: str


@dataclass
class Ended:
    outcome: str
    outputs: dict[str, Any]


Flow = _Continue | EndFlow | ReturnFlow | Wait


# --- journal ------------------------------------------------------------------------------


class Journal:
    """Index of a run's events by address."""

    def __init__(self, events: list[Event]) -> None:
        self.events: list[Event] = []
        self.by_addr: dict[tuple[Any, ...], list[Event]] = {}
        self.by_call: dict[str, list[Event]] = {}
        self.children: dict[tuple[Any, ...], str] = {}
        self.last_id = 0
        self.ids: set[int] = set()
        self.read_mark = 0
        for e in events:
            self.add(e)
        self.read_mark = self.last_id

    def add(self, e: Event) -> None:
        if e.event_id is not None:
            if e.event_id in self.ids:
                return
            self.ids.add(e.event_id)
        self.events.append(e)
        self.last_id = max(self.last_id, e.event_id or 0)
        self.by_addr.setdefault((e.call_id, e.step_id, e.iteration), []).append(e)
        if e.call_id:
            self.by_call.setdefault(e.call_id, []).append(e)
        if e.type == "call_started":
            d = e.data
            self.children[(d.get("parent_call"), d.get("step_id"), d.get("iteration", ""), d.get("item"))] = e.call_id or ""

    def at(self, addr: tuple[Any, ...], *types: str) -> list[Event]:
        evs = self.by_addr.get(addr, [])
        return [e for e in evs if not types or e.type in types]

    def last(self, addr: tuple[Any, ...], *types: str) -> Event | None:
        evs = self.at(addr, *types)
        return evs[-1] if evs else None

    def call_events(self, call_id: str, *types: str) -> list[Event]:
        return [e for e in self.by_call.get(call_id, []) if not types or e.type in types]

    def call_finished(self, call_id: str) -> Event | None:
        evs = self.call_events(call_id, "call_finished")
        return evs[-1] if evs else None

    def of_type(self, *types: str) -> list[Event]:
        return [e for e in self.events if e.type in types]


# --- frames ---------------------------------------------------------------------------------


DEFERRED_SUFFIX = "~entradas"  # address of the requester question for deferred inputs, next to the step

@dataclass
class Frame:
    call_id: str
    revision: Revision
    steps: list[Step]
    state: dict[str, dict[str, Any]]
    scope: set[str]
    guardrails: list[dict[str, Any]]
    route: list[str]
    parent: Frame | None = None
    iteration_of: Step | None = None  # the foreach step when this call is an iteration
    item_index: int | None = None

    @property
    def bp(self) -> Blueprint:
        return self.revision.blueprint


@dataclass
class RunReport:
    run_id: str
    state: str
    outcome: str | None = None
    outputs: dict[str, Any] = field(default_factory=dict)
    pending: list[history.Pending] = field(default_factory=list)
    conducted_elsewhere: bool = False
    error: str | None = None


class Decider:
    """Decisions based on time and execution history."""

    def __init__(self, now: Callable[[], datetime]) -> None:
        self.now = now

    def deadline_passed(self, addr: tuple[Any, ...], opened: Event, timeout: str | None) -> bool:
        if not timeout or not opened.at:
            return False
        return self.now() >= datetime.fromisoformat(opened.at) + timedelta(seconds=to_seconds(timeout))

    def stale(self, addr: tuple[Any, ...], field_name: str, meta: dict[str, Any], validity: str) -> bool:
        recorded = meta.get("recorded_at") or meta.get("observed_at")
        if not recorded:
            return False
        return self.now() > datetime.fromisoformat(recorded) + timedelta(seconds=to_seconds(validity))

    def replaying(self) -> bool:
        return False

    def confirmation_checks(self, addr: tuple[Any, ...], phase: str, opening: str, field: str) -> int:
        return 1

    def gate_recorded(self, addr: tuple[Any, ...]) -> bool:
        return False

    def attempt_in_progress(self, journal: Journal, attempt: Event) -> bool:
        """Whether replay has reached an attempt that was still in progress in the record."""
        return False

    def abandonment(self, ex: Any, addr: tuple[Any, ...]) -> Event | None:
        """The requester's abandonment that stops the run before the step at `addr` starts (a safe point)."""
        rows = ex.trail.events_where("run_id=? AND type='run_abandoned'", (ex.run_id,))
        return rows[-1] if rows else None


def _now_iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat(timespec="milliseconds")


def step_class(step: Step, spec: IntegrationSpec | None) -> str:
    k = step.kind
    if k == "action":
        if step.op in ("compute", "assign"):
            return "calculo"
        if step.op == "retrieve":
            return "busca"
        eff = spec.efeito if spec else step.effect
        return {"api": "api", "browser": "navegador", "file": "arquivo", "model": "modelo", "desktop": "navegador"}.get(
            eff or "", "calculo")
    return {"interpret": "agente", "assess": "agente", "plan": "agente", "diagnose": "agente", "interrupt": "pergunta",
            "confirm": "confirmacao", "call": "chamada", "if": "decisao", "switch": "decisao", "loop": "laco",
            "foreach": "laco"}.get(k, "controle")


# --- executor ---------------------------------------------------------------------------------


class Executor:
    def __init__(
        self,
        *,
        trail: Any,
        source: RuntimeSource,
        contracts: Contracts,
        ports: dict[str, IntegrationPort],
        functions: Functions,
        decider: Decider | None = None,
        gates: GatePolicy | None = None,
        observer: StepObserver | None = None,
        agency: Any = None,
        poll_interval: float = 0.5,
        code_version: dict[str, Any] | None = None,
    ) -> None:
        self.trail = trail
        self.source = source
        self.contracts = contracts
        self.vocab: Vocabulary = contracts.vocab
        self.ports = ports
        self.functions = functions
        self.decider = decider or Decider(lambda: datetime.now(UTC))
        self.gates = gates
        self.observer = observer
        self.agency = agency
        self.poll_interval = poll_interval
        self.code_version = code_version or {}
        self.journal = Journal([])
        self.run: dict[str, Any] = {}
        self.run_id = ""
        self.every_instruction = False
        self.root_limits: dict[str, Any] = {}
        self.slots: dict[str, asyncio.Semaphore] = {}
        self.totals = {"machine": 0.0, "model_calls": 0, "tokens": 0}

    # ======================================================================================
    # entry points
    # ======================================================================================
    async def start(self, *, aop: str, version: int, inputs: dict[str, Any], actor: Actor, channel: str = "processo",
                    data_mode: str = "controlado", supervision: str = "excecao", resolutions: dict[str, int] | None = None,
                    test: bool = False, conversation_id: str | None = None, contracts_evidence: str | None = None,
                    input_meta: dict[str, dict[str, Any]] | None = None, deferred: list[str] | None = None,
                    admission: dict[str, Any] | None = None, every_instruction: bool = False) -> RunReport:
        """Admission and conduction composed: the caller receives the first wait or the outcome."""
        run_id = self.admit(aop=aop, version=version, inputs=inputs, actor=actor, channel=channel, data_mode=data_mode,
                            supervision=supervision, resolutions=resolutions, test=test, conversation_id=conversation_id,
                            contracts_evidence=contracts_evidence, input_meta=input_meta, deferred=deferred,
                            admission=admission, every_instruction=every_instruction)
        return await self.conduct(run_id)

    async def admit_only(self, **kw: Any) -> str:
        """Admission with the start signature (replay of a run that was never conducted)."""
        return self.admit(**kw)

    def admitted(self, conversation_id: str, admission: dict[str, Any]) -> str | None:
        """The run a conversation already admitted for this turn and command, if any."""
        key = {k: admission.get(k) for k in ("turno", "comando")}
        for e in self.trail.events_where("type='run_started' AND conversation_id=?", (conversation_id,)):
            got = e.data.get("admission") or {}
            if {k: got.get(k) for k in key} == key:
                return e.run_id
        return None

    def admit(self, *, aop: str, version: int, inputs: dict[str, Any], actor: Actor, channel: str = "processo",
              data_mode: str = "controlado", supervision: str = "excecao", resolutions: dict[str, int] | None = None,
              test: bool = False, conversation_id: str | None = None, contracts_evidence: str | None = None,
              input_meta: dict[str, dict[str, Any]] | None = None, deferred: list[str] | None = None,
              admission: dict[str, Any] | None = None, every_instruction: bool = False) -> str:
        """Records the run with its root call and runs no step (§3.1). With an `admission` (the conversation's
        turn and command), a repeated admission returns the run admitted first."""
        if admission is not None and conversation_id:
            prior = self.admitted(conversation_id, admission)
            if prior is not None:
                return prior
        rev = self.source.revision_for(aop, version)
        bp = rev.blueprint
        defaults = {n: f.padrao for n in bp.inputs if n not in inputs
                    and (f := self.vocab.fields.get(n)) is not None and f.padrao is not None}
        if defaults:   # an input the requester did not give takes its field's default, recorded as such
            inputs = {**inputs, **defaults}
            input_meta = {**(input_meta or {}), **{n: {"origin": {"kind": "padrao"}} for n in defaults}}
        deferred = [d for d in bp.inputs if d in set(deferred or []) and d not in inputs]
        values = self.validate_inputs(bp, inputs, deferred)
        run_id = self.trail.new_run({"aop": aop, "version": version, "inputs": values, "actor": actor.to_obj(),
                                     "channel": channel, "data_mode": data_mode, "supervision": supervision,
                                     "conversation_id": conversation_id, "test": test, "domain": bp.domain})
        self.run_id = run_id
        self.trail.put_revision(rev)
        snap = contracts_evidence
        if snap is None:
            ev = self.trail.put_evidence(jsonutil.dumps(self.contracts.to_obj()).encode(), kind="contratos",
                                         media_type="application/json", label="contratos do catálogo")
            snap = ev.sha256
        self.emit(Event("run_started", run_id=run_id, actor=actor.to_obj(), revision_id=rev.revision_id,
                        conversation_id=conversation_id, evidence=[snap],
                        data={"aop": aop, "version": version, "inputs": values, "channel": channel, "data_mode": data_mode,
                              "supervision": supervision, "resolutions": resolutions or {}, "contracts": snap,
                              "code": self.code_version, "test": test, "deferred": deferred,
                              **({"every_instruction": True} if every_instruction else {}),
                              **({"admission": admission} if admission is not None else {})}), journal=False)
        root_id = self.trail.new_call(run_id, {"aop": aop, "version": version, "revision_id": rev.revision_id})
        now = _now_iso(self.decider.now())
        state = {}
        for name, value in values.items():
            meta = {"origin": {"kind": "entrada", "actor": actor.to_obj()}, "observed_at": now, "recorded_at": now,
                    "validity": self.vocab.validity_of(name), "partial": False}
            if input_meta and name in input_meta:
                meta.update(input_meta[name])
            state[name] = {"v": value, "m": meta}
        self.emit(Event("call_started", run_id=run_id, call_id=root_id, revision_id=rev.revision_id,
                        conversation_id=conversation_id,
                        data={"aop": aop, "version": version, "inputs": state, "route": [bp.ref], "parent_call": None,
                              "guardrails": [dict(g) for g in bp.guardrails]}), journal=False)
        return run_id

    def validate_inputs(self, bp: Blueprint, inputs: dict[str, Any], deferred: list[str] | None = None) -> dict[str, Any]:
        out = {}
        for name in bp.inputs:
            if name not in inputs:
                if name in (deferred or []):
                    continue  # asked of the requester when a step first reads it
                raise ContractError(f"entrada ausente: {name}")
            out[name] = validate(inputs[name], self.vocab.field_type(name), self.vocab, name)
        extra = set(inputs) - set(bp.inputs)
        if extra:
            raise ContractError(f"entradas que a AOP não declara: {', '.join(sorted(extra))}")
        return out

    async def conduct(self, run_id: str) -> RunReport:
        self.run_id = run_id
        run = self.trail.run_row(run_id)
        if run is None:
            raise ContractError(f"execução não encontrada: {run_id}")
        self.run = run
        if not self.trail.take_conduction(run_id):
            events = self.trail.events(run_id)
            return RunReport(run_id, history.run_state(events, conducting=True), pending=history.pending(events),
                             conducted_elsewhere=True)
        try:
            return await self._conduct()
        finally:
            self.trail.release_conduction(run_id)

    async def _conduct(self) -> RunReport:
        events = self.trail.events(self.run_id)
        self.journal = Journal(events)
        started = self.journal.of_type("run_started")[0]
        self.resolutions = started.data.get("resolutions", {})
        self.deferred = set(started.data.get("deferred") or [])
        self.every_instruction = bool(started.data.get("every_instruction"))
        for e in self.journal.of_type("run_finished", "run_failed"):
            return self.report()
        self.totals = {"machine": 0.0, "model_calls": 0, "tokens": 0}
        for e in self.journal.of_type("attempt_finished"):
            self._count(e.data)
        while True:
            mark = self.journal.last_id
            abandoned = self.journal.of_type("run_abandoned")
            if abandoned:  # the requester gave up before any write: the run closes without an outcome of the AOP
                self.emit(Event("run_finished", run_id=self.run_id, call_id=self.root_call_id(),
                                data={"outcome": "abandonado", "outputs": {}, "abandoned": abandoned[-1].event_id,
                                      "totals": dict(self.totals)}))
                return self.report()
            try:
                result = await self.run_root()
            except RunFailure as exc:
                self.emit(Event("run_failed", run_id=self.run_id, data={"error": str(exc)}))
                return self.report(error=str(exc))
            if isinstance(result, Ended):
                root = self.root_call_id()
                self.emit(Event("run_finished", run_id=self.run_id, call_id=root,
                                data={"outcome": result.outcome, "outputs": result.outputs, "totals": dict(self.totals)}))
                return self.report()
            # waiting: if acts arrived during the pass, walk again
            fresh = self.refresh()
            new_acts = [e for e in fresh if e.type in _ACT_TYPES]
            del mark
            if not new_acts and not self.journal.of_type("run_abandoned") and not self.replay_has_pending_checks():
                return self.report()

    def replay_has_pending_checks(self) -> bool:
        if not self.decider.replaying():
            return False
        for event, kind in history.open_items(self.journal.events):
            if kind != "confirm":
                continue
            opening = history.opening_ref(self.journal.events, event)
            checks = self.journal.at(event.address, "value_refreshed")
            for field_name in event.data.get("quotes") or {}:
                expected = self.decider.confirmation_checks(event.address, "pending", opening, field_name)
                seen = sum(e.data.get("confirmation_check") == "pending" and e.data.get("opening") == opening
                           and e.data.get("field") == field_name for e in checks)
                if seen < expected:
                    return True
        return False

    def refresh(self) -> list[Event]:
        """Reads events recorded since the last read, including acts of other commands recorded
        between this conductor's own events."""
        fresh = [e for e in self.trail.events(self.run_id, after=self.journal.read_mark) if e.event_id not in self.journal.ids]
        for e in fresh:
            self.journal.add(e)
        self.journal.read_mark = self.journal.last_id
        return fresh

    def report(self, error: str | None = None) -> RunReport:
        events = self.trail.events(self.run_id)
        state = history.run_state(events)
        fin = [e for e in events if e.type == "run_finished"]
        out = RunReport(self.run_id, state, pending=history.pending(events), error=error)
        if fin:
            out.outcome = fin[-1].data.get("outcome")
            out.outputs = {k: v for k, v in (fin[-1].data.get("outputs") or {}).items()}
        failed = [e for e in events if e.type == "run_failed"]
        if failed:
            out.error = failed[-1].data.get("error")
        return out

    def root_call_id(self) -> str:
        for e in self.journal.of_type("call_started"):
            if not e.data.get("parent_call"):
                return e.call_id or "C-01"
        return "C-01"

    # ======================================================================================
    # events
    # ======================================================================================
    def emit(self, event: Event, evidence: list[Evidence] | None = None, journal: bool = True) -> Event:
        event.run_id = event.run_id or self.run_id
        if event.actor is None:
            event.actor = EXECUTOR.to_obj()
        if evidence:
            event.evidence = [e.sha256 for e in evidence]
        ev = self.trail.append(event)
        if journal:
            self.journal.add(ev)
        return ev

    def step_event(self, type_: str, frame: Frame, step: Step, iteration: str, data: dict[str, Any] | None = None,
                   actor: dict[str, Any] | None = None, evidence: list[Evidence] | None = None) -> Event:
        return self.emit(Event(type_, call_id=frame.call_id, step_id=step.id, iteration=iteration, line=step.line,
                               revision_id=frame.revision.revision_id, data=data or {}, actor=actor,
                               conversation_id=self.run.get("conversation_id")), evidence)

    # ======================================================================================
    # calls
    # ======================================================================================
    async def run_root(self) -> Ended | Wait:
        root = self.root_call_id()
        started = self.journal.call_events(root, "call_started")[0]
        rev = self.revision(started.revision_id or "")
        self.root_limits = rev.blueprint.limits_declared
        frame = Frame(call_id=root, revision=rev, steps=rev.blueprint.body, state=copy.deepcopy(started.data["inputs"]),
                      scope=set(rev.blueprint.resource_names), guardrails=list(started.data.get("guardrails", [])),
                      route=list(started.data.get("route", [rev.blueprint.ref])))
        return await self.run_call(frame)

    def revision(self, revision_id: str) -> Revision:
        rev = self.trail.get_revision(revision_id)
        if rev is None:
            rev = self.source.revision(revision_id)
        return rev

    async def run_call(self, frame: Frame) -> Ended | Wait:
        fin = self.journal.call_finished(frame.call_id)
        if fin is not None:
            return Ended(fin.data["outcome"], fin.data.get("outputs", {}))
        flow = await self.block(frame, frame.steps, "")
        if isinstance(flow, Wait):
            return flow
        if frame.iteration_of is not None:
            outcome, outputs = "concluido", {}
            if isinstance(flow, EndFlow):
                outcome = flow.outcome
            else:
                collect = frame.iteration_of.collect or ""
                if collect in frame.state:
                    outputs = {collect: frame.state[collect]}
        elif isinstance(flow, EndFlow):
            outcome, outputs = flow.outcome, {}
        elif isinstance(flow, ReturnFlow):
            outcome, outputs = "concluido", flow.outputs
        else:
            raise RunFailure(f"{frame.bp.ref}: o corpo terminou sem devolver nem encerrar")
        self.emit(Event("call_finished", call_id=frame.call_id, revision_id=frame.revision.revision_id,
                        data={"outcome": outcome, "outputs": outputs}))
        return Ended(outcome, outputs)

    async def block(self, frame: Frame, steps: list[Step], iteration: str) -> Flow:
        for step in steps:
            flow = await self.step(frame, step, iteration)
            if flow is not CONTINUE:
                return flow
        return CONTINUE

    # ======================================================================================
    # steps
    # ======================================================================================
    def effective(self, frame: Frame, step: Step, iteration: str) -> Step:
        """Applies recorded local adjustments (and, in 1b, extensions) for this call."""
        adjustments = [e for e in self.journal.call_events(frame.call_id, "local_adjustment")]
        if adjustments:
            last = adjustments[-1]
            new_rev = last.data.get("revision_id")
            if new_rev and new_rev != frame.revision.revision_id:
                frame.revision = self.revision(new_rev)
        try:
            return frame.revision.blueprint.step(step.id)
        except KeyError:
            return step

    async def step(self, frame: Frame, step: Step, iteration: str) -> Flow:
        addr = (frame.call_id, step.id, iteration)
        deferred = self.deferred_here(frame, step)
        if deferred is not None:
            given = self.journal.last((frame.call_id, deferred, iteration), "step_finished")
            if given is not None:
                self.apply_finished(frame, given)
        fin = self.journal.last(addr, "step_finished")
        if fin is not None:
            invalidated = self.journal.last(addr, history.CONFIRMATION_INVALIDATION) if step.kind == "confirm" else None
            if invalidated is None or (invalidated.event_id or 0) < (fin.event_id or 0):
                return self.apply_finished(frame, fin)
        started = self.journal.last(addr, "step_started")
        if started is None and self.decider.abandonment(self, addr) is not None:
            self.refresh()          # a running run stops before its next step; conduction closes it as abandoned
            return Wait("abandonada")
        if started is None and deferred is not None:
            need = [i for i in frame.bp.inputs if i in self.deferred and i not in frame.state and i in step.reads]
            if need:
                asked = await self.ask_inputs(frame, step, iteration, need)
                if asked is not None:
                    return asked
        if started is None:
            step = self.effective(frame, step, iteration)
            view = self.view(frame, step, iteration)
            if self.observer is not None:
                await self.observer.before_step(view)
            gate = self.gate(frame, step, iteration, view)
            if gate is not None:
                return gate
            reads = {r: frame.state[r]["v"] for r in step.reads if r in frame.state}
            self.step_event("step_started", frame, step, iteration, {"reads": reads, "kind": step.kind})
        else:
            rev_id = started.revision_id
            if rev_id and rev_id != frame.revision.revision_id:
                frame.revision = self.revision(rev_id)
            step = frame.revision.blueprint.step(step.id) if step.id else step
        handler = getattr(self, f"do_{step.kind}")
        return await handler(frame, step, iteration)

    def deferred_here(self, frame: Frame, step: Step) -> str | None:
        """The address of the input request for this step, when the run has deferred inputs and this is the root call."""
        if not getattr(self, "deferred", None) or frame.parent is not None or not step.id:
            return None
        return f"{step.id}{DEFERRED_SUFFIX}"

    async def ask_inputs(self, frame: Frame, step: Step, iteration: str, need: list[str]) -> Flow | None:
        """Asks the requester for deferred inputs the step reads, as a requester interrupt at its own address;
        None once they are given and written as inputs."""
        pseudo = dataclasses.replace(step, id=f"{step.id}{DEFERRED_SUFFIX}", kind="interrupt", to="requester",
                                     question=None, show=[], fields=list(need), choose_from=None, alcada=None,
                                     timeout=None, on_timeout=None, reads=[], writes=list(need))
        flow = await self.do_interrupt(frame, pseudo, iteration)
        return flow if isinstance(flow, Wait) else None

    def apply_finished(self, frame: Frame, fin: Event) -> Flow:
        for name, val in (fin.data.get("writes") or {}).items():
            frame.state[name] = val
        flow = fin.data.get("flow")
        if not flow:
            return CONTINUE
        if "end" in flow:
            return EndFlow(flow["end"])
        if "return" in flow:
            return ReturnFlow(flow["return"])
        return CONTINUE

    def finish(self, frame: Frame, step: Step, iteration: str, writes: dict[str, dict[str, Any]],
               flow: Flow = CONTINUE, extra: dict[str, Any] | None = None) -> Flow:
        for name, val in writes.items():
            frame.state[name] = val
        data: dict[str, Any] = {"writes": writes}
        if isinstance(flow, EndFlow):
            data["flow"] = {"end": flow.outcome}
        elif isinstance(flow, ReturnFlow):
            data["flow"] = {"return": flow.outputs}
        if extra:
            data.update(extra)
        self.step_event("step_finished", frame, step, iteration, data)
        self.check_invariants(frame, step, iteration, writes)
        return flow

    def check_invariants(self, frame: Frame, step: Step, iteration: str, writes: dict[str, Any]) -> None:
        for inv in frame.bp.invariants:
            reads = inv.get("reads", [])
            if not set(reads) & set(writes) or not all(r in frame.state for r in reads):
                continue
            try:
                ok = ex.truth(self.eval(frame, inv["expr"], set(reads)))
            except (ex.Missing, ex.ExpressionError):
                continue
            if not ok:
                self.step_event("condition_failed", frame, step, iteration,
                                {"kind": "invariante", "name": inv["name"], "expr": inv["expr"],
                                 "values": {r: frame.state[r]["v"] for r in reads}})
                raise _Pause("resultado_inesperado", f"invariante {inv['name']} violada: {inv['expr']}")

    # -- delta of a compound step -----------------------------------------------------------------
    @staticmethod
    def snapshot(frame: Frame) -> dict[str, str]:
        return {k: jsonutil.normalized(v) for k, v in frame.state.items()}

    @staticmethod
    def delta(frame: Frame, before: dict[str, str]) -> dict[str, dict[str, Any]]:
        return {k: v for k, v in frame.state.items() if before.get(k) != jsonutil.normalized(v)}

    # ======================================================================================
    # views and gates
    # ======================================================================================
    def view(self, frame: Frame, step: Step, iteration: str) -> StepView:
        spec = self.contracts.integrations.get(step.integration or "") if step.integration else None
        lines = frame.revision.text.split("\n")
        text = lines[step.line - 1].strip() if 0 < step.line <= len(lines) else step.kind
        reads = {r: frame.state[r]["v"] for r in step.reads if r in frame.state}
        does = text
        other_domain = step.kind == "call" and (step.aop or "").split(".", 1)[0] != frame.bp.domain
        return StepView(run_id=self.run_id, call_id=frame.call_id, aop=frame.bp.aop, version=frame.bp.version,
                        step_id=step.id, line=step.line, kind=step.kind, klass=step_class(step, spec), text=text,
                        reads=reads, does=does, effect=(spec.efeito if spec else step.effect),
                        writes_external=bool(spec and spec.writes), irreversible=bool(spec and spec.irreversivel),
                        other_domain_call=other_domain, iteration=iteration)

    def supervision_mode(self) -> str:
        mode = self.run.get("supervision", "excecao")
        for e in self.journal.of_type("supervision_changed"):
            mode = e.data.get("to", mode)
        return mode

    def by_instruction(self) -> bool:
        return self.every_instruction and self.supervision_mode() == "passo_a_passo"

    def gate(self, frame: Frame, step: Step, iteration: str, view: StepView) -> Flow | None:
        if step.kind in ("return", "end", "checkpoint") and not self.by_instruction():
            return None
        addr = (frame.call_id, step.id, iteration)
        opened = self.journal.last(addr, "gate_opened")
        if opened is None:
            if self.decider.replaying():
                if not self.decider.gate_recorded(addr):
                    return None
            elif self.gates is None or not self.gates.opens(view, self.supervision_mode()):
                return None
            data = {"step": step.id, "line": step.line, "text": view.text, "reads": view.reads, "does": view.does,
                    "klass": view.klass, "mode": self.supervision_mode()}
            opened = self.step_event("gate_opened", frame, step, iteration, data)
            rng = self.active_range(frame, step, view, opened)
            if rng is not None:
                self.step_event("gate_released", frame, step, iteration,
                                {"auto": True, "range_of": rng.event_id, "ate": rng.data.get("ate")}, actor=rng.actor)
                return None
            return Wait("aguardando_liberacao")
        released = [e for e in self.journal.events if e.type == "gate_released" and (e.event_id or 0) > (opened.event_id or 0)
                    and e.call_id in (None, frame.call_id) and (e.step_id is None or (e.step_id, e.iteration) == (step.id, iteration))]
        if released:
            if released[-1].step_id is None:
                # a release recorded by a command for the call: bind it to this gate
                self.step_event("gate_released", frame, step, iteration,
                                {"auto": True, "range_of": released[-1].event_id, "ate": released[-1].data.get("ate")},
                                actor=released[-1].actor)
            return None
        return Wait("aguardando_liberacao")

    def active_range(self, frame: Frame, step: Step, view: StepView, opened: Event) -> Event | None:
        """A release with `ate` keeps releasing gates until the target is reached. A line or step
        target refers to the call where the release was given; a class target holds in every call."""
        rel = [e for e in self.journal.events if e.type == "gate_released" and not e.data.get("auto") and e.data.get("ate")]
        if not rel:
            return None
        last = rel[-1]
        target = str(last.data["ate"])
        same_call = last.call_id in (None, frame.call_id)
        reached = (target == view.klass or (same_call and ((target.isdigit() and step.line >= int(target))
                                                          or target == step.id)))
        return None if reached else last

    # ======================================================================================
    # values and expressions
    # ======================================================================================
    def eval(self, frame: Frame, text: str, fields: set[str]) -> Any:
        node = ex.parse(text)

        def resolve(p: ex.Path) -> Any:
            if p.root not in fields and p.root not in frame.state:
                raise KeyError(p.root)
            if p.root not in frame.state:
                return ex.MISSING
            return ex.lookup(frame.state[p.root]["v"], p.parts[1:])

        return ex.evaluate(node, resolve)

    def fields_of(self, step: Step) -> set[str]:
        return set(step.reads) | set(step.writes)

    def meta_for(self, origin: dict[str, Any], name: str, observed_at: str | None, partial: bool = False,
                 *, recorded_at: str | None = None) -> dict[str, Any]:
        return {"origin": origin, "observed_at": observed_at, "recorded_at": recorded_at or _now_iso(self.decider.now()),
                "validity": self.vocab.validity_of(name), "partial": partial}

    def derived_meta(self, frame: Frame, step: Step, reads: list[str], name: str) -> dict[str, Any]:
        times = [frame.state[r]["m"].get("observed_at") for r in reads if r in frame.state and frame.state[r]["m"].get("observed_at")]
        recorded = [frame.state[r]["m"].get("recorded_at") or frame.state[r]["m"].get("observed_at")
                    for r in reads if r in frame.state and (frame.state[r]["m"].get("recorded_at") or frame.state[r]["m"].get("observed_at"))]
        partial = any(frame.state[r]["m"].get("partial") for r in reads if r in frame.state)
        return self.meta_for({"kind": "passo", "call": frame.call_id, "step": step.id}, name, min(times) if times else None,
                             partial, recorded_at=min(recorded) if recorded else None)

    def typed(self, name: str, value: Any) -> Any:
        ftype = self.vocab.fields[name].tipo if name in self.vocab.fields else TypeRef("Qualquer")
        return validate(value, ftype, self.vocab, name)

    async def freshen(self, frame: Frame, step: Step, iteration: str, *, skip: set[str] | None = None) -> None:
        """Refreshes stale values produced by read actions of this call; stale inputs become missing."""
        for name in step.reads:
            if name not in frame.state or (skip is not None and name in skip):
                continue
            val = frame.state[name]
            validity = val["m"].get("validity") or self.vocab.validity_of(name)
            if not validity:
                continue
            addr = (frame.call_id, step.id, iteration)
            recorded = [e for e in self.journal.at(addr, "value_refreshed") if e.data.get("field") == name]
            if recorded:
                frame.state[name] = recorded[-1].data["new"]
                continue
            if not self.decider.stale(addr, name, val["m"], validity):
                continue
            origin = val["m"].get("origin", {})
            producer = origin.get("step")
            if origin.get("kind") == "passo" and origin.get("call") == frame.call_id and producer and origin.get("read"):
                got = await self.refresh_value(frame, step, iteration, name, producer)
                if got is not None:
                    new, obs = got
                    if new is not None:
                        self.step_event("value_refreshed", frame, step, iteration,
                                        {"field": name, "old": val, "new": new, "producer": producer,
                                         "observation": obs.to_obj()})
                        frame.state[name] = new
                        continue
            raise _Pause("dado_vencido", f"o valor de {name} venceu ({validity}) e precisa ser informado de novo",
                         klass="entrada_ausente", field=name)

    async def refresh_value(self, frame: Frame, step: Step, iteration: str, name: str,
                            producer: str, *, key: str | None = None) -> tuple[dict[str, Any] | None, Observation] | None:
        prod = frame.bp.step(producer)
        starts = self.journal.at((frame.call_id, producer, iteration), "attempt_started")
        if not starts:
            starts = [e for e in self.journal.call_events(frame.call_id, "attempt_started") if e.step_id == producer]
        if not starts or not prod.integration:
            return None
        spec = self.contracts.integrations[prod.integration]
        inputs = starts[-1].data.get("inputs", {})
        req = ActionRequest(integration=spec, inputs=inputs, timeout=float(to_seconds(prod.timeout or spec.prazo)),
                            idempotency_key=key or f"{self.run_id}:{frame.call_id}:{producer}:atualizacao",
                            data_mode=self.run.get("data_mode", "controlado"), actor=self.run_actor(),
                            run_id=self.run_id, call_id=frame.call_id, step_id=producer, scope=sorted(frame.scope))
        obs = await self.invoke_port(spec, req)
        if obs.result != "ok" or not obs.output:
            return None, obs
        idx = prod.writes.index(name)
        out_name = list(spec.saidas)[idx]
        if out_name not in obs.output:
            return None, obs
        value = self.typed(name, obs.output[out_name])
        meta = self.meta_for({"kind": "passo", "call": frame.call_id, "step": producer, "read": True}, name,
                             obs.observed_at or _now_iso(self.decider.now()), obs.partial)
        return {"v": value, "m": meta}, obs

    def run_actor(self) -> Actor:
        return Actor.from_obj(self.run.get("actor")) or EXECUTOR

    # ======================================================================================
    # actions
    # ======================================================================================
    async def do_action(self, frame: Frame, step: Step, iteration: str) -> Flow:
        try:
            if step.op == "assign":
                value = self.eval(frame, step.expr or "", self.fields_of(step))
                target = step.writes[0]
                val = {"v": self.typed(target, value), "m": self.derived_meta(frame, step, step.reads, target)}
                return self.finish(frame, step, iteration, {target: val})
            if step.op == "compute":
                return self.compute(frame, step, iteration)
            if self.paused_open(frame, step, iteration):
                genuine = self.genuine_gap(frame, step, iteration)
                if genuine is not None:
                    return await self.on_gap(frame, step, iteration, "lacuna_genuina", "pedido do operador",
                                             guidance=genuine.data.get("orientacao"),
                                             failing={"integration": step.integration, "reasons": [], "inputs": {}})
                return Wait("aguardando_retomada")
            return await self.external(frame, step, iteration)
        except _Pause as p:
            return self.pause(frame, step, iteration, p)
        except ex.Missing as m:
            return self.pause(frame, step, iteration, _Pause("entrada_ausente", f"valor ausente: {m.path}",
                                                             klass="entrada_ausente"))

    def compute(self, frame: Frame, step: Step, iteration: str) -> Flow:
        fn = self.contracts.functions.get(step.function or "")
        if fn is None:
            raise RunFailure(f"função desconhecida: {step.function}")
        args = {k: self.eval(frame, v, self.fields_of(step)) for k, v in step.args.items()}
        try:
            out = self.functions.call(fn.name, args)
        except Exception as exc:  # a function error fails the run
            raise RunFailure(f"erro na função {fn.name}: {exc}") from exc
        writes = {}
        for target, out_name in zip(step.writes, fn.saidas, strict=False):
            if out_name not in out:
                raise RunFailure(f"a função {fn.name} não devolveu {out_name}")
            value = self.typed(target, out[out_name])
            writes[target] = {"v": value, "m": self.derived_meta(frame, step, step.reads, target)}
        return self.finish(frame, step, iteration, writes, extra={"function_version": self.functions.version(fn.name)})

    def guardrails_for(self, frame: Frame, effect: str) -> list[dict[str, Any]]:
        out = []
        for g in frame.guardrails:
            spec = self.contracts.guardrails.get(g["name"])
            if spec and effect in spec.aplica_a:
                out.append({"name": spec.name, "descricao": spec.descricao, "from": g.get("from"),
                            "verificador": spec.verificador})
        return out

    def slot(self, spec: IntegrationSpec) -> asyncio.Semaphore:
        if spec.name not in self.slots:
            self.slots[spec.name] = asyncio.Semaphore(max(1, spec.concorrencia))
        return self.slots[spec.name]

    def _count(self, data: dict[str, Any]) -> None:
        m = (data.get("observation") or {}).get("measures") or {}
        self.totals["machine"] += float(m.get("duration", 0) or 0)
        self.totals["tokens"] += int(m.get("tokens_in", 0) or 0) + int(m.get("tokens_out", 0) or 0)
        if data.get("model"):
            self.totals["model_calls"] += 1

    def limit_reached(self, model: bool) -> str | None:
        lim = self.root_limits
        if "machine_time" in lim and self.totals["machine"] >= to_seconds(lim["machine_time"]):
            return f"tempo de máquina da execução atingiu o teto ({lim['machine_time']})"
        if model and "model_calls" in lim and self.totals["model_calls"] >= int(lim["model_calls"]):
            return f"chamadas de modelo atingiram o teto ({lim['model_calls']})"
        if model and "model_tokens" in lim and self.totals["tokens"] >= int(lim["model_tokens"]):
            return f"tokens de modelo atingiram o teto ({lim['model_tokens']})"
        return None

    async def invoke_port(self, spec: IntegrationSpec, req: ActionRequest) -> Observation:
        port = self.ports.get(spec.via)
        if port is None:
            return Observation("falha", reason=f"sem adaptador para via {spec.via}", error_kind="indisponivel")
        t0 = time.monotonic()
        try:
            obs = await asyncio.wait_for(port.invoke(req), timeout=req.timeout)
        except TimeoutError:
            obs = Observation("prazo", reason=f"sem resposta em {spec.prazo if not req.timeout else req.timeout}s",
                              error_kind="prazo")
        except Exception as exc:  # an adapter exception is a failed attempt
            obs = Observation("falha", reason=f"{type(exc).__name__}: {exc}", error_kind="nao_declarado")
        obs.measures.setdefault("duration", round(time.monotonic() - t0, 3))
        return obs

    async def external(self, frame: Frame, step: Step, iteration: str, *, agentic: dict[str, Any] | None = None,
                       output_type: str | None = None) -> Flow:
        spec = self.contracts.integrations.get(step.integration or "")
        if spec is None:
            raise RunFailure(f"integração desconhecida: {step.integration}")
        addr = (frame.call_id, step.id, iteration)
        if spec.recurso not in frame.scope:
            raise RunFailure(f"escopo: {spec.name} usa {spec.recurso}, fora do escopo de {frame.bp.ref}")
        fields = self.fields_of(step)
        model = spec.efeito in MODEL_EFFECTS
        max_attempts = step.attempts or spec.tentativas
        timeout = float(to_seconds(step.timeout or spec.prazo))
        key = f"{self.run_id}:{frame.call_id}:{step.id}:{iteration}"
        guardrails = self.guardrails_for(frame, spec.efeito) if model else []
        while True:
            cycle = self.attempt_cycle(addr)
            done = cycle["finished"]
            # a recorded approved attempt without the step's end is reused
            approved = [e for e in done if e.data.get("verdict", {}).get("approved")]
            if approved:
                return self.accept(frame, step, iteration, spec, approved[-1], output_type)
            # lost attempt: started without result
            if cycle["lost"] is not None:
                lost = cycle["lost"]
                if self.decider.attempt_in_progress(self.journal, lost):
                    return Wait("em_andamento")
                self.step_event("attempt_finished", frame, step, iteration,
                                {"attempt": lost.data["attempt"], "integration": spec.name, "model": model,
                                 "observation": {"result": "falha", "reason": "tentativa_perdida",
                                                 "error_kind": "tentativa_perdida", "measures": {}},
                                 "verdict": {"approved": False, "reason": "tentativa_perdida"}})
                continue
            if cycle["assist_open"] is not None:
                return Wait("aguardando_assistencia")
            last = done[-1] if done else None
            error = last.data["observation"].get("error_kind") if last is not None else None
            if spec.writes and error in spec.erros and frame.bp.outcomes.get(error) == "recusa":
                return self.finish(frame, step, iteration, {}, EndFlow(error))
            # A retry can start a new cycle while the original write still needs reconciliation.
            previous = last or (self.journal.last(addr, "attempt_finished") if spec.resultado_incerto == "conferir" else None)
            if spec.writes and previous is not None and self.uncertain_attempt(previous):
                verified = await self.uncertain(frame, step, iteration, spec, key, previous)
                if isinstance(verified, Event):
                    return self.accept(frame, step, iteration, spec, verified, output_type)
                if isinstance(verified, _Pause):
                    raise verified
            if len(done) >= max_attempts + cycle["extra"]:
                return await self.exhausted(frame, step, iteration, spec, done)
            reached = self.limit_reached(model)
            if reached and not cycle["limit_released"]:
                raise _Pause("limite", reached, klass="limite")
            n = len(done) + 1
            async with self.slot(spec):
                quotes = {name for name in step.reads if self.is_quote(frame, name)} if spec.writes else set()
                if quotes:
                    flow = await self.confirm_before_write(frame, iteration, quotes)
                    if flow is not CONTINUE:
                        return flow
                await self.freshen(frame, step, iteration, skip=quotes)
                if (step.precondition and (quotes or not self.journal.at(addr, "attempt_started"))
                        and not ex.truth(self.eval(frame, step.precondition, fields))):
                    self.step_event("condition_failed", frame, step, iteration,
                                    {"kind": "pre_condicao", "expr": step.precondition,
                                     "values": {r: frame.state[r]["v"] for r in step.reads if r in frame.state}})
                    raise _Pause("violacao_de_controle", f"pré-condição não vale: {step.precondition}",
                                 klass="violacao_de_controle")
                inputs = {k: self.eval(frame, v, fields) for k, v in step.args.items()}
                if agentic is not None and step.subject:
                    inputs["assunto"] = self.eval(frame, step.subject, fields)
                if agentic is None:
                    for k, ref in spec.entradas.items():
                        if k in inputs:
                            try:
                                inputs[k] = validate(inputs[k], ref, self.vocab, k)
                            except ContractError as exc:
                                raise _Pause("entrada_ausente", str(exc), klass="entrada_ausente") from exc
                start = self.step_event("attempt_started", frame, step, iteration,
                                        {"attempt": n, "integration": spec.name, "resource": spec.recurso,
                                         "inputs": inputs, "timeout": timeout, "key": key,
                                         "resume_point": cycle["resume_point"], "guardrails": [g["name"] for g in guardrails]})
                if self.decider.attempt_in_progress(self.journal, start):
                    return Wait("em_andamento")
                req = ActionRequest(integration=spec, inputs=inputs, timeout=timeout, idempotency_key=key,
                                    data_mode=self.run.get("data_mode", "controlado"), actor=self.run_actor(),
                                    run_id=self.run_id, call_id=frame.call_id, step_id=step.id,
                                    instruction=step.instruction, objective=step.objective,
                                    output_schema=self.output_schema(spec, step, output_type),
                                    guardrails=guardrails, recorder=_Recorder(self, frame, step, iteration),
                                    resume_point=cycle["resume_point"], agentic=agentic or {},
                                    channel=self.run.get("channel", "processo"), scope=sorted(frame.scope))
                obs = await self.invoke_port(spec, req)
            verdict = self.judge(frame, step, spec, obs, inputs, guardrails, output_type)
            data = {"attempt": n, "integration": spec.name, "model": model, "observation": obs.to_obj(), "verdict": verdict}
            ev = self.step_event("attempt_finished", frame, step, iteration, data, evidence=obs.evidence)
            self._count(data)
            if obs.result == "assistencia":
                self.step_event("assistance_requested", frame, step, iteration,
                                {"reason": obs.reason or "verificacao_de_acesso", "address": (obs.resume_point or {}).get("url"),
                                 "resume_point": obs.resume_point})
                return Wait("aguardando_assistencia")
            if verdict["approved"]:
                return self.accept(frame, step, iteration, spec, ev, output_type)

    @staticmethod
    def uncertain_attempt(attempt: Event) -> bool:
        obs = attempt.data["observation"]
        return obs.get("result") == "prazo" or obs.get("error_kind") in ("tentativa_perdida", "indisponivel")

    def attempt_cycle(self, addr: tuple[Any, ...]) -> dict[str, Any]:
        """Attempts of the current cycle: after the last retry or the last window release."""
        evs = self.journal.at(addr)
        cut = 0
        extra = 0
        limit_released = False
        resume_point = None
        assist_open = None
        for i, e in enumerate(evs):
            if e.type == "retry_requested":
                cut, extra = i, 0
                limit_released = bool(e.data.get("limit_released", True))
            elif e.type == "assistance_requested":
                assist_open = e
                resume_point = e.data.get("resume_point")
            elif e.type == "assistance_finished":
                assist_open = None
                cut = i
        cycle = evs[cut:]
        starts = [e for e in cycle if e.type == "attempt_started"]
        finished = [e for e in cycle if e.type == "attempt_finished"]
        lost = None
        fin_numbers = {e.data.get("attempt") for e in finished}
        for s in starts:
            if s.data.get("attempt") not in fin_numbers:
                lost = s
        if assist_open is not None:
            closers = [e for e in self.journal.call_events(addr[0], "assistance_finished")
                       if (e.event_id or 0) > (assist_open.event_id or 0) and e.step_id in (None, addr[1])]
            if closers:
                if closers[-1].step_id is None:
                    self.emit(Event("assistance_finished", call_id=addr[0], step_id=addr[1], iteration=addr[2],
                                    actor=closers[-1].actor, data={"bound_to": closers[-1].event_id}))
                assist_open = None
                cut_events = self.journal.at(addr)
                idx = max(i for i, e in enumerate(cut_events) if e.type == "assistance_finished")
                cycle = cut_events[idx:]
                finished = [e for e in cycle if e.type == "attempt_finished"]
                lost = None
        return {"finished": finished, "lost": lost, "extra": extra, "limit_released": limit_released,
                "resume_point": resume_point, "assist_open": assist_open}

    def output_schema(self, spec: IntegrationSpec, step: Step, output_type: str | None) -> dict[str, str]:
        if output_type:
            return {"valor": output_type}
        return {k: str(v) for k, v in spec.saidas.items()}

    def judge(self, frame: Frame, step: Step, spec: IntegrationSpec, obs: Observation, inputs: dict[str, Any],
              guardrails: list[dict[str, Any]], output_type: str | None) -> dict[str, Any]:
        """Validates the output, runs guardrail verifiers and checks the postcondition."""
        if obs.result != "ok":
            return {"approved": False, "reason": obs.reason or obs.result, "error_kind": obs.error_kind or obs.result}
        out = obs.output or {}
        try:
            if output_type:
                validate(out.get("valor"), parse_type(output_type), self.vocab, "saída")
            else:
                for name, ref in spec.saidas.items():
                    validate(out.get(name), ref, self.vocab, name)
                for target, name in zip(step.writes, spec.saidas, strict=False):
                    if out.get(name) is not None:
                        self.typed(target, out[name])
        except ContractError as exc:
            return {"approved": False, "reason": f"saída fora do contrato: {exc}", "error_kind": "contrato"}
        verdicts = []
        for g in guardrails:
            if not g.get("verificador"):
                verdicts.append({"guardrail": g["name"], "verified": False})
                continue
            res = self.functions.call(g["verificador"], {"saida": out, "entrada": inputs}).get("verificacao", {})
            verdicts.append({"guardrail": g["name"], "approved": bool(res.get("aprovado")), "reason": res.get("motivo")})
            if not res.get("aprovado"):
                return {"approved": False, "reason": f"guardrail {g['name']}: {res.get('motivo')}",
                        "error_kind": "guardrail", "guardrails": verdicts}
        if step.postcondition:
            tmp = dict(frame.state)
            values = self.outputs_to_writes(frame, step, spec, out, output_type, obs)
            tmp.update(values)
            probe = Frame(frame.call_id, frame.revision, frame.steps, tmp, frame.scope, frame.guardrails, frame.route)
            try:
                ok = ex.truth(self.eval(probe, step.postcondition, self.fields_of(step)))
            except (ex.Missing, ex.ExpressionError) as exc:
                ok = False
                return {"approved": False, "reason": f"pós-condição não avaliada: {exc}", "error_kind": "pos_condicao"}
            if not ok:
                return {"approved": False, "reason": f"pós-condição não vale: {step.postcondition}",
                        "error_kind": "pos_condicao", "guardrails": verdicts}
        return {"approved": True, "guardrails": verdicts}

    def outputs_to_writes(self, frame: Frame, step: Step, spec: IntegrationSpec, out: dict[str, Any],
                          output_type: str | None, obs: Observation | dict[str, Any]) -> dict[str, dict[str, Any]]:
        if isinstance(obs, dict):
            observed_at, partial = obs.get("observed_at"), bool(obs.get("partial"))
        else:
            observed_at, partial = obs.observed_at, obs.partial
        observed_at = observed_at or _now_iso(self.decider.now())
        origin = {"kind": "passo", "call": frame.call_id, "step": step.id, "read": spec.acesso == "leitura"}
        writes = {}
        if output_type:
            target = step.writes[0]
            writes[target] = {"v": self.typed(target, out.get("valor")), "m": self.meta_for(origin, target, observed_at, partial)}
            return writes
        for target, name in zip(step.writes, spec.saidas, strict=False):
            if out.get(name) is None:
                continue
            writes[target] = {"v": self.typed(target, out[name]), "m": self.meta_for(origin, target, observed_at, partial)}
        return writes

    def accept(self, frame: Frame, step: Step, iteration: str, spec: IntegrationSpec, ev: Event,
               output_type: str | None) -> Flow:
        obs = ev.data.get("observation") or {}
        writes = self.outputs_to_writes(frame, step, spec, obs.get("output") or {}, output_type, obs)
        return self.finish(frame, step, iteration, writes, extra={"attempt": ev.data.get("attempt")})

    async def uncertain(self, frame: Frame, step: Step, iteration: str, spec: IntegrationSpec, key: str,
                        last: Event) -> Event | _Pause | None:
        """Handling of a write whose result is uncertain, before any new attempt."""
        addr = (frame.call_id, step.id, iteration)
        if spec.resultado_incerto == "pedir_conferencia":
            return _Pause("conferencia", f"o resultado de {spec.name} é incerto: confira no sistema antes de retomar",
                          klass="resultado_incerto")
        if spec.resultado_incerto != "conferir" or not spec.verificacao:
            return None
        retry = self.journal.last(addr, "retry_requested")
        checked = [e for e in self.journal.at(addr, "uncertain_checked") if e.data.get("after") == last.event_id
                   and (retry is None or (e.event_id or 0) > (retry.event_id or 0))]
        if checked:
            found = checked[-1].data.get("found")
            obs = Observation.from_obj(checked[-1].data["observation"])
        else:
            vspec = self.contracts.integrations[spec.verificacao]
            req = ActionRequest(integration=vspec, inputs={"chave_idempotencia": key}, timeout=float(to_seconds(vspec.prazo)),
                                idempotency_key=f"{key}:conferencia", data_mode=self.run.get("data_mode", "controlado"),
                                actor=self.run_actor(), run_id=self.run_id, call_id=frame.call_id, step_id=step.id,
                                scope=sorted(frame.scope))
            obs = await self.invoke_port(vspec, req)
            found = None
            if obs.result == "ok" and obs.output:
                found = {k: v for k, v in obs.output.items() if v is not None} or None
            self.step_event("uncertain_checked", frame, step, iteration,
                            {"after": last.event_id, "integration": vspec.name, "observation": obs.to_obj(), "found": found})
        if obs.result != "ok":
            return _Pause("conferencia", f"a verificação de {spec.name} não confirmou o resultado",
                          klass="resultado_incerto")
        if found:
            n = int(last.data.get("attempt", 0))
            data = {"attempt": n, "integration": spec.name, "model": False, "verified_by": spec.verificacao,
                    "observation": {"result": "ok", "output": found, "measures": {}}, "verdict": {"approved": True}}
            return self.step_event("attempt_finished", frame, step, iteration, data)
        return None

    def classify(self, spec: IntegrationSpec, done: list[Event]) -> tuple[str, str]:
        kinds = [(e.data.get("verdict", {}).get("error_kind") or e.data["observation"].get("error_kind") or "") for e in done]
        reasons = [e.data.get("verdict", {}).get("reason") or "" for e in done]
        if any(k == "guardrail" for k in kinds):
            return "violacao_de_controle", "rejeição de guardrail depois das tentativas"
        if any(k == "permissao" for k in kinds):
            return "permissao_insuficiente", "o sistema recusou por permissão"
        if kinds and all(k in ("prazo", "indisponivel", "tentativa_perdida", "falha", "") for k in kinds):
            return "transitoria", "tempo esgotado, indisponibilidade ou tentativa perdida"
        if kinds and all(k in spec.erros for k in kinds):
            return "transitoria", "erro declarado pelo contrato"
        if any(k in ("contrato", "pos_condicao") for k in kinds):
            return "resultado_inesperado", "saída fora do contrato ou pós-condição que não vale"
        if kinds and all(k == "nao_declarado" for k in kinds) and len(set(reasons)) == 1:
            return "resultado_inesperado", "erro não declarado pelo contrato, igual em todas as tentativas"
        if any(k == "nao_declarado" for k in kinds):
            return "resultado_inesperado", "erro não declarado pelo contrato"
        return "transitoria", "falha nas tentativas"

    async def exhausted(self, frame: Frame, step: Step, iteration: str, spec: IntegrationSpec, done: list[Event]) -> Flow:
        klass, rule = self.classify(spec, done)
        addr = (frame.call_id, step.id, iteration)
        if not [e for e in self.journal.at(addr, "failure_classified") if (e.event_id or 0) > (done[-1].event_id or 0)]:
            self.step_event("failure_classified", frame, step, iteration,
                            {"class": klass, "rule": rule, "attempts": len(done),
                             "reasons": [e.data.get("verdict", {}).get("reason") for e in done]})
        if klass == "transitoria":
            h = step.on_exhausted or Handling("pause")
            if h.kind == "end":
                return self.finish(frame, step, iteration, {}, EndFlow(h.outcome or ""), extra={"exhausted": True})
            if h.kind == "continue_with":
                writes = self.continue_with(frame, step, h)
                return self.finish(frame, step, iteration, writes, extra={"exhausted": True})
            raise _Pause("esgotado", f"tentativas esgotadas em {spec.name}", klass=klass)
        if klass == "resultado_inesperado":
            if not self.journal.at(addr, "gap_detected"):
                self.step_event("gap_detected", frame, step, iteration, {"class": klass, "rule": rule,
                                                                         "integration": spec.name})
            if self.agency is not None:
                return await self.on_gap(frame, step, iteration, klass, rule, failing={
                    "integration": spec.name, "reasons": [e.data.get("verdict", {}).get("reason") for e in done],
                    "inputs": (self.journal.at(addr, "attempt_started")[-1].data.get("inputs") if self.journal.at(
                        addr, "attempt_started") else {})})
            raise _Pause("lacuna", f"resultado inesperado em {spec.name}: {rule}", klass=klass)
        raise _Pause(klass, f"{rule} em {spec.name}", klass=klass)

    def continue_with(self, frame: Frame, step: Step, h: Handling) -> dict[str, dict[str, Any]]:
        writes = {}
        for name, lit in h.values.items():
            value = self.typed(name, ex.literal_value(lit))
            writes[name] = {"v": value, "m": self.meta_for({"kind": "tratamento", "call": frame.call_id, "step": step.id},
                                                          name, _now_iso(self.decider.now()))}
        return writes

    def pause(self, frame: Frame, step: Step, iteration: str, p: _Pause) -> Flow:
        addr = (frame.call_id, step.id, iteration)
        last_pause = self.journal.last(addr, "step_paused")
        last_retry = self.journal.last(addr, "retry_requested")
        if last_pause is not None and (last_retry is None or (last_retry.event_id or 0) < (last_pause.event_id or 0)):
            return Wait("aguardando_retomada")
        data = {"reason": p.reason, "detail": p.detail, "class": p.klass}
        if p.field:
            data["field"] = p.field
        if p.klass == "permissao_insuficiente":
            data["escalar"] = "gerente"
        self.step_event("step_paused", frame, step, iteration, data)
        return Wait("aguardando_retomada")

    def paused_open(self, frame: Frame, step: Step, iteration: str) -> bool:
        addr = (frame.call_id, step.id, iteration)
        last_pause = self.journal.last(addr, "step_paused")
        if last_pause is None:
            return False
        retries = [e for e in self.journal.call_events(frame.call_id, "retry_requested")
                   if (e.event_id or 0) > (last_pause.event_id or 0) and e.step_id in (None, step.id)]
        if retries and retries[-1].step_id is None:
            self.step_event("retry_requested", frame, step, iteration, dict(retries[-1].data, bound_to=retries[-1].event_id),
                            actor=retries[-1].actor)
        return not retries

    # ======================================================================================
    # agentic nodes
    # ======================================================================================
    async def do_interpret(self, frame: Frame, step: Step, iteration: str) -> Flow:
        if self.paused_open(frame, step, iteration):
            return Wait("aguardando_retomada")
        step.integration = step.integration or AGENTIC_INTEGRATION["interpret"]
        agentic = {"kind": "interpret", "subject": step.subject, "objective": step.objective, "output_type": step.output_type}
        try:
            return await self.external(frame, step, iteration, agentic=agentic, output_type=step.output_type)
        except _Pause as p:
            return self.pause(frame, step, iteration, p)
        except ex.Missing as m:
            return self.pause(frame, step, iteration, _Pause("entrada_ausente", f"valor ausente: {m.path}", klass="entrada_ausente"))

    async def do_assess(self, frame: Frame, step: Step, iteration: str) -> Flow:
        if self.paused_open(frame, step, iteration):
            return Wait("aguardando_retomada")
        step.integration = step.integration or AGENTIC_INTEGRATION["assess"]
        agentic = {"kind": "assess", "subject": step.subject, "objective": step.objective, "criteria": step.criteria,
                   "decisions": step.decisions, "output_type": "Avaliacao"}
        try:
            flow = await self.external(frame, step, iteration, agentic=agentic, output_type="Avaliacao")
        except _Pause as p:
            return self.pause(frame, step, iteration, p)
        return flow

    async def do_plan(self, frame: Frame, step: Step, iteration: str) -> Flow:
        if self.agency is not None:
            return await self.declared_plan(frame, step, iteration)
        if self.agency is None:
            if self.paused_open(frame, step, iteration) or self.journal.last((frame.call_id, step.id, iteration), "step_paused"):
                return Wait("aguardando_retomada")
            return self.pause(frame, step, iteration, _Pause("agencia_indisponivel",
                                                              "planejar precisa do módulo de agência", klass="lacuna"))
        return Wait("aguardando_retomada")

    async def do_diagnose(self, frame: Frame, step: Step, iteration: str) -> Flow:
        if self.agency is not None:
            return await self.declared_diagnose(frame, step, iteration)
        if self.agency is None:
            if self.journal.last((frame.call_id, step.id, iteration), "step_paused"):
                return Wait("aguardando_retomada")
            return self.pause(frame, step, iteration, _Pause("agencia_indisponivel",
                                                              "diagnosticar precisa do módulo de agência", klass="lacuna"))
        return Wait("aguardando_retomada")


    # ======================================================================================
    # emergent agency, authorization and extensions (executor §7, §9)
    # ======================================================================================
    def genuine_gap(self, frame: Frame, step: Step, iteration: str) -> Event | None:
        acts = [e for e in self.journal.call_events(frame.call_id, "gap_diagnosis_requested") if e.step_id in (None, step.id)]
        return acts[-1] if acts else None

    def governing(self, frame: Frame) -> Frame | None:
        """The nearest call on the route whose AOP permits emergent agency. A failure inside an
        extension never starts another one."""
        g: Frame | None = frame
        while g is not None:
            if g.bp.aop.startswith("inst/"):
                return None
            g = g.parent
        f: Frame | None = frame
        while f is not None:
            if f.bp.agency.get("emergent") and f.iteration_of is None:
                return f
            f = f.parent
        return None

    def available(self, frame: Frame) -> list[str]:
        return sorted(frame.state)

    def splices(self, frame: Frame, step: Step, iteration: str, gov: Frame) -> list[dict[str, Any]]:
        out = []
        outcomes = [o for o in gov.bp.outcomes if o != "concluido"]

        def point(f: Frame, s: Step, it: str) -> dict[str, Any]:
            lines = f.revision.text.split("\n")
            return {"ponto": f"{f.call_id}:{s.id}", "call": f.call_id, "step": s.id, "iteration": it, "line": s.line,
                    "text": lines[s.line - 1].strip() if 0 < s.line <= len(lines) else "", "writes": list(s.writes),
                    "desfechos": [o for o in f.bp.outcomes if o != "concluido"],
                    "classes": {o: c for o, c in f.bp.outcomes.items() if o != "concluido"}, "campos": self.available(f),
                    "aop": f.bp.ref}

        if frame is gov:
            out.append(point(frame, step, iteration))
        child = frame
        f = frame.parent
        while f is not None and child is not gov:
            started = self.journal.call_events(child.call_id, "call_started")
            sid = started[0].data.get("step_id") if started else None
            it = started[0].data.get("iteration", "") if started else ""
            if sid and child.iteration_of is None:
                try:
                    s = f.bp.step(sid)
                except KeyError:
                    s = None
                if s is not None and s.kind == "call":
                    out.append(point(f, s, it))
            if f is gov:
                break
            child, f = f, f.parent
        for p in out:
            p["desfechos"] = [o for o in p["desfechos"] if o in outcomes] or p["desfechos"]
        return out

    def gap_context(self, frame: Frame, step: Step, iteration: str, klass: str, rule: str, gov: Frame,
                    failing: dict[str, Any], guidance: str | None) -> Any:
        from types import SimpleNamespace

        lines = frame.revision.text.split("\n")
        fail = dict(failing, aop=frame.bp.ref, call=frame.call_id, step=step.id, line=step.line,
                    text=lines[step.line - 1].strip() if 0 < step.line <= len(lines) else "")
        ag = gov.bp.agency
        return SimpleNamespace(run_id=self.run_id, addr=(frame.call_id, step.id, iteration), klass=klass, rule=rule,
                               failing=fail, governing={"aop": gov.bp.ref, "call": gov.call_id, "domain": gov.bp.domain,
                                                        "invariantes": gov.bp.invariants},
                               splices=self.splices(frame, step, iteration, gov), ceiling=list(ag.get("capabilities", [])),
                               level=ag.get("authorization", ""), budget=dict(ag.get("investigation", {})), guidance=guidance,
                               channel=self.run.get("channel", "processo"), data_mode=self.run.get("data_mode", "controlado"))

    def plan_input_values(self, frame: Frame, step: Step) -> dict[str, dict[str, Any]]:
        """The declared plan node's inputs for this instance, each with its data class; agency sends a model
        only the classes its resource accepts."""
        out: dict[str, dict[str, Any]] = {}
        for name, expr in step.args.items():
            parts = str(expr).split(".")
            if not re.fullmatch(r"[a-z_][\w.]*", str(expr)) or parts[0] not in self.vocab.fields:
                continue
            try:
                value = self.eval(frame, expr, self.fields_of(step))
            except Exception:
                continue
            out[name] = {"v": value, "classe": self.vocab.path_class(parts)}
        return out

    def extension_at(self, addr: tuple[Any, ...]) -> Event | None:
        evs = [e for e in self.journal.of_type("extension_applied")
               if (e.call_id, e.step_id, e.iteration) == tuple(addr)]
        return evs[-1] if evs else None

    def latest_plan(self, addr: tuple[Any, ...]) -> Event | None:
        compiled, failed = history.plan_revisions(self.journal.at(addr, *history.PLAN_RESULTS))
        return compiled or failed

    def pending_plan_revision(self, opened: Event, gap: tuple[Any, ...]) -> Event | None:
        # The request was consumed when compilation began. A request submitted while the
        # model was working is still pending if that attempt failed.
        failed_starts = history.failed_plan_requests(self.journal.at(gap, "plan_requested", "agency_no_plan"))
        cutoff = max([opened.event_id or 0, *(event_id or 0 for event_id in failed_starts)])
        return next((e for e in reversed(self.journal.call_events(opened.call_id or "", "plan_revision_requested"))
                     if (e.event_id or 0) > cutoff and (e.address == opened.address or e.step_id is None)), None)

    def authorization_verdict(self, splice: tuple[Any, ...], opened: Event, level: dict[str, Any], revision: int) -> str:
        """pendente | autorizado | recusado. Records refused acts with their reason."""
        acts = [e for e in self.journal.call_events(splice[0], "authorization_granted", "authorization_refused")
                if (e.event_id or 0) > (opened.event_id or 0) and e.step_id in (None, splice[1])]
        checked = {e.data.get("ato") for e in self.journal.at(splice, "authorization_rejected")}
        roles, mode = list(level.get("roles", [])), level.get("mode", "any")
        granted: dict[str, str] = {}  # role -> user
        users: set[str] = set()
        for act in acts:
            actor = Actor.from_obj(act.actor) or EXECUTOR
            problem = None
            if act.data.get("revisao") not in (None, revision):
                problem = f"a autorização cita a revisão {act.data.get('revisao')}; a pendente é a {revision}"
            elif actor.role not in roles:
                problem = f"a alçada pede {' + '.join(roles) if mode == 'all' else ', '.join(roles)}; o papel ativo é {actor.role}"
            elif act.type == "authorization_granted" and actor.user in users:
                problem = "a mesma pessoa não autoriza duas vezes"
            elif act.type == "authorization_granted" and actor.role in granted:
                problem = f"o papel {actor.role} já autorizou"
            if problem:
                if act.event_id not in checked:
                    self.emit(Event("authorization_rejected", call_id=splice[0], step_id=splice[1], iteration=splice[2],
                                    actor=act.actor, data={"ato": act.event_id, "reason": problem}))
                continue
            if act.type == "authorization_refused":
                return "recusado"
            granted[actor.role or ""] = actor.user or ""
            users.add(actor.user or "")
            if mode == "any" or set(roles) <= set(granted):
                return "autorizado"
        return "pendente"

    def request_authorization(self, splice: tuple[Any, ...], plan: dict[str, Any], gap: tuple[Any, ...],
                              level_name: str, level: dict[str, Any], kind: str, timeout: str | None = None) -> None:
        self.emit(Event("authorization_requested", call_id=splice[0], step_id=splice[1], iteration=splice[2],
                        line=(plan.get("ponto") or {}).get("linha"), conversation_id=self.run.get("conversation_id"),
                        data={"alcada": level_name, "roles": level.get("roles", []), "mode": level.get("mode", "any"),
                              "revisao": plan.get("revisao"), "revision_id": plan.get("revision_id"), "aop": plan.get("aop"),
                              "gap": list(gap), "kind": kind, "timeout": timeout,
                              "until": history.deadline(Event("x", at=_now_iso(self.decider.now())), timeout)}))

    async def on_gap(self, frame: Frame, step: Step, iteration: str, klass: str, rule: str, *, failing: dict[str, Any],
                     guidance: str | None = None) -> Flow:
        addr = (frame.call_id, step.id, iteration)
        gov = self.governing(frame)
        if gov is None or self.run.get("channel") == "conversa":
            raise _Pause("lacuna", f"{rule}; a política de agência não permite um caminho emergente", klass=klass)
        ctx = self.gap_context(frame, step, iteration, klass, rule, gov, failing, guidance)
        level_name = gov.bp.agency.get("authorization", "")
        level = gov.bp.alcadas.get(level_name, {"roles": ["operador"], "mode": "any"})
        plan = self.latest_plan(addr)
        genuine_wait = Wait("aguardando_resposta" if step.kind == "interrupt" else "aguardando_retomada")
        if plan is None:
            result = await self.agency.emergent(self, ctx)
            plan = self.latest_plan(addr)
            if not result.get("ok"):
                if klass == "lacuna_genuina":
                    return genuine_wait  # the call keeps waiting as it was; the diagnosis is on record
                raise _Pause("lacuna", f"sem plano que caiba no teto: {result.get('erros', '')[:300]}", klass=klass)
            if klass == "lacuna_genuina":
                for t in ("step_paused", "interrupt_opened"):
                    if self.journal.last(addr, t) is not None and not self.journal.at(addr, "item_superseded"):
                        self.step_event("item_superseded", frame, step, iteration, {"by": "agencia", "item": t})
            sp = result["ponto"]
            self.request_authorization((sp["call"], sp["step"], sp["iteration"]), result, addr, level_name, level, "extensao")
            return Wait("aguardando_autorizacao")
        if plan.type == "agency_no_plan":
            if klass == "lacuna_genuina":
                return genuine_wait
            raise _Pause("lacuna", "sem plano que caiba no teto", klass=klass)
        data = plan.data
        splice = (data["ponto"]["call"], data["ponto"]["step"], data["ponto"]["iteration"])
        ext = self.extension_at(splice)
        if ext is None:
            opened = self.journal.last(splice, "authorization_requested")
            closed = self.journal.last(splice, "authorization_closed")
            if closed is not None and opened is not None and (closed.event_id or 0) > (opened.event_id or 0):
                if closed.data.get("result") == "recusado":
                    raise _Pause("lacuna", "o plano foi recusado; a chamada aguarda a operação", klass=klass)
            else:
                assert opened is not None
                change = self.pending_plan_revision(opened, addr)
                if change:
                    result = await self.agency.revise(self, ctx, str(change.data.get("pedido", "")), data)
                    if result.get("ok"):
                        sp = result["ponto"]
                        self.request_authorization((sp["call"], sp["step"], sp["iteration"]), result, addr, level_name, level,
                                                   "extensao")
                    return Wait("aguardando_autorizacao")
                verdict = self.authorization_verdict(splice, opened, level, int(data.get("revisao", 1)))
                if verdict == "pendente":
                    return Wait("aguardando_autorizacao")
                self.emit(Event("authorization_closed", call_id=splice[0], step_id=splice[1], iteration=splice[2],
                                data={"result": verdict, "revisao": data.get("revisao"), "revision_id": data.get("revision_id")}))
                if verdict == "recusado":
                    raise _Pause("lacuna", "o plano foi recusado; a chamada aguarda a operação", klass=klass)
                ext = self.emit(Event("extension_applied", call_id=splice[0], step_id=splice[1], iteration=splice[2],
                                      revision_id=data.get("revision_id"), line=(data.get("ponto") or {}).get("linha"),
                                      data={"aop": data.get("aop"), "revision_id": data.get("revision_id"),
                                            "revisao": data.get("revisao"), "gap": list(addr),
                                            "replaces": "step" if splice == addr else "call",
                                            "diagnostico": data.get("diagnostico"), "kind": "extensao"}))
        if splice == addr:
            return await self.run_extension(frame, step, iteration, ext)
        return self.finish(frame, step, iteration, {}, EndFlow("substituido"), extra={"substituido_por": ext.data.get("aop")})

    async def run_extension(self, frame: Frame, step: Step, iteration: str, ext: Event) -> Flow:
        rev = self.revision(ext.data["revision_id"])
        bp = rev.blueprint
        key = (frame.call_id, step.id, iteration, -1)
        child_id = self.journal.children.get(key)
        if child_id is None:
            inputs = {}
            for name in bp.inputs:
                if name == "diagnostico":
                    inputs[name] = {"v": ext.data.get("diagnostico") or {}, "m": self.meta_for(
                        {"kind": "agencia", "event": ext.event_id}, name, ext.at)}
                elif ext.data.get("kind") == "plano" and name in step.args:
                    value = self.eval(frame, step.args[name], self.fields_of(step))
                    root = step.args[name].split(".", 1)[0]
                    meta = frame.state[root]["m"] if root in frame.state else {}
                    inputs[name] = {"v": value, "m": meta}
                elif name in frame.state:
                    inputs[name] = frame.state[name]
                else:
                    raise RunFailure(f"a extensão lê {name}, ausente em {frame.call_id}")
            missing = [r for r in bp.resource_names if r not in frame.scope]
            if missing:
                raise RunFailure(f"escopo: a extensão usa {', '.join(missing)}, fora do escopo de {frame.bp.ref}")
            child_id = self.trail.new_call(self.run_id, {"aop": bp.aop, "version": bp.version, "revision_id": rev.revision_id,
                                                         "parent_call": frame.call_id, "step_id": step.id,
                                                         "iteration": iteration, "item": -1})
            self.emit(Event("call_started", call_id=child_id, revision_id=rev.revision_id,
                            conversation_id=self.run.get("conversation_id"),
                            data={"aop": bp.aop, "version": bp.version, "parent_call": frame.call_id, "step_id": step.id,
                                  "iteration": iteration, "item": -1, "inputs": inputs, "route": frame.route + [bp.ref],
                                  "guardrails": frame.guardrails, "extension": True}))
        started = self.journal.call_events(child_id, "call_started")[0]
        child = Frame(call_id=child_id, revision=rev, steps=bp.body, state=copy.deepcopy(started.data["inputs"]),
                      scope=set(bp.resource_names), guardrails=list(started.data.get("guardrails", [])),
                      route=list(started.data.get("route", [])), parent=frame)
        result = await self.run_call(child)
        if isinstance(result, Wait):
            return result
        if result.outcome != "concluido":
            return self.finish(frame, step, iteration, {}, EndFlow(result.outcome), extra={"extension": bp.ref})
        targets = list(step.returns or step.writes) if step.kind == "plan" else list(step.writes)
        writes = {}
        for target in targets:
            if target in result.outputs:
                val = result.outputs[target]
                writes[target] = {"v": val["v"], "m": dict(val["m"], origin={"kind": "extensao", "call": child_id})}
        return self.finish(frame, step, iteration, writes, extra={"extension": bp.ref})

    async def declared_plan(self, frame: Frame, step: Step, iteration: str) -> Flow:
        from types import SimpleNamespace

        addr = (frame.call_id, step.id, iteration)
        level = frame.bp.alcadas.get(step.authorization or "", {"roles": ["operador"], "mode": "any"})
        caps = list(step.capabilities)
        ctx = SimpleNamespace(run_id=self.run_id, addr=addr, klass="planejar", rule="nó declarado",
                              valores=self.plan_input_values(frame, step),
                              failing={"objetivo": step.objective}, governing={"aop": frame.bp.ref, "call": frame.call_id,
                                                                               "domain": frame.bp.domain,
                                                                               "invariantes": frame.bp.invariants},
                              splices=[{"ponto": f"{frame.call_id}:{step.id}", "call": frame.call_id, "step": step.id,
                                        "iteration": iteration, "line": step.line, "text": "", "writes": list(step.returns),
                                        "desfechos": [], "campos": list(step.args), "aop": frame.bp.ref}],
                              ceiling=caps, level=step.authorization or "", budget={}, guidance=None,
                              channel=self.run.get("channel", "processo"), data_mode=self.run.get("data_mode", "controlado"))
        ext = self.extension_at(addr)
        if ext is not None:
            return await self.run_extension(frame, step, iteration, ext)
        plan = self.latest_plan(addr)
        if plan is None:
            result = await self.agency.plan_node(self, ctx, step)
            if not result.get("ok"):
                return self.pause(frame, step, iteration, _Pause("lacuna", "nenhum plano cabe nas capacidades declaradas",
                                                                 klass="lacuna"))
            self.request_authorization(addr, result, addr, step.authorization or "", level, "plano", step.timeout)
            return Wait("aguardando_autorizacao")
        if plan.type == "agency_no_plan":
            return self.pause(frame, step, iteration, _Pause("lacuna", "nenhum plano cabe nas capacidades declaradas",
                                                             klass="lacuna"))
        data = plan.data
        opened = self.journal.last(addr, "authorization_requested")
        assert opened is not None
        closed = self.journal.last(addr, "authorization_closed")
        verdict = closed.data["result"] if closed is not None and (closed.event_id or 0) > (opened.event_id or 0) else None
        if verdict is None:
            change = self.pending_plan_revision(opened, addr)
            if change:
                result = await self.agency.plan_node(self, ctx, step, request=str(change.data.get("pedido", "")), previous=data)
                if result.get("ok"):
                    self.request_authorization(addr, result, addr, step.authorization or "", level, "plano", step.timeout)
                return Wait("aguardando_autorizacao")
            verdict = self.authorization_verdict(addr, opened, level, int(data.get("revisao", 1)))
            if verdict == "pendente" and self.decider.deadline_passed(addr, opened, step.timeout):
                verdict = "expirado"
            if verdict == "pendente":
                return Wait("aguardando_autorizacao")
            self.emit(Event("authorization_closed", call_id=frame.call_id, step_id=step.id, iteration=iteration,
                            data={"result": verdict, "revisao": data.get("revisao"), "revision_id": data.get("revision_id")}))
        if verdict == "autorizado":
            ext = self.emit(Event("extension_applied", call_id=frame.call_id, step_id=step.id, iteration=iteration,
                                  revision_id=data.get("revision_id"),
                                  data={"aop": data.get("aop"), "revision_id": data.get("revision_id"),
                                        "revisao": data.get("revisao"), "gap": list(addr), "replaces": "step",
                                        "kind": "plano"}))
            return await self.run_extension(frame, step, iteration, ext)
        h = step.on_rejected if verdict == "recusado" else step.on_timeout
        if h is None or h.kind == "pause":
            return self.pause(frame, step, iteration, _Pause("plano", f"plano {verdict}", klass="lacuna"))
        if h.kind == "end":
            return self.finish(frame, step, iteration, {}, EndFlow(h.outcome or ""), extra={"plan": verdict})
        return self.finish(frame, step, iteration, self.continue_with(frame, step, h), extra={"plan": verdict})

    async def declared_diagnose(self, frame: Frame, step: Step, iteration: str) -> Flow:
        from types import SimpleNamespace

        addr = (frame.call_id, step.id, iteration)
        done = self.journal.last(addr, "diagnosis_finished")
        if done is None:
            ctx = SimpleNamespace(run_id=self.run_id, addr=addr, klass="diagnosticar", rule="nó declarado",
                                  failing={"objetivo": step.objective}, governing={"aop": frame.bp.ref, "call": frame.call_id,
                                                                                   "domain": frame.bp.domain},
                                  splices=[], ceiling=list(step.sources), level="", budget=dict(step.budget),
                                  guidance=None, channel=self.run.get("channel", "processo"),
                                  data_mode=self.run.get("data_mode", "controlado"))
            await self.agency.diagnose_node(self, ctx, step)
            done = self.journal.last(addr, "diagnosis_finished")
        assert done is not None
        target = step.writes[0]
        value = self.typed(target, done.data["diagnostico"])
        return self.finish(frame, step, iteration, {target: {"v": value, "m": self.meta_for(
            {"kind": "agencia", "event": done.event_id}, target, done.at)}})

    # ======================================================================================
    # control flow
    # ======================================================================================
    async def do_if(self, frame: Frame, step: Step, iteration: str) -> Flow:
        addr = (frame.call_id, step.id, iteration)
        before = self.snapshot(frame)
        taken = self.journal.last(addr, "branch_taken")
        if taken is None or self.decider.replaying():
            idx = None
            values = {}
            for i, b in enumerate(step.branches):
                if b.when == "otherwise":
                    idx = i
                    break
                try:
                    ok = ex.truth(self.eval(frame, b.when, set(b.reads)))
                except ex.Missing as m:
                    return self.pause(frame, step, iteration, _Pause("entrada_ausente", f"valor ausente: {m.path}",
                                                                     klass="entrada_ausente"))
                values[b.when] = ok
                if ok:
                    idx = i
                    break
            if taken is None:
                self.step_event("branch_taken", frame, step, iteration, {"branch": idx, "conditions": values})
            elif taken.data.get("branch") != idx:
                self.step_event("divergence", frame, step, iteration, {"recorded": taken.data.get("branch"), "recomputed": idx})
                idx = taken.data.get("branch")
        else:
            idx = taken.data.get("branch")
        if idx is None:
            return self.finish(frame, step, iteration, {})
        flow = await self.block(frame, step.branches[idx].body, iteration)
        if isinstance(flow, Wait):
            return flow
        return self.finish(frame, step, iteration, self.delta(frame, before), flow)

    async def do_switch(self, frame: Frame, step: Step, iteration: str) -> Flow:
        addr = (frame.call_id, step.id, iteration)
        before = self.snapshot(frame)
        taken = self.journal.last(addr, "branch_taken")
        try:
            value = self.eval(frame, step.by or "", set(step.reads))
        except ex.Missing as m:
            return self.pause(frame, step, iteration, _Pause("entrada_ausente", f"valor ausente: {m.path}", klass="entrada_ausente"))
        idx = len(step.branches) - 1
        case = None
        for i, b in enumerate(step.branches):
            if b.when == "otherwise":
                continue
            for v in b.when:
                lit = ex.literal_value(v)
                if jsonutil.normalized(lit) == jsonutil.normalized(value):
                    idx, case = i, v
                    break
            if case is not None:
                break
        if taken is None:
            self.step_event("branch_taken", frame, step, iteration,
                            {"branch": idx, "expr": step.by, "value": value, "case": case})
        elif taken.data.get("branch") != idx:
            if self.decider.replaying():
                self.step_event("divergence", frame, step, iteration, {"recorded": taken.data.get("branch"), "recomputed": idx})
            idx = taken.data.get("branch")
        flow = await self.block(frame, step.branches[idx].body, iteration)
        if isinstance(flow, Wait):
            return flow
        return self.finish(frame, step, iteration, self.delta(frame, before), flow)

    async def do_loop(self, frame: Frame, step: Step, iteration: str) -> Flow:
        before = self.snapshot(frame)
        n_max = step.max_iterations or 0
        for n in range(1, n_max + 1):
            it = f"{iteration}.{n}" if iteration else str(n)
            flow = await self.block(frame, step.body, it)
            if flow is not CONTINUE:
                if isinstance(flow, Wait):
                    return flow
                return self.finish(frame, step, iteration, self.delta(frame, before), flow)
            try:
                if ex.truth(self.eval(frame, step.until or "falso", set(step.reads))):
                    return self.finish(frame, step, iteration, self.delta(frame, before), extra={"iterations": n})
            except ex.Missing as m:
                return self.pause(frame, step, iteration, _Pause("entrada_ausente", f"valor ausente: {m.path}",
                                                                 klass="entrada_ausente"))
        h = step.on_exhausted or Handling("pause")
        if h.kind == "end":
            return self.finish(frame, step, iteration, self.delta(frame, before), EndFlow(h.outcome or ""),
                               extra={"exhausted": True})
        if h.kind == "continue_with":
            frame.state.update(self.continue_with(frame, step, h))
            return self.finish(frame, step, iteration, self.delta(frame, before), extra={"exhausted": True})
        return self.pause(frame, step, iteration, _Pause("esgotado", f"laço atingiu {n_max} repetições", klass="transitoria"))

    async def do_foreach(self, frame: Frame, step: Step, iteration: str) -> Flow:
        try:
            source = self.eval(frame, step.source or "", set(step.reads))
        except ex.Missing as m:
            return self.pause(frame, step, iteration, _Pause("entrada_ausente", f"valor ausente: {m.path}", klass="entrada_ausente"))
        items = list(source or [])[: step.max_items or 0]
        item_meta = None
        src_root = (step.source or "").split(".", 1)[0]
        if src_root in frame.state:
            item_meta = frame.state[src_root]["m"]
        children: list[Frame] = []
        for i, item in enumerate(items):
            key = (frame.call_id, step.id, iteration, i)
            child_id = self.journal.children.get(key)
            state = copy.deepcopy(frame.state)
            meta = dict(item_meta or {}, origin={"kind": "item", "call": frame.call_id, "step": step.id, "index": i})
            state[step.item or ""] = {"v": item, "m": meta}
            if child_id is None:
                child_id = self.trail.new_call(self.run_id, {"aop": frame.bp.aop, "version": frame.bp.version,
                                                             "revision_id": frame.revision.revision_id,
                                                             "parent_call": frame.call_id, "step_id": step.id,
                                                             "iteration": iteration, "item": i})
                self.emit(Event("call_started", call_id=child_id, revision_id=frame.revision.revision_id,
                                conversation_id=self.run.get("conversation_id"),
                                data={"aop": frame.bp.aop, "version": frame.bp.version, "parent_call": frame.call_id,
                                      "step_id": step.id, "iteration": iteration, "item": i,
                                      "inputs": {step.item: state[step.item or ""]}, "route": frame.route + [f"{step.id}[{i}]"],
                                      "guardrails": frame.guardrails}))
            children.append(Frame(call_id=child_id, revision=frame.revision, steps=step.body, state=state,
                                  scope=frame.scope, guardrails=frame.guardrails, route=frame.route, parent=frame,
                                  iteration_of=step, item_index=i))
        single_step = self.by_instruction()
        if step.parallel and not self.decider.replaying() and not single_step:
            results = await self.parallel(children, step.parallel)
        else:
            results = []
            for child in children:
                result = await self.run_call(child)
                if single_step and isinstance(result, Wait):
                    return result
                results.append(result)
        if any(isinstance(r, Wait) for r in results):
            return Wait("aguardando")
        collected = []
        partial = False
        for child, r in zip(children, results, strict=True):
            assert isinstance(r, Ended)
            if r.outcome != "concluido":
                collected.append({"desfecho": r.outcome})
                continue
            val = r.outputs.get(step.collect or "")
            if val is None:
                collected.append({"desfecho": "sem_valor"})
                continue
            partial = partial or bool(val["m"].get("partial"))
            collected.append(val["v"])
        target = step.writes[0]
        value = self.typed(target, collected)
        meta = self.meta_for({"kind": "passo", "call": frame.call_id, "step": step.id}, target,
                             _now_iso(self.decider.now()) if not self.decider.replaying() else None, partial)
        return self.finish(frame, step, iteration, {target: {"v": value, "m": meta}})

    async def parallel(self, children: list[Frame], k: int) -> list[Ended | Wait]:
        sem = asyncio.Semaphore(k)
        results: list[Ended | Wait | None] = [None] * len(children)
        pending_acts = asyncio.Event()

        async def run(i: int) -> None:
            async with sem:
                results[i] = await self.run_call(children[i])

        tasks = [asyncio.create_task(run(i)) for i in range(len(children))]

        async def poll() -> None:
            # while iterations work, pick up acts from other terminals for waiting iterations
            while not all(t.done() for t in tasks):
                await asyncio.sleep(self.poll_interval)
                new = self.refresh()
                if any(e.type in _ACT_TYPES for e in new):
                    pending_acts.set()
                    for i, r in enumerate(results):
                        if isinstance(r, Wait) and tasks[i].done():
                            results[i] = None
                            tasks[i] = asyncio.create_task(run(i))

        poller = asyncio.create_task(poll())
        try:
            while True:
                await asyncio.gather(*tasks)
                if all(t.done() for t in tasks):
                    break
        except Exception:
            for t in tasks:
                t.cancel()
            raise
        finally:
            poller.cancel()
        return [r if r is not None else Wait("aguardando") for r in results]

    # ======================================================================================
    # people
    # ======================================================================================
    def authorized(self, frame: Frame, step: Step, actor: Actor) -> str | None:
        """Why an actor may not answer this interrupt, or None."""
        level = frame.bp.alcadas.get(step.alcada or "") if step.alcada else None
        run_actor = Actor.from_obj(self.run.get("actor"))
        if step.to == "requester":
            if actor.kind == "cliente" and run_actor and run_actor.kind == "cliente":
                return None if actor.customer == run_actor.customer else "só o solicitante responde"
            if run_actor and actor.user == run_actor.user:
                return None
            return "só o solicitante responde"
        if level:
            if actor.role in level["roles"]:
                return None
            return f"a alçada {step.alcada} pede {', '.join(level['roles'])}; o papel ativo é {actor.role}"
        if step.to == "attendant":
            return None if actor.role == "atendente" else "só o atendente responde"
        role = (step.to or "").replace("role:", "")
        return None if actor.role == role else f"a pergunta é para {role}; o papel ativo é {actor.role}"

    async def do_interrupt(self, frame: Frame, step: Step, iteration: str) -> Flow:
        addr = (frame.call_id, step.id, iteration)
        opened = self.journal.last(addr, "interrupt_opened")
        if opened is None:
            try:
                shown = {f: self.eval(frame, f, self.fields_of(step)) for f in step.show}
                choices = self.eval(frame, step.choose_from, self.fields_of(step)) if step.choose_from else None
            except ex.Missing as m:
                return self.pause(frame, step, iteration, _Pause("entrada_ausente", f"valor ausente: {m.path}",
                                                                 klass="entrada_ausente"))
            level = frame.bp.alcadas.get(step.alcada or "") if step.alcada else None
            opened = self.step_event("interrupt_opened", frame, step, iteration, {
                "to": step.to, "question": step.question, "show": shown, "fields": step.fields,
                "entradas": step.id.endswith(DEFERRED_SUFFIX),
                "types": {f: str(self.vocab.fields[f].tipo) for f in step.fields if f in self.vocab.fields},
                "choices": choices, "alcada": step.alcada, "roles": level["roles"] if level else [],
                "timeout": step.timeout, "until": history.deadline(Event("x", at=_now_iso(self.decider.now())), step.timeout)})
        verdicts = {e.data.get("answer"): e for e in self.journal.at(addr, "answer_accepted", "answer_rejected")}
        answers = [e for e in self.journal.call_events(frame.call_id, "answer_submitted")
                   if (e.event_id or 0) > (opened.event_id or 0) and e.step_id in (None, step.id)]
        for ans in answers:
            if ans.event_id in verdicts:
                if verdicts[ans.event_id].type == "answer_accepted":
                    return self.accept_answer(frame, step, iteration, ans)
                continue
            actor = Actor.from_obj(ans.actor) or EXECUTOR
            problem = self.authorized(frame, step, actor)
            if problem is None and ans.data.get("aberto") not in (None, history.opening_ref(self.journal.events, opened)):
                problem = "a resposta cita outro item: este foi substituído"
            values = dict(ans.data.get("values") or {})
            if problem is None:
                problem = self.answer_problem(step, values, opened.data.get("choices"))
            if problem:
                self.step_event("answer_rejected", frame, step, iteration, {"answer": ans.event_id, "reason": problem},
                                actor=ans.actor)
                continue
            self.step_event("answer_accepted", frame, step, iteration, {"answer": ans.event_id}, actor=ans.actor)
            return self.accept_answer(frame, step, iteration, ans)
        expired = self.journal.last(addr, "interrupt_expired")
        if expired is None and self.decider.deadline_passed(addr, opened, step.timeout):
            expired = self.step_event("interrupt_expired", frame, step, iteration,
                                      {"handling": step.on_timeout.to_obj() if step.on_timeout else "pause"})
        if expired is not None:
            return self.apply_timeout(frame, step, iteration, step.on_timeout)
        genuine = self.genuine_gap(frame, step, iteration)
        if genuine is not None:
            return await self.on_gap(frame, step, iteration, "lacuna_genuina", "pedido do operador",
                                     guidance=genuine.data.get("orientacao"), failing={"integration": None, "reasons": [],
                                                                                       "inputs": {}, "question": step.question})
        return Wait("aguardando_resposta")

    def answer_problem(self, step: Step, values: dict[str, Any], choices: Any) -> str | None:
        missing = [f for f in step.fields if f not in values]
        if missing:
            return f"faltam campos: {', '.join(missing)}"
        extra = [f for f in values if f not in step.fields]
        if extra:
            return f"campos que a pergunta não pede: {', '.join(extra)}"
        for f in step.fields:
            try:
                values[f] = self.typed(f, values[f])
            except ContractError as exc:
                return str(exc)
        if step.choose_from:
            chosen = values[step.fields[0]]
            if not any(jsonutil.normalized(chosen) == jsonutil.normalized(c) for c in (choices or [])):
                return "a escolha precisa ser um dos itens mostrados"
        return None

    def accept_answer(self, frame: Frame, step: Step, iteration: str, ans: Event) -> Flow:
        values = dict(ans.data.get("values") or {})
        writes = {}
        for f in step.fields:
            value = self.typed(f, values[f])
            if step.choose_from:
                choices = self.journal.last((frame.call_id, step.id, iteration), "interrupt_opened").data.get("choices") or []
                for c in choices:
                    if jsonutil.normalized(value) == jsonutil.normalized(self.typed(f, c)):
                        value = self.typed(f, c)
            writes[f] = {"v": value, "m": self.meta_for({"kind": "pessoa", "actor": ans.actor, "event": ans.event_id}, f, ans.at)}
        return self.finish(frame, step, iteration, writes, extra={"answer": ans.event_id})

    def apply_timeout(self, frame: Frame, step: Step, iteration: str, h: Handling | None) -> Flow:
        if h is None or h.kind == "pause":
            return self.pause(frame, step, iteration, _Pause("prazo_vencido", "o prazo venceu sem resposta", klass="entrada_ausente"))
        if h.kind == "end":
            return self.finish(frame, step, iteration, {}, EndFlow(h.outcome or ""), extra={"expired": True})
        return self.finish(frame, step, iteration, self.continue_with(frame, step, h), extra={"expired": True})

    def is_quote(self, frame: Frame, name: str) -> bool:
        entry = frame.state.get(name)
        # A validity-bearing record with its own expiry uses the source's clock.
        return bool(entry and self.vocab.validity_of(name) and isinstance(entry["v"], dict)
                    and "valida_ate" in entry["v"])

    def shown_quotes(self, frame: Frame, step: Step) -> set[str]:
        return {path.split(".")[0] for path in step.show if self.is_quote(frame, path.split(".")[0])}

    async def check_quote(self, frame: Frame, step: Step, iteration: str, name: str, phase: str, opening: str) -> bool:
        addr = (frame.call_id, step.id, iteration)
        checks = [e for e in self.journal.at(addr, "value_refreshed")
                  if e.data.get("field") == name and e.data.get("confirmation_check")]
        for event in reversed(checks):
            if event.data.get("new") is not None:
                frame.state[name] = event.data["new"]
                break
        count = self.decider.confirmation_checks(addr, phase, opening, name)
        previous = [e for e in checks if e.data["confirmation_check"] == phase and e.data["opening"] == opening]
        if self.decider.replaying():
            count -= len(previous)
        available = checks[-1].data["new"] is not None if checks else True
        for _ in range(count):
            old = frame.state[name]
            producer = old["m"].get("origin", {}).get("step")
            key = f"{self.run_id}:{frame.call_id}:{step.id}:{iteration}:termos:{phase}:{opening}:{name}"
            refreshed = None
            if producer and old["m"]["origin"].get("read"):
                with suppress(ContractError):
                    refreshed = await self.refresh_value(frame, step, iteration, name, producer, key=key)
            new, obs = refreshed if refreshed is not None else (None, None)
            if new is not None and obs is not None:
                try:
                    if datetime.fromisoformat(str(new["v"]["valida_ate"])) <= datetime.fromisoformat(obs.observed_at or ""):
                        new = None
                except (KeyError, ValueError, TypeError):
                    new = None
            self.step_event("value_refreshed", frame, step, iteration,
                            {"field": name, "old": old, "new": new, "producer": producer,
                             "observation": obs.to_obj() if obs else {"result": "falha"},
                             "confirmation_check": phase, "opening": opening, "key": key})
            available = new is not None
            if new is not None:
                frame.state[name] = new
        return available

    async def present_confirmation(
        self, frame: Frame, step: Step, iteration: str, status: history.Confirmation, phase: str
    ) -> Event:
        addr = (frame.call_id, step.id, iteration)
        opened = status.opening
        if opened is not None and status.invalidated is not None:
            return self.step_event(history.CONFIRMATION_REQUEST, frame, step, iteration, status.invalidated.data["replacement"])
        opening = history.opening_ref(self.journal.events, opened) if opened is not None else ""
        names = self.shown_quotes(frame, step)
        available = True
        for name in sorted(names):
            available = await self.check_quote(frame, step, iteration, name, phase, opening) and available
        shown = {f: self.eval(frame, f, self.fields_of(step)) for f in step.show} if available else {}
        quotes = {name: {key: frame.state[name]["v"].get(key) for key in ("id", "valida_ate")} for name in sorted(names)}
        presentation = {
            "show": shown, "authenticate": step.authenticate, "timeout": step.timeout,
            "until": history.deadline(Event("x", at=_now_iso(self.decider.now())), step.timeout),
            "aberto": f"{frame.call_id}:{step.id}:{iteration}#{len(self.journal.at(addr, history.CONFIRMATION_REQUEST)) + 1}",
            **({"quotes": quotes, "terms_available": available} if names else {}),
        }
        if opened is not None:
            previous = opened.data["show"]
            changed = [path for path in step.show
                       if jsonutil.normalized(shown.get(path)) != jsonutil.normalized(previous.get(path))]
            changed_quotes = [name for name in sorted(names)
                              if (opened.data.get("quotes") or {}).get(name) != quotes[name]]
            if not changed and not changed_quotes and opened.data.get("terms_available", True) == available:
                return opened
            self.step_event(history.CONFIRMATION_INVALIDATION, frame, step, iteration,
                            {"aberto": opening, "fields": changed, "quotes": changed_quotes,
                             "available": available, "replacement": presentation})
        return self.step_event(history.CONFIRMATION_REQUEST, frame, step, iteration, presentation)

    async def confirm_before_write(self, frame: Frame, iteration: str, quotes: set[str]) -> Flow:
        openings = [e for e in self.journal.call_events(frame.call_id, history.CONFIRMATION_REQUEST)
                    if e.iteration == iteration and quotes <= (e.data.get("quotes") or {}).keys()]
        if not openings:
            raise _Pause("confirmacao", "a escrita exige a confirmação dos termos da cotação", klass="violacao_de_controle")
        opened = openings[-1]
        status = history.confirmation(self.journal.at(opened.address, *history.CONFIRMATION_EVENTS))
        confirmed = status.closed
        if status.opening is not opened or confirmed is None or confirmed.data.get("result") != "confirmado":
            raise _Pause("confirmacao", "a escrita exige uma confirmação vigente", klass="violacao_de_controle")
        confirmation = frame.bp.step(opened.step_id or "")
        current = await self.present_confirmation(frame, confirmation, iteration, status, "write")
        if current is not opened:
            return Wait("aguardando_confirmacao")
        return CONTINUE

    def presented(self, opening: str, act: Event) -> bool:
        started = self.journal.of_type("run_started")[0]
        received, required = confirmation_delivery(self.journal.events, opening, through=act.at or "")
        if not required:
            return not (started.data.get("admission") or {}).get("apresentacao")
        return received is not None and act.data.get("apresentacao") == received

    async def do_confirm(self, frame: Frame, step: Step, iteration: str) -> Flow:
        addr = (frame.call_id, step.id, iteration)
        status = history.confirmation(self.journal.at(addr, *history.CONFIRMATION_EVENTS))
        opened, closed = status.opening, status.closed
        if closed is not None:
            return self.close_confirmation(frame, step, iteration, closed.data["result"])
        if opened is None or status.invalidated is not None or (self.shown_quotes(frame, step) and (
                self.decider.replaying() or not self.decider.deadline_passed(addr, opened, step.timeout))):
            try:
                opened = await self.present_confirmation(frame, step, iteration, status, "pending")
            except ex.Missing as m:
                return self.pause(frame, step, iteration, _Pause("entrada_ausente", f"valor ausente: {m.path}",
                                                                 klass="entrada_ausente"))
        assert opened is not None
        acts = [e for e in self.journal.call_events(frame.call_id, "confirmation_given", "confirmation_refused")
                if (e.event_id or 0) > (opened.event_id or 0) and e.step_id in (None, step.id)
                and (e.iteration or "") == iteration]
        opening = history.opening_ref(self.journal.events, opened)
        rejected = {e.data.get("act") for e in self.journal.at(addr, "confirmation_rejected")}
        expired = self.decider.deadline_passed(addr, opened, step.timeout)
        for act in acts:
            if act.event_id in rejected:
                continue
            if act.data.get("aberto") != opening:
                self.step_event("confirmation_rejected", frame, step, iteration,
                                {"act": act.event_id, "reason": "a confirmação cita outra apresentação"}, actor=act.actor)
                continue
            actor = Actor.from_obj(act.actor) or EXECUTOR
            run_actor = Actor.from_obj(self.run.get("actor"))
            is_requester = bool(run_actor and ((actor.kind == "cliente" and actor.customer == run_actor.customer)
                                               or (actor.kind == "usuario" and actor.user == run_actor.user)))
            if not is_requester:
                self.step_event("confirmation_rejected", frame, step, iteration,
                                {"act": act.event_id, "reason": "só o solicitante confirma"}, actor=act.actor)
                continue
            if actor.kind == "cliente" and act.type == "confirmation_given" and not self.presented(opening, act):
                self.step_event("confirmation_rejected", frame, step, iteration,
                                {"act": act.event_id, "reason": "a apresentação não foi entregue por inteiro"}, actor=act.actor)
                continue
            if act.type == "confirmation_given" and step.authenticate and not act.data.get("authenticated"):
                self.step_event("confirmation_rejected", frame, step, iteration,
                                {"act": act.event_id, "reason": "falta a confirmação forte do canal"}, actor=act.actor)
                continue
            if act.type == "confirmation_given" and not opened.data.get("terms_available", True):
                self.step_event("confirmation_rejected", frame, step, iteration,
                                {"act": act.event_id, "reason": "os termos estão indisponíveis"}, actor=act.actor)
                continue
            until = opened.data.get("until")
            if expired and (self.decider.replaying() or (
                    until and act.at and datetime.fromisoformat(act.at) >= datetime.fromisoformat(until))):
                break
            result = "confirmado" if act.type == "confirmation_given" else "recusado"
            self.step_event(history.CONFIRMATION_CLOSE, frame, step, iteration,
                            {"result": result, "act": act.event_id, "aberto": opening, "show": opened.data["show"]},
                            actor=act.actor)
            return self.close_confirmation(frame, step, iteration, result)
        if expired:
            self.step_event(history.CONFIRMATION_CLOSE, frame, step, iteration,
                            {"result": "expirado", "aberto": opening, "show": opened.data["show"]})
            return self.close_confirmation(frame, step, iteration, "expirado")
        return Wait("aguardando_confirmacao")

    def close_confirmation(self, frame: Frame, step: Step, iteration: str, result: str) -> Flow:
        if result == "confirmado":
            return self.finish(frame, step, iteration, {}, extra={"confirmation": result})
        h = step.on_rejected if result == "recusado" else step.on_timeout
        if h is None or h.kind == "pause":
            return self.pause(frame, step, iteration, _Pause("confirmacao", f"confirmação {result}", klass="entrada_ausente"))
        if h.kind == "end":
            return self.finish(frame, step, iteration, {}, EndFlow(h.outcome or ""), extra={"confirmation": result})
        return self.finish(frame, step, iteration, self.continue_with(frame, step, h), extra={"confirmation": result})

    # ======================================================================================
    # calls, checkpoints, ends
    # ======================================================================================
    def call_domain(self, frame: Frame) -> str:
        if not frame.bp.aop.startswith("inst/"):
            return frame.bp.domain
        # Instance plans keep the domain used for compilation in the recorded request.
        for compiled in self.journal.of_type("plan_compiled"):
            if compiled.data.get("revision_id") == frame.revision.revision_id:
                for request in self.journal.at(compiled.address, "plan_requested"):
                    if request.data.get("lote") == compiled.data.get("lote"):
                        domain = (request.data.get("governante") or {}).get("domain")
                        if domain:
                            return str(domain)
        return frame.parent.bp.domain if frame.parent else frame.bp.domain

    async def do_call(self, frame: Frame, step: Step, iteration: str) -> Flow:
        key = (frame.call_id, step.id, iteration, None)
        child_id = self.journal.children.get(key)
        version = step.version or 1
        if step.compatible:
            version = int(self.resolutions.get(f"{frame.bp.aop}.v{frame.bp.version}>{step.aop}", version))
        if child_id is None:
            rev = self.source.revision_for(step.aop or "", version)
            self.trail.put_revision(rev)
            callee = rev.blueprint
            if not callee.callable_from(self.call_domain(frame)):
                raise RunFailure(f"{callee.ref} pertence a {callee.domain} e não está compartilhada")
            missing_scope = [r for r in callee.resource_names if r not in frame.scope]
            if missing_scope:
                raise RunFailure(f"escopo: {callee.ref} usa {', '.join(missing_scope)}, fora do escopo de {frame.bp.ref}")
            try:
                args = {k: self.eval(frame, v, self.fields_of(step)) for k, v in step.args.items()}
            except ex.Missing as m:
                return self.pause(frame, step, iteration, _Pause("entrada_ausente", f"valor ausente: {m.path}",
                                                                 klass="entrada_ausente"))
            inputs = {}
            for name in callee.inputs:
                expr = step.args.get(name, name)
                root = expr.split(".", 1)[0]
                src_meta = frame.state[root]["m"] if root in frame.state else {}
                try:
                    value = self.typed(name, args[name])
                except ContractError as exc:
                    return self.pause(frame, step, iteration, _Pause("entrada_ausente", str(exc), klass="entrada_ausente"))
                inputs[name] = {"v": value, "m": self.meta_for({"kind": "chamada", "call": frame.call_id,
                                                                "step": step.id, "from": src_meta.get("origin")},
                                                               name, src_meta.get("observed_at"),
                                                               bool(src_meta.get("partial")),
                                                               recorded_at=src_meta.get("recorded_at"))}
            guardrails = list(frame.guardrails) + [g for g in callee.guardrails if g["name"] not in
                                                   {x["name"] for x in frame.guardrails}]
            child_id = self.trail.new_call(self.run_id, {"aop": callee.aop, "version": callee.version,
                                                         "revision_id": rev.revision_id, "parent_call": frame.call_id,
                                                         "step_id": step.id, "iteration": iteration})
            self.emit(Event("call_started", call_id=child_id, revision_id=rev.revision_id,
                            conversation_id=self.run.get("conversation_id"),
                            data={"aop": callee.aop, "version": callee.version, "parent_call": frame.call_id,
                                  "step_id": step.id, "iteration": iteration, "item": None, "inputs": inputs,
                                  "route": frame.route + [callee.ref], "guardrails": guardrails,
                                  "compatible": step.compatible}))
        started = self.journal.call_events(child_id, "call_started")[0]
        rev = self.revision(started.revision_id or "")
        child = Frame(call_id=child_id, revision=rev, steps=rev.blueprint.body, state=copy.deepcopy(started.data["inputs"]),
                      scope=set(rev.blueprint.resource_names), guardrails=list(started.data.get("guardrails", [])),
                      route=list(started.data.get("route", [])), parent=frame)
        result = await self.run_call(child)
        if isinstance(result, Wait):
            return result
        if result.outcome == "substituido":
            ext = self.extension_at((frame.call_id, step.id, iteration))
            if ext is None:
                raise RunFailure(f"{child_id} foi substituída sem extensão registrada")
            return await self.run_extension(frame, step, iteration, ext)
        if result.outcome != "concluido":
            return self.finish(frame, step, iteration, {}, EndFlow(result.outcome), extra={"child": child_id})
        callee = rev.blueprint
        outs = callee.outputs + callee.optional_outputs
        writes = {}
        for target, out_name in zip(step.writes, outs, strict=False):
            if out_name in result.outputs:
                val = result.outputs[out_name]
                writes[target] = {"v": val["v"], "m": dict(val["m"], origin={"kind": "chamada", "call": child_id,
                                                                            "output": out_name})}
        return self.finish(frame, step, iteration, writes, extra={"child": child_id})

    async def do_checkpoint(self, frame: Frame, step: Step, iteration: str) -> Flow:
        self.step_event("checkpoint", frame, step, iteration, {"name": step.name, "state": frame.state})
        return self.finish(frame, step, iteration, {})

    async def do_return(self, frame: Frame, step: Step, iteration: str) -> Flow:
        outputs = {}
        for name in step.fields:
            if name not in frame.state:
                raise RunFailure(f"{frame.bp.ref}: saída obrigatória ausente: {name}")
            outputs[name] = frame.state[name]
        for name in frame.bp.optional_outputs:
            if name in frame.state and name not in outputs:
                outputs[name] = frame.state[name]
        missing = [o for o in frame.bp.outputs if o not in outputs]
        if missing and frame.iteration_of is None:
            raise RunFailure(f"{frame.bp.ref}: saídas obrigatórias ausentes: {', '.join(missing)}")
        return self.finish(frame, step, iteration, {}, ReturnFlow(outputs))

    async def do_end(self, frame: Frame, step: Step, iteration: str) -> Flow:
        return self.finish(frame, step, iteration, {}, EndFlow(step.outcome or ""))


_ACT_TYPES = {"answer_submitted", "confirmation_given", "confirmation_refused", "gate_released", "retry_requested",
              "assistance_finished", "supervision_changed", "local_adjustment", "authorization_granted",
              "authorization_refused", "plan_revision_requested", "gap_diagnosis_requested", "run_abandoned"}


class _Pause(Exception):
    def __init__(self, reason: str, detail: str, klass: str = "", *, field: str | None = None) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail
        self.klass = klass
        self.field = field


class _Recorder:
    """ActionRecorder for adapters: evidence and browser actions, recorded in the trail."""

    def __init__(self, ex_: Executor, frame: Frame, step: Step, iteration: str) -> None:
        self.ex = ex_
        self.frame = frame
        self.step = step
        self.iteration = iteration

    def evidence(self, content: bytes, *, kind: str, media_type: str, label: str | None = None) -> Evidence:
        return self.ex.trail.put_evidence(content, kind=kind, media_type=media_type, label=label)

    def cua_action(self, **data: Any) -> None:
        shots = data.pop("evidence", [])
        self.ex.step_event("cua_action", self.frame, self.step, self.iteration, data,
                           evidence=[e for e in shots if isinstance(e, Evidence)])
