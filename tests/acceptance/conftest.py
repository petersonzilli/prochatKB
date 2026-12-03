"""Acceptance fixtures: a controlled-mode station with the seed AOPs published.
At the end of every scenario, every recorded execution is replayed and must match."""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from aopkb.core.events import Actor, Event
from aopkb.gateway.app import create_app
from aopkb.harness.process import ProcessHarness
from aopkb.replay.engine import replay
from aopkb.station.lifecycle import iniciar, seed_order
from aopkb.station.station import Station
from aopkb.studio.studio import Studio

USERS = {"ana": "operador", "gil": "gerente", "arq": "arquiteto", "aud": "auditoria", "pol": "politica"}


def actor(user: str, role: str | None = None) -> Actor:
    return Actor("usuario", user=user, role=role or USERS.get(user, "engenharia"))


def open_station(home: Path) -> Station:
    return Station(home, gateway_transport=httpx.ASGITransport(app=create_app(home)), browser="http", failure_delay=0)


@pytest.fixture(scope="session")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    home = tmp_path_factory.mktemp("modelo") / "estacao"
    st = open_station(home)
    iniciar(st, "eng", "senha-da-eng-1")
    st.users.set_roles("eng", ["engenharia", *(f"engenharia@{domain}" for domain in st.catalog().domains)], by="eng")
    for u, r in USERS.items():
        grants = [f"arquiteto@{domain}" for domain in sorted(st.catalog().domains)] if r == "arquiteto" else [r]
        st.users.create(u, grants, "senha-inicial-1", by="eng", must_change=False)
    studio = Studio(st)
    for stem in seed_order(st):
        asyncio.run(studio.publish(stem, actor("arq")))
    st.close()
    return home


@pytest.fixture
def st(template: Path, tmp_path: Path) -> Iterator[Station]:
    home = tmp_path / "estacao"
    shutil.copytree(template, home, symlinks=True)
    station = open_station(home)
    yield station
    failures = []
    for run in station.trail.runs():
        res = asyncio.run(replay(station.trail, run["run_id"], station.functions))
        if not res.matches:
            failures.append((run["run_id"], res.error, [s.__dict__ for s in res.steps if s.status == "diverge"][:3]))
    station.close()
    assert not failures, f"replay diverge: {failures}"


@pytest.fixture
def cli(st: Station, monkeypatch: pytest.MonkeyPatch) -> CliRunner:
    monkeypatch.setenv("AOPKB_HOME", str(st.home))
    # Keep the real CLI session and services, with the fixture's in-process gateway.
    monkeypatch.setattr("aopkb.cli.common.station", lambda: st)
    return CliRunner()


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def harness(st: Station, **kw: Any) -> ProcessHarness:
    return ProcessHarness(st, poll_interval=0.02, **kw)


def answer(st: Station, run_id: str, call_id: str, who: Actor, values: dict[str, Any]) -> Event:
    return harness(st).answer(run_id, call_id, who, values)


def solicitacao(day: str, index: int) -> dict[str, Any]:
    import yaml

    data = yaml.safe_load((Path(__file__).resolve().parents[2] / "seed" / "controlado" / "dados.yaml").read_text())
    return dict(data["solicitacoes"][day][index], data=day)
