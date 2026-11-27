"""Problems reported in Portuguese with code, line, excerpt and suggestion (aop-language §10)."""

from __future__ import annotations

from dataclasses import dataclass, field

from aopkb.core.errors import AopkbError


@dataclass
class Problem:
    code: str
    line: int
    message: str
    excerpt: str = ""
    column: int = 0
    width: int = 0
    hints: list[str] = field(default_factory=list)

    def render(self) -> str:
        head = f"{self.code} · linha {self.line} · {self.message}" if self.line else f"{self.code} · {self.message}"
        out = [head]
        if self.excerpt:
            out.append("  " + self.excerpt)
            if self.width:
                out.append("  " + " " * self.column + "^" * self.width)
        out.extend(self.hints)
        return "\n".join(out)

    def to_json(self) -> dict[str, object]:
        return {"codigo": self.code, "linha": self.line, "mensagem": self.message, "trecho": self.excerpt,
                "sugestao": "\n".join(self.hints)}


class AopSyntaxError(AopkbError):
    def __init__(self, problems: list[Problem]) -> None:
        super().__init__("\n\n".join(p.render() for p in problems))
        self.problems = problems


def mark(excerpt: str, token: str) -> tuple[int, int]:
    """Column and width of `token` inside an excerpt, for the caret line."""
    i = excerpt.find(token)
    return (i, len(token)) if i >= 0 else (0, 0)
