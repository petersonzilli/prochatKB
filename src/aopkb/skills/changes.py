"""Skill change requests (learning §8): a branch `mudanca/<id>` with the patch and tests,
tested in the sandbox, merged and tagged only on the technical owner's approval."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from aopkb.core import jsonutil
from aopkb.core.errors import AopkbError, Refused
from aopkb.core.events import Actor

from .repo import SkillsRepo
from .sandbox import Sandbox


def _now() -> str:
    from datetime import UTC, datetime
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class ChangeRequests:
    def __init__(self, trail: Any, repo: SkillsRepo, sandbox: Sandbox) -> None:
        self.trail = trail
        self.repo = repo
        self.sandbox = sandbox

    def _event(self, cid: str, type_: str, actor: Actor, data: dict[str, Any]) -> None:
        self.trail.insert("mudanca_eventos", {"mudanca_id": cid, "at": _now(), "type": type_,
                                              "actor": jsonutil.dumps(actor.to_obj()), "data": jsonutil.dumps(data)})

    def create(self, skill: str, files: dict[str, str], actor: Actor, proposal: str | None, reason: str) -> str:
        """Opens a change request: a branch with the new files of the skill folder."""
        seq = self.trail.next_seq("mudancas")
        cid = f"M-{seq:04d}"
        git = self.repo.git
        base_tag = sorted(v for v in self.repo.versions() if v.startswith(skill + "@"))[-1]
        git.run("branch", f"mudanca/{cid}", base_tag)
        git.run("checkout", "-q", f"mudanca/{cid}")
        try:
            folder = self.repo.root / skill
            for name, content in files.items():
                (folder / name).write_text(content, encoding="utf-8")
            manifest = yaml.safe_load((folder / "skill.yaml").read_text(encoding="utf-8"))
            git.commit([skill], f"mudanca {cid}: {skill} v{manifest['versao']}\n\n{reason}", (actor.user or "agente", "agente@estacao.local"))
        finally:
            git.run("checkout", "-q", "principal")
        data = {"skill": skill, "base": base_tag, "versao": manifest["versao"], "ramo": f"mudanca/{cid}",
                "arquivos": sorted(files), "proposta": proposal, "motivo": reason, "autor": actor.to_obj()}
        self.trail.insert("mudancas", {"mudanca_id": cid, "seq": seq, "at": _now(), "data": jsonutil.dumps(data)})
        self._event(cid, "estado", actor, {"para": "aberta"})
        return cid

    def get(self, cid: str) -> dict[str, Any]:
        rows = self.trail.select("SELECT * FROM mudancas WHERE mudanca_id=?", (cid,))
        if not rows:
            raise AopkbError(f"pedido de mudança não encontrado: {cid}")
        d = jsonutil.loads(rows[0]["data"])
        d["mudanca_id"] = cid
        d["historico"] = [dict(e, data=jsonutil.loads(e["data"]), actor=jsonutil.loads(e["actor"])) for e in
                          self.trail.select("SELECT * FROM mudanca_eventos WHERE mudanca_id=? ORDER BY id", (cid,))]
        d["estado"] = "aberta"
        d["testes"] = None
        for e in d["historico"]:
            if e["type"] == "estado":
                d["estado"] = e["data"]["para"]
            elif e["type"] == "testes":
                d["testes"] = e["data"]
        return d

    def list(self) -> list[dict[str, Any]]:
        return [self.get(r["mudanca_id"]) for r in self.trail.select("SELECT mudanca_id FROM mudancas ORDER BY seq")]

    def diff(self, cid: str) -> str:
        d = self.get(cid)
        return self.repo.git.run("diff", d["base"], d["ramo"], "--", d["skill"])

    async def test(self, cid: str, actor: Actor) -> dict[str, Any]:
        d = self.get(cid)
        res = await self.sandbox.test(d["ramo"], skill=d["skill"])
        data = {"ok": res.ok, "testes": res.tests, "erro": res.error}
        self._event(cid, "testes", actor, data)
        return data

    async def approve(self, cid: str, actor: Actor, justification: str) -> str:
        d = self.get(cid)
        if actor.role != "engenharia":
            raise Refused("aprovar um pedido de mudança pede o papel engenharia", "papel")
        if (d["autor"] or {}).get("user") == actor.user:
            raise Refused("ninguém aprova a mudança que escreveu", "segregacao")
        if d["estado"] != "aberta":
            raise AopkbError(f"{cid} está {d['estado']}")
        tests = await self.test(cid, actor)
        if not tests["ok"]:
            raise AopkbError(f"os testes de {cid} falham no sandbox; a mudança não é aprovada")
        git = self.repo.git
        git.run("merge", "-q", "--no-ff", "-m", f"mudanca {cid} aprovada por {actor.user}: {justification}", d["ramo"],
                author=(actor.user or "", f"{actor.user}@estacao.local"))
        tag = f"{d['skill']}@{d['versao']}"
        if tag not in self.repo.versions():
            git.tag(tag)
        self._event(cid, "estado", actor, {"para": "aprovada", "justificativa": justification, "tag": tag,
                                           "commit": git.head()})
        return tag

    def refuse(self, cid: str, actor: Actor, justification: str) -> None:
        if actor.role != "engenharia":
            raise Refused("recusar um pedido de mudança pede o papel engenharia", "papel")
        self._event(cid, "estado", actor, {"para": "recusada", "justificativa": justification})

    def files_at(self, cid: str) -> dict[str, str]:
        d = self.get(cid)
        return {name: self.repo.git.show(d["ramo"], f"{d['skill']}/{name}") for name in d["arquivos"]}


def tag_branch_copy(root: Path, cid_branch: str, tag: str) -> None:
    """In a temporary copy of the skills repository, tags a change branch for validation."""
    from aopkb.registry.git import Git

    g = Git(root)
    if tag not in g.tags():
        g.tag(tag, cid_branch)
