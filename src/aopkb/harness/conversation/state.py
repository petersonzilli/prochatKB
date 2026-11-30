"""A conversation's state, computed from its events (conversational harness §2, §4, §5): status, focus
stack, queued calls, context store, values held for an open question, the open goal recovery and the
strong-confirmation code expected. Pure functions; nothing here writes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from aopkb.core.events import Event


@dataclass
class Entry:
    id: str
    campo: str
    valor: Any
    origem: dict[str, Any]
    em: str | None = None


@dataclass
class ConvState:
    conversation_id: str
    customer: str = ""
    channel: str = "chat"
    mode: str = "ao_vivo"
    status: str = "ativa"
    stack: list[str] = field(default_factory=list)           # run ids, focus last
    queue: list[dict[str, Any]] = field(default_factory=list)  # calls waiting their turn: {aop, entradas, motivo}
    context: list[Entry] = field(default_factory=list)
    held: dict[tuple[str, str, str], dict[str, Any]] = field(default_factory=dict)  # (run, call, step) → values
    recovery: dict[str, Any] | None = None                    # open goal recovery offer
    recovery_at: int = 0                                      # the offer's event
    pushed_at: dict[str, int] = field(default_factory=dict)   # run → event that pushed it
    code: dict[str, Any] | None = None                        # {run, call, step}: a code is expected
    said: set[tuple[str, ...]] = field(default_factory=set)   # one-time notices already given
    instances: list[str] = field(default_factory=list)        # every run the conversation started
    clarify: dict[str, Any] | None = None                     # open clarification: of a task or of a reference
    turns: int = 0
    last_event: int = 0

    @property
    def focus(self) -> str | None:
        return self.stack[-1] if self.stack else None

    def entry(self, path: str) -> Any:
        """The value at `path` in the latest context entry of its first part (`saldo.disponivel`)."""
        head, *rest = path.split(".")
        for e in reversed(self.context):
            if e.campo == head:
                value = e.valor
                for part in rest:
                    if not isinstance(value, dict) or part not in value:
                        raise KeyError(path)
                    value = value[part]
                return value
        raise KeyError(path)

    def entry_of(self, path: str) -> Entry | None:
        head = path.split(".", 1)[0]
        return next((e for e in reversed(self.context) if e.campo == head), None)


def compute(conversation_id: str, events: list[Event]) -> ConvState:
    st = ConvState(conversation_id)
    for e in events:
        d = e.data
        st.last_event = e.event_id or st.last_event
        t = e.type
        if t == "conversation_started":
            st.customer, st.channel, st.mode = d.get("cliente", ""), d.get("canal", "chat"), d.get("modo", "ao_vivo")
        elif t == "conversation_state_changed":
            st.status = d.get("para", st.status)
        elif t == "turn_received":
            st.turns += 1
        elif t == "focus_changed":
            run, act = d.get("execucao"), d.get("acao")
            if act == "empilhada" and run:
                st.stack.append(run)
                st.pushed_at[run] = e.event_id or 0
                if run not in st.instances:
                    st.instances.append(run)
            elif act == "retirada" and run in st.stack:
                st.stack.remove(run)
            elif act == "enfileirada":
                st.queue.append({k: d[k] for k in ("aop", "entradas", "motivo") if k in d})
            elif act == "desenfileirada" and st.queue:
                st.queue.pop(0)
        elif t == "context_entry_added":
            st.context.append(Entry(d["id"], d["campo"], d.get("valor"), d.get("origem") or {}, e.at))
        elif t == "input_values_held":
            key = (d["execucao"], d["chamada"], d["passo"])
            st.held[key] = dict(d.get("valores") or {})
        elif t == "goal_recovery_offered":
            st.recovery = dict(d)
            st.recovery_at = e.event_id or 0
        elif t in ("goal_recovery_chosen", "goal_recovery_closed"):
            st.recovery = None
        elif t == "confirmation_code_sent":
            st.code = {k: d.get(k) for k in ("execucao", "chamada", "passo", "aberto", "desafio", "apresentacao")}
        elif t == "confirmation_code_checked" and d.get("valido") or t == "confirmation_code_dropped":
            st.code = None
        elif t == "clarification_requested":
            st.clarify = {"tipo": "tarefa", **dict(d)}
        elif t == "clarification_resolved":
            st.clarify = None
        elif t == "notice_given":
            st.said.add(tuple(d.get("chave") or []))
    return st
