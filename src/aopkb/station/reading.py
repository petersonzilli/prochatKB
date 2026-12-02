"""Reading services shared by the interfaces: runs, calls, pending items, audit views."""

from __future__ import annotations

from typing import Any

from aopkb.core import history
from aopkb.core.events import Event

from .station import Station


def line_of(st: Station, revision_id: str | None, line: int | None) -> str:
    if not revision_id or not line:
        return ""
    rev = st.trail.get_revision(revision_id)
    if rev is None:
        return ""
    lines = rev.text.split("\n")
    return lines[line - 1].strip() if 0 < line <= len(lines) else ""


def run_view(st: Station, run_id: str) -> dict[str, Any]:
    view, _ = _read_run(st, run_id)
    return view


def _read_run(st: Station, run_id: str) -> tuple[dict[str, Any], list[Event]]:
    run = st.trail.run_row(run_id)
    if run is None:
        raise KeyError(run_id)
    events = st.trail.events(run_id)
    states = history.call_states(events)
    calls = []
    for e in events:
        if e.type != "call_started":
            continue
        d = e.data
        call_finished = next((x for x in events if x.type == "call_finished" and x.call_id == e.call_id), None)
        last = [x for x in events if x.call_id == e.call_id and x.type in ("step_started", "step_finished")]
        current = last[-1] if last and last[-1].type == "step_started" else None
        calls.append({"chamada": e.call_id, "pai": d.get("parent_call"), "aop": d.get("aop"), "versao": d.get("version"),
                      "item": d.get("item"), "estado": states.get(e.call_id or "", "em_andamento"),
                      "desfecho": call_finished.data.get("outcome") if call_finished else None,
                      "linha": current.line if current else None,
                      "texto": line_of(st, current.revision_id, current.line) if current else ""})
    run_finished = next((e for e in reversed(events) if e.type == "run_finished"), None)
    started = next((e for e in events if e.type == "run_started"), None)
    view = {"execucao": run_id, "aop": run["aop"], "versao": run["version"], "estado": history.run_state(events),
            "modo": run["data_mode"], "supervisao": run["supervision"], "ator": run["actor"], "inicio": run["at"],
            "teste": run["test"], "conversa": run["conversation_id"],
            "resolucoes": started.data.get("resolutions", {}) if started else {},
            "desfecho": run_finished.data.get("outcome") if run_finished else None,
            "saidas": {k: v.get("v") for k, v in (run_finished.data.get("outputs") or {}).items()} if run_finished else {},
            "chamadas": calls, "pendencias": [p.__dict__ for p in history.pending(events)],
            "totais": history.totals(events)}
    return view, events


def audit_summary(st: Station, run_id: str) -> dict[str, Any]:
    view, events = _read_run(st, run_id)
    started = next(e for e in events if e.type == "run_started")
    revisions = sorted({e.revision_id for e in events if e.revision_id})
    revs = []
    for rid in revisions:
        r = st.trail.get_revision(rid)
        if r is not None:
            revs.append({"revisao": rid[:12], "aop": r.blueprint.ref, "origem": r.origin, "commit": (r.commit or "")[:10]})
    interventions = [_ev(st, e) for e in events if e.type in (
        "answer_submitted", "answer_accepted", "answer_rejected", "gate_released", "retry_requested", "assistance_finished",
        "local_adjustment", "confirmation_given", "confirmation_refused", "supervision_changed", "act_refused",
        "interrupt_expired")]
    agency = [_ev(st, e) for e in events if e.type in (
        "failure_classified", "gap_detected", "step_paused", "diagnosis_finished", "investigation_action_executed",
        "investigation_action_checked", "plan_compiled", "agency_no_plan", "plan_revision_requested", "authorization_requested",
        "authorization_granted", "authorization_refused", "authorization_rejected", "authorization_closed", "extension_applied",
        "attempt_finished") and (e.type != "attempt_finished" or e.data.get("integration", "").startswith("agente."))]
    return {**view, "codigo": started.data.get("code"), "contratos": started.data.get("contracts"), "revisoes": revs,
            "intervencoes": interventions, "agencia": agency, "custodia": st.trail.custody()}


def _ev(st: Station, e: Event) -> dict[str, Any]:
    return {"evento": e.event_id, "tipo": e.type, "chamada": e.call_id, "passo": e.step_id, "iteracao": e.iteration,
            "linha": e.line, "texto": line_of(st, e.revision_id, e.line), "ator": e.actor, "em": e.at, "dados": e.data,
            "evidencias": e.evidence}


KLASS_EVENTS = {
    "api": ("attempt_started", "attempt_finished"), "navegador": ("cua_action", "assistance_requested", "assistance_finished"),
    "pergunta": ("interrupt_opened", "answer_submitted", "answer_accepted", "answer_rejected", "interrupt_expired"),
    "confirmacao": ("confirmation_requested", "confirmation_given", "confirmation_closed", "confirmation_refused",
                    "confirmation_rejected", "confirmation_invalidated"),
    "decisao": ("branch_taken",), "chamada": ("call_started", "call_finished"),
}


def audit_trail(st: Station, run_id: str, call: str | None = None, klass: str | None = None) -> list[dict[str, Any]]:
    out = []
    for e in st.trail.events(run_id):
        if call and e.call_id != call:
            continue
        if klass and e.type not in KLASS_EVENTS.get(klass, (klass,)):
            continue
        out.append(_ev(st, e))
    return out


def audit_revisions(st: Station, run_id: str) -> list[dict[str, Any]]:
    events = st.trail.events(run_id)
    out = []
    for rid in sorted({e.revision_id for e in events if e.revision_id}):
        r = st.trail.get_revision(rid)
        if r is None:
            continue
        steps = sorted({(e.call_id, e.step_id, e.line) for e in events if e.revision_id == rid and e.type == "step_finished"})
        adj = [e for e in events if e.type == "local_adjustment" and e.data.get("revision_id") == rid]
        out.append({"revisao": rid, "aop": r.blueprint.ref, "origem": r.origin, "base": r.base, "commit": r.commit,
                    "passos": [{"chamada": c, "passo": s, "linha": ln} for c, s, ln in steps],
                    "ajuste": [{"por": a.actor, "alcada": a.data.get("level"), "justificativa": a.data.get("justification"),
                                "antes": a.data.get("before"), "depois": a.data.get("after"), "linha": a.line} for a in adj]})
    return out
