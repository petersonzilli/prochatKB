"""O navegador da estacao: o Chrome instalado, com perfil dedicado e persistente.

O gateway e o adaptador de navegador usam o mesmo Chrome. Ele roda como
processo proprio, com janela, para que o operador possa agir nela quando um
site pedir uma verificacao de acesso. Nenhum codigo contorna a verificacao (INT-40).

Guarda tambem os segredos da estacao: a credencial com que o navegador entra em
um site que exige conta (D-55).

Nao importa nenhum outro modulo do projeto.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
from pathlib import Path
from typing import Any

import yaml

ACCESS_CHECK_MARKS = (
    "Network Check",
    "Navegador desatualizado",
    "Verificando se sua conexão é segura",
    "precisa rever a segurança da sua conexão",
    "Just a moment",
    "Verify you are human",
    "Verifique que você é humano",
)
_CHROME_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/opt/google/chrome/chrome",
)


def is_access_check(status: int, text: str) -> bool:
    """O site pede uma verificacao de acesso: pelo codigo HTTP ou pelo texto da pagina."""
    return status in (403, 412, 429) or any(mark.casefold() in text.casefold() for mark in ACCESS_CHECK_MARKS)


class Secrets:
    """Os segredos da estacao, em um arquivo so do usuario. Nao entram no Git, na trilha nem nas evidencias."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def _read(self) -> dict[str, dict[str, str]]:
        try:
            data = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return {}
        return data if isinstance(data, dict) else {}

    def names(self) -> list[str]:
        return sorted(self._read())

    def get(self, name: str) -> dict[str, str] | None:
        """`usuario` e `senha` do segredo, ou nada se ele nao existir."""
        found = self._read().get(name)
        return found if isinstance(found, dict) and found.get("usuario") and found.get("senha") else None

    def set(self, name: str, usuario: str, senha: str) -> None:
        data = self._read()
        data[name] = {"usuario": usuario, "senha": senha}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        self.path.chmod(0o600)
        self.path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=True), encoding="utf-8")


async def sign_in(page: Any, entry: dict[str, str], secret: dict[str, str]) -> bool:
    """Preenche a pagina de entrada com o segredo e envia. Devolve se o site aceitou.

    `entry` traz os rotulos dos campos, o nome do botao e o texto que identifica a pagina de entrada.
    """
    await page.get_by_label(entry["usuario"], exact=True).fill(secret["usuario"])
    await page.get_by_label(entry["senha"], exact=True).fill(secret["senha"])
    await page.get_by_role("button", name=entry["enviar"], exact=True).click()
    await page.wait_for_load_state("domcontentloaded")
    return entry["pagina"] not in await page.inner_text("body")


class ChromeProcess:
    """O Chrome instalado, com perfil dedicado e porta de depuracao local."""

    def __init__(self, profile_dir: Path, *, headless: bool = False) -> None:
        self.profile_dir = Path(profile_dir)
        self.state_file = self.profile_dir.parent / "cua.json"
        self.headless = headless

    def _state(self) -> dict[str, Any] | None:
        try:
            state = json.loads(self.state_file.read_text(encoding="utf-8"))
            os.kill(state["pid"], 0)
            with socket.create_connection(("127.0.0.1", state["port"]), timeout=1):
                return state
        except (OSError, ValueError, KeyError):
            return None

    @staticmethod
    def binary() -> str:
        """O caminho do Chrome instalado. Falha se nao houver."""
        configured = os.environ.get("AOPKB_CHROME")
        for candidate in (configured, *_CHROME_PATHS, shutil.which("google-chrome"), shutil.which("chrome")):
            if candidate and Path(candidate).exists():
                return candidate
        raise RuntimeError("Chrome nao encontrado. Instale o Chrome ou defina AOPKB_CHROME.")

    async def endpoint(self) -> str:
        state = self._state()
        if state is None:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            self.profile_dir.mkdir(parents=True, exist_ok=True)
            arguments = [
                self.binary(),
                f"--remote-debugging-port={port}",
                f"--user-data-dir={self.profile_dir}",
                "--no-first-run",
                "--no-default-browser-check",
                "--window-size=1280,900",
                "about:blank",
            ]
            if self.headless:
                arguments.insert(1, "--headless=new")
            process = subprocess.Popen(
                arguments,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
            self.state_file.write_text(json.dumps({"pid": process.pid, "port": port}), encoding="utf-8")
            for _ in range(100):
                state = self._state()
                if state:
                    break
                await asyncio.sleep(0.1)
            else:
                raise RuntimeError("o Chrome nao abriu a porta de depuracao")
        return f"http://127.0.0.1:{state['port']}"  # type: ignore[index]

    def is_open(self) -> bool:
        return self._state() is not None

    def close(self) -> None:
        state = self._state()
        if state:
            with contextlib.suppress(ProcessLookupError):
                os.kill(state["pid"], signal.SIGTERM)
        self.state_file.unlink(missing_ok=True)
