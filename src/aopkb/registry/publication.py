"""Write side of the registry: only `studio` imports this module (R6)."""

from __future__ import annotations

import fcntl
import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from aopkb.core.blueprint import Blueprint, from_yaml, to_yaml
from aopkb.core.errors import AopkbError
from aopkb.language.printer import print_text
from aopkb.trail.store import utcnow

from .git import Git
from .index import Registry


class Publisher:
    def __init__(self, registry: Registry) -> None:
        self.reg = registry
        self.git = Git(registry.base)

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Serialize station publications, including validation and registry writes."""
        with (self.git.root / ".git" / "aopkb-publicacao.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise AopkbError("já há uma publicação em andamento nesta estação") from exc
            yield

    def publish_aop(self, bp: Blueprint, *, user: str, role: str, proposals: list[str] | None = None,
                    summary: str = "", resume: bool = False) -> str:
        if self.reg.row(bp.aop, bp.version) is not None:
            raise ValueError(f"{bp.ref} já está publicada; uma versão publicada nunca é reescrita")
        rel = self.reg.path_for(bp.aop, bp.version)
        path = self.reg.base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        y = to_yaml(bp)
        props = proposals or []
        message = f"aop: publica {bp.ref}\n\n{summary or bp.description}\n\nPropostas: {', '.join(props) or 'nenhuma'}\n" \
                  f"Publicado por: {user} ({role})"
        commit = self.find_commit({rel: y}, message, user) if resume else None
        if commit is None:
            path.write_text(y, encoding="utf-8")
            commit = self.git.commit([rel], message, (user, f"{user}@estacao.local"))
        self.index(bp, rel, commit, user, role, props)
        self.record_publication("aop", bp.ref, commit, user, role, props, message)
        return commit

    def find_commit(self, files: dict[str, str], message: str, user: str) -> str | None:
        """Locate an earlier commit by its authorship, publication message and file contents."""
        commits = self.git.run("log", "--format=%H", "--fixed-strings", f"--grep={message.splitlines()[0]}",
                               "--", *files).splitlines()
        for commit in commits:
            if self.git.run("show", "-s", "--format=%an%n%B", commit) != f"{user}\n{message}".strip():
                continue
            if self.includes_files(commit, files):
                return commit
        return None

    def includes_files(self, commit: str, files: dict[str, str]) -> bool:
        paths = self.git.run("ls-tree", "-r", "--name-only", commit, "--", *files).splitlines()
        return set(files) <= set(paths) and all(
            self.git.run("show", f"{commit}:{path}", strip=False) == content for path, content in files.items())

    def record_publication(self, kind: str, ref: str, commit: str, user: str, role: str,
                           proposals: list[str], message: str) -> None:
        if not self.reg.trail.select("SELECT id FROM registro_publicacoes WHERE kind=? AND ref=? AND commit_ref=?",
                                     (kind, ref, commit)):
            self.reg.trail.insert("registro_publicacoes", {"kind": kind, "ref": ref, "commit_ref": commit, "user": user,
                                                           "role": role, "proposals": proposals, "message": message,
                                                           "at": utcnow()})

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
                            detail: str = "", *, commit: str | None = None) -> None:
        self.reg.trail.insert("registro_homologacoes", {
            "caller": caller.aop, "caller_version": caller.version, "callee": callee, "resolved": resolved, "ok": 1 if ok else 0,
            "cases": json.dumps(cases), "commit_ref": commit or self.git.head(), "at": utcnow(), "detail": detail})

    def declare_distinct(self, code: str, justification: str, user: str, role: str) -> None:
        self.reg.trail.insert("registro_distintos", {"code": code, "justification": justification, "user": user, "role": role,
                                                     "at": utcnow()})

    def commit_files(self, paths: list[str], message: str, *, user: str, role: str, kind: str, ref: str,
                     proposals: list[str] | None = None) -> str:
        props = proposals or []
        full = self.file_message(message, user, role, props)
        commit = self.git.commit(paths, full, (user, f"{user}@estacao.local"))
        self.record_publication(kind, ref, commit, user, role, props, full)
        return commit

    @staticmethod
    def file_message(message: str, user: str, role: str, proposals: list[str]) -> str:
        return f"{message}\n\nPropostas: {', '.join(proposals) or 'nenhuma'}\nPublicado por: {user} ({role})"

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
