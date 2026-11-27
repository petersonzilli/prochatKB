"""Sintaxe das expressoes (docs/specs/linguagem-aop.md, "Expressoes").

Comparacoes e logica, sem aritmetica. Aqui fica so a leitura do texto: a
avaliacao e do executor, e a conferencia de tipos e do compilador.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from .errors import AopkbError


class ExpressionError(AopkbError):
    """Expressao invalida ou que le um campo ausente."""


_TOKEN_RE = re.compile(
    r"""\s*(?:
        (?P<str>"(?:[^"\\]|\\.)*")
      | (?P<date>\d{4}-\d{2}-\d{2})
      | (?P<dur>(?:\d+(?:h|min|s))+)(?![\w.])
      | (?P<num>\d+(?:\.\d+)?)
      | (?P<op>==|!=|<=|>=|<|>|\(|\)|,)
      | (?P<name>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)
    )""",
    re.VERBOSE,
)
COMPARISONS = ("==", "!=", "<=", ">=", "<", ">")
_FUNCTIONS = {"vazio", "tamanho"}
Node = tuple[Any, ...]


def _tokenize(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    position = 0
    while position < len(text):
        if text[position:].strip() == "":
            break
        match = _TOKEN_RE.match(text, position)
        if not match:
            raise ExpressionError(f"expressao invalida: {text!r} (posicao {position})")
        kind = match.lastgroup or ""
        tokens.append((kind, match[kind]))
        position = match.end()
    return tokens


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.tokens = _tokenize(text)
        self.index = 0

    def _peek(self) -> tuple[str, str] | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def _take(self, value: str | None = None) -> tuple[str, str]:
        token = self._peek()
        if token is None or (value is not None and token[1] != value):
            raise ExpressionError(f"expressao invalida: {self.text!r}")
        self.index += 1
        return token

    def _is(self, value: str) -> bool:
        token = self._peek()
        return token is not None and token[0] in ("op", "name") and token[1] == value

    def parse(self) -> Node:
        node = self._or()
        if self._peek() is not None:
            raise ExpressionError(f"expressao invalida: {self.text!r}")
        return node

    def _or(self) -> Node:
        node = self._and()
        while self._is("ou"):
            self._take()
            node = ("or", node, self._and())
        return node

    def _and(self) -> Node:
        node = self._not()
        while self._is("e"):
            self._take()
            node = ("and", node, self._not())
        return node

    def _not(self) -> Node:
        if self._is("nao"):
            self._take()
            return ("not", self._not())
        return self._comparison()

    def _comparison(self) -> Node:
        node = self._primary()
        token = self._peek()
        if token and token[0] == "op" and token[1] in COMPARISONS:
            self._take()
            return ("cmp", token[1], node, self._primary())
        return node

    def _primary(self) -> Node:
        kind, value = self._take()
        if kind == "str":
            return ("lit", value[1:-1].replace('\\"', '"').replace("\\\\", "\\"))
        if kind == "date":
            return ("lit", value)
        if kind == "dur":
            return ("dur", value)
        if kind == "num":
            return ("lit", float(value) if "." in value else int(value))
        if kind == "op" and value == "(":
            node = self._or()
            self._take(")")
            return node
        if kind == "name":
            if value in ("verdadeiro", "falso"):
                return ("lit", value == "verdadeiro")
            if value in _FUNCTIONS and self._is("("):
                self._take("(")
                argument = self._or()
                self._take(")")
                return ("fn", value, argument)
            return ("name", value)
        raise ExpressionError(f"expressao invalida: {self.text!r}")


@lru_cache(maxsize=1024)
def parse(text: str) -> Node:
    return _Parser(text).parse()


def names(node: Node) -> set[str]:
    """Os identificadores citados, com o caminho completo."""
    if node[0] == "name":
        return {node[1]}
    return {name for part in node[1:] if isinstance(part, tuple) for name in names(part)}


def roots(text: str) -> set[str]:
    """Raizes dos identificadores citados: candidatos a campo."""
    return {name.split(".", 1)[0] for name in names(parse(text))}
