"""Portugues estruturado: leitura do texto e geracao do texto canonico.

Responsabilidades e importacoes permitidas: docs/modules.md.
"""

from .errors import AopSyntaxError, Problem
from .parser import Doc, parse
from .printer import from_blueprint, render, text_of

__all__ = ["AopSyntaxError", "Doc", "Problem", "from_blueprint", "parse", "render", "text_of"]
