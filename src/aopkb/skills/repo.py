"""The skills repository: one folder per domain and per skill, versions as tags `dominio/nome@N`."""

from __future__ import annotations

import io
import shutil
import tarfile
from pathlib import Path
from typing import Any

import yaml

from aopkb.registry.git import Git, GitError


class SkillsRepo:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.git = Git(root)

    def init_from_seed(self, seed: Path) -> list[str]:
        """Creates the repository from the seed skills and tags their versions. Keeps an existing repository."""
        if self.git.exists():
            return []
        self.git.init()
        if seed.is_dir():
            shutil.copytree(seed, self.root, dirs_exist_ok=True)
        (self.root / "README.md").write_text("Habilidades de código dos domínios. Versões são tags dominio/nome@N.\n")
        self.git.commit([], "habilidades: semente da estação", ("aopkb", "aopkb@estacao.local"))
        tags = []
        for manifest in sorted(self.root.glob("*/*/skill.yaml")):
            m = yaml.safe_load(manifest.read_text(encoding="utf-8"))
            tag = f"{m['skill']}@{m['versao']}"
            self.git.tag(tag)
            tags.append(tag)
        return tags

    def versions(self) -> list[str]:
        return sorted(t for t in self.git.tags() if "@" in t)

    def exists(self, ref: str) -> bool:
        return ref in self.versions()

    def manifest(self, ref: str) -> dict[str, Any]:
        name, _ = ref.split("@", 1)
        return yaml.safe_load(self.git.show(ref, f"{name}/skill.yaml"))

    def source(self, ref: str, path: str) -> str:
        name, _ = ref.split("@", 1)
        return self.git.show(ref, f"{name}/{path}")

    def files(self, ref: str) -> list[str]:
        name, _ = ref.split("@", 1)
        out = self.git.run("ls-tree", "-r", "--name-only", ref, "--", name)
        return [p[len(name) + 1:] for p in out.split("\n") if p]

    def export(self, ref: str, dest: Path, skill: str | None = None) -> dict[str, Any]:
        """Writes the skill's files at a tag (`dominio/nome@N`) or at a branch of a change request
        (with `skill`) into `dest` (flat) and returns the manifest."""
        name = skill or ref.split("@", 1)[0]
        import subprocess
        proc = subprocess.run(["git", "-C", str(self.root), "archive", "--format=tar", ref, name], capture_output=True)
        if proc.returncode != 0:
            raise GitError(f"versão de habilidade inexistente: {ref}")
        dest.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as tar:
            for member in tar.getmembers():
                if not member.isfile():
                    continue
                rel = member.name[len(name) + 1:]
                if not rel or ".." in rel.split("/"):
                    continue
                target = dest / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                f = tar.extractfile(member)
                if f is not None:
                    target.write_bytes(f.read())
        return yaml.safe_load((dest / "skill.yaml").read_text(encoding="utf-8"))
