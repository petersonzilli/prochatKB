"""O CNPJota no ar numa porta: saber o que responde nela e parar so o CNPJota (docs/specs/cnpjota.md, "Servico no ar", D-115).

A identificacao vem do proprio servico, pelo `/saude`. Nada aqui procura processos pela porta:
um programa que nao responde como CNPJota nunca e parado.
"""

from __future__ import annotations

import contextlib
import os
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

import httpx

SERVICE = "cnpjota"
HEALTH_PATH = "/saude"

State = Literal["no_ar", "livre", "ocupada"]


@dataclass(frozen=True)
class Probe:
    state: State
    info: dict | None = None  # o JSON do /saude, quando e um CNPJota


def probe(port: int, *, timeout: float = 2.0) -> Probe:
    """Pergunta ao `/saude` da porta. Porta sem resposta HTTP de CNPJota conta como ocupada por outro programa."""
    try:
        response = httpx.get(f"http://127.0.0.1:{port}{HEALTH_PATH}", timeout=timeout)
    except httpx.ConnectError:
        return Probe("livre")
    except httpx.HTTPError:
        return Probe("ocupada")
    try:
        info = response.json()
    except ValueError:
        return Probe("ocupada")
    if response.status_code == 200 and isinstance(info, dict) and info.get("servico") == SERVICE and isinstance(info.get("pid"), int):
        return Probe("no_ar", info)
    return Probe("ocupada")


StopResult = Literal["parado", "nada_no_ar", "ocupada", "nao_parou"]


def stop(port: int, *, wait: float = 10.0, kill: Callable[[int, int], None] = os.kill) -> tuple[StopResult, Probe]:
    """Envia SIGTERM ao PID que o proprio CNPJota informou e espera a porta ficar livre."""
    found = probe(port)
    if found.state == "livre":
        return "nada_no_ar", found
    if found.state == "ocupada" or found.info is None:
        return "ocupada", found
    with contextlib.suppress(ProcessLookupError):
        kill(int(found.info["pid"]), signal.SIGTERM)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if probe(port, timeout=0.5).state == "livre":
            return "parado", found
        time.sleep(0.1)
    return "nao_parou", found


def describe(info: dict, host: str) -> list[str]:
    """As linhas que `no-ar` e `servir` mostram sobre o CNPJota que esta no ar."""
    check = info.get("verificacao_apos") or 0
    notice = info.get("aviso") or ""
    since = str(info.get("desde") or "")
    with contextlib.suppress(ValueError):
        since = datetime.fromisoformat(since).strftime("%d/%m/%Y %H:%M (%z)")
    return [
        f"CNPJota no ar em http://{host}:{info.get('porta')}",
        f"PID {info.get('pid')} · desde {since}",
        f"Verificação de acesso: {f'após {check} páginas' if check else 'desligada'} · "
        f"{info.get('itens_por_pagina')} itens por página · aviso: {notice or 'desligado'}",
        f"Retrato: {info.get('retrato') or 'não informado'}",
    ]
