"""Gerador do texto canonico (docs/specs/linguagem-aop.md, "Forma canonica").

O mesmo documento produz sempre o mesmo texto e as mesmas linhas. E o que
garante a ida e volta sem perda (INT-16) e a linha de cada passo (INT-62).
"""

from __future__ import annotations

import re
from typing import Any

from aopkb.core.blueprint import Blueprint

from .parser import EXECUTAR_OPTIONS, HEADER, LIMITS, Doc

WIDTH = 100
_BARE = re.compile(r"[a-z_][a-z0-9_]*")
_BLOCK_KINDS = {"if", "switch", "loop", "foreach", "interrupt"}


def quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def literal(value: Any) -> str:
    """Um valor literal: logico, numero, valor de enumeracao sem aspas ou texto entre aspas."""
    if isinstance(value, bool):
        return "verdadeiro" if value else "falso"
    if isinstance(value, int | float):
        return str(value)
    return value if _BARE.fullmatch(value) else quote(value)


def treatment(value: Any) -> str:
    if value == "pause":
        return "pausar"
    if "end" in value:
        return f"encerrar como {value['end']}"
    return "seguir com " + ", ".join(f"{name} = {literal(item)}" for name, item in value["continue_with"].items())


def _arguments(args: dict[str, Any]) -> str:
    return ", ".join(f"{name} = {value}" for name, value in args.items())


def has_block(step: dict[str, Any]) -> bool:
    """O passo ocupa mais de uma linha: fica separado dos vizinhos por uma linha em branco."""
    if step["kind"] in _BLOCK_KINDS:
        return True
    return step["kind"] == "action" and step["op"] == "invoke" and _invoke_options(step, 0) is not None


def _invoke_head(step: dict[str, Any]) -> str:
    return f"{', '.join(step['targets'])} = executar {step['integration']}"


def _invoke_options(step: dict[str, Any], indent: int) -> list[tuple[str, str]] | None:
    """As opcoes de um `executar`, ou None quando a instrucao cabe em uma linha so com `com`."""
    options: list[tuple[str, str]] = []
    for key, name in EXECUTAR_OPTIONS.items():
        value = step.get(name)
        if value is None or value == {}:
            continue
        if key == "com":
            options.append((key, _arguments(value)))
        elif key == "instrucao":
            options.append((key, quote(value)))
        elif key == "ao_esgotar":
            options.append((key, treatment(value)))
        else:
            options.append((key, str(value)))
    if not options:
        return None
    if [key for key, _ in options] == ["com"] and indent + len(_invoke_head(step)) + 5 + len(options[0][1]) <= WIDTH:
        return None
    return options


class _Printer:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.step_lines: dict[str, int] = {}

    def emit(self, text: str = "") -> None:
        self.lines.append(text)

    def comment(self, text: str | None, indent: int) -> None:
        for line in (text or "").splitlines():
            self.emit(" " * indent + f"# {line}".rstrip())

    def document(self, doc: Doc) -> None:
        comments = doc.get("comments") or {}
        for key, name in HEADER.items():
            value: Any = doc.get(name)
            if key in ("saidas_condicionais", "desfechos", "guardrails", "alcadas") and not value:
                continue
            self.comment(comments.get(key), 0)
            if key == "alcadas":
                self.emit("alcadas:")
                for alcada, roles in value.items():
                    self.emit(f"  {alcada}: {', '.join(roles)}")
            elif key == "limites":
                self.emit("limites:")
                for label, limit in LIMITS.items():
                    self.emit(f"  {label}: {value[limit]}")
            elif isinstance(value, list):
                empty = "nenhuma" if key == "entradas" else "nenhum" if key == "recursos" else ""
                self.emit(f"{key}: {', '.join(value) or empty}".rstrip())
            else:
                self.emit(f"{key}: {value}")
        self.emit()
        self.emit("passos:")
        self.block(doc["body"], 2, "p")

    def block(self, steps: list[dict[str, Any]], indent: int, prefix: str) -> None:
        for position, step in enumerate(steps, start=1):
            if position > 1 and (has_block(step) or has_block(steps[position - 2])):
                self.emit()
            self.comment(step.get("comment"), indent)
            step_id = f"{prefix}{position}"
            self.step_lines[step_id] = len(self.lines) + 1
            self.step(step, indent, step_id)

    def step(self, step: dict[str, Any], indent: int, step_id: str) -> None:
        pad = " " * indent
        kind = step["kind"]
        if kind == "action":
            targets = ", ".join(step["targets"])
            if step["op"] == "invoke":
                options = _invoke_options(step, indent)
                if options is None:
                    inline = f" com {_arguments(step['args'])}" if step.get("args") else ""
                    self.emit(f"{pad}{_invoke_head(step)}{inline}")
                else:
                    self.emit(f"{pad}{_invoke_head(step)}:")
                    for key, value in options:
                        self.emit(f"{pad}  {key}: {value}")
            elif step["op"] == "compute":
                inline = f" com {_arguments(step['args'])}" if step.get("args") else ""
                self.emit(f"{pad}{targets} = calcular {step['function']}{inline}")
            else:
                self.emit(f"{pad}{targets} = {step['args']['value']}")
        elif kind == "if":
            for number, branch in enumerate(step["branches"], start=1):
                if number == 1:
                    self.emit(f"{pad}se {branch['when']}:")
                elif branch["when"] == "otherwise":
                    self.emit(f"{pad}senao:")
                else:
                    self.emit(f"{pad}senao se {branch['when']}:")
                self.block(branch["body"], indent + 2, f"{step_id}.{number}.")
        elif kind == "switch":
            self.emit(f"{pad}escolher conforme {step['by']}:")
            for number, case in enumerate(step["branches"], start=1):
                if case["when"] == "otherwise":
                    self.emit(f"{pad}  outro:")
                else:
                    head = f"{pad}  quando {', '.join(literal(value) for value in case['when'])}:"
                    self.emit(head + (f"  # {case['comment']}" if case.get("comment") else ""))
                self.block(case["body"], indent + 4, f"{step_id}.{number}.")
        elif kind == "loop":
            self.emit(f"{pad}repetir ate {step['until']}, no maximo {step['max_iterations']} vezes:")
            self.block(step["body"], indent + 2, f"{step_id}.1.")
            if step["on_exhausted"] != "pause":
                self.emit(f"{pad}ao_esgotar: {treatment(step['on_exhausted'])}")
        elif kind == "foreach":
            parallel = f", em paralelo ate {step['parallel']}" if step.get("parallel") else ""
            self.emit(
                f"{pad}{step['targets'][0]} = para cada {step['item']} em {step['source']}, no maximo {step['max_items']} itens{parallel}:"
            )
            self.block(step["body"], indent + 2, f"{step_id}.1.")
            self.emit(f"{pad}  coletar {step['collect']}")
        elif kind == "interrupt":
            self.emit(f"{pad}solicitar a {step['role']}:")
            rows: list[tuple[str, Any]] = [
                ("pergunta", quote(step["question"]) if step.get("question") is not None else None),
                ("mostrar", ", ".join(step.get("show") or []) or None),
                ("campos", ", ".join(step.get("fields") or []) or None),
                ("alcada", step.get("alcada")),
                ("prazo", step.get("timeout")),
                ("ao_expirar", treatment(step["on_timeout"]) if step.get("on_timeout") is not None else None),
            ]
            for key, value in rows:
                if value is not None:
                    self.emit(f"{pad}  {key}: {value}")
        elif kind == "checkpoint":
            self.emit(f"{pad}checkpoint {quote(step['name'])}")
        elif kind == "call":
            inline = f" com {_arguments(step['args'])}" if step.get("args") else ""
            self.emit(f"{pad}{', '.join(step['targets'])} = chamar {step['aop']}.v{step['version']}{inline}")
        elif kind == "return":
            self.emit(f"{pad}devolver {', '.join(step['fields'])}".rstrip())
        elif kind == "end":
            self.emit(f"{pad}encerrar como {step['outcome']}")


def render(doc: Doc) -> tuple[str, dict[str, int]]:
    """O texto canonico e a linha em que cada passo comeca, pelo id posicional."""
    printer = _Printer()
    printer.document(doc)
    return "\n".join(printer.lines) + "\n", printer.step_lines


_COMPUTED = {"id", "line", "reads", "writes", "effect"}


def _raw(step: dict[str, Any]) -> dict[str, Any]:
    raw = {key: value for key, value in step.items() if key not in _COMPUTED}
    if step["kind"] in ("action", "call", "foreach"):
        raw["targets"] = list(step.get("writes", []))
    if "branches" in raw:
        raw["branches"] = [
            {**{key: value for key, value in branch.items() if key != "reads"}, "body": [_raw(item) for item in branch["body"]]}
            for branch in raw["branches"]
        ]
    if "body" in raw:
        raw["body"] = [_raw(item) for item in raw["body"]]
    return raw


def from_blueprint(blueprint: Blueprint) -> Doc:
    """O documento de um blueprint: tudo o que o arquiteto escreveu, sem o que o compilador calculou."""
    data = blueprint.model_dump(mode="json", by_alias=True)
    return {
        "aop": data["aop"],
        "version": data["version"],
        "name": data["name"],
        "description": data["description"],
        "inputs": data["contract"]["inputs"],
        "outputs": data["contract"]["outputs"],
        "optional_outputs": data["contract"]["optional_outputs"],
        "outcomes": [item for item in data["contract"]["outcomes"] if item != "concluido"],
        # Os recursos de AOPs chamadas tambem sao declarados no cabecalho (FNF-4).
        "resources": [item["name"] for item in data["scope"]["resources"]],
        "guardrails": [item["name"] for item in data["scope"]["guardrails"]],
        "alcadas": data["alcadas"],
        "limits": data["limits"]["declared"],
        "comments": data["comments"],
        "body": [_raw(step) for step in data["body"]],
    }


def text_of(blueprint: Blueprint) -> str:
    """O portugues estruturado de um blueprint publicado."""
    return render(from_blueprint(blueprint))[0]
