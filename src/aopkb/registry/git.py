"""Thin wrapper over the git command line, used for `base/` and `skills/`."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path


class GitError(Exception):
    pass


class Git:
    def __init__(self, root: Path) -> None:
        self.root = root

    def run(self, *args: str, author: tuple[str, str] | None = None, check: bool = True, strip: bool = True) -> str:
        env = dict(os.environ)
        name, email = author or ("aopkb", "aopkb@estacao.local")
        env.update({"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name,
                    "GIT_COMMITTER_EMAIL": email, "GIT_TERMINAL_PROMPT": "0"})
        proc = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True, env=env)
        if check and proc.returncode != 0:
            raise GitError(f"git {' '.join(args)}: {proc.stderr.strip() or proc.stdout.strip()}")
        return proc.stdout.strip() if strip else proc.stdout

    def exists(self) -> bool:
        return (self.root / ".git").exists()

    def init(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        if not self.exists():
            self.run("init", "-q", "-b", "principal")
            self.run("config", "commit.gpgsign", "false")
            self.run("config", "tag.gpgsign", "false")

    def commit(self, paths: list[str], message: str, author: tuple[str, str]) -> str:
        if paths:
            self.run("add", "--", *paths)
        else:
            self.run("add", "-A")
        status = self.run("diff", "--cached", "--name-only", "--", *paths)
        if not status:
            raise GitError("nada a publicar: os arquivos não mudaram")
        if paths:
            self.run("commit", "-q", "-m", message, "--only", "--", *paths, author=author)
        else:
            self.run("commit", "-q", "-m", message, author=author)
        return self.head()

    def head(self) -> str:
        return self.run("rev-parse", "HEAD", check=False)

    def show(self, commit: str, path: str) -> str:
        return self.run("show", f"{commit}:{path}")

    def last_commit_of(self, path: str) -> str:
        return self.run("log", "-n", "1", "--format=%H", "--", path, check=False)

    def tag(self, name: str, ref: str = "HEAD") -> None:
        self.run("tag", name, ref)

    def tags(self) -> list[str]:
        out = self.run("tag", "--list", check=False)
        return [t for t in out.split("\n") if t]

    def fsck(self) -> bool:
        proc = subprocess.run(["git", "-C", str(self.root), "fsck", "--no-progress"], capture_output=True, text=True)
        return proc.returncode == 0

    def dirty(self) -> bool:
        return bool(self.run("status", "--porcelain", check=False))
