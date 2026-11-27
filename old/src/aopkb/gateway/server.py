"""Ciclo de vida do gateway: processo separado, so na interface local."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from .app import GatewayConfig, create_app

DEFAULT_PORT = 8765


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _available(port: int) -> int:
    """A porta padrao, ou uma porta livre se ela estiver ocupada por outro programa."""
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return free_port()
    return port


def url_of(port: int) -> str:
    return f"http://127.0.0.1:{port}"


def status(home: Path) -> dict[str, Any] | None:
    """O gateway da estacao, se estiver no ar."""
    try:
        info = json.loads((Path(home) / "gateway.json").read_text(encoding="utf-8"))
        answer = httpx.get(f"{url_of(info['port'])}/v1/estado", timeout=2).json()
    except (OSError, ValueError, KeyError, httpx.HTTPError):
        return None
    return {**info, **answer} if answer.get("servico") == "aopkb-gateway" else None


def start(home: Path, port: int | None = None) -> dict[str, Any]:
    """Inicia o gateway em outro processo, se ainda nao estiver no ar."""
    home = Path(home)
    running = status(home)
    if running:
        return running
    port = port or int(os.environ.get("AOPKB_GATEWAY_PORT", 0)) or _available(DEFAULT_PORT)
    home.mkdir(parents=True, exist_ok=True)
    with (home / "gateway.saida.log").open("ab") as output:
        process = subprocess.Popen(
            [sys.executable, "-m", "aopkb.gateway", "--home", str(home), "--port", str(port)],
            stdout=output,
            stderr=output,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    (home / "gateway.json").write_text(json.dumps({"pid": process.pid, "port": port}), encoding="utf-8")
    for _ in range(100):
        running = status(home)
        if running:
            return running
        if process.poll() is not None:
            break
        time.sleep(0.1)
    raise RuntimeError(f"o gateway nao iniciou. Veja {home / 'gateway.saida.log'}")


def stop(home: Path) -> bool:
    running = status(home)
    if not running:
        return False
    with contextlib.suppress(ProcessLookupError):
        os.kill(running["pid"], signal.SIGTERM)
    (Path(home) / "gateway.json").unlink(missing_ok=True)
    return True


def serve(config: GatewayConfig) -> None:
    uvicorn.run(create_app(config), host="127.0.0.1", port=config.port, log_level="warning")


@contextmanager
def in_thread(config: GatewayConfig):
    """Sobe o servico em uma thread deste processo. Para testes: o HTTP e real."""
    server = uvicorn.Server(uvicorn.Config(create_app(config), host="127.0.0.1", port=config.port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    try:
        yield url_of(config.port)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
