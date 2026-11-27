"""Publicacao: o unico ponto do codigo que grava no registro.

So o `studio` importa este modulo (R6). So o arquiteto publica, e nada e
publicado automaticamente (INT-17, INT-56). Uma versao publicada nunca e
regravada (INT-11).
"""

from __future__ import annotations

from datetime import UTC, datetime

from aopkb.core import blueprint_yaml
from aopkb.core.blueprint import Blueprint
from aopkb.core.errors import AopkbError

from .base import git
from .git import GitRegistry


class PublicationError(AopkbError):
    """A publicacao foi recusada."""


def publish(registry: GitRegistry, blueprint: Blueprint, *, summary: str, author: str, proposals: tuple[str, ...] = ()) -> str:
    """Grava o blueprint, faz o commit e atualiza o indice. Devolve o commit."""
    ref = blueprint.ref
    path = registry.path(ref)
    if path.exists():
        raise PublicationError(f"{ref} ja esta publicada. Uma versao publicada nunca e regravada: publique a v{ref.version + 1}.")
    versions = registry.versions(ref.aop)
    expected = (versions[-1] if versions else 0) + 1
    if ref.version != expected:
        raise PublicationError(f"a proxima versao de {ref.aop} e a v{expected}, e o rascunho declara a v{ref.version}.")
    if blueprint.signature.fnf != 4:
        raise PublicationError(f"so um blueprint com fnf 4 e publicado. Este tem fnf {blueprint.signature.fnf}.")
    text = blueprint_yaml.dumps(blueprint)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    relative = str(path.relative_to(registry.base))
    message = f"Publica {ref}\n\n{summary}\n\nPublicado por: {author}"
    if proposals:
        message += "\nPropostas atendidas: " + ", ".join(proposals)
    try:
        git(registry.base, "add", relative)
        git(registry.base, "commit", "-q", "-m", message, "--", relative)
    except AopkbError:
        path.unlink(missing_ok=True)  # sem commit nao ha publicacao
        raise
    return registry.get(ref).commit or ""


def declare_distinct(registry: GitRegistry, digest: str, justificativa: str, usuario: str) -> None:
    """O arquiteto declara distintos dois trechos apontados como copia exata (FNF-3)."""
    if not justificativa.strip():
        raise PublicationError("a declaracao de trechos distintos exige justificativa.")
    registry._db.execute(
        "INSERT OR REPLACE INTO registro_distintos VALUES (?, ?, ?, ?)",
        (digest, justificativa.strip(), usuario, datetime.now(UTC).isoformat(timespec="seconds")),
    )
