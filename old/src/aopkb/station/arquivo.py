"""Audita com o codigo que gravou a execucao: prepara esse codigo numa pasta de trabalho e roda o comando com ele (D-83).

O codigo atual le so o formato atual (regra 9). Uma execucao de formato anterior e auditada pelo codigo do commit que a
gravou: o commit gravado no inicio da execucao (D-82) ou, numa estacao arquivada, o de `arquivo.yaml` (D-81).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

import aopkb
from aopkb.core import history
from aopkb.core.errors import BlueprintFormatError

GUARD = "AOPKB_CODIGO_ARQUIVADO"  # marca o processo filho: ele nao prepara outro codigo


class ArchivedCodeError(Exception):
    """O codigo que gravou a execucao nao pode ser preparado aqui."""


def station_commit(home: Path) -> str | None:
    """O commit do codigo de uma estacao arquivada, de `arquivo.yaml`."""
    path = home / "arquivo.yaml"
    if not path.exists():
        return None
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return str(data["codigo"]) if data.get("codigo") else None


def format_error(trail: Any, run_id: str) -> Exception | None:
    """O erro de formato da primeira revisao da execucao que esta versao nao le, ou nada."""
    for revision_id in history.revisions_used(trail.events(run_id)):
        try:
            trail.get_revision(revision_id).blueprint()
        except (BlueprintFormatError, ValidationError) as error:
            return error
    return None


def run_commit(trail: Any, run_id: str, home: Path) -> tuple[str, bool] | None:
    """O commit que gravou a execucao e se havia alteracao nao commitada. Sem registro na trilha, o da estacao arquivada."""
    started = next((e for e in trail.events(run_id) if e.type is history.EventType.RUN_STARTED), None)
    code = (started.data.get("code") if started else None) or {}
    if code.get("commit"):
        return str(code["commit"]), bool(code.get("modified"))
    commit = station_commit(home)
    return (commit, False) if commit else None


def cache_dir() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "aopkb" / "codigo"


def _git(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=120, check=False)


def prepare(commit: str) -> Path:
    """A pasta de trabalho com o codigo do commit, criada a partir do repositorio deste codigo, com as dependencias."""
    source = Path(aopkb.__file__).resolve().parent
    top = _git("rev-parse", "--show-toplevel", cwd=source)
    if top.returncode != 0:
        raise ArchivedCodeError("este codigo nao esta num repositorio Git, e o commit nao pode ser preparado")
    repo = Path(top.stdout.strip())
    if _git("cat-file", "-e", f"{commit}^{{commit}}", cwd=repo).returncode != 0:
        raise ArchivedCodeError(f"o commit {commit[:12]} nao esta no repositorio {repo}")
    full = _git("rev-parse", f"{commit}^{{commit}}", cwd=repo).stdout.strip()
    folder = cache_dir() / full[:12]
    if not (folder / "pyproject.toml").exists():
        folder.parent.mkdir(parents=True, exist_ok=True)
        _git("worktree", "prune", cwd=repo)
        added = _git("worktree", "add", "--detach", str(folder), full, cwd=repo)
        if added.returncode != 0:
            raise ArchivedCodeError(f"git worktree add falhou: {added.stderr.strip()}")
    uv = shutil.which("uv")
    if uv is None:
        raise ArchivedCodeError("o uv nao foi encontrado para instalar as dependencias do codigo")
    synced = subprocess.run(
        [uv, "sync", "--frozen", "--project", str(folder)], capture_output=True, text=True, timeout=600, env=_child_env(full), check=False
    )
    if synced.returncode != 0:
        raise ArchivedCodeError(f"uv sync falhou em {folder}: {synced.stderr.strip().splitlines()[-1:]}")
    return folder


def _child_env(commit: str) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT")}
    env[GUARD] = commit
    return env


def run(folder: Path, commit: str, args: list[str]) -> int:
    """Roda `aopkb <args>` com o codigo da pasta, na mesma estacao. Devolve o codigo de saida."""
    uv = shutil.which("uv") or "uv"
    return subprocess.run([uv, "run", "--frozen", "--project", str(folder), "aopkb", *args], env=_child_env(commit), check=False).returncode


def capture(folder: Path, commit: str, args: list[str], home: Path) -> tuple[int, str]:
    """Roda `aopkb <args>` com o codigo da pasta, na estacao `home`, e devolve o codigo de saida e o texto. Para o painel."""
    uv = shutil.which("uv") or "uv"
    done = subprocess.run(
        [uv, "run", "--frozen", "--project", str(folder), "aopkb", *args],
        capture_output=True,
        text=True,
        timeout=600,
        env={**_child_env(commit), "AOPKB_HOME": str(home)},
        check=False,
    )
    return done.returncode, (done.stdout + (f"\n{done.stderr}" if done.returncode and done.stderr else "")).strip()
