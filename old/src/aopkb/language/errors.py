"""Erros de sintaxe do portugues estruturado, em portugues (INT-14)."""

from __future__ import annotations

from dataclasses import dataclass

from aopkb.core.errors import AopkbError


@dataclass(frozen=True)
class Problem:
    """Um erro de sintaxe (`L...`) ou de compilacao (`C...`), com linha, trecho e sugestao."""

    code: str
    line: int
    message: str
    excerpt: str = ""
    hint: str = ""

    def __str__(self) -> str:
        text = f"{self.code} · linha {self.line} · {self.message}"
        if self.excerpt:
            text += f"\n  {self.excerpt.strip()}"
        if self.hint:
            text += f"\n{self.hint}"
        return text


class AopSyntaxError(AopkbError):
    def __init__(self, problem: Problem) -> None:
        super().__init__(str(problem))
        self.problem = problem
        self.problems = [problem]
