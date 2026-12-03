"""Gateway process lifecycle: start on demand, state in `gateway.json`, stop, status."""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from aopkb.core.errors import AopkbError

from .common import PROTOCOL

DEFAULT_PORT = 8765


def _free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def _pick_port() -> int:
    if _free(DEFAULT_PORT):
        return DEFAULT_PORT
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def state(home: Path) -> dict[str, Any] | None:
    path = home / "gateway.json"
    if not path.exists():
        return None
    info = json.loads(path.read_text())
    try:
        r = httpx.get(f"http://127.0.0.1:{info['porta']}/saude", timeout=1.5)
        if r.status_code == 200 and r.json().get("estacao") == str(home):
            return info | {"no_ar": True, "protocolo": r.json().get("protocolo", 1)}
    except httpx.HTTPError:
        pass
    return info | {"no_ar": False}


def ensure(home: Path) -> str:
    info = state(home)
    if info and info.get("no_ar"):
        if info["protocolo"] != PROTOCOL:
            raise AopkbError("gateway de outra versão em execução. Use aopkb gateway parar e aopkb gateway iniciar.")
        return f"http://127.0.0.1:{info['porta']}"
    return start(home)


def start(home: Path) -> str:
    port = _pick_port()
    log = open(home / "gateway.saida.log", "a")  # noqa: SIM115
    proc = subprocess.Popen([sys.executable, "-m", "aopkb.gateway.server", "--home", str(home), "--porta", str(port)],
                            stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
    (home / "gateway.json").write_text(json.dumps({"pid": proc.pid, "porta": port}))
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(url + "/saude", timeout=0.5).status_code == 200:
                return url
        except httpx.HTTPError:
            time.sleep(0.1)
    raise RuntimeError("o gateway não subiu; veja gateway.saida.log na estação")


def stop(home: Path) -> bool:
    info = state(home)
    if not info:
        return False
    if info.get("no_ar"):
        try:
            httpx.post(f"http://127.0.0.1:{info['porta']}/v1/parar", timeout=2)
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    try:
        os.kill(int(info["pid"]), 15)
    except (ProcessLookupError, PermissionError):
        pass
    (home / "gateway.json").unlink(missing_ok=True)
    return True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    parser.add_argument("--porta", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    import uvicorn

    from .app import create_app

    uvicorn.run(create_app(Path(args.home)), host="127.0.0.1", port=args.porta, log_level="warning")


if __name__ == "__main__":
    main()
