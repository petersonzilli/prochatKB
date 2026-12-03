"""Instruction inspection from effective source and the recorded run."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from functools import cache
from typing import Any

from aopkb.core import history
from aopkb.core.events import Event
from aopkb.core.ports import Revision

from .station import Station


@dataclass
class Instruction:
    event: Event
    ref: str
    text: str
    item: Any
    inputs: dict[str, Any] = field(default_factory=dict)
    attempts: list[dict[str, Any]] = field(default_factory=list)
    branch: dict[str, Any] | None = None
    children: list[dict[str, Any]] = field(default_factory=list)
    output: dict[str, Any] = field(default_factory=dict)
    outcome: str | None = None
    complete: bool = False
    evidence: list[str] = field(default_factory=list)
    operation: str | None = None


@dataclass
class Inspection:
    current: Instruction
    upcoming: Instruction | None
    source_at: Instruction
    source: list[tuple[int, str]]
    visited: list[Instruction]


def values(state: dict[str, Any]) -> dict[str, Any]:
    return {name: entry["v"] for name, entry in state.items()}


def inspect(st: Station, events: list[Event], selected: int | None = None) -> Inspection | None:
    @cache
    def revision(event_id: str | None) -> Revision | None:
        return st.trail.get_revision(event_id) if event_id else None

    calls = {e.call_id: e for e in events if e.type == "call_started"}
    groups: defaultdict[tuple[Any, ...], list[Event]] = defaultdict(list)
    children: defaultdict[tuple[Any, ...], list[Event]] = defaultdict(list)
    for event in events:
        if event.step_id is not None:
            groups[event.address].append(event)
        if (event.type == "call_started" and event.data.get("parent_call")
                and (event.data.get("item") is None or event.data.get("extension"))):
            children[event.data["parent_call"], event.data.get("step_id"), event.data.get("iteration", "")].append(event)

    def describe(event: Event, *, details: bool) -> Instruction | None:
        rev = revision(event.revision_id)
        if rev is None or event.line is None:
            return None
        caller = calls.get(event.call_id)
        lines = rev.text.splitlines()
        text = lines[event.line - 1].strip() if 0 < event.line <= len(lines) else ""
        instruction = Instruction(event, rev.blueprint.ref, text, caller.data.get("item") if caller else None)
        if not details:
            return instruction
        instruction.inputs = event.data.get("reads", {})
        try:
            step = rev.blueprint.step(event.step_id or "")
        except KeyError:
            step = None
        if step is not None:
            instruction.operation = (f"Função local {step.function}" if step.function else {
                "assign": "Atribuição de valor",
                "return": "Retorno dos campos declarados",
                "end": "Encerramento com desfecho",
                "checkpoint": "Registro do ponto de controle",
                "loop": "Repetição das instruções do bloco",
                "foreach": "Processamento dos itens da lista",
            }.get(step.op or step.kind))
        attempts = {}
        for fact in groups[event.address]:
            data = fact.data
            if fact.type == "attempt_started":
                attempt = {"n": data.get("attempt"), "integration": data.get("integration"), "inputs": data.get("inputs", {})}
                attempts[attempt["n"]] = attempt
                instruction.attempts.append(attempt)
            elif fact.type == "attempt_finished":
                if original := attempts.get(data.get("attempt")):
                    obs = data.get("observation", {})
                    verdict = data.get("verdict") or {}
                    original.update(result=obs.get("result"), reason=verdict.get("reason") or obs.get("reason"),
                                    output=obs.get("output"), approved=verdict.get("approved"))
            elif fact.type == "branch_taken":
                instruction.branch = data
            elif fact.type == "step_finished":
                flow = data.get("flow", {})
                instruction.complete = True
                instruction.output = values(flow.get("return", data.get("writes", {})))
                instruction.outcome = flow.get("end")
            instruction.evidence.extend(digest for digest in fact.evidence if digest not in instruction.evidence)
        for child in children[event.address]:
            d = child.data
            instruction.children.append({"call": child.call_id, "ref": f"{d['aop']}.v{d['version']}", "inputs": values(d.get("inputs", {}))})
        return instruction

    open_gates = [event for event, kind in history.open_items(events) if kind == "gate"]
    started = {event.address: event for event in events if event.type == "step_started"}
    visits = sorted(started.values(), key=lambda e: e.event_id or 0)
    upcoming = open_gates[0] if open_gates else None
    chosen = next((e for e in (*visits, *open_gates) if e.event_id == selected), None)
    current = chosen or (visits[-1] if visits else upcoming)
    if current is None or (focus := describe(current, details=True)) is None:
        return None

    next_instruction = describe(upcoming, details=False) if upcoming else None
    source_at = next_instruction if chosen is None and next_instruction else focus
    source = revision(source_at.event.revision_id)
    assert source is not None
    return Inspection(focus, next_instruction, source_at,
                      list(enumerate(source.text.splitlines(), 1)),
                      [v for e in visits if (v := describe(e, details=False)) is not None])
