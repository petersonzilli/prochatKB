"""The sandbox: a fresh folder with the skill's source at its tag, a subprocess
without network, without secrets and without access to the station folder,
with limits on time and output size (integrations §8)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .repo import SkillsRepo

MAX_OUTPUT = 1_000_000

BOOT = r'''
import json, sys, traceback, importlib
sys.path.insert(0, ".")
pedido = json.loads(sys.stdin.read())
try:
    if pedido["acao"] == "executar":
        mod, fn = pedido["entrada"].split(":")
        saida = getattr(importlib.import_module(mod), fn)(**pedido["entradas"])
        print(json.dumps({"ok": True, "saidas": saida}, ensure_ascii=False, default=str))
    else:
        resultados = []
        for arquivo in pedido["testes"]:
            m = importlib.import_module(arquivo[:-3])
            for nome in sorted(dir(m)):
                if nome.startswith("test_") and callable(getattr(m, nome)):
                    try:
                        getattr(m, nome)()
                        resultados.append({"teste": f"{arquivo}::{nome}", "ok": True})
                    except Exception as exc:
                        resultados.append({"teste": f"{arquivo}::{nome}", "ok": False, "erro": f"{type(exc).__name__}: {exc}"})
        print(json.dumps({"ok": all(r["ok"] for r in resultados), "testes": resultados}, ensure_ascii=False))
except Exception as exc:
    print(json.dumps({"ok": False, "erro": f"{type(exc).__name__}: {exc}", "tipo": "nao_declarado",
                      "rastro": traceback.format_exc()[-2000:]}, ensure_ascii=False))
'''


@dataclass
class SandboxResult:
    ok: bool
    outputs: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    error_kind: str | None = None
    tests: list[dict[str, Any]] = field(default_factory=list)
    log: str = ""
    timed_out: bool = False


def _profile(protect: Path, workdir: Path) -> str:
    return (
        "(version 1)\n(allow default)\n(deny network*)\n"
        f'(deny file-read* file-write* (subpath "{protect.resolve()}"))\n'
        f'(allow file-read* file-write* (subpath "{workdir.resolve()}"))\n'
    )


class Sandbox:
    def __init__(self, repo: SkillsRepo, base: Path, protect: Path) -> None:
        self.repo = repo
        self.base = base
        self.protect = protect

    async def _run(self, workdir: Path, request: dict[str, Any], timeout: float) -> SandboxResult:
        (workdir / "_boot.py").write_text(BOOT, encoding="utf-8")
        env = {"PATH": "/usr/bin:/bin", "HOME": str(workdir), "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8"}
        argv = [sys.executable, "-I", "_boot.py"]
        if shutil.which("sandbox-exec"):
            (workdir / "_perfil.sb").write_text(_profile(self.protect, workdir), encoding="utf-8")
            argv = ["sandbox-exec", "-f", str(workdir / "_perfil.sb"), *argv]
        proc = await asyncio.create_subprocess_exec(*argv, cwd=workdir, env=env, stdin=asyncio.subprocess.PIPE,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(json.dumps(request, default=str).encode()), timeout)
        except TimeoutError:
            return SandboxResult(False, error=f"tempo esgotado ({timeout}s)", error_kind="prazo", timed_out=True)
        finally:
            if proc.returncode is None:   # on its deadline or the caller's: the skill never outlives the call
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                await asyncio.shield(proc.wait())
        if len(out) > MAX_OUTPUT:
            return SandboxResult(False, error="saída acima do limite", error_kind="nao_declarado")
        try:
            data = json.loads(out.decode() or "{}")
        except json.JSONDecodeError:
            return SandboxResult(False, error=f"saída inválida: {out[:200]!r}", error_kind="nao_declarado",
                                 log=err.decode()[-4000:])
        return SandboxResult(bool(data.get("ok")), outputs=data.get("saidas") or {}, error=data.get("erro"),
                             error_kind=data.get("tipo") if not data.get("ok") else None, tests=data.get("testes") or [],
                             log=(data.get("rastro") or "") + err.decode()[-4000:])

    def _workdir(self) -> Path:
        d = self.base / uuid.uuid4().hex[:12]
        d.mkdir(parents=True)
        return d

    async def run(self, ref: str, inputs: dict[str, Any], timeout: float = 10.0) -> SandboxResult:
        workdir = self._workdir()
        try:
            manifest = self.repo.export(ref, workdir)
            return await self._run(workdir, {"acao": "executar", "entrada": manifest["entrada"], "entradas": inputs}, timeout)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    async def run_code(self, code: str, inputs: dict[str, Any], timeout: float = 20.0) -> SandboxResult:
        """Runs code written for an investigation test: a module with `executar(**entradas)`."""
        workdir = self._workdir()
        try:
            (workdir / "teste_investigacao.py").write_text(code, encoding="utf-8")
            return await self._run(workdir, {"acao": "executar", "entrada": "teste_investigacao:executar", "entradas": inputs},
                                   timeout)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    async def test(self, ref: str | None = None, folder: Path | None = None, timeout: float = 60.0,
                   extra: dict[str, str] | None = None, skill: str | None = None) -> SandboxResult:
        """Runs a skill's unit tests (at a tag, or from a folder with a change), plus extra files."""
        workdir = self._workdir()
        try:
            if ref:
                manifest = self.repo.export(ref, workdir, skill)
            else:
                assert folder is not None
                shutil.copytree(folder, workdir, dirs_exist_ok=True)
                import yaml
                manifest = yaml.safe_load((workdir / "skill.yaml").read_text(encoding="utf-8"))
            for name, content in (extra or {}).items():
                (workdir / name).write_text(content, encoding="utf-8")
            tests = list(manifest.get("testes") or []) + [n for n in (extra or {}) if n.startswith("test_")]
            if not tests:  # nothing ran is never a pass
                return SandboxResult(False, error="a habilidade não declara testes", error_kind="sem_testes")
            return await self._run(workdir, {"acao": "testar", "testes": tests}, timeout)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)


def protect_default() -> Path:
    return Path(os.environ.get("AOPKB_HOME", Path.home() / ".aopkb"))
