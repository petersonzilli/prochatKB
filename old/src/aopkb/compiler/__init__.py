"""Transforma a arvore sintatica em blueprint verificado.

Responsabilidades e importacoes permitidas: docs/modules.md.
"""

from .compiler import CompileError, compile_doc, fingerprint, sequence_hash

__all__ = ["CompileError", "compile_doc", "fingerprint", "sequence_hash"]
