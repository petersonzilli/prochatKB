"""Linha de comando (docs/specs/cli.md). Monta as dependencias e confere o papel.

So a `cli` monta as dependencias concretas (R10). Cada arquivo traz os comandos de um papel.
"""

from __future__ import annotations

from . import auditoria, autoria, estacao, operacao, propostas, sessao, usuarios  # noqa: F401 - registram os comandos
from .comum import app, pairs

__all__ = ["app", "main", "pairs"]


def main() -> None:
    app()
