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

    def base_tag(self, skill: str) -> str:
        tags = sorted((v for v in self.repo.versions() if v.startswith(skill + "@")), key=lambda t: int(t.rsplit("@", 1)[1]))
        if not tags:
            raise AopkbError(f"habilidade sem versão publicada: {skill}")
        return tags[-1]

    def check(self, skill: str, files: dict[str, str]) -> list[str]:
        """Problems of a new version's files against the skill format and the published version."""
        base_tag = self.base_tag(skill)
        base = self.repo.manifest(base_tag)
        existing = set(self.repo.files(base_tag))
        problems: list[str] = []
        try:
            man = yaml.safe_load(files["skill.yaml"]) if "skill.yaml" in files else None
        except yaml.YAMLError as exc:
            return [f"skill.yaml não é YAML válido: {exc}"]
        if not isinstance(man, dict):
            return ["a nova versão precisa de skill.yaml"]
        for key in ("skill", "versao", "dono", "descricao", "entrada", "contrato", "testes"):
            if key not in man:
                problems.append(f"skill.yaml sem a chave {key!r} (formato da versão publicada: {', '.join(base)})")
        if man.get("skill") not in (None, skill):
            problems.append(f"skill.yaml: skill deve ser {skill!r}")
        if "versao" in man and man["versao"] != int(base["versao"]) + 1:
            problems.append(f"skill.yaml: versao deve ser {int(base['versao']) + 1}")
        entry = str(man.get("entrada") or "")
        module, sep, func = entry.partition(":")
        code = files.get(f"{module}.py")
        if not sep or module.endswith(".py"):
            problems.append(f"skill.yaml: entrada no formato modulo:funcao (como {base.get('entrada')!r}), não {entry!r}")
        elif code is None and f"{module}.py" not in existing:
            problems.append(f"skill.yaml: o módulo {module}.py da entrada não está entre os arquivos")
        elif code is not None and f"def {func}(" not in code:
            problems.append(f"{module}.py não define {func}()")
        if man.get("contrato") is not None and man.get("contrato") != base.get("contrato"):
            problems.append("skill.yaml: o contrato muda; a versão nova mantém o contrato da integração "
                            f"({base.get('contrato')})")
        tests = man.get("testes") or []
        if "testes" in man and not tests:
            problems.append("skill.yaml: testes vazio; a versão nova declara seus testes")
        for t in tests:
            if t not in files and t not in existing:
                problems.append(f"skill.yaml: o teste {t} não está entre os arquivos")
        return problems

    def create(self, skill: str, files: dict[str, str], actor: Actor, proposal: str | None, reason: str) -> str:
        """Opens a change request: a branch with the new files of the skill folder."""
        problems = self.check(skill, files)
        if problems:
            raise AopkbError("a nova versão da habilidade não segue o formato:\n" + "\n".join(f"- {p}" for p in problems))
        seq = self.trail.next_seq("mudancas")
        cid = f"M-{seq:04d}"
        git = self.repo.git
        base_tag = self.base_tag(skill)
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
