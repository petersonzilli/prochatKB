"""O compilador: do documento ao blueprint verificado (docs/specs/compilador.md).

Ele confere o que o arquiteto declarou. Nao divide passos, nao fatora trechos e
nao corrige nomes. Quando algo nao confere, explica e para (INT-14, INT-20 a
INT-26). Os erros de uma etapa so aparecem se as etapas anteriores passaram.
"""

from __future__ import annotations

import copy
import json
import math
import re
from collections.abc import Collection, Iterable
from typing import Any

from pydantic import ValidationError

import aopkb
from aopkb.catalog.loader import Catalog
from aopkb.core import expressions
from aopkb.core.blueprint import OTHERWISE, Blueprint
from aopkb.core.contracts import IntegrationSpec
from aopkb.core.durations import from_seconds, to_seconds
from aopkb.core.errors import AopkbError, NotFoundError
from aopkb.core.ids import AopRef, sha256_hex
from aopkb.core.ports import BlueprintSource
from aopkb.language import Doc, Problem, render

NAMES, FNF1, FNF2, FNF3, FNF4, BOUNDS, PARALLEL = range(1, 8)
_TEXT_LIKE = {"Texto", "Cnpj", "Uf", "Data", "DataHora", "Duracao"}
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


class CompileError(AopkbError):
    def __init__(self, problems: list[Problem], text: str = "") -> None:
        super().__init__("\n\n".join(str(problem) for problem in problems))
        self.problems = problems
        self.text = text  # o texto canonico a que as linhas se referem


def _base(type_expr: str) -> str:
    return type_expr.strip().removesuffix("?")


def _optional(type_expr: str) -> bool:
    return type_expr.strip().endswith("?")


def fingerprint(step: dict[str, Any]) -> Any:
    """O que um passo faz, sem nome, comentario, id nem linha. Base da busca de copias exatas (FNF-3)."""
    out: dict[str, Any] = {}
    for key, value in sorted(step.items()):
        if key in ("id", "line", "src", "comment", "reads", "writes", "effect") or key.startswith("_") or value in (None, [], {}):
            continue
        if key == "branches":
            out[key] = [{"when": branch["when"], "body": [fingerprint(item) for item in branch["body"]]} for branch in value]
        elif key == "body":
            out[key] = [fingerprint(item) for item in value]
        else:
            out[key] = value
    return out


def sequence_hash(steps: list[dict[str, Any]]) -> str:
    return sha256_hex(json.dumps([fingerprint(step) for step in steps], sort_keys=True, ensure_ascii=False))[:16]


def _blocks(body: list[dict[str, Any]]) -> Iterable[list[dict[str, Any]]]:
    yield body
    for step in body:
        for branch in step.get("branches") or []:
            yield from _blocks(branch["body"])
        if "body" in step:
            yield from _blocks(step["body"])


def _walk(body: list[dict[str, Any]]) -> Iterable[dict[str, Any]]:
    for block in _blocks(body):
        yield from block


class _Compiler:
    def __init__(
        self, doc: Doc, catalog: Catalog, source: BlueprintSource, published: Iterable[Blueprint], distinct: Collection[str]
    ) -> None:
        self.doc = copy.deepcopy(doc)
        self.catalog = catalog
        self.contracts = catalog.contracts
        self.source = source
        self.published = list(published)
        self.distinct = set(distinct)
        self.text, self.lines = render(self.doc)
        self.text_lines = self.text.splitlines()
        self.problems: list[tuple[int, Problem]] = []
        self.ref = AopRef(doc["aop"], doc["version"])
        self.outcomes = set(doc.get("outcomes") or [])
        self.roles = set(catalog.domains.get("papeis") or [])
        self.enum_values = {value for definition in self.contracts.types.values() for value in (definition.enum or [])}
        self.children: dict[str, Blueprint] = {}
        self.written_at: dict[str, int] = {}
        self._number(self.doc["body"], "p")

    # --- apoio ---

    def _number(self, steps: list[dict[str, Any]], prefix: str) -> None:
        for position, step in enumerate(steps, start=1):
            step["id"] = f"{prefix}{position}"
            step["line"] = self.lines[step["id"]]
            for target in step.get("targets") or step.get("fields") or []:
                if step["kind"] != "return":
                    self.written_at.setdefault(target, step["line"])
            for number, branch in enumerate(step.get("branches") or [], start=1):
                self._number(branch["body"], f"{step['id']}.{number}.")
            if "body" in step:
                self._number(step["body"], f"{step['id']}.1.")

    def _header_line(self, key: str) -> int:
        for number, line in enumerate(self.text_lines, start=1):
            if line.startswith(f"{key}:"):
                return number
        return 1

    def error(self, stage: int, code: str, line: int, message: str, hint: str = "") -> None:
        excerpt = self.text_lines[line - 1] if 0 < line <= len(self.text_lines) else ""
        self.problems.append((stage, Problem(code, line, message, excerpt, hint)))

    def _failed(self) -> list[Problem]:
        if not self.problems:
            return []
        first = min(stage for stage, _ in self.problems)
        return [problem for stage, problem in self.problems if stage == first]

    # --- tipos ---

    def field_type(self, name: str, line: int) -> str | None:
        field = self.contracts.fields.get(name)
        if field is None:
            close = sorted(self.contracts.fields, key=lambda other: -len(set(other) & set(name)))[:3]
            self.error(
                NAMES,
                "C101",
                line,
                f'campo que nao existe no catalogo: "{name}"',
                f"Campos parecidos no catalogo: {', '.join(close)}. Um campo novo entra primeiro no catalogo de campos.",
            )
            return None
        return field.tipo

    def path_type(self, path: str, line: int) -> str | None:
        root, *members = path.split(".")
        current = self.field_type(root, line)
        for member in members:
            if current is None:
                return None
            definition = self.contracts.types.get(_base(current))
            if _base(current) == "Qualquer":
                return "Qualquer"
            if definition is None or not definition.registro or member not in definition.registro:
                self.error(
                    NAMES,
                    "C101",
                    line,
                    f'"{path}": o tipo {_base(current)} nao tem o membro "{member}"',
                    f"Membros de {_base(current)}: {', '.join((definition.registro or {}) if definition else []) or 'nenhum'}.",
                )
                return None
            current = definition.registro[member]
        return current

    def _enum_of(self, type_expr: str) -> list[str] | None:
        definition = self.contracts.types.get(_base(type_expr))
        return definition.enum if definition else None

    def compatible(self, source: Any, target: str | None) -> bool:
        """`source` pode ocupar um lugar de tipo `target`? A falta de valor e conferida em execucao."""
        if source is None or target is None:
            return True
        want = _base(target)
        if isinstance(source, tuple):  # valor escrito no texto: de enumeracao, ou texto entre aspas
            values = self._enum_of(want)
            if want == "Qualquer" or (values is not None and source[1] in values):
                return True
            return source[0] == "text" and want in _TEXT_LIKE
        have = _base(source)
        if "Qualquer" in (have, want) or have == want:
            return True
        if {have, want} <= {"Inteiro", "Decimal"}:
            return True
        if have.startswith("Lista[") and want.startswith("Lista["):
            return self.compatible(have[6:-1], want[6:-1])
        have_enum, want_enum = self._enum_of(have), self._enum_of(want)
        if have_enum is not None and want_enum is not None:
            return set(have_enum) <= set(want_enum)  # um conjunto menor de rotas cabe no maior
        return "Texto" in (have, want) and {have, want} <= _TEXT_LIKE

    def infer(self, text: str, available: set[str], line: int, stage: int = FNF2) -> tuple[Any, set[str]]:
        """O tipo de uma expressao e os campos que ela le."""
        reads: set[str] = set()

        def visit(node: expressions.Node) -> Any:
            kind = node[0]
            if kind == "lit":
                value = node[1]
                if isinstance(value, bool):
                    return "Logico"
                if isinstance(value, int):
                    return "Inteiro"
                if isinstance(value, float):
                    return "Decimal"
                return "Data" if _DATE_RE.fullmatch(value) else ("text", value)
            if kind == "dur":
                return "Duracao"
            if kind == "name":
                path = node[1]
                root = path.split(".", 1)[0]
                if root in self.contracts.fields:
                    reads.add(root)
                    if root not in available:
                        later = self.written_at.get(root)
                        self.error(
                            FNF2,
                            "C203",
                            line,
                            f'campo lido antes de existir: "{root}"',
                            f"Campos disponiveis neste ponto: {', '.join(sorted(available)) or 'nenhum'}."
                            + (f' "{root}" e gravado na linha {later}.' if later else f' Nenhum passo grava "{root}".'),
                        )
                    return self.path_type(path, line)
                if "." not in path and path in self.enum_values:
                    return ("enum", path)
                self.error(NAMES, "C101", line, f'"{path}" nao e um campo nem um valor de enumeracao do catalogo')
                return None
            if kind == "fn":
                visit(node[2])
                return "Logico" if node[1] == "vazio" else "Inteiro"
            if kind == "not":
                self._logical(visit(node[1]), line)
                return "Logico"
            if kind in ("and", "or"):
                self._logical(visit(node[1]), line)
                self._logical(visit(node[2]), line)
                return "Logico"
            left, right = visit(node[2]), visit(node[3])
            if isinstance(left, tuple) and isinstance(right, tuple):
                matches = True
            elif isinstance(right, tuple):
                matches = self.compatible(right, left)
            else:
                matches = self.compatible(left, right) or (isinstance(left, str) and self.compatible(right, left))
            if not matches:
                self.error(stage, "C201", line, f"comparacao entre tipos diferentes: {self._show(left)} {node[1]} {self._show(right)}")
            return "Logico"

        return visit(expressions.parse(text)), reads

    @staticmethod
    def _show(type_expr: Any) -> str:
        if isinstance(type_expr, tuple):
            return f'o {"texto" if type_expr[0] == "text" else "valor"} "{type_expr[1]}"'
        return str(type_expr)

    def _logical(self, type_expr: Any, line: int) -> None:
        if type_expr is not None and (isinstance(type_expr, tuple) or _base(type_expr) not in ("Logico", "Qualquer")):
            self.error(
                FNF2,
                "C202",
                line,
                f"a condicao nao e logica: {self._show(type_expr)}",
                "Uma condicao compara campos e valores, ou le um campo de tipo Logico.",
            )

    def condition(self, text: str, available: set[str], line: int) -> set[str]:
        type_expr, reads = self.infer(text, available, line)
        self._logical(type_expr, line)
        return reads

    def arguments(self, step: dict[str, Any], contract: dict[str, str], what: str, available: set[str]) -> set[str]:
        """Confere os argumentos contra os parametros: nomes (C104) e tipos (C201)."""
        line, reads = step["line"], set()
        for name in step["args"]:
            if name not in contract:
                self.error(
                    NAMES,
                    "C104",
                    line,
                    f'argumento que nao corresponde a um parametro de {what}: "{name}"',
                    f"Parametros de {what}: {', '.join(contract) or 'nenhum'}.",
                )
        for name, type_expr in contract.items():
            if name not in step["args"]:
                if not _optional(type_expr):
                    self.error(
                        NAMES, "C104", line, f'falta o argumento "{name}" de {what}', f"Parametros de {what}: {', '.join(contract)}."
                    )
                continue
            have, read = self.infer(step["args"][name], available, line)
            reads |= read
            if not self.compatible(have, type_expr):
                self.error(
                    FNF2, "C201", line, f'tipo do argumento "{name}" diferente do parametro: {self._show(have)}, esperado {type_expr}'
                )
        return reads

    def targets(self, step: dict[str, Any], outputs: list[tuple[str, str]], what: str, *, minimum: int | None = None) -> None:
        """Confere os campos de destino contra as saidas, pela ordem do contrato (D-37)."""
        line, targets = step["line"], step["targets"]
        least = len(outputs) if minimum is None else minimum
        if not least <= len(targets) <= len(outputs):
            names = ", ".join(name for name, _ in outputs) or "nenhuma"
            self.error(
                NAMES,
                "C104",
                line,
                f"{len(targets)} destinos para {len(outputs)} saidas de {what}",
                f"Saidas de {what}, em ordem: {names}.",
            )
            return
        for target, (name, type_expr) in zip(targets, outputs, strict=False):
            have = self.field_type(target, line)
            if have is not None and not self.compatible(type_expr, have):
                self.error(FNF2, "C201", line, f'"{target}" e {have}, mas a saida "{name}" de {what} e {type_expr}')

    def child(self, step: dict[str, Any]) -> Blueprint | None:
        ref = f"{step['aop']}.v{step['version']}"
        if ref not in self.children:
            try:
                self.children[ref] = self.source.get(AopRef(step["aop"], step["version"])).blueprint()
            except NotFoundError:
                self.error(
                    NAMES,
                    "C103",
                    step["line"],
                    f"AOP ou versao chamada que nao existe: {ref}",
                    "Publique a AOP chamada antes, ou corrija o identificador e a versao.",
                )
                return None
        return self.children[ref]

    # --- etapas 1 a 3: nomes, decomposicao e tipagem ---

    def header(self) -> None:
        doc = self.doc
        for key, label in (("inputs", "entradas"), ("outputs", "saidas"), ("optional_outputs", "saidas_condicionais")):
            for name in doc.get(key) or []:
                self.field_type(name, self._header_line(label))
        for name in doc.get("resources") or []:
            if name not in self.catalog.resources:
                self.error(NAMES, "C102", self._header_line("recursos"), f'recurso que nao existe no catalogo: "{name}"')
        for name in doc.get("guardrails") or []:
            if name not in self.contracts.guardrails:
                self.error(NAMES, "C102", self._header_line("guardrails"), f'guardrail que nao existe no catalogo: "{name}"')
        for alcada, roles in (doc.get("alcadas") or {}).items():
            for role in roles:
                if role not in self.roles:
                    self.error(
                        NAMES,
                        "C102",
                        self._header_line("alcadas"),
                        f'papel desconhecido na alcada "{alcada}": "{role}"',
                        f"Papeis reconhecidos: {', '.join(sorted(self.roles))}.",
                    )

    def flow(self, body: list[dict[str, Any]], available: set[str], *, in_loop: bool = False) -> tuple[set[str], bool]:
        """Percorre um bloco com os campos disponiveis. Devolve os disponiveis ao fim e se o bloco termina a chamada."""
        available = set(available)
        for step in body:
            step["reads"], step["writes"] = [], []
            getattr(self, f"_{step['kind']}")(step, available, in_loop)
            available |= set(step["writes"])
            if step["kind"] in ("return", "end") or step.get("_ends"):
                return available, True
        return available, False

    def _action(self, step: dict[str, Any], available: set[str], _in_loop: bool) -> None:
        line, op = step["line"], step["op"]
        step["effect"] = "none"
        if op == "assign":
            have, reads = self.infer(step["args"]["value"], available, line)
            want = self.field_type(step["targets"][0], line)
            if not self.compatible(have, want):
                self.error(FNF2, "C201", line, f'"{step["targets"][0]}" e {want} e recebe {self._show(have)}')
            step["reads"], step["writes"] = sorted(reads), step["targets"]
            return
        name = step.get("integration") or step.get("function") or ""
        spec = self.contracts.integrations.get(name)
        expected_local = op == "compute"
        if spec is None or (spec.via == "local") != expected_local:
            kind = "funcao de calculo" if expected_local else "integracao"
            options = sorted(key for key, value in self.contracts.integrations.items() if (value.via == "local") == expected_local)
            self.error(NAMES, "C102", line, f'{kind} que nao existe no catalogo: "{name}"', f"No catalogo: {', '.join(options)}.")
            for target in step["targets"]:
                self.field_type(target, line)
            step["writes"] = step["targets"]
            return
        step["effect"] = spec.effect
        reads = self.arguments(step, spec.inputs, f"`{name}`", available)
        self.targets(step, list(spec.outputs.items()), f"`{name}`")
        if op == "invoke":
            # FNF-1: um efeito por acao, com o que o efeito exige.
            if (spec.effect == "model") != (step.get("instruction") is not None):
                self.error(
                    FNF1,
                    "C151",
                    line,
                    "`instrucao` ausente em acao de modelo" if spec.effect == "model" else "`instrucao` em acao que nao aciona modelo",
                    "So uma integracao de efeito `model` recebe `instrucao`, e ela e obrigatoria.",
                )
            if spec.effect == "browser" and not step.get("postcondition"):
                self.error(
                    FNF1,
                    "C152",
                    line,
                    "`pos_condicao` ausente em acao de navegador",
                    "Diga o que precisa ser verdade depois da acao. Exemplo: pos_condicao: paginas_consultadas >= 1",
                )
            if step.get("postcondition"):
                reads |= self.condition(step["postcondition"], available | set(step["targets"]), line) - set(step["targets"])
            if step.get("on_exhausted") is not None and isinstance(step["on_exhausted"], dict):
                self._outcome(step["on_exhausted"].get("end"), line)
                step["_ends_maybe"] = True
        step["reads"], step["writes"] = sorted(reads), step["targets"]

    def _outcome(self, outcome: str | None, line: int) -> None:
        if outcome is not None and outcome not in self.outcomes:
            self.error(
                FNF2,
                "C207",
                line,
                f'desfecho nao declarado: "{outcome}"',
                f"Desfechos declarados em `desfechos`: {', '.join(sorted(self.outcomes)) or 'nenhum'}.",
            )

    def _if(self, step: dict[str, Any], available: set[str], in_loop: bool) -> None:
        ends: list[set[str]] = []
        all_end = True
        for branch in step["branches"]:
            branch["reads"] = [] if branch["when"] == OTHERWISE else sorted(self.condition(branch["when"], available, step["line"]))
            after, terminates = self.flow(branch["body"], available, in_loop=in_loop)
            if not terminates:
                ends.append(after)
                all_end = False
        has_else = step["branches"][-1]["when"] == OTHERWISE
        if has_else and ends:
            step["writes"] = sorted(set.intersection(*ends) - available)  # so o que existe ao fim de todos os ramos
        step["_ends"] = has_else and all_end

    def _switch(self, step: dict[str, Any], available: set[str], in_loop: bool) -> None:
        line = step["line"]
        on_type, reads = self.infer(step["by"], available, line)
        values = self._enum_of(on_type) if isinstance(on_type, str) else None
        ends: list[set[str]] = []
        for case in step["branches"]:
            first = case["body"][0]["line"] - 1 if case["body"] else line
            for value in case["when"] if case["when"] != OTHERWISE else []:
                if values is not None and value not in values:
                    self.error(
                        FNF2,
                        "C201",
                        first,
                        f'o caso "{value}" nao e um valor de {_base(on_type)}',
                        f"Valores de {_base(on_type)}: {', '.join(values)}.",
                    )
            after, terminates = self.flow(case["body"], available, in_loop=in_loop)
            if not terminates:
                ends.append(after)
        if ends:
            step["writes"] = sorted(set.intersection(*ends) - available)  # so o que existe ao fim de todos os casos
        step["reads"] = sorted(reads)
        step["_ends"] = not ends

    def _loop(self, step: dict[str, Any], available: set[str], in_loop: bool) -> None:
        after, _ = self.flow(step["body"], available, in_loop=in_loop)
        step["reads"] = sorted(self.condition(step["until"], after, step["line"]))
        step["writes"] = sorted(after - available)
        if isinstance(step["on_exhausted"], dict):
            self._outcome(step["on_exhausted"].get("end"), step["line"])

    def _foreach(self, step: dict[str, Any], available: set[str], _in_loop: bool) -> None:
        line = step["line"]
        source_type, reads = self.infer(step["source"], available, line)
        item_type = self.field_type(step["item"], line)
        target_type = self.field_type(step["targets"][0], line)
        if isinstance(source_type, str) and item_type and _base(source_type) not in ("Qualquer", f"Lista[{_base(item_type)}]"):
            self.error(
                FNF2,
                "C201",
                line,
                f'"{step["source"]}" e {source_type}, mas o item "{step["item"]}" e {item_type}',
                f"A origem de um `para cada` e uma lista do tipo do item: Lista[{_base(item_type)}].",
            )
        after, _ = self.flow(step["body"], available | {step["item"]}, in_loop=True)
        for inner in _walk(step["body"]):
            for target in inner.get("targets") or (inner.get("fields") if inner["kind"] == "interrupt" else []) or []:
                if target in available or target == step["item"]:
                    self.error(
                        FNF2,
                        "C206",
                        inner["line"],
                        f'o bloco de `para cada` grava um campo de fora: "{target}"',
                        "Cada item tem estado proprio. Grave em um campo novo e use `coletar` para levar o resultado.",
                    )
            reads |= {name for name in inner.get("reads", []) if name in available}
            for branch in inner.get("branches") or []:
                reads |= {name for name in branch.get("reads", []) if name in available}
        if step["collect"] not in after - available:
            self.error(FNF2, "C203", line, f'o bloco nao grava o campo coletado: "{step["collect"]}"')
        collect_type = self.field_type(step["collect"], line)
        if target_type and collect_type and _base(target_type) != f"Lista[{_base(collect_type)}]":
            self.error(
                FNF2,
                "C201",
                line,
                f'"{step["targets"][0]}" e {target_type}, mas coleta "{step["collect"]}", que e {collect_type}',
                f"O campo da lista precisa ser Lista[{_base(collect_type)}].",
            )
        step["reads"], step["writes"] = sorted(reads), step["targets"]

    def _interrupt(self, step: dict[str, Any], available: set[str], _in_loop: bool) -> None:
        line = step["line"]
        if step["role"] not in self.roles:
            self.error(
                NAMES, "C102", line, f'papel desconhecido: "{step["role"]}"', f"Papeis reconhecidos: {', '.join(sorted(self.roles))}."
            )
        reads: set[str] = set()
        for path in step["show"]:
            root = path.split(".", 1)[0]
            if self.path_type(path, line) is not None:
                reads.add(root)
                if root not in available:
                    self.error(
                        FNF2,
                        "C203",
                        line,
                        f'campo lido antes de existir: "{root}"',
                        f"Campos disponiveis neste ponto: {', '.join(sorted(available))}.",
                    )
        for name in step["fields"]:
            self.field_type(name, line)
        if not step["fields"] or step.get("question") is None:
            self.error(NAMES, "C104", line, "`solicitar` precisa de `pergunta` e de `campos`")
        writes = list(step["fields"])
        on_timeout = step.get("on_timeout")
        if isinstance(on_timeout, dict):
            self._outcome(on_timeout.get("end"), line)
            values = on_timeout.get("continue_with")
            if values is not None:
                for name, value in values.items():
                    if name not in step["fields"]:
                        self.error(NAMES, "C104", line, f'`ao_expirar` grava "{name}", que nao esta em `campos`')
                    elif name in self.contracts.fields and self.contracts.check_field(name, value):
                        self.error(
                            FNF2, "C201", line, f'`ao_expirar`: "{value}" nao e um valor de {self.contracts.fields[name].tipo} ("{name}")'
                        )
                # Ao expirar, so os campos de `seguir com` existem. Os outros nao podem ser lidos adiante.
                writes = [name for name in step["fields"] if name in values]
        step["reads"], step["writes"] = sorted(reads), writes
        step["_fields"] = list(step["fields"])

    def _checkpoint(self, step: dict[str, Any], _available: set[str], _in_loop: bool) -> None:
        pass

    def _call(self, step: dict[str, Any], available: set[str], in_loop: bool) -> None:
        line = step["line"]
        ref = f"{step['aop']}.v{step['version']}"
        child = self.child(step)
        if child is None:
            for target in step["targets"]:
                self.field_type(target, line)
            step["writes"] = step["targets"]
            return
        contract = {name: self.contracts.fields[name].tipo for name in child.contract.inputs if name in self.contracts.fields}
        reads = self.arguments(step, contract, f"`{ref}`", available)
        outputs = [
            (name, self.contracts.fields[name].tipo)
            for name in child.contract.outputs + child.contract.optional_outputs
            if name in self.contracts.fields
        ]
        self.targets(step, outputs, f"`{ref}`", minimum=len(child.contract.outputs))
        if not in_loop:  # em um `para cada`, o desfecho encerra so o item
            for outcome in child.contract.outcomes:
                if outcome != "concluido":
                    self._outcome(outcome, line)
        step["reads"], step["writes"] = sorted(reads), step["targets"]

    def _return(self, step: dict[str, Any], available: set[str], _in_loop: bool) -> None:
        line = step["line"]
        outputs, optional = self.doc.get("outputs") or [], self.doc.get("optional_outputs") or []
        for name in step["fields"]:
            if name not in outputs and name not in optional:
                self.error(FNF2, "C204", line, f'`devolver` cita "{name}", que nao esta em `saidas` nem em `saidas_condicionais`')
            elif name not in available:
                self.error(
                    FNF2,
                    "C204",
                    line,
                    f'saida ausente neste caminho: "{name}"',
                    f"Campos disponiveis neste ponto: {', '.join(sorted(available))}.",
                )
        for name in outputs:
            if name not in step["fields"]:
                self.error(
                    FNF2, "C204", line, f'saida obrigatoria ausente em `devolver`: "{name}"', f"Saidas obrigatorias: {', '.join(outputs)}."
                )
        step["reads"] = list(step["fields"])

    def _end(self, step: dict[str, Any], _available: set[str], _in_loop: bool) -> None:
        self._outcome(step["outcome"], step["line"])

    # --- etapa 4: fatoracao ---

    def factoring(self) -> None:
        seen: set[str] = set()

        def visit(ref: str, trail: list[str]) -> None:
            aop = ref.rsplit(".v", 1)[0]
            if aop == self.doc["aop"]:
                self.error(
                    FNF3,
                    "C301",
                    self._call_line(trail[0] if trail else ref),
                    "ciclo de chamadas: " + " -> ".join([str(self.ref), *trail, ref]),
                    "Uma AOP nao pode chamar a si mesma, nem direta nem indiretamente.",
                )
                return
            if ref in seen:
                return
            seen.add(ref)
            try:
                blueprint = self.children.get(ref) or self.source.get(AopRef.parse(ref)).blueprint()
            except NotFoundError:
                return
            for called in blueprint.calls:
                visit(called, [*trail, ref])

        for step in _walk(self.doc["body"]):
            if step["kind"] == "call":
                visit(f"{step['aop']}.v{step['version']}", [])

        # Copias exatas: uma sequencia de dois ou mais passos que aparece em mais de um lugar.
        places: dict[str, list[tuple[str, int, int]]] = {}

        def windows(body: list[dict[str, Any]], owner: str) -> None:
            for block in _blocks(body):
                index = 0
                while index + 1 < len(block):
                    pair = json.dumps([fingerprint(block[index]), fingerprint(block[index + 1])], sort_keys=True, ensure_ascii=False)
                    places.setdefault(pair, []).append((owner, block[index].get("line", 0), index))
                    index += 1

        windows(self.doc["body"], "")
        for blueprint in self.published:
            if blueprint.aop != self.doc["aop"]:
                data = blueprint.model_dump(mode="json", by_alias=True)["body"]
                windows(_as_raw(data), str(blueprint.ref))
        reported: set[int] = set()
        for pair, found in places.items():
            own = [place for place in found if place[0] == ""]
            if not own or len(found) < 2:
                continue
            digest = sha256_hex(pair)[:16]
            if digest in self.distinct:
                continue
            for _owner, line, _index in own:
                if line - 1 in reported:  # continuacao de uma copia ja apontada
                    reported.add(line)
                    continue
                reported.add(line)
                others = sorted({f"{owner or 'esta AOP'} (linha {other})" for owner, other, _ in found if (owner, other) != ("", line)})
                self.error(
                    FNF3,
                    "C302",
                    line,
                    "copia exata de um trecho que aparece em outro lugar: " + ", ".join(others),
                    f'Fatore o trecho em uma AOP propria, ou declare os trechos distintos: aopkb aop distinto {digest} --justificativa "..."',
                )

    def _call_line(self, ref: str) -> int:
        for step in _walk(self.doc["body"]):
            if step["kind"] == "call" and f"{step['aop']}.v{step['version']}" == ref:
                return step["line"]
        return 1

    # --- etapa 5: escopo ---

    def scope(self) -> dict[str, Any]:
        declared = list(self.doc.get("resources") or [])
        origin: dict[str, str] = {}
        used_at: dict[str, int] = {}
        for step in _walk(self.doc["body"]):
            if step["kind"] == "action" and step["op"] == "invoke":
                spec = self.contracts.integrations[step["integration"]]
                if spec.resource:
                    origin.setdefault(spec.resource, str(self.ref))
                    used_at.setdefault(spec.resource, step["line"])
            elif step["kind"] == "call":
                child = self.children[f"{step['aop']}.v{step['version']}"]
                for entry in child.scope.resources:
                    origin.setdefault(entry.name, entry.origin)
                    used_at.setdefault(entry.name, step["line"])
            for alcada in (step.get("alcada"), step.get("adjustable_by")):
                if alcada and alcada not in (self.doc.get("alcadas") or {}):
                    self.error(
                        FNF4,
                        "C403",
                        step["line"],
                        f'alcada usada e nao declarada: "{alcada}"',
                        f"Alcadas declaradas no cabecalho: {', '.join(self.doc.get('alcadas') or {}) or 'nenhuma'}.",
                    )
        for name, line in used_at.items():
            if name not in declared:
                self.error(
                    FNF4,
                    "C401",
                    line,
                    f'recurso usado e nao declarado: "{name}"',
                    f"Acrescente `{name}` a `recursos`. Ele e exigido por {origin[name]}.",
                )
        for name in declared:
            if name not in used_at:
                self.error(
                    FNF4,
                    "C402",
                    self._header_line("recursos"),
                    f'recurso declarado e nao usado: "{name}"',
                    "Remova o recurso de `recursos`. Uma AOP so recebe o que usa.",
                )
        return {
            "resources": [{"name": name, "from": origin[name]} for name in declared if name in origin],
            "guardrails": [{"name": name, "from": str(self.ref)} for name in self.doc.get("guardrails") or []],
        }

    # --- etapa 6: limites ---

    def bounds(self) -> dict[str, Any]:
        def block(body: list[dict[str, Any]]) -> tuple[int, int, int]:
            machine = human = model = 0
            for step in body:
                one = single(step)
                machine, human, model = machine + one[0], human + one[1], model + one[2]
            return machine, human, model

        def single(step: dict[str, Any]) -> tuple[int, int, int]:
            kind = step["kind"]
            if kind == "action" and step["op"] == "invoke":
                spec = self.contracts.integrations[step["integration"]]
                attempts = step.get("attempts") or spec.attempts
                seconds = attempts * to_seconds(step.get("timeout") or spec.timeout)
                return seconds, 0, attempts if spec.effect == "model" else 0
            if kind == "interrupt":
                if not step.get("timeout") or step.get("on_timeout") is None:
                    self.error(BOUNDS, "C501", step["line"], "interrupcao sem limite", "Toda interrupcao tem `prazo` e `ao_expirar`.")
                    return 0, 0, 0
                return 0, to_seconds(step["timeout"]), 0
            if kind in ("if", "switch"):
                results = [block(branch["body"]) for branch in step["branches"]]
                return max(r[0] for r in results), max(r[1] for r in results), max(r[2] for r in results)
            if kind == "loop":
                machine, human, model = block(step["body"])
                times = step["max_iterations"]
                return machine * times, human * times, model * times
            if kind == "foreach":
                machine, human, model = block(step["body"])
                items = step["max_items"]
                rounds = math.ceil(items / step["parallel"]) if step.get("parallel") else items
                # Um item que aguarda nao detem os outros (INT-34): as esperas humanas correm juntas.
                return machine * rounds, human, model * items
            if kind == "call":
                computed = self.children[f"{step['aop']}.v{step['version']}"].limits.computed
                return to_seconds(computed.machine_time or "0s"), to_seconds(computed.human_wait or "0s"), computed.model_calls or 0
            return 0, 0, 0

        machine, human, model = block(self.doc["body"])
        declared = self.doc["limits"]
        line = self._header_line("limites")
        for label, key, value, limit in (
            ("tempo_maquina", "machine_time", machine, to_seconds(declared["machine_time"])),
            ("espera_humana", "human_wait", human, to_seconds(declared["human_wait"])),
        ):
            if value > limit:
                self.error(
                    BOUNDS,
                    "C502",
                    line,
                    f"pior caso de {label} acima do teto: {from_seconds(value)}, teto {declared[key]}",
                    "Reduza tentativas, prazos ou tetos de laco, ou aumente o teto em `limites`.",
                )
        if model > declared["model_calls"]:
            self.error(
                BOUNDS,
                "C502",
                line,
                f"pior caso de chamadas_de_modelo acima do teto: {model}, teto {declared['model_calls']}",
                "Reduza tentativas ou tetos de laco, ou aumente o teto em `limites`.",
            )
        return {
            "declared": declared,
            "computed": {"machine_time": from_seconds(machine), "human_wait": from_seconds(human), "model_calls": model},
        }

    # --- etapa 7: paralelismo ---

    def _integrations_in(self, body: list[dict[str, Any]], seen: set[str]) -> dict[str, IntegrationSpec]:
        found: dict[str, IntegrationSpec] = {}
        for step in _walk(body):
            if step["kind"] == "action" and step.get("op") == "invoke":
                found[step["integration"]] = self.contracts.integrations[step["integration"]]
            elif step["kind"] == "call":
                ref = f"{step['aop']}.v{step['version']}"
                if ref in seen:
                    continue
                seen.add(ref)
                try:
                    blueprint = self.children.get(ref) or self.source.get(AopRef.parse(ref)).blueprint()
                except NotFoundError:
                    continue
                data = blueprint.model_dump(mode="json", by_alias=True)["body"]
                found.update(self._integrations_in(data, seen))
        return found

    def parallel(self) -> bool:
        certified = False
        for step in _walk(self.doc["body"]):
            if step["kind"] != "foreach" or not step.get("parallel"):
                continue
            certified = True
            for name, spec in self._integrations_in(step["body"], set()).items():
                if spec.access == "escrita" and not spec.independent_writes:
                    self.error(
                        PARALLEL,
                        "C601",
                        step["line"],
                        f"laco paralelo com escrita em recurso: `{name}` grava em `{spec.resource}`",
                        "Remova `em paralelo`, ou peca a Engenharia que declare a escrita independente por item no catalogo.",
                    )
                if step["parallel"] > spec.concurrency:
                    self.error(
                        PARALLEL,
                        "C602",
                        step["line"],
                        f"concorrencia acima do limite de `{name}`: em paralelo ate {step['parallel']}, limite {spec.concurrency}",
                        f"Use `em paralelo ate {spec.concurrency}` ou menos.",
                    )
        return certified

    # --- etapa 8: emissao ---

    def compile(self) -> Blueprint:
        self.header()
        _, terminates = self.flow(self.doc["body"], set(self.doc.get("inputs") or []))
        if not terminates:
            last = self.doc["body"][-1]
            self.error(
                FNF2,
                "C205",
                last["line"],
                "caminho que nao termina em `devolver` ou `encerrar`",
                "Todo caminho da AOP termina devolvendo as saidas ou encerrando com um desfecho.",
            )
        self._check()
        self.factoring()
        self._check()
        scope = self.scope()
        self._check()
        limits = self.bounds()
        self._check()
        certified = self.parallel()
        self._check()
        model = any(step.get("effect") == "model" for step in _walk(self.doc["body"])) or any(
            child.signature.ai_level > 0 for child in self.children.values()
        )
        calls: list[str] = []
        for step in _walk(self.doc["body"]):
            ref = f"{step.get('aop')}.v{step.get('version')}"
            if step["kind"] == "call" and ref not in calls:
                calls.append(ref)
        doc = self.doc
        data = {
            "aop": doc["aop"],
            "version": doc["version"],
            "name": doc["name"],
            "description": doc["description"],
            "comments": doc.get("comments") or {},
            "contract": {
                "inputs": doc.get("inputs") or [],
                "outputs": doc.get("outputs") or [],
                "optional_outputs": doc.get("optional_outputs") or [],
                "outcomes": ["concluido", *(doc.get("outcomes") or [])],
            },
            "scope": scope,
            "alcadas": doc.get("alcadas") or {},
            "limits": limits,
            "calls": calls,
            "signature": {
                "fnf": 4,
                "fnf3_search": "exact_only",
                "extensions": ["B", "O"] if certified else ["B"],
                "ai_level": 1 if model else 0,
            },
            "source": {"text_sha256": sha256_hex(self.text), "compiler": aopkb.__version__},
            "body": [_emit(step) for step in doc["body"]],
        }
        try:
            return Blueprint.model_validate(data)
        except ValidationError as error:
            details = "; ".join(f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}" for item in error.errors())
            raise CompileError([Problem("C000", 1, f"o blueprint gerado e invalido: {details}")], self.text) from error

    def _check(self) -> None:
        failed = self._failed()
        if failed:
            raise CompileError(sorted(failed, key=lambda problem: problem.line), self.text)


def _emit(step: dict[str, Any]) -> dict[str, Any]:
    out = {key: value for key, value in step.items() if key not in ("targets", "src") and not key.startswith("_") and value is not None}
    if "branches" in out:
        out["branches"] = [
            {**{key: value for key, value in b.items() if key != "body" and value is not None}, "body": [_emit(item) for item in b["body"]]}
            for b in out["branches"]
        ]
    if "body" in out:
        out["body"] = [_emit(item) for item in out["body"]]
    if step["kind"] == "interrupt":
        out["writes"] = step.get("_fields", out.get("writes", []))
    return out


def _as_raw(body: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Passos de um blueprint publicado, na forma em que o compilador compara trechos."""
    out = []
    for step in body:
        raw = {key: value for key, value in step.items() if key not in ("id", "reads", "writes", "effect")}
        if step["kind"] in ("action", "call", "foreach"):
            raw["targets"] = step.get("writes", [])
        if "branches" in raw:
            raw["branches"] = [{"when": b["when"], "body": _as_raw(b["body"])} for b in raw["branches"]]
        if "body" in raw:
            raw["body"] = _as_raw(raw["body"])
        out.append(raw)
    return out


def compile_doc(
    doc: Doc,
    catalog: Catalog,
    source: BlueprintSource,
    *,
    published: Iterable[Blueprint] = (),
    distinct: Collection[str] = (),
) -> Blueprint:
    """Compila um documento. Levanta `CompileError` com os erros da primeira etapa que falhar."""
    return _Compiler(doc, catalog, source, published, distinct).compile()
