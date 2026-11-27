"""Avaliacao das expressoes do blueprint (docs/specs/linguagem-aop.md, "Expressoes").

Um identificador e um campo quando sua raiz esta em `reads` do passo. Fora
disso, e um valor de enumeracao (D-36). A sintaxe fica em `core.expressions`.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from typing import Any

from aopkb.core.durations import to_seconds
from aopkb.core.expressions import ExpressionError, Node, parse, roots

__all__ = ["ExpressionError", "argument", "condition", "evaluate", "roots"]

_COMPARE: dict[str, Callable[[Any, Any], bool]] = {
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
}


def _lookup(path: str, state: dict[str, Any]) -> Any:
    root, *rest = path.split(".")
    if root not in state:
        raise ExpressionError(f"campo ausente no estado: {root}")
    value = state[root]
    for part in rest:
        # O executor nao infere dado ausente (INT-35): um membro que falta vale ausente.
        value = value.get(part) if isinstance(value, dict) else None
    return value


class _Dur(tuple):
    """Duracao literal, comparada em segundos."""


def _eval(node: Node, state: dict[str, Any], fields: Collection[str]) -> Any:
    kind = node[0]
    if kind == "lit":
        return node[1]
    if kind == "dur":
        return _Dur(("dur", node[1]))
    if kind == "name":
        path = node[1]
        if path.split(".", 1)[0] in fields:
            return _lookup(path, state)
        if "." in path:
            raise ExpressionError(f"`{path}` nao esta entre os campos lidos pelo passo")
        return path  # valor de enumeracao
    if kind == "fn":
        value = _eval(node[2], state, fields)
        if node[1] == "vazio":
            return value is None or value == "" or value == [] or value == {}
        if not isinstance(value, list | str | dict):
            raise ExpressionError("tamanho() exige lista, texto ou registro")
        return len(value)
    if kind == "not":
        return not _truth(_eval(node[1], state, fields))
    if kind == "and":
        return _truth(_eval(node[1], state, fields)) and _truth(_eval(node[2], state, fields))
    if kind == "or":
        return _truth(_eval(node[1], state, fields)) or _truth(_eval(node[2], state, fields))
    if kind == "cmp":
        left, right = _eval(node[2], state, fields), _eval(node[3], state, fields)
        if isinstance(left, _Dur) or isinstance(right, _Dur):
            left = to_seconds(left[1]) if isinstance(left, _Dur) else to_seconds(left)
            right = to_seconds(right[1]) if isinstance(right, _Dur) else to_seconds(right)
        try:
            return _COMPARE[node[1]](left, right)
        except TypeError:
            raise ExpressionError(f"comparacao entre valores incompativeis: {left!r} {node[1]} {right!r}") from None
    raise ExpressionError(f"no desconhecido: {kind}")


def _truth(value: Any) -> bool:
    if not isinstance(value, bool):
        raise ExpressionError(f"esperado valor logico, recebido {value!r}")
    return value


def evaluate(text: str, state: dict[str, Any], fields: Collection[str]) -> Any:
    value = _eval(parse(text), state, fields)
    return value[1] if isinstance(value, _Dur) else value


def condition(text: str, state: dict[str, Any], fields: Collection[str]) -> bool:
    return _truth(_eval(parse(text), state, fields))


def argument(value: Any, state: dict[str, Any], fields: Collection[str]) -> Any:
    """Um argumento de `args`: texto e expressao, o resto e valor literal."""
    return evaluate(value, state, fields) if isinstance(value, str) else value
