"""Leitura e gravacao de blueprint em YAML, com chaves em ordem fixa.

So converte texto em modelo e modelo em texto. Quem le e grava arquivos sao
`registry` e `trail`. A gravacao e deterministica: o mesmo blueprint produz
sempre o mesmo texto (docs/specs/blueprint.md, "Legivel em diff").
"""

from __future__ import annotations

from typing import Any

import yaml
from pydantic import ValidationError

from .blueprint import Blueprint
from .errors import BlueprintFormatError

# Ordem das chaves de um passo. As do cabecalho seguem a ordem do modelo.
_STEP_KEYS = [
    "id",
    "line",
    "kind",
    "comment",
    "effect",
    "op",
    "integration",
    "function",
    "by",
    "role",
    "question",
    "show",
    "fields",
    "alcada",
    "name",
    "aop",
    "version",
    "item",
    "source",
    "max_items",
    "parallel",
    "collect",
    "until",
    "max_iterations",
    "outcome",
    "reads",
    "args",
    "instruction",
    "postcondition",
    "adjustable_by",
    "attempts",
    "timeout",
    "on_timeout",
    "on_exhausted",
    "writes",
    "branches",
    "body",
]
_BRANCH_KEYS = ["when", "comment", "reads", "body"]

# Valores escritos em uma linha so.
_FLOW_VALUES = {"declared", "computed", "args", "on_timeout", "on_exhausted", "when"}
_FLOW_ITEMS = {"resources", "guardrails"}
# Listas com um item por linha, para um diff por dependencia.
_BLOCK_LISTS = {"calls"}
# Chaves obrigatorias que podem estar vazias.
_KEEP_EMPTY = {"continue_with"}
_BLOCK_BEFORE = {"contract", "scope", "alcadas", "limits", "calls", "signature", "source", "body"}


class _Flow:
    def __init__(self, value: Any) -> None:
        self.value = value


class _Dumper(yaml.SafeDumper):
    def increase_indent(self, flow: bool = False, indentless: bool = False) -> None:
        return super().increase_indent(flow, False)


def _represent_flow(dumper: yaml.SafeDumper, data: _Flow) -> yaml.Node:
    if isinstance(data.value, dict):
        return dumper.represent_mapping("tag:yaml.org,2002:map", data.value, flow_style=True)
    return dumper.represent_sequence("tag:yaml.org,2002:seq", data.value, flow_style=True)


def _represent_str(dumper: yaml.SafeDumper, data: str) -> yaml.Node:
    style = '"' if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Dumper.add_representer(_Flow, _represent_flow)
_Dumper.add_representer(str, _represent_str)


def _is_empty(value: Any) -> bool:
    return value is None or value == [] or value == {}


def _prune(value: Any) -> Any:
    """Remove chaves ausentes ou vazias, de dentro para fora."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            item = _prune(item)
            if key in _KEEP_EMPTY or not _is_empty(item):
                out[key] = item
        return out
    if isinstance(value, list):
        return [_prune(item) for item in value]
    return value


def _is_scalar_list(value: Any) -> bool:
    return isinstance(value, list) and all(not isinstance(item, dict | list) for item in value)


def _ordered(mapping: dict[str, Any], order: list[str]) -> dict[str, Any]:
    return {key: mapping[key] for key in order if key in mapping}


def _layout(value: Any, key: str | None = None) -> Any:
    if key in _FLOW_VALUES:
        return _Flow(value) if isinstance(value, dict | list) else value
    if isinstance(value, dict):
        if "kind" in value and "id" in value:
            value = _ordered(value, _STEP_KEYS)
        elif "when" in value and "body" in value:
            value = _ordered(value, _BRANCH_KEYS)
        return {k: _layout(v, k) for k, v in value.items()}
    if isinstance(value, list):
        if key in _BLOCK_LISTS:
            return value
        if _is_scalar_list(value):
            return _Flow(value)
        if key in _FLOW_ITEMS:
            return [_Flow(item) for item in value]
        return [_layout(item) for item in value]
    return value


def _space_out(text: str) -> str:
    """Linha em branco antes de cada secao e entre os passos do corpo."""
    lines: list[str] = []
    in_body = False
    first_step = True
    for line in text.splitlines():
        top_key = line.split(":", 1)[0] if line and not line[0].isspace() else None
        if top_key is not None:
            in_body = top_key == "body"
            if top_key in _BLOCK_BEFORE:
                lines.append("")
        elif in_body and line.startswith("  - "):
            if not first_step:
                lines.append("")
            first_step = False
        lines.append(line)
    return "\n".join(lines) + "\n"


def dumps(blueprint: Blueprint) -> str:
    data = _prune(blueprint.model_dump(mode="json", by_alias=True))
    text = yaml.dump(
        _layout(data),
        Dumper=_Dumper,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=10**9,
    )
    return _space_out(text)


def loads(text: str) -> Blueprint:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise BlueprintFormatError(f"YAML invalido: {error}") from error
    if not isinstance(data, dict):
        raise BlueprintFormatError("o blueprint precisa ser um mapa YAML")
    try:
        return Blueprint.model_validate(data)
    except ValidationError as error:
        details = "; ".join(f"{'.'.join(str(part) for part in item['loc']) or '(raiz)'}: {item['msg']}" for item in error.errors())
        raise BlueprintFormatError(f"blueprint invalido: {details}") from error
