"""O que a linha de comando e o painel mostram da estacao: o estado, as pendencias e as execucoes recentes.

As duas interfaces leem daqui, para mostrar o mesmo (D-87).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from aopkb.core import history
from aopkb.core.ids import AopRef

from .station import Station

PROPOSTAS_ABERTAS = ("aberta", "em_curadoria", "aprovada")


@dataclass(frozen=True)
class StationState:
    home: Path
    published: list[AopRef]
    waiting_runs: list[str]
    open_proposals: list[tuple[str, str]]
    last_backup: Any | None
    restores: list[Any] = field(default_factory=list)


@dataclass(frozen=True)
class Pendencia:
    """Algo que aguarda uma pessoa, com o papel que precisa agir."""

    run_id: str
    aop: str
    call_id: str
    status: str
    papel: str
    line: int | None
    line_text: str | None
    since: datetime
    data: dict[str, Any]


@dataclass(frozen=True)
class RunLine:
    run_id: str
    aop: str
    version: int
    status: str
    usuario: str
    started_at: datetime
    calls: int


def station_state(station: Station) -> StationState:
    trail = station.trail
    waiting = [
        run.run_id for run in trail.list_runs() if history.run_status(trail.events(run.run_id), trail.calls(run.run_id)) == "aguardando"
    ]
    custody = trail.custody()
    return StationState(
        home=station.home,
        published=[entry.ref for entry in station.registry.entries()],
        waiting_runs=waiting,
        open_proposals=[(item.proposta_id, item.estado) for item in station.proposals.list() if item.estado in PROPOSTAS_ABERTAS],
        last_backup=next((item for item in reversed(custody) if item.kind == "backup"), None),
        restores=[item for item in custody if item.kind == "restore"],
    )


def role_of_pending(status: str, data: dict[str, Any]) -> str:
    """Quem age numa pendencia: a resposta e de quem a AOP declarou; a janela e a retomada, do operador."""
    return str(data.get("role") or "operador") if status == "aguardando_resposta" else "operador"


def pendencias(station: Station) -> list[Pendencia]:
    found = []
    for run_id in station_state(station).waiting_runs:
        report = station.executor.report(run_id)
        for item in report.waiting:
            found.append(
                Pendencia(
                    run_id=run_id,
                    aop=item.aop,
                    call_id=item.call_id,
                    status=item.status,
                    papel=role_of_pending(item.status, item.data),
                    line=item.line,
                    line_text=item.line_text,
                    since=item.since,
                    data=item.data,
                )
            )
    return found


def recent_runs(station: Station, limit: int = 10) -> list[RunLine]:
    trail = station.trail
    runs = sorted(trail.list_runs(), key=lambda run: run.started_at, reverse=True)[:limit]
    lines = []
    for run in runs:
        calls = trail.calls(run.run_id)
        lines.append(
            RunLine(
                run.run_id,
                run.aop,
                run.version,
                history.run_status(trail.events(run.run_id), calls),
                run.actor.usuario,
                run.started_at,
                len(calls),
            )
        )
    return lines
