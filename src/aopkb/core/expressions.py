"""Expressions of Structured Portuguese (aop-language §5).

Conditions, arguments, pre/postconditions and invariants are kept in the
blueprint as canonical text. This module parses them, prints them in canonical
form, lists the paths they read and evaluates them over a state.

There is no arithmetic: calculations go to `calcular` with a catalog function.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .durations import is_duration


class ExpressionError(ValueError):
    def __init__(self, message: str, column: int = 0) -> None:
        super().__init__(message)
        self.column = column


# --- syntax tree -----------------------------------------------------------


@dataclass(frozen=True)
class Lit:
    value: Any
    kind: str  # texto, numero, data, datahora, duracao, logico


@dataclass(frozen=True)
class Path:
    parts: tuple[str, ...]

    @property
    def root(self) -> str:
        return self.parts[0]

    @property
    def text(self) -> str:
        return ".".join(self.parts)


@dataclass(frozen=True)
class Not:
    arg: Node


@dataclass(frozen=True)
class BoolOp:
    op: str  # e, ou
    args: tuple[Node, ...]


@dataclass(frozen=True)
class Cmp:
    op: str  # == != < <= > >= em
    left: Node
    right: Node


@dataclass(frozen=True)
class Func:
    name: str  # vazio, tamanho
    arg: Node


Node = Lit | Path | Not | BoolOp | Cmp | Func

FUNCTIONS = ("vazio", "tamanho")
KEYWORDS = {"e", "ou", "nao", "em", "verdadeiro", "falso"}

_TOKEN = re.compile(
    r"""\s*(?:
      (?P<str>"(?:[^"\\]|\\.)*")
    | (?P<datetime>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?)
    | (?P<date>\d{4}-\d{2}-\d{2})
    | (?P<dur>(?:\d+(?:d|h|min|s))+(?![A-Za-z0-9_]))
    | (?P<num>\d+(?:\.\d+)?)
    | (?P<op>==|!=|<=|>=|<|>|\(|\)|,)
    | (?P<name>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)
    )""",
    re.VERBOSE,
)


def _tokens(text: str) -> list[tuple[str, str, int]]:
    out: list[tuple[str, str, int]] = []
    pos = 0
    text = text.rstrip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise ExpressionError(f"trecho não reconhecido: {text[pos:].strip()!r}", pos)
        kind = m.lastgroup or ""
        value = m.group(kind)
        start = m.start(kind)
        out.append((kind, value, start))
        pos = m.end()
    return out


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.toks = _tokens(text)
        self.i = 0

    def peek(self) -> tuple[str, str, int] | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self) -> tuple[str, str, int]:
        tok = self.peek()
        if tok is None:
            raise ExpressionError("expressão incompleta", len(self.text))
        self.i += 1
        return tok

    def is_word(self, word: str) -> bool:
        tok = self.peek()
        return tok is not None and tok[0] == "name" and tok[1] == word

    def is_op(self, op: str) -> bool:
        tok = self.peek()
        return tok is not None and tok[0] == "op" and tok[1] == op

    def parse(self) -> Node:
        node = self.or_()
        tok = self.peek()
        if tok is not None:
            raise ExpressionError(f"trecho inesperado: {self.text[tok[2]:].strip()!r}", tok[2])
        return node

    def or_(self) -> Node:
        args = [self.and_()]
        while self.is_word("ou"):
            self.take()
            args.append(self.and_())
        return args[0] if len(args) == 1 else BoolOp("ou", tuple(args))

    def and_(self) -> Node:
        args = [self.not_()]
        while self.is_word("e"):
            self.take()
            args.append(self.not_())
        return args[0] if len(args) == 1 else BoolOp("e", tuple(args))

    def not_(self) -> Node:
        if self.is_word("nao"):
            self.take()
            return Not(self.not_())
        return self.cmp()

    def cmp(self) -> Node:
        left = self.primary()
        tok = self.peek()
        if tok and tok[0] == "op" and tok[1] in ("==", "!=", "<", "<=", ">", ">="):
            self.take()
            return Cmp(tok[1], left, self.primary())
        if self.is_word("em"):
            self.take()
            return Cmp("em", left, self.primary())
        return left

    def primary(self) -> Node:
        kind, value, pos = self.take()
        if kind == "str":
            return Lit(value[1:-1].replace('\\"', '"').replace("\\\\", "\\"), "texto")
        if kind == "num":
            return Lit(Decimal(value) if "." in value else int(value), "numero")
        if kind == "date":
            return Lit(value, "data")
        if kind == "datetime":
            return Lit(value, "datahora")
        if kind == "dur":
            return Lit(value, "duracao")
        if kind == "op" and value == "(":
            node = self.or_()
            if not self.is_op(")"):
                raise ExpressionError("parêntese não fechado", pos)
            self.take()
            return node
        if kind == "name":
            if value in ("verdadeiro", "falso"):
                return Lit(value == "verdadeiro", "logico")
            if value in FUNCTIONS and self.is_op("("):
                self.take()
                arg = self.or_()
                if not self.is_op(")"):
                    raise ExpressionError(f"{value}( sem fechar parêntese", pos)
                self.take()
                return Func(value, arg)
            if value in KEYWORDS:
                raise ExpressionError(f"palavra {value!r} fora de lugar", pos)
            return Path(tuple(value.split(".")))
        raise ExpressionError(f"trecho inesperado: {value!r}", pos)


def parse(text: str) -> Node:
    if not text or not text.strip():
        raise ExpressionError("expressão vazia")
    return _Parser(text).parse()


# --- printing ----------------------------------------------------------------

_PREC = {"ou": 1, "e": 2, "nao": 3, "cmp": 4, "atom": 5}


def _prec(node: Node) -> int:
    if isinstance(node, BoolOp):
        return _PREC[node.op]
    if isinstance(node, Not):
        return _PREC["nao"]
    if isinstance(node, Cmp):
        return _PREC["cmp"]
    return _PREC["atom"]


def to_text(node: Node) -> str:
    if isinstance(node, Lit):
        if node.kind == "texto":
            return '"' + str(node.value).replace("\\", "\\\\").replace('"', '\\"') + '"'
        if node.kind == "logico":
            return "verdadeiro" if node.value else "falso"
        return str(node.value)
    if isinstance(node, Path):
        return node.text
    if isinstance(node, Func):
        return f"{node.name}({to_text(node.arg)})"
    if isinstance(node, Not):
        inner = to_text(node.arg)
        return f"nao {inner if _prec(node.arg) >= _PREC['nao'] else '(' + inner + ')'}"
    if isinstance(node, Cmp):
        def side(n: Node) -> str:
            t = to_text(n)
            return t if _prec(n) > _PREC["cmp"] else f"({t})"
        return f"{side(node.left)} {node.op} {side(node.right)}"
    if isinstance(node, BoolOp):
        mine = _PREC[node.op]
        parts = []
        for arg in node.args:
            t = to_text(arg)
            parts.append(t if _prec(arg) > mine else f"({t})")
        return f" {node.op} ".join(parts)
    raise TypeError(node)


def canonical(text: str) -> str:
    return to_text(parse(text))


# --- analysis ----------------------------------------------------------------


def paths(node: Node) -> list[Path]:
    out: list[Path] = []

    def walk(n: Node) -> None:
        if isinstance(n, Path):
            out.append(n)
        elif isinstance(n, Not | Func):
            walk(n.arg)
        elif isinstance(n, Cmp):
            walk(n.left)
            walk(n.right)
        elif isinstance(n, BoolOp):
            for a in n.args:
                walk(a)

    walk(node)
    return out


def field_roots(node: Node, is_field: Callable[[str], bool]) -> list[str]:
    """Roots of paths that are fields, in order of appearance, without repeats."""
    seen: list[str] = []
    for p in paths(node):
        if is_field(p.root) and p.root not in seen:
            seen.append(p.root)
    return seen


def is_literal_text(text: str) -> bool:
    try:
        node = parse(text)
    except ExpressionError:
        return False
    return isinstance(node, Lit)


# --- evaluation --------------------------------------------------------------


class Missing(Exception):
    """A path read a value that is missing."""

    def __init__(self, path: str) -> None:
        super().__init__(path)
        self.path = path


MISSING = object()


def lookup(value: Any, parts: tuple[str, ...] | list[str]) -> Any:
    """Walks members of records. Returns MISSING when a member is absent."""
    for part in parts:
        if isinstance(value, dict) and part in value and value[part] is not None:
            value = value[part]
        else:
            return MISSING
    return value


def _num(v: Any) -> Any:
    if isinstance(v, bool):
        return v
    if isinstance(v, float):
        return Decimal(str(v))
    return v


def evaluate(node: Node, resolve: Callable[[Path], Any], *, missing_ok: bool = False) -> Any:
    """Evaluates over a state. `resolve` returns a value, MISSING for a missing
    field, or raises KeyError when the path is not a field (an enumeration value)."""

    def val(n: Node) -> Any:
        if isinstance(n, Lit):
            return n.value
        if isinstance(n, Path):
            try:
                v = resolve(n)
            except KeyError:
                if len(n.parts) == 1:
                    return n.parts[0]  # enumeration value
                raise
            if v is MISSING:
                raise Missing(n.text)
            return v
        if isinstance(n, Func):
            if n.name == "vazio":
                try:
                    v = val(n.arg)
                except Missing:
                    return True
                return v is None or v == "" or (isinstance(v, list | dict | tuple) and len(v) == 0)
            if n.name == "tamanho":
                try:
                    v = val(n.arg)
                except Missing:
                    return 0
                return len(v) if v is not None else 0
        if isinstance(n, Not):
            return not truth(val(n.arg))
        if isinstance(n, BoolOp):
            if n.op == "e":
                return all(truth(val(a)) for a in n.args)
            return any(truth(val(a)) for a in n.args)
        if isinstance(n, Cmp):
            left, right = _num(val(n.left)), _num(val(n.right))
            if n.op == "em":
                if isinstance(right, dict):
                    return left in right
                if isinstance(right, list | tuple):
                    return left in right or any(_same(left, r) for r in right)
                return False
            if n.op == "==":
                return _same(left, right)
            if n.op == "!=":
                return not _same(left, right)
            try:
                if n.op == "<":
                    return left < right
                if n.op == "<=":
                    return left <= right
                if n.op == ">":
                    return left > right
                if n.op == ">=":
                    return left >= right
            except TypeError as exc:
                raise ExpressionError(f"comparação entre tipos diferentes: {left!r} {n.op} {right!r}") from exc
        raise TypeError(n)

    return val(node)


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return a == b
    return _num(a) == _num(b)


def truth(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    raise ExpressionError(f"condição não lógica: {v!r}")


def literal_value(text: str) -> Any:
    """Value of a literal in `seguir com` (text, number, logical, date, duration or enum value)."""
    node = parse(text)
    if isinstance(node, Lit):
        return node.value
    if isinstance(node, Path) and len(node.parts) == 1:
        return node.parts[0]
    raise ExpressionError(f"em seguir com, use valores literais: {text!r}")


def looks_like_duration(text: str) -> bool:
    return is_duration(text)
