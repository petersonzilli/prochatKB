"""Write side of the registry: only `studio` imports this module (R6)."""

from __future__ import annotations

import json
from typing import Any

from aopkb.core.blueprint import Blueprint, from_yaml, to_yaml
from aopkb.language.printer import print_text
from aopkb.trail.store import utcnow

from .git import Git
from .index import Registry


class Publisher:
    def __init__(self, registry: Registry) -> None:
        self.reg = registry
        self.git = Git(registry.base)

    def publish_aop(self, bp: Blueprint, *, user: str, role: str, proposals: list[str] | None = None,
                    summary: str = "") -> str:
        if self.reg.row(bp.aop, bp.version) is not None:
            raise ValueError(f"{bp.ref} já está publicada; uma versão publicada nunca é reescrita")
        rel = self.reg.path_for(bp.aop, bp.version)
        path = self.reg.base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        y = to_yaml(bp)
        path.write_text(y, encoding="utf-8")
        props = proposals or []
        message = f"aop: publica {bp.ref}\n\n{summary or bp.description}\n\nPropostas: {', '.join(props) or 'nenhuma'}\n" \
                  f"Publicado por: {user} ({role})"
        commit = self.git.commit([rel], message, (user, f"{user}@estacao.local"))
        self.index(bp, rel, commit, user, role, props)
        self.reg.trail.insert("registro_publicacoes", {"kind": "aop", "ref": bp.ref, "commit_ref": commit, "user": user,
                                                       "role": role, "proposals": props, "message": message, "at": utcnow()})
        return commit

    def index(self, bp: Blueprint, rel: str, commit: str, user: str, role: str, proposals: list[str]) -> None:
        y = to_yaml(bp)
        text = print_text(bp)[0]
        import hashlib
        self.reg.trail.insert("registro_versoes", {
            "aop": bp.aop, "version": bp.version, "domain": bp.domain, "path": rel, "commit_ref": commit,
            "blueprint_sha": hashlib.sha256(y.encode()).hexdigest(), "text": text, "blueprint": y,
            "signature": json.dumps(bp.signature), "calls": json.dumps(bp.calls), "shared": 1 if bp.shared else 0,
            "channels": json.dumps(bp.effective_channels), "at": utcnow(), "publisher": user, "role": role,
            "proposals": json.dumps(proposals)})

    def record_homologation(self, caller: Blueprint, callee: str, resolved: int, ok: bool, cases: list[str],
                            detail: str = "") -> None:
        self.reg.trail.insert("registro_homologacoes", {
            "caller": caller.aop, "caller_version": caller.version, "callee": callee, "resolved": resolved, "ok": 1 if ok else 0,
            "cases": json.dumps(cases), "commit_ref": self.git.head(), "at": utcnow(), "detail": detail})

    def declare_distinct(self, code: str, justification: str, user: str, role: str) -> None:
        self.reg.trail.insert("registro_distintos", {"code": code, "justification": justification, "user": user, "role": role,
                                                     "at": utcnow()})

    def commit_files(self, paths: list[str], message: str, *, user: str, role: str, kind: str, ref: str,
                     proposals: list[str] | None = None) -> str:
        props = proposals or []
        full = f"{message}\n\nPropostas: {', '.join(props) or 'nenhuma'}\nPublicado por: {user} ({role})"
        commit = self.git.commit(paths, full, (user, f"{user}@estacao.local"))
        self.reg.trail.insert("registro_publicacoes", {"kind": kind, "ref": ref, "commit_ref": commit, "user": user,
                                                       "role": role, "proposals": props, "message": full, "at": utcnow()})
        return commit

    def rebuild_index(self) -> int:
        """Inserts index rows missing for blueprint files in the repository."""
        added = 0
        for path in self.reg.iter_blueprint_files():
            bp = from_yaml(path.read_text(encoding="utf-8"))
            if self.reg.row(bp.aop, bp.version) is not None:
                continue
            rel = str(path.relative_to(self.reg.base))
            self.index(bp, rel, self.git.last_commit_of(rel), "reindexacao", "engenharia", [])
            added += 1
        return added

    def publications(self) -> list[dict[str, Any]]:
        return self.reg.trail.select("SELECT * FROM registro_publicacoes ORDER BY id")
