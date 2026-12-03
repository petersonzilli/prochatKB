"""Replay (trail §9): reapplies an execution's logic over what was recorded and
compares step by step. Contacts no system, site or model; never imports
adapters, the gateway or agency (R5). Local functions are injected."""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from aopkb.core import history, jsonutil
from aopkb.core.contracts import Contracts
from aopkb.core.events import Actor, Event
from aopkb.core.ports import ActionRequest, Functions, Observation, Revision, StepObserver
from aopkb.core.presentations import RECEIPT_EVENTS
from aopkb.executor.engine import Decider, Executor, Journal
from aopkb.trail.store import Trail

OPENINGS = ("interrupt_opened", history.CONFIRMATION_REQUEST, "step_paused", "assistance_requested", "gate_opened",
            "authorization_requested")
ACTS = ("answer_submitted", "confirmation_given", "confirmation_refused", "retry_requested", "assistance_finished",
        "gate_released", "authorization_granted", "authorization_refused", "plan_revision_requested",
        "gap_diagnosis_requested", "run_abandoned")
# acts answered by an opening event recorded at another address (the authorization request at the splice point)
PRESEED = ("local_adjustment", "supervision_changed", *RECEIPT_EVENTS)


@dataclass
class StepCompare:
    call_id: str
    step_id: str
    iteration: str
    line: int | None
    status: str  # confere | diverge | outra_versao | em_aberto
    detail: str = ""


@dataclass
class ReplayResult:
    run_id: str
    steps: list[StepCompare] = field(default_factory=list)
    outcome_recorded: str | None = None
    outcome_replayed: str | None = None
    state_recorded: str = ""
    state_replayed: str = ""
    error: str | None = None

    @property
    def matches(self) -> bool:
        return self.error is None and not any(s.status == "diverge" for s in self.steps) and (
            self.outcome_recorded == self.outcome_replayed and self.state_recorded == self.state_replayed)

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = defaultdict(int)
        for s in self.steps:
            out[s.status] += 1
        return dict(out)


class ReplayTrail(Trail):
    """In-memory trail that keeps the original identifiers and releases human acts
    right after the opening event they answered."""

    def __init__(self, original: Trail, run_id: str) -> None:
        super().__init__(None)
        self.original = original
        self.orig_run_id = run_id
        self.orig_calls = {(c["parent_call"], c["step_id"], c["iteration"] or "", c["item"]): c["call_id"]
                           for c in original.call_rows(run_id)}
        self.extra = 0
        events = original.events(run_id)
        self.acts_after: dict[tuple[Any, ...], list[Event]] = defaultdict(list)
        occurrences: dict[tuple[Any, ...], int] = defaultdict(int)
        last_open_in_call: dict[str | None, tuple[Any, ...]] = {}
        last_open_at: dict[tuple[Any, ...], tuple[Any, ...]] = {}
        authorization_splice: dict[tuple[Any, ...], tuple[Any, ...]] = {}
        failed_starts = history.failed_plan_requests(events)
        key: tuple[Any, ...] | None
        for e in events:
            if e.type in OPENINGS or e.type == "plan_requested":
                base = (e.type, *e.address)
                occurrences[base] += 1
                key = base + (occurrences[base],)
                if e.type == "authorization_requested":
                    authorization_splice[tuple(e.data.get("gap") or e.address)] = e.address
                if e.type == "plan_requested":
                    # A failed revision leaves the authorization open. Release later acts after
                    # the failed attempt starts, so replay consumes each request in its own pass.
                    splice = authorization_splice.get(e.address)
                    if splice is None or e.event_id not in failed_starts:
                        continue
                else:
                    splice = e.address
                last_open_in_call[splice[0]] = key
                last_open_at[splice] = key
            elif e.type in ACTS and not (e.type == "run_abandoned" and e.data.get("ponto_seguro")):
                key = last_open_at.get((e.call_id, e.step_id, e.iteration)) if e.step_id else None
                key = key or last_open_in_call.get(e.call_id)
                if key is None and e.call_id is None:
                    key = next(reversed(last_open_in_call.values()), None) if last_open_in_call else None
                if key is not None:
                    self.acts_after[key].append(e)
        self.preseed = [e for e in events if e.type in PRESEED]
        self.seen: dict[tuple[Any, ...], int] = defaultdict(int)
        for rev in original.revisions():
            r = original.get_revision(rev["revision_id"])
            if r is not None:
                self.put_revision(r)

    def new_run(self, data: dict[str, Any]) -> str:
        with self.tx() as db:
            db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (self.orig_run_id, 1, data["aop"], data["version"], jsonutil.dumps(data.get("inputs", {})),
                        jsonutil.dumps(data.get("actor")), data.get("channel", "processo"), data.get("data_mode"),
                        data.get("supervision"), data.get("conversation_id"), 1 if data.get("test") else 0,
                        data.get("domain"), datetime.now(UTC).isoformat()))
        return self.orig_run_id

    def new_call(self, run_id: str, data: dict[str, Any]) -> str:
        key = (data.get("parent_call"), data.get("step_id"), data.get("iteration", "") or "", data.get("item"))
        cid = self.orig_calls.get(key)
        if cid is None:
            self.extra += 1
            cid = f"R-{self.extra:02d}"
        with self.tx() as db:
            db.execute("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (run_id, cid, 1000 + self.extra + len(self.call_rows(run_id)), data.get("parent_call"), data["aop"],
                        data["version"], data.get("revision_id"), data.get("step_id"), data.get("iteration", ""),
                        data.get("item"), datetime.now(UTC).isoformat()))
        return cid

    def append(self, event: Event, evidence: Any = None) -> Event:
        if event.type == "run_started":
            out = super().append(event, evidence)
            for e in self.preseed:
                super().append(_copy(e))
            return out
        out = super().append(event, evidence)
        if event.type in OPENINGS or event.type == "plan_requested":
            base = (event.type, *event.address)
            self.seen[base] += 1
            for act in self.acts_after.get(base + (self.seen[base],), []):
                super().append(_copy(act))
        return out


def _copy(e: Event) -> Event:
    return Event(e.type, run_id=e.run_id, call_id=e.call_id, step_id=e.step_id, iteration=e.iteration, line=e.line,
                 revision_id=e.revision_id, actor=e.actor, data=dict(e.data), evidence=list(e.evidence),
                 conversation_id=e.conversation_id, at=e.at)


class RecordedPort:
    """Every integration answers with the recorded observation of that attempt."""

    def __init__(self, original: list[Event]) -> None:
        self.queues: dict[str, deque[dict[str, Any]]] = defaultdict(deque)
        for e in original:
            if e.type == "attempt_finished" and not e.data.get("verified_by"):
                key = f"{e.run_id}:{e.call_id}:{e.step_id}:{e.iteration}"
                self.queues[key].append(e.data.get("observation") or {})
            elif e.type == "uncertain_checked":
                key = f"{e.run_id}:{e.call_id}:{e.step_id}:{e.iteration}:conferencia"
                self.queues[key].append(e.data.get("observation") or {})
            elif e.type == "value_refreshed":
                key = e.data.get("key") or f"{e.run_id}:{e.call_id}:{e.data.get('producer')}:atualizacao"
                self.queues[key].append(e.data.get("observation") or {})
        self.missing: list[str] = []

    async def invoke(self, request: ActionRequest) -> Observation:
        key = request.idempotency_key
        q = self.queues.get(key)
        if not q:
            self.missing.append(key)
            return Observation("falha", reason="sem observação gravada para esta tentativa", error_kind="sem_gravacao")
        obs = Observation.from_obj(q.popleft())
        return obs


AGENCY_EVENTS = ("diagnosis_started", "investigation_action_proposed", "investigation_action_checked",
                 "investigation_action_executed", "diagnosis_finished", "plan_requested", "plan_generated", "plan_compiled",
                 "agency_no_plan")


class ReplayAgency:
    """Agency in replay: re-appends the recorded batch for the same address instead of calling a model (R5)."""

    def __init__(self, original: list[Event]) -> None:
        self.batches: dict[tuple[Any, ...], dict[int, list[Event]]] = defaultdict(dict)
        for e in original:
            if e.type in AGENCY_EVENTS and e.data.get("lote") is not None:
                self.batches[(e.call_id, e.step_id, e.iteration)].setdefault(int(e.data["lote"]), []).append(e)

    def _replay(self, ex: Any, addr: tuple[Any, ...]) -> list[Event]:
        done = {int(e.data["lote"]) for e in ex.journal.at(tuple(addr)) if e.data.get("lote") is not None}
        pending = sorted(n for n in self.batches.get(tuple(addr), {}) if n not in done)
        if not pending:
            return []
        out = []
        for e in self.batches[tuple(addr)][pending[0]]:
            out.append(ex.emit(_copy(e)))
        return out

    def _result(self, evs: list[Event]) -> dict[str, Any]:
        latest = next(history.plan_results(reversed(evs)), None)
        return dict(latest.data) if latest else {"ok": False, "erros": "sem lote gravado"}

    async def emergent(self, ex: Any, ctx: Any) -> dict[str, Any]:
        return self._result(self._replay(ex, ctx.addr))

    async def revise(self, ex: Any, ctx: Any, request: str, previous: dict[str, Any]) -> dict[str, Any]:
        return self._result(self._replay(ex, ctx.addr))

    async def plan_node(self, ex: Any, ctx: Any, step: Any, request: str | None = None,
                        previous: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._result(self._replay(ex, ctx.addr))

    async def diagnose_node(self, ex: Any, ctx: Any, step: Any) -> dict[str, Any]:
        evs = self._replay(ex, ctx.addr)
        fin = [e for e in evs if e.type == "diagnosis_finished"]
        return fin[-1].data.get("diagnostico", {}) if fin else {}


class ReplayDecider(Decider):
    def __init__(self, original: list[Event]) -> None:
        super().__init__(lambda: datetime(2000, 1, 1, tzinfo=UTC))
        self.expired = {(*e.address, e.data.get("aberto")) for e in original
                        if e.type == "interrupt_expired" or (e.type == "confirmation_closed" and e.data.get("result") == "expirado")}
        self.refreshed = {(*e.address, e.data.get("field")) for e in original
                          if (e.type == "value_refreshed" and not e.data.get("confirmation_check"))
                          or (e.type == "step_paused" and e.data.get("reason") == "dado_vencido" and e.data.get("field"))}
        self.quote_checks: dict[tuple[Any, ...], int] = defaultdict(int)
        for e in original:
            if e.type == "value_refreshed" and e.data.get("confirmation_check"):
                self.quote_checks[(*e.address, e.data["confirmation_check"], e.data["opening"], e.data["field"])] += 1
        self.gates = {(e.call_id, e.step_id, e.iteration) for e in original if e.type == "gate_opened"}
        # an abandonment of a running run stops it before the first step the original did not start
        self.stopped = next((e for e in reversed(original) if e.type == "run_abandoned" and e.data.get("ponto_seguro")), None)
        self.started = {(e.call_id, e.step_id, e.iteration) for e in original if e.type == "step_started"}
        self.released = False
        self.in_progress: dict[tuple[str | None, str | None, str], tuple[Event, int]] = {}
        self.reached_attempts: set[tuple[str | None, str | None, str]] = set()
        if history.run_state(original) in ("em_andamento", "aguardando"):
            finished_calls = {e.call_id for e in original if e.type == "call_finished"}
            starts: dict[tuple[str | None, str | None, str], int] = defaultdict(int)
            for event in original:
                if event.call_id in finished_calls:
                    continue
                if event.type == "attempt_started":
                    starts[event.address] += 1
                    self.in_progress[event.address] = (event, starts[event.address])
                elif event.type in ("attempt_finished", "step_finished", "step_paused", "retry_requested",
                                    "assistance_requested", "failure_classified"):
                    self.in_progress.pop(event.address, None)

    def gate_recorded(self, addr: tuple[Any, ...]) -> bool:
        return tuple(addr) in self.gates

    def attempt_in_progress(self, journal: Journal, attempt: Event) -> bool:
        frontier = self.in_progress.get(attempt.address)
        if frontier is None:
            return False
        recorded, occurrence = frontier
        if occurrence != len(journal.at(attempt.address, "attempt_started")):
            return False
        fields = ("attempt", "integration", "inputs", "key")
        if any(attempt.data.get(field) != recorded.data.get(field) for field in fields):
            return False
        self.reached_attempts.add(attempt.address)
        return True

    def abandonment(self, ex: Any, addr: tuple[Any, ...]) -> Event | None:
        if self.stopped is None or tuple(addr) in self.started:
            return None
        if not self.released:
            ex.trail.append(_copy(self.stopped))
            self.released = True
        return self.stopped

    def deadline_passed(self, addr: tuple[Any, ...], opened: Event, timeout: str | None) -> bool:
        return (*addr, opened.data.get("aberto")) in self.expired or (*addr, None) in self.expired

    def stale(self, addr: tuple[Any, ...], field_name: str, meta: dict[str, Any], validity: str) -> bool:
        return (*addr, field_name) in self.refreshed

    def replaying(self) -> bool:
        return True

    def confirmation_checks(self, addr: tuple[Any, ...], phase: str, opening: str, field: str) -> int:
        return self.quote_checks.get((*addr, phase, opening, field), 0)


async def replay(original: Trail, run_id: str, functions: Functions, observer: StepObserver | None = None) -> ReplayResult:
    events = original.events(run_id)
    run = original.run_row(run_id)
    result = ReplayResult(run_id)
    if run is None or not events:
        result.error = f"execução não encontrada: {run_id}"
        return result
    started = next(e for e in events if e.type == "run_started")
    contracts = Contracts.from_obj(jsonutil.loads(original.read_evidence(started.data["contracts"]).decode()))
    rtrail = ReplayTrail(original, run_id)
    port = RecordedPort(events)
    decider = ReplayDecider(events)
    source = _Source(original)
    ex = Executor(trail=rtrail, source=source, contracts=contracts, ports={v: port for v in
                  ("gateway", "skill", "navegador", "modelo", "local", "conhecimento")}, functions=functions,
                  decider=decider, observer=observer, poll_interval=0, agency=ReplayAgency(events))
    root = next(e for e in events if e.type == "call_started" and not e.data.get("parent_call"))
    input_meta = {k: v["m"] for k, v in root.data["inputs"].items()}
    admitted_only = history.run_state(events) == "admitida"   # never conducted: replay admits and stops
    try:
        await (ex.admit_only if admitted_only else ex.start)(aop=started.data["aop"], version=started.data["version"], inputs=started.data["inputs"],
                       actor=Actor.from_obj(started.actor) or Actor("executor"), channel=started.data.get("channel", "processo"),
                       data_mode=started.data.get("data_mode", "controlado"), supervision=started.data.get("supervision", "excecao"),
                       resolutions=started.data.get("resolutions"), test=bool(started.data.get("test")),
                       conversation_id=started.conversation_id, contracts_evidence=started.data["contracts"],
                       input_meta=input_meta, deferred=started.data.get("deferred"), admission=started.data.get("admission"),
                       every_instruction=bool(started.data.get("every_instruction")))
    except Exception as exc:  # replay reports, never raises
        result.error = f"{type(exc).__name__}: {exc}"
    replayed = rtrail.events(run_id)
    compare(events, replayed, result)
    for address, (attempt, _) in decider.in_progress.items():
        if address not in decider.reached_attempts:
            result.steps.append(StepCompare(attempt.call_id or "", attempt.step_id or "", attempt.iteration,
                                            attempt.line, "diverge", "replay não alcançou a tentativa em aberto"))
    if port.missing:
        for key in port.missing:
            _, call, step, it = (key.split(":") + ["", "", "", ""])[:4]
            result.steps.append(StepCompare(call, step, it, None, "diverge", "tentativa sem observação gravada"))
    return result


class _Source:
    def __init__(self, trail: Trail) -> None:
        self.trail = trail

    def revision_for(self, aop: str, version: int) -> Revision:
        for r in self.trail.revisions():
            if r["aop"] == aop and r["version"] == version and r["origin"] == "publicada":
                rev = self.trail.get_revision(r["revision_id"])
                if rev is not None:
                    return rev
        for r in self.trail.revisions():
            if r["aop"] == aop and r["version"] == version:
                rev = self.trail.get_revision(r["revision_id"])
                if rev is not None:
                    return rev
        raise KeyError(f"revisão não gravada na trilha: {aop}.v{version}")

    def revision(self, revision_id: str) -> Revision:
        rev = self.trail.get_revision(revision_id)
        if rev is None:
            raise KeyError(revision_id)
        return rev


def _values(writes: dict[str, Any]) -> str:
    return jsonutil.normalized({k: {"v": v.get("v"), "parcial": bool((v.get("m") or {}).get("partial"))}
                                for k, v in (writes or {}).items()})


def compare(original: list[Event], replayed: list[Event], result: ReplayResult) -> None:
    def index(evs: list[Event], t: str) -> dict[tuple[Any, ...], Event]:
        return {(e.call_id, e.step_id, e.iteration): e for e in evs if e.type == t}

    of, rf = index(original, "step_finished"), index(replayed, "step_finished")
    ob, rb = index(original, "branch_taken"), index(replayed, "branch_taken")
    oc, rc = index(original, "failure_classified"), index(replayed, "failure_classified")
    ostart = index(original, "step_started")
    for addr, e in ostart.items():
        line = e.line
        if addr not in of:
            status = "em_aberto" if addr not in rf else "diverge"
            result.steps.append(StepCompare(addr[0] or "", addr[1] or "", addr[2], line, status,
                                            "" if status == "em_aberto" else "replay concluiu um passo que a trilha não concluiu"))
            continue
        if addr not in rf:
            result.steps.append(StepCompare(addr[0] or "", addr[1] or "", addr[2], line, "diverge", "replay não refez o passo"))
            continue
        o, r = of[addr], rf[addr]
        diffs = []
        if _values(o.data.get("writes")) != _values(r.data.get("writes")):
            diffs.append(f"campos gravados: {_values(o.data.get('writes'))} ≠ {_values(r.data.get('writes'))}")
        if jsonutil.normalized(o.data.get("flow")) != jsonutil.normalized(r.data.get("flow")) and \
                _flow_outcome(o) != _flow_outcome(r):
            diffs.append(f"fluxo: {o.data.get('flow')} ≠ {r.data.get('flow')}")
        if addr in ob and (addr not in rb or ob[addr].data.get("branch") != rb[addr].data.get("branch")):
            diffs.append("ramo diferente")
        if addr in oc and (addr not in rc or oc[addr].data.get("class") != rc[addr].data.get("class")):
            diffs.append("classificação diferente")
        if diffs:
            status = "outra_versao" if o.data.get("function_version") and o.data.get("function_version") != r.data.get(
                "function_version") else "diverge"
            result.steps.append(StepCompare(addr[0] or "", addr[1] or "", addr[2], line, status, "; ".join(diffs)))
        else:
            result.steps.append(StepCompare(addr[0] or "", addr[1] or "", addr[2], line, "confere"))
    for addr, e in rf.items():
        if addr not in of and addr not in ostart:
            result.steps.append(StepCompare(addr[0] or "", addr[1] or "", addr[2], e.line, "diverge",
                                            "passo concluído no replay que a trilha não tem"))
    def priced_confirmations(evs: list[Event]) -> dict[tuple[Any, ...], list[str]]:
        confirmations: dict[tuple[Any, ...], list[str]] = defaultdict(list)
        quoted = {e.address for e in evs if e.type == history.CONFIRMATION_REQUEST and e.data.get("quotes")}
        for e in evs:
            if e.address in quoted and e.type in history.CONFIRMATION_EVENTS:
                facts = {k: e.data[k] for k in ("aberto", "show", "quotes", "fields", "available", "result") if k in e.data}
                confirmations[e.address].append(jsonutil.normalized([e.type, facts]))
        return confirmations

    original_terms, replayed_terms = priced_confirmations(original), priced_confirmations(replayed)
    for addr in original_terms.keys() | replayed_terms.keys():
        if original_terms.get(addr) != replayed_terms.get(addr):
            result.steps.append(StepCompare(addr[0] or "", addr[1] or "", addr[2], None, "diverge",
                                            "as apresentações e decisões sobre a cotação divergem"))
    ocf = {e.call_id: e.data.get("outcome") for e in original if e.type == "call_finished"}
    rcf = {e.call_id: e.data.get("outcome") for e in replayed if e.type == "call_finished"}
    for cid, outcome in ocf.items():
        if rcf.get(cid) != outcome:
            result.steps.append(StepCompare(cid or "", "", "", None, "diverge", f"fim da chamada: {outcome} ≠ {rcf.get(cid)}"))
    result.state_recorded, result.state_replayed = history.run_state(original), history.run_state(replayed)
    ofin = [e for e in original if e.type == "run_finished"]
    rfin = [e for e in replayed if e.type == "run_finished"]
    result.outcome_recorded = ofin[-1].data.get("outcome") if ofin else None
    result.outcome_replayed = rfin[-1].data.get("outcome") if rfin else None
    if result.state_recorded != result.state_replayed:
        result.steps.append(StepCompare("", "", "", None, "diverge",
                                        f"estado da execução: {result.state_recorded} ≠ {result.state_replayed}"))


def _flow_outcome(e: Event) -> Any:
    f = e.data.get("flow") or {}
    return f.get("end") if "end" in f else ("return" if "return" in f else None)


def replay_sync(original: Trail, run_id: str, functions: Functions) -> ReplayResult:
    return asyncio.run(replay(original, run_id, functions))
