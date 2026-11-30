"""Conversation reconstruction (trail §9.6): checks a conversation's own records — turns, command sequences, admissions,
focus changes and the acts that authorized effects — for order and targets, and replays every run it linked.
Reads only the trail; contacts no system, site or model."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from aopkb.core.events import Event
from aopkb.core.ports import Functions
from aopkb.trail.store import Trail

from .engine import ReplayResult, replay

ROUTER = "atendimento.roteamento/rotear"


@dataclass
class ConversationCheck:
    conversation_id: str
    problems: list[str] = field(default_factory=list)
    runs: dict[str, ReplayResult] = field(default_factory=dict)

    @property
    def matches(self) -> bool:
        return not self.problems and all(r.matches for r in self.runs.values())


def _command_ids(events: list[Event]) -> tuple[dict[int, list[str]], list[str]]:
    accepted: dict[int, list[str]] = {}
    problems = []
    turns: set[int] = set()
    for e in events:
        if e.type == "turn_received":
            turns.add(int(e.data.get("turno") or 0))
        elif e.type == "dialogue_routed":
            n = int(e.data.get("turno") or 0)
            if n not in turns:
                problems.append(f"roteamento do turno {n} antes do turno")
            if (e.data.get("validacao") or {}).get("aceita"):
                accepted[n] = list(e.data.get("aceitos") or [])
    return accepted, problems


def _presentations(trail: Trail, conversation_id: str, events: list[Event]) -> list[str]:
    queued: dict[str, Event] = {}
    open_ids: set[str] = set()
    closed: set[str] = set()
    delivered: dict[str, dict[str, Any]] = {}
    problems: list[str] = []
    for event in events:
        data = event.data
        if event.type == "turn_rendered" and data.get("apresentar"):
            queued[f"P-{event.event_id}"] = event
        elif event.type in ("presentation_started", "presentation_delivered", "presentation_interrupted"):
            identity = data["id"]
            if identity not in queued or identity in closed:
                problems.append(f"apresentação fora de ordem: {identity}")
                continue
            if event.type == "presentation_started":
                if identity in open_ids:
                    problems.append(f"apresentação iniciada duas vezes: {identity}")
                open_ids.add(identity)
                continue
            if identity not in open_ids and not data.get("descartada"):
                problems.append(f"apresentação encerrada sem início: {identity}")
            if event.type == "presentation_delivered":
                if data.get("texto_entregue") != queued[identity].data["texto"]:
                    problems.append(f"apresentação completa com texto diferente: {identity}")
                delivered[identity] = dict(data.get("confirmacao") or {})
            open_ids.discard(identity)
            closed.add(identity)
    receipts = trail.events_where("conversation_id=? AND type='presentation_receipt'", (conversation_id,))
    for receipt in receipts:
        identity = receipt.data["id"]
        target = delivered.get(identity, {})
        if target.get("execucao") != receipt.run_id or target.get("aberto") != receipt.data.get("aberto"):
            problems.append(f"recibo da confirmação sem entrega completa: {identity}")
    return problems


async def verify_conversation(trail: Trail, conversation_id: str, functions: Functions) -> ConversationCheck:
    out = ConversationCheck(conversation_id)
    events = trail.conversation_events(conversation_id)
    if not events:
        out.problems.append(f"conversa sem registros: {conversation_id}")
        return out
    out.problems += _presentations(trail, conversation_id, events)
    accepted, problems = _command_ids(events)
    out.problems += problems
    known = {cid for ids in accepted.values() for cid in ids}
    turns = {int(e.data.get("turno") or 0) for e in events if e.type == "turn_received"}
    for e in events:
        if e.type == "command_applied" and str(e.data.get("comando")) not in known:
            out.problems.append(f"comando aplicado sem aceite: {e.data.get('comando')}")
    runs = {r["run_id"]: r for r in trail.conversation_runs(conversation_id)}
    linked: list[str] = []
    for e in events:
        if e.type == "focus_changed" and e.data.get("acao") == "empilhada":
            run = str(e.data.get("execucao"))
            if run not in runs:
                out.problems.append(f"foco em execução de outra conversa: {run}")
            elif run not in linked:
                linked.append(run)
    for e in trail.events_where("type='run_started' AND conversation_id=?", (conversation_id,)):
        adm: dict[str, Any] = e.data.get("admission") or {}
        if not adm:
            continue
        cid, turn = str(adm.get("comando")), int(adm.get("turno") or 0)
        if cid not in known and not (cid.startswith(f"T{turn}.a") and turn in turns):
            out.problems.append(f"{e.run_id}: admitida por um comando sem aceite ({cid})")
        if e.run_id not in linked:
            out.problems.append(f"{e.run_id}: admitida e nunca ligada à agenda")
        admitted = [x for x in trail.events_where("type='run_started' AND conversation_id=?", (conversation_id,))
                    if (x.data.get("admission") or {}).get("comando") == cid and (x.data.get("admission") or {}).get("turno") == turn]
        if len(admitted) > 1:
            out.problems.append(f"comando {cid} admitiu {len(admitted)} execuções")
    for run in [r for r in runs if runs[r]["aop"] != ROUTER] + [r for r in runs if runs[r]["aop"] == ROUTER]:
        out.runs[run] = await replay(trail, run, functions)
    return out
