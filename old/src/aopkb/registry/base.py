"""O repositorio Git da base de conhecimento (`base/`). Nesta fase, so a criacao."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from aopkb.core.errors import AopkbError

_IDENTITY = ["-c", "user.name=aopkb", "-c", "user.email=aopkb@localhost"]


def git(base: Path, *arguments: str) -> str:
    result = subprocess.run(["git", *_IDENTITY, *arguments], cwd=base, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise AopkbError(f"git {' '.join(arguments)}: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout.strip()


def init_base(base: Path, seed: Path) -> bool:
    """Cria `base/` com os catalogos da semente e faz o primeiro commit. Nao regrava uma base existente.

    As AOPs nao entram aqui: elas nascem de rascunhos e sao publicadas pelo arquiteto.
    """
    base = Path(base)
    if (base / ".git").exists():
        return False
    base.mkdir(parents=True, exist_ok=True)
    shutil.copytree(seed / "catalogos", base / "catalogos", dirs_exist_ok=True)
    git(base, "init", "-q", "-b", "main")
    git(base, "add", "-A")
    git(base, "commit", "-q", "-m", "Base inicial: catalogos do dominio cadastro.empresas")
    return True


def changed_catalogs(base: Path) -> list[str]:
    """Os arquivos de `catalogos/` com mudanca ainda sem commit, relativos a `catalogos/`."""
    out = git(Path(base), "status", "--porcelain", "--untracked-files=all", "--", "catalogos")
    return sorted(line.split(maxsplit=1)[1].strip('"').removeprefix("catalogos/") for line in out.splitlines() if line.strip())


def publish_catalog(base: Path, message: str, files: list[str]) -> str:
    """Faz o commit dos arquivos indicados de `catalogos/` e devolve o commit."""
    paths = [f"catalogos/{name}" for name in files]
    git(Path(base), "add", "--", *paths)
    git(Path(base), "commit", "-q", "-m", message, "--", *paths)
    return git(Path(base), "rev-parse", "HEAD")
