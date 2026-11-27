"""A conducao das execucoes pelo painel: em segundo plano, com a tela acompanhando (D-87).

Cada ato que move uma execucao (executar, responder, retomar, assistir) vira uma conducao: uma thread com a propria
estacao e o proprio laco, que chama a mesma rotina do executor que a linha de comando chama. A trava de conducao da
trilha vale igual: se outro comando conduz a execucao, o ato fica gravado e a execucao segue no outro comando.

No passo a passo (D-78), a conducao para antes de cada passo mostrado em detalhe e espera o comando que a pessoa manda
pela tela: os mesmos de `--passo-a-passo` (`passo.Navigator`).
"""

from __future__ import annotations

import asyncio
import logging
import queue
import secrets
import threading
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from aopkb.core.errors import AopkbError
from aopkb.core.ports import StepView
from aopkb.core.records import Actor
from aopkb.executor import Refused
from aopkb.station.passo import Leave, Navigator, happened, short
from aopkb.station.station import Station

LOG_LIMIT = 300


log = logging.getLogger("aopkb.painel")


@dataclass
class Job:
    """Uma conducao: quem, o que, em que execucao e como terminou."""

    job_id: str
    kind: str
    actor: Actor
    step_by_step: bool
    run_id: str | None = None
    state: str = "conduzindo"  # conduzindo, aguardando_passo, terminou, recusado, falhou, parou
    status: str | None = None  # o estado da execucao quando a conducao terminou
    driven_elsewhere: bool = False
    error: str | None = None
    started_at: datetime = field(default_factory=lambda: datetime.now().astimezone())
    view: StepView | None = None  # o passo que espera o comando da pessoa
    log: list[str] = field(default_factory=list)
    commands: queue.Queue[str] = field(default_factory=queue.Queue)

    @property
    def active(self) -> bool:
        return self.state in ("conduzindo", "aguardando_passo")


class WebStepper:
    """O observador da conducao: aprende a execucao no primeiro passo e, no passo a passo, espera a tela."""

    def __init__(self, job: Job, station: Station) -> None:
        self.job, self.trail = job, station.trail
        self.navigator = Navigator(read=self._read) if job.step_by_step else None
        self.lock = asyncio.Lock()
        self.seen = 0
        self.detail = False

    def _read(self, _prompt: str) -> str:
        self.job.state = "aguardando_passo"
        try:
            return self.job.commands.get()
        finally:
            self.job.state = "conduzindo"

    def _note(self, line: str) -> None:
        self.job.log.append(line)
        del self.job.log[:-LOG_LIMIT]

    def flush(self, run_id: str) -> None:
        events = [event for event in self.trail.events(run_id) if event.event_id > self.seen]
        if events:
            self.seen = events[-1].event_id
        if self.detail:
            for event in events:
                line = happened(event)
                if line:
                    self._note(f"    {event.call_id or '-'}: {line}")

    async def before_step(self, view: StepView) -> None:
        self.job.run_id = self.job.run_id or view.run_id
        if self.navigator is None:
            return
        async with self.lock:
            self.flush(view.run_id)
            where = f"{view.call_id} · {view.aop.split('/')[-1]}.v{view.version} · passo {view.step_id}" + (
                f" · item {view.iteration}" if view.iteration else ""
            )
            self.detail = self.navigator.wants_detail(view.kind, view.step_id, view.line)
            if not self.detail:
                self._note(f"  · {where} · {view.kind} · linha {view.line}: {view.line_text}")
                return
            self._note(
                f"{where} · {view.kind} · linha {view.line}: {view.line_text}" + (f" · vai ler: {short(view.reads)}" if view.reads else "")
            )
            self.job.view = view
            try:
                await asyncio.to_thread(self.navigator.ask)
            except Leave:
                raise Leave(view.run_id) from None
            finally:
                self.job.view = None


async def landing(job: Job) -> str:
    """Espera a conducao dizer em que execucao esta, ou terminar, e devolve a tela para onde levar a pessoa."""
    for _ in range(200):
        if job.run_id or not job.active:
            break
        await asyncio.sleep(0.025)
    return f"/execucoes/{job.run_id}" if job.run_id and job.state != "recusado" else f"/conducoes/{job.job_id}"


class Conductor:
    """As conducoes do painel, em memoria: e uma pessoa por vez, e a trilha guarda o que importa."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def launch(
        self,
        kind: str,
        actor: Actor,
        work: Callable[[Station], Coroutine[Any, Any, Any]],
        *,
        run_id: str | None = None,
        step_by_step: bool = False,
    ) -> Job:
        job = Job(job_id=secrets.token_hex(6), kind=kind, actor=actor, step_by_step=step_by_step, run_id=run_id)
        with self._lock:
            self.jobs[job.job_id] = job
        threading.Thread(target=self._run, args=(job, work), name=f"conducao-{job.job_id}", daemon=True).start()
        return job

    def _run(self, job: Job, work: Callable[[Station], Coroutine[Any, Any, Any]]) -> None:
        station: Station | None = None
        try:
            station = Station(self.home)
            stepper = WebStepper(job, station)
            station.observe(stepper)
            report = asyncio.run(work(station))
            if report is not None:
                stepper.flush(report.run.run_id)
                job.run_id = report.run.run_id
                job.status, job.driven_elsewhere = report.status, report.driven_elsewhere
            job.state = "terminou"
        except Leave:
            job.state = "parou"
        except Refused as error:
            job.state, job.error = "recusado", str(error)
        except (AopkbError, OSError, ValueError) as error:
            job.state, job.error = "falhou", str(error)
            log.warning("conducao %s de %s falhou: %s", job.kind, job.run_id or "-", error)
        except Exception as error:  # a tela mostra a falha em vez de a conducao sumir
            job.state, job.error = "falhou", f"{type(error).__name__}: {error}"
            log.exception("conducao %s de %s: erro inesperado", job.kind, job.run_id or "-")
        finally:
            if station is not None:
                station.release_browser()
                station.close()

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def of_run(self, run_id: str) -> Job | None:
        """A conducao mais recente de uma execucao."""
        found = [job for job in self.jobs.values() if job.run_id == run_id]
        return max(found, key=lambda job: job.started_at) if found else None

    def command(self, job_id: str, text: str) -> bool:
        job = self.jobs.get(job_id)
        if job is None or job.state != "aguardando_passo":
            return False
        job.commands.put(text)
        return True
