"""States computed from events by pure functions (trail §2): call states, run
state and pending items with who must act."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .durations import to_seconds
from .events import Event

WAIT_STATES = {
    "interrupt": "aguardando_resposta",
    "confirm": "aguardando_confirmacao",
    "gate": "aguardando_liberacao",
    "assist": "aguardando_assistencia",
    "pause": "aguardando_retomada",
    "authorize": "aguardando_autorizacao",
}

CONFIRMATION_REQUEST = "confirmation_requested"
CONFIRMATION_INVALIDATION = "confirmation_invalidated"
CONFIRMATION_CLOSE = "confirmation_closed"
CONFIRMATION_EVENTS = (CONFIRMATION_REQUEST, CONFIRMATION_INVALIDATION, CONFIRMATION_CLOSE)


@dataclass
class Confirmation:
    opening: Event | None = None
    invalidated: Event | None = None
    closed: Event | None = None


def confirmation(events: Iterable[Event]) -> Confirmation:
    """Fold the confirmation events at one address in trail order."""
    state = Confirmation()
    for e in events:
        if e.type == CONFIRMATION_REQUEST:
            state = Confirmation(opening=e)
        elif e.type == CONFIRMATION_INVALIDATION and state.opening is not None:
            state.invalidated = e
            state.closed = None
        elif e.type == CONFIRMATION_CLOSE and state.opening is not None and state.invalidated is None:
            state.closed = e
    return state


PLAN_RESULTS = ("plan_compiled", "agency_no_plan")


def plan_results(events: Iterable[Event]) -> Iterator[Event]:
    """Final outcomes of plan batches, excluding individual failed compiler attempts."""
    return (e for e in events if e.type == "agency_no_plan" or (e.type == "plan_compiled" and e.data.get("ok")))


def plan_revisions(events: Iterable[Event], revision: int | None = None) -> tuple[Event | None, Event | None]:
    """Latest compiled and latest failed revision at one address, in trail order."""
    compiled = failed = None
    for e in plan_results(events):
        if revision is not None and e.data.get("revisao") != revision:
            continue
        if e.type == "plan_compiled":
            compiled = e
        else:
            failed = e
    return compiled, failed


def failed_plan_requests(events: list[Event]) -> set[int | None]:
    """The starts of plan batches that ultimately failed, even if acts arrived during compilation."""
    failed = {(e.address, e.data.get("lote")) for e in events if e.type == "agency_no_plan"}
    return {e.event_id for e in events if e.type == "plan_requested" and (e.address, e.data.get("lote")) in failed}


@dataclass
class Pending:
    call_id: str
    state: str
    step_id: str | None
    iteration: str
    line: int | None
    reason: str
    who: str
    until: str | None = None
    data: dict[str, Any] = field(default_factory=dict)
    command: str = ""


def _closes(open_type: str) -> tuple[str, ...]:
    return {
        "interrupt_opened": ("answer_accepted", "interrupt_expired", "item_superseded"),
        CONFIRMATION_REQUEST: ("confirmation_accepted", CONFIRMATION_CLOSE, "confirmation_expired",
                               CONFIRMATION_INVALIDATION),
        "gate_opened": ("gate_released",),
        "assistance_requested": ("assistance_finished",),
        "step_paused": ("retry_requested", "item_superseded"),
        "authorization_requested": ("authorization_closed", "authorization_requested"),
    }[open_type]


_KIND = {"interrupt_opened": "interrupt", CONFIRMATION_REQUEST: "confirm", "gate_opened": "gate",
         "assistance_requested": "assist", "step_paused": "pause", "authorization_requested": "authorize"}


def open_items(events: list[Event]) -> list[tuple[Event, str]]:
    """Waiting items still open: (opening event, kind)."""
    opened: dict[tuple[Any, ...], Event] = {}
    finished_calls = {e.call_id for e in events if e.type == "call_finished"}
    for e in events:
        if e.type in _KIND:
            opened[(e.type, e.call_id, e.step_id, e.iteration)] = e
        else:
            for t in _KIND:
                if e.type in _closes(t):
                    key = (t, e.call_id, e.step_id, e.iteration)
                    if key in opened and (opened[key].event_id or 0) < (e.event_id or 0):
                        del opened[key]
                    if t == "gate_opened" and e.type == "gate_released" and e.step_id is None:
                        for k in [k for k in opened if k[0] == "gate_opened" and k[1] == e.call_id]:
                            del opened[k]
                    if t == "step_paused" and e.type == "retry_requested" and e.step_id is None:
                        for k in [k for k in opened if k[0] == "step_paused" and k[1] == e.call_id]:
                            del opened[k]
                    if t == "assistance_requested" and e.type == "assistance_finished" and e.step_id is None:
                        for k in [k for k in opened if k[0] == "assistance_requested" and (e.call_id is None or k[1] == e.call_id)]:
                            del opened[k]
    return [(ev, _KIND[k[0]]) for k, ev in opened.items() if ev.call_id not in finished_calls]


def opening_ref(events: list[Event], opened: Event) -> str:
    """A stable identity of the event that opened a pending item: its address and how many items of that kind the
    address opened before it. Replay renumbers events; this identity survives it (exact pending acts)."""
    same = [e for e in events if e.type == opened.type and e.call_id == opened.call_id and e.step_id == opened.step_id
            and (e.iteration or "") == (opened.iteration or "") and (e.event_id or 0) <= (opened.event_id or 0)]
    return f"{opened.call_id}:{opened.step_id}:{opened.iteration or ''}#{len(same)}"


def run_state(events: list[Event], conducting: bool = False) -> str:
    types = {e.type for e in events}
    if "run_finished" in types:
        fin = next(e for e in events if e.type == "run_finished")
        return "abandonada" if fin.data.get("abandoned") else "concluida"
    if "run_failed" in types:
        return "falhou"
    if conducting:
        return "em_andamento"
    if types <= {"run_started", "call_started"}:
        return "admitida"  # admitted, no step conducted yet
    return "aguardando" if open_items(events) else "em_andamento"


def call_states(events: list[Event]) -> dict[str, str]:
    states: dict[str, str] = {}
    for e in events:
        if e.type == "call_started" and e.call_id:
            states[e.call_id] = "em_andamento"
        elif e.type == "call_finished" and e.call_id:
            states[e.call_id] = "concluida"
    for ev, kind in open_items(events):
        if ev.call_id and states.get(ev.call_id) != "concluida":
            states[ev.call_id] = WAIT_STATES[kind]
    for e in events:  # a call whose gap waits for agency or authorization waits too
        if e.type == "gap_detected" and e.call_id and states.get(e.call_id) == "em_andamento":
            states[e.call_id] = "aguardando"
    # a call whose children wait, waits too
    parents = {e.call_id: e.data.get("parent_call") for e in events if e.type == "call_started"}
    for cid, st in list(states.items()):
        if st.startswith("aguardando"):
            p = parents.get(cid)
            while p:
                if states.get(p) == "em_andamento":
                    states[p] = "aguardando"
                p = parents.get(p)
    return states


def deadline(opened: Event, timeout: str | None) -> str | None:
    if not timeout or not opened.at:
        return None
    at = datetime.fromisoformat(opened.at)
    return (at + timedelta(seconds=to_seconds(timeout))).isoformat()


def pending(events: list[Event]) -> list[Pending]:
    run_id = events[0].run_id if events else ""
    out: list[Pending] = []
    for ev, kind in open_items(events):
        d = ev.data
        call = ev.call_id or ""
        if kind == "interrupt":
            to = d.get("to", "")
            level = d.get("alcada")
            who = (f"alçada {level}: {', '.join(d.get('roles', []))}" if level else
                   "solicitante" if to == "requester" else "atendente" if to == "attendant" else to.replace("role:", ""))
            fields = " ".join(f"--campo {f}=..." for f in d.get("fields", []))
            cmd = f"aopkb responder {run_id} {call} {fields}"
            out.append(Pending(call, WAIT_STATES[kind], ev.step_id, ev.iteration, ev.line, d.get("question", ""), who,
                               d.get("until"), d, cmd))
        elif kind == "confirm":
            available = d.get("terms_available", True)
            reason = "confirmação do solicitante" if available else "termos temporariamente indisponíveis"
            command = f"aopkb confirmar {run_id} {call}"
            if d.get("quotes"):
                command += f" --aberto '{opening_ref(events, ev)}'"
            out.append(Pending(call, WAIT_STATES[kind], ev.step_id, ev.iteration, ev.line, reason,
                               "solicitante", d.get("until"), d, command))
        elif kind == "gate":
            out.append(Pending(call, WAIT_STATES[kind], ev.step_id, ev.iteration, ev.line,
                               f"supervisão: {d.get('does', '')}", "operador", None, d, f"aopkb avancar {run_id} {call}"))
        elif kind == "assist":
            out.append(Pending(call, WAIT_STATES[kind], ev.step_id, ev.iteration, ev.line,
                               f"navegador precisa de uma pessoa: {d.get('reason', '')}", "operador", None, d,
                               f"aopkb assistir {run_id} {call} --concluido"))
        elif kind == "pause":
            out.append(Pending(call, WAIT_STATES[kind], ev.step_id, ev.iteration, ev.line,
                               f"{d.get('reason', 'pausa')}: {d.get('detail', '')}".rstrip(": "), d.get("escalar") or "operador",
                               None, d,
                               f"aopkb retomar {run_id} {call}"))
        elif kind == "authorize":
            roles = d.get("roles") or []
            who = f"alçada {d.get('alcada', '')}: {(' + ' if d.get('mode') == 'all' else ', ').join(roles)}"
            out.append(Pending(call, WAIT_STATES[kind], ev.step_id, ev.iteration, ev.line,
                               f"autorização de {'extensão' if d.get('kind') == 'extensao' else 'plano'} {d.get('aop', '')}",
                               who, d.get("until"), d, f"aopkb plano ver {run_id} {call}"))
    return out


def totals(events: list[Event]) -> dict[str, Any]:
    t = {"tempo_maquina_s": 0.0, "chamadas_de_modelo": 0, "tokens": 0, "tentativas": 0}
    for e in events:
        if e.type == "attempt_finished":
            m = e.data.get("observation", {}).get("measures", {}) or {}
            t["tempo_maquina_s"] += float(m.get("duration", 0) or 0)
            t["tokens"] += int(m.get("tokens_in", 0) or 0) + int(m.get("tokens_out", 0) or 0)
            t["tentativas"] += 1
            if e.data.get("model"):
                t["chamadas_de_modelo"] += 1
    return t
