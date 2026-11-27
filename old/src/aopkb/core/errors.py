"""Erros compartilhados."""

from __future__ import annotations


class AopkbError(Exception):
    """Base de todos os erros do aplicativo."""


class BlueprintFormatError(AopkbError):
    """O blueprint nao segue o formato de docs/specs/blueprint.md."""


class TrailError(AopkbError):
    """Falha ao gravar ou ler a trilha."""


class AppendOnlyError(TrailError):
    """Tentativa de alterar ou apagar um registro da trilha (INT-57)."""


class NotFoundError(AopkbError):
    """O registro pedido nao existe."""
