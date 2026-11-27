"""O registro: blueprints publicados no Git, com indice de versoes e dependencias.

O Git e a fonte da verdade. O indice, em `trilha.sqlite`, e reconstruivel
(docs/specs/aprendizado.md, "Registro"). Aqui so ha leitura: a publicacao fica
em `registry.publication`, que so o `studio` importa (R6, INT-17).
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from aopkb.core import blueprint_yaml
from aopkb.core.blueprint import Blueprint
from aopkb.core.errors import NotFoundError
from aopkb.core.ids import AopRef, sha256_hex
from aopkb.core.records import Revision

from .base import git

_SCHEMA = """
CREATE TABLE IF NOT EXISTS registro (
    aop TEXT NOT NULL, version INTEGER NOT NULL, path TEXT NOT NULL, commit_id TEXT, sha256 TEXT NOT NULL,
    calls TEXT NOT NULL, signature TEXT NOT NULL, published_at TEXT NOT NULL, aop_text TEXT NOT NULL,
    PRIMARY KEY (aop, version)
);
CREATE TABLE IF NOT EXISTS registro_distintos (
    hash TEXT PRIMARY KEY, justificativa TEXT NOT NULL, usuario TEXT NOT NULL, declarado_em TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Entry:
    ref: AopRef
    path: str
    commit: str | None
    sha256: str
    calls: tuple[str, ...]
    signature: dict
    published_at: datetime


_VERSION_RE = re.compile(r"\.v(\d+)\.blueprint\.yaml$")


class GitRegistry:
    """Implementa `BlueprintSource` sobre o repositorio `base/`."""

    def __init__(self, base: Path, db_path: Path, *, render: Callable[[Blueprint], str] | None = None) -> None:
        self.base = Path(base)
        self.root = self.base / "aops"
        self._render = render
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(db_path, isolation_level=None, timeout=30)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)

    # --- leitura ---

    def _folder(self, aop: str) -> tuple[Path, str]:
        domain, name = aop.split("/", 1)
        return self.root.joinpath(*domain.split(".")), name

    def path(self, ref: AopRef) -> Path:
        folder, name = self._folder(ref.aop)
        return folder / f"{name}.v{ref.version}.blueprint.yaml"

    def versions(self, aop: str) -> list[int]:
        folder, name = self._folder(aop)
        found = []
        for path in folder.glob(f"{name}.v*.blueprint.yaml"):
            match = _VERSION_RE.search(path.name)
            if match and path.name == f"{name}.v{match[1]}.blueprint.yaml":
                found.append(int(match[1]))
        return sorted(found)

    def latest(self, aop: str) -> AopRef:
        versions = self.versions(aop)
        if not versions:
            raise NotFoundError(f"AOP nao publicada: {aop}")
        return AopRef(aop, versions[-1])

    def refs(self) -> list[AopRef]:
        found = []
        for path in sorted(self.root.rglob("*.blueprint.yaml")) if self.root.exists() else []:
            name, _, version = path.name.removesuffix(".blueprint.yaml").rpartition(".v")
            domain = ".".join(path.parent.relative_to(self.root).parts)
            if name and version.isdigit():
                found.append(AopRef(f"{domain}/{name}", int(version)))
        return sorted(found)

    def blueprints(self) -> list[Blueprint]:
        return [blueprint_yaml.loads(self.path(ref).read_text(encoding="utf-8")) for ref in self.refs()]

    def close(self) -> None:
        self._db.close()

    def _row(self, ref: AopRef) -> sqlite3.Row | None:
        return self._db.execute("SELECT * FROM registro WHERE aop = ? AND version = ?", (ref.aop, ref.version)).fetchone()

    def commit_of(self, ref: AopRef) -> str | None:
        try:
            return git(self.base, "log", "-1", "--format=%H", "--", str(self.path(ref).relative_to(self.base))) or None
        except Exception:
            return None

    def get(self, ref: AopRef) -> Revision:
        path = self.path(ref)
        if not path.exists():
            raise NotFoundError(f"AOP nao publicada: {ref}")
        text = path.read_text(encoding="utf-8")
        row = self._row(ref)
        if row is None or row["sha256"] != sha256_hex(text):
            row = self._index(blueprint_yaml.loads(text), text)  # indice ausente ou defasado: refaz a partir do Git
        return Revision(
            revision_id=sha256_hex(text),
            aop=ref.aop,
            version=ref.version,
            origin="publicada",
            aop_text=row["aop_text"],
            blueprint_yaml=text,
            commit=row["commit_id"],
            created_at=datetime.fromisoformat(row["published_at"]),
        )

    def entry(self, ref: AopRef) -> Entry:
        self.get(ref)
        row = self._row(ref)
        if row is None:  # `get` ja recusou o que nao esta no registro; aqui o indice ficou para tras do Git
            raise NotFoundError(f"{ref} nao esta no indice do registro")
        return Entry(
            ref,
            row["path"],
            row["commit_id"],
            row["sha256"],
            tuple(json.loads(row["calls"])),
            json.loads(row["signature"]),
            datetime.fromisoformat(row["published_at"]),
        )

    def entries(self) -> list[Entry]:
        return [self.entry(ref) for ref in self.refs()]

    def dependents(self, ref: AopRef) -> list[tuple[AopRef, bool]]:
        """Quem chama a versao: (AOP, direta?). Inclui as chamadas indiretas (INT-18)."""
        calls = {blueprint.ref: {AopRef.parse(item) for item in blueprint.calls} for blueprint in self.blueprints()}
        found: dict[AopRef, bool] = {}
        frontier = {ref}
        while frontier:
            target = frontier.pop()
            for caller, called in calls.items():
                if target in called and caller not in found:
                    found[caller] = target == ref
                    frontier.add(caller)
        return sorted(found.items())

    def distinct(self) -> dict[str, str]:
        """Trechos que o arquiteto declarou distintos na FNF-3, com a justificativa."""
        return {row["hash"]: row["justificativa"] for row in self._db.execute("SELECT * FROM registro_distintos")}

    def head(self) -> str | None:
        try:
            return git(self.base, "rev-parse", "HEAD")
        except Exception:
            return None

    # --- indice ---

    def _index(self, blueprint: Blueprint, text: str) -> sqlite3.Row:
        ref = blueprint.ref
        path = self.path(ref)
        published = datetime.fromtimestamp(path.stat().st_mtime, UTC)
        try:
            stamp = git(self.base, "log", "-1", "--format=%cI", "--", str(path.relative_to(self.base)))
            published = datetime.fromisoformat(stamp) if stamp else published
        except Exception:
            pass
        self._db.execute(
            "INSERT OR REPLACE INTO registro VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                ref.aop,
                ref.version,
                str(path.relative_to(self.base)),
                self.commit_of(ref),
                sha256_hex(text),
                json.dumps(blueprint.calls),
                blueprint.signature.model_dump_json(),
                published.isoformat(),
                self._render(blueprint) if self._render else "",
            ),
        )
        return self._row(ref)  # type: ignore[return-value]

    def rebuild(self) -> int:
        """Refaz o indice a partir do repositorio."""
        self._db.execute("DELETE FROM registro")
        for ref in self.refs():
            text = self.path(ref).read_text(encoding="utf-8")
            self._index(blueprint_yaml.loads(text), text)
        return len(self.refs())
