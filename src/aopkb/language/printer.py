"""Canonical printer of Structured Portuguese (aop-language §7).

`print_text(bp)` returns the canonical text and the line of each step. The same
blueprint always yields the same text.
"""

from __future__ import annotations

from typing import Any

from aopkb.core.blueprint import Blueprint, Branch, Handling, Step

WIDTH = 100
_LIMIT_PT = {"machine_time": "tempo_maquina", "human_wait": "espera_humana", "model_calls": "chamadas_de_modelo",
             "model_tokens": "tokens_de_modelo"}
_BUDGET_PT = {"machine_time": "tempo_maquina", "model_calls": "chamadas_de_modelo", "actions": "acoes",
              "model_tokens": "tokens_de_modelo"}


def quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def handling_text(h: Handling) -> str:
    if h.kind == "pause":
        return "pausar"
    if h.kind == "end":
        return f"encerrar como {h.outcome}"
    return "seguir com " + ", ".join(f"{k} = {v}" for k, v in h.values.items())


def args_text(args: dict[str, str]) -> str:
    return ", ".join(f"{k} = {v}" for k, v in args.items())


def budget_text(b: dict[str, Any], names: dict[str, str]) -> str:
    return ", ".join(f"{names[k]} {v}" for k, v in b.items())


class _Out:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.step_lines: dict[str, int] = {}

    def add(self, text: str) -> int:
        self.lines.append(text)
        return len(self.lines)


def print_text(bp: Blueprint) -> tuple[str, dict[str, int]]:
    out = _Out()
    _header(bp, out)
    out.add("")
    out.add("passos:")
    _block(bp.body, 1, out)
    return "\n".join(out.lines) + "\n", out.step_lines


def _comment(out: _Out, text: str | None, indent: int) -> None:
    if text:
        for line in text.split("\n"):
            out.add("  " * indent + ("# " + line if line else "#"))


def _header(bp: Blueprint, out: _Out) -> None:
    def key(name: str, value: str) -> None:
        _comment(out, bp.comments.get(name), 0)
        out.add(f"{name}: {value}" if value != "" else f"{name}:")

    key("aop", bp.aop)
    key("versao", str(bp.version))
    key("nome", bp.name)
    key("descricao", bp.description)
    if bp.shared:
        key("compartilhada", "sim")
    if bp.channels:
        key("canais", ", ".join(bp.channels))
    key("entradas", ", ".join(bp.inputs) or "nenhuma")
    key("saidas", ", ".join(bp.outputs) or "nenhuma")
    if bp.optional_outputs:
        key("saidas_condicionais", ", ".join(bp.optional_outputs))
    outcomes = [f"{k} ({v})" for k, v in bp.outcomes.items() if k != "concluido"]
    if outcomes:
        key("desfechos", ", ".join(outcomes))
    resources = bp.declared_resources or [r["name"] for r in bp.resources]
    key("recursos", ", ".join(resources) or "nenhum")
    guardrails = bp.declared_guardrails or [g["name"] for g in bp.guardrails]
    if guardrails:
        key("guardrails", ", ".join(guardrails))
    if bp.invariants:
        key("invariantes", "")
        for inv in bp.invariants:
            out.add(f"  {inv['name']}: {inv['expr']}")
    if bp.alcadas:
        key("alcadas", "")
        for name, lvl in bp.alcadas.items():
            sep = " + " if lvl["mode"] == "all" else ", "
            out.add(f"  {name}: {sep.join(lvl['roles'])}")
    if bp.agency.get("emergent") or bp.comments.get("agencia"):
        a = bp.agency
        key("agencia", "")
        out.add(f"  emergente: {'permitida' if a.get('emergent') else 'desligada'}")
        if a.get("capabilities"):
            out.add(f"  capacidades: {', '.join(a['capabilities'])}")
        if a.get("authorization"):
            out.add(f"  autorizacao: {a['authorization']}")
        if a.get("investigation"):
            out.add(f"  investigacao: {budget_text(a['investigation'], _BUDGET_PT)}")
    key("limites", "")
    for k in ("machine_time", "human_wait", "model_calls", "model_tokens"):
        if k in bp.limits_declared:
            out.add(f"  {_LIMIT_PT[k]}: {bp.limits_declared[k]}")


def _block(steps: list[Step], level: int, out: _Out) -> None:
    rendered = [_render(s, level) for s in steps]
    for i, (step, lines) in enumerate(zip(steps, rendered, strict=True)):
        multi = len(lines) > 1
        if i > 0 and (multi or len(rendered[i - 1]) > 1):
            out.add("")
        _comment(out, step.comment, level)
        _emit(step, lines, out)


# A rendered step is a list of items: either a text line (str) or a nested
# (step, lines) pair whose first line is recorded as that step's line.
Rendered = list[Any]


def _emit(step: Step, lines: Rendered, out: _Out) -> None:
    first = True
    for item in lines:
        if isinstance(item, str):
            n = out.add(item)
            if first:
                out.step_lines[step.id] = n
                first = False
        elif isinstance(item, tuple) and item[0] == "block":
            _block(item[1], item[2], out)


def _render(s: Step, level: int) -> Rendered:
    ind = "  " * level
    opt = "  " * (level + 1)
    k = s.kind
    targets = ", ".join(s.writes)
    if k == "action":
        if s.op == "assign":
            return [f"{ind}{targets} = {s.expr}"]
        if s.op == "compute":
            tail = f" com {args_text(s.args)}" if s.args else ""
            return [f"{ind}{targets} = calcular {s.function}{tail}"]
        verb = "buscar" if s.op == "retrieve" else "executar"
        head = f"{ind}{targets} = {verb} {s.integration}"
        options = _options(s, "executar", opt)
        if not options:
            return [head]
        if len(options) == 1 and s.args:
            short = f"{head} com {args_text(s.args)}"
            if len(short) <= WIDTH:
                return [short]
        return [head + ":"] + options
    if k in ("interpret", "assess", "diagnose"):
        verb = {"interpret": "interpretar", "assess": "avaliar", "diagnose": "diagnosticar"}[k]
        return [f"{ind}{targets} = {verb} {s.subject}:"] + _options(s, verb, opt)
    if k == "plan":
        return [f"{ind}{targets} = planejar:"] + _options(s, "planejar", opt)
    if k == "if":
        lines: Rendered = []
        for i, b in enumerate(s.branches):
            if i == 0:
                lines.append(f"{ind}se {b.when}:")
            elif b.when == "otherwise":
                lines.append(f"{ind}senao:")
            else:
                lines.append(f"{ind}senao se {b.when}:")
            lines.append(("block", b.body, level + 1))
        return lines
    if k == "switch":
        lines = [f"{ind}escolher conforme {s.by}:"]
        for b in s.branches:
            lines.append(_case_line(b, opt))
            lines.append(("block", b.body, level + 2))
        return lines
    if k == "loop":
        lines = [f"{ind}repetir ate {s.until}, no maximo {s.max_iterations} vezes:", ("block", s.body, level + 1)]
        if s.on_exhausted and s.on_exhausted.kind != "pause":
            lines.append(f"{ind}ao_esgotar: {handling_text(s.on_exhausted)}")
        return lines
    if k == "foreach":
        par = s.requested_parallel if s.requested_parallel is not None else s.parallel
        head = f"{ind}{targets} = para cada {s.item} em {s.source}, no maximo {s.max_items} itens"
        if par:
            head += f", em paralelo ate {par}"
        return [head + ":", ("block", s.body, level + 1), f"{opt}coletar {s.collect}"]
    if k == "interrupt":
        to = "solicitante" if s.to == "requester" else "atendente" if s.to == "attendant" else str(s.to)[5:]
        return [f"{ind}solicitar a {to}:"] + _options(s, "solicitar", opt)
    if k == "confirm":
        return [f"{ind}confirmar com solicitante:"] + _options(s, "confirmar", opt)
    if k == "checkpoint":
        return [f"{ind}checkpoint {quote(s.name or '')}"]
    if k == "call":
        tail = f" com {args_text(s.args)}" if s.args else ""
        lhs = f"{targets} = " if s.writes else ""
        return [f"{ind}{lhs}chamar {s.aop}.v{s.version}{'+' if s.compatible else ''}{tail}"]
    if k == "return":
        return [f"{ind}devolver {', '.join(s.fields)}"]
    if k == "end":
        return [f"{ind}encerrar como {s.outcome}"]
    raise ValueError(f"passo sem forma de texto: {k}")


def _case_line(b: Branch, opt: str) -> str:
    head = f"{opt}outro:" if b.when == "otherwise" else f"{opt}quando {', '.join(b.when)}:"
    return f"{head}  # {b.comment}" if b.comment else head


def _options(s: Step, verb: str, opt: str) -> list[str]:
    out: list[str] = []

    def add(name: str, value: str | None) -> None:
        if value not in (None, ""):
            out.append(f"{opt}{name}: {value}")

    if verb == "executar":
        add("com", args_text(s.args) if s.args else None)
        add("instrucao", quote(s.instruction) if s.instruction is not None else None)
        add("pre_condicao", s.precondition)
        add("pos_condicao", s.postcondition)
        add("ajustavel", s.adjustable_by)
        add("tentativas", str(s.attempts) if s.attempts else None)
        add("prazo", s.timeout)
        if s.on_exhausted and s.on_exhausted.kind != "pause":
            add("ao_esgotar", handling_text(s.on_exhausted))
    elif verb == "interpretar":
        add("objetivo", quote(s.objective or ""))
        add("como", s.output_type)
        add("com", args_text(s.args) if s.args else None)
        add("pos_condicao", s.postcondition)
        add("ajustavel", s.adjustable_by)
        add("tentativas", str(s.attempts) if s.attempts else None)
        add("prazo", s.timeout)
        if s.on_exhausted and s.on_exhausted.kind != "pause":
            add("ao_esgotar", handling_text(s.on_exhausted))
    elif verb == "avaliar":
        add("objetivo", quote(s.objective or ""))
        add("criterios", s.criteria)
        add("decisoes", ", ".join(s.decisions))
        add("com", args_text(s.args) if s.args else None)
        add("ajustavel", s.adjustable_by)
        add("tentativas", str(s.attempts) if s.attempts else None)
        add("prazo", s.timeout)
        if s.on_exhausted and s.on_exhausted.kind != "pause":
            add("ao_esgotar", handling_text(s.on_exhausted))
    elif verb == "planejar":
        add("objetivo", quote(s.objective or ""))
        add("com", args_text(s.args))
        add("devolve", ", ".join(s.returns))
        add("capacidades", ", ".join(s.capabilities))
        add("autorizacao", s.authorization)
        add("limites", budget_text(s.plan_limits, _BUDGET_PT) if s.plan_limits else None)
        add("prazo", s.timeout)
        add("ao_recusar", handling_text(s.on_rejected) if s.on_rejected else None)
        add("ao_expirar", handling_text(s.on_timeout) if s.on_timeout else None)
    elif verb == "diagnosticar":
        add("objetivo", quote(s.objective or ""))
        add("com", args_text(s.args))
        add("fontes", ", ".join(s.sources))
        add("orcamento", budget_text(s.budget, _BUDGET_PT))
    elif verb == "solicitar":
        add("pergunta", quote(s.question or ""))
        add("mostrar", ", ".join(s.show))
        add("campos", ", ".join(s.fields))
        add("escolher_de", s.choose_from)
        add("alcada", s.alcada)
        add("prazo", s.timeout)
        add("ao_expirar", handling_text(s.on_timeout) if s.on_timeout else None)
    elif verb == "confirmar":
        add("mostrar", ", ".join(s.show))
        add("autenticar", "sim" if s.authenticate else None)
        add("prazo", s.timeout)
        add("ao_expirar", handling_text(s.on_timeout) if s.on_timeout else None)
        add("ao_recusar", handling_text(s.on_rejected) if s.on_rejected else None)
    return out
