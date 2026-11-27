"""A auditoria com o codigo da epoca pelo painel (D-83, D-94): execucao de formato anterior e estacao arquivada.

O codigo atual le so o formato atual (regra 9). O painel prepara o codigo do commit que gravou a execucao, como o
`aopkb auditar`, e roda nele os mesmos comandos da linha de comando, num processo filho, mostrando o texto que eles
escrevem. Preparar o codigo pode levar minutos na primeira vez: roda em segundo plano, e a tela se atualiza ate terminar.
Tudo so le a trilha e as evidencias (INT-59, INT-60).
"""

from __future__ import annotations

import re
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from aopkb.core.errors import NotFoundError
from aopkb.station import arquivo
from aopkb.trail import SqliteTrail

from .nucleo import Panel, Redirect, station_kind

RUN_ID = re.compile(r"E-\d{4,}")
LISTED = re.compile(r"^(E-\d{4,}) · (\S+) · (\S+) · (\S+) · (.+)$")
# As partes da auditoria, nos comandos da linha de comando. A trilha so entra na estacao arquivada: na estacao atual,
# a tela da trilha ja le uma execucao de formato anterior.
# Cada parte: o titulo e as opcoes do `auditar`, ou `None` para o `replay`.
PARTS: dict[str, tuple[str, list[str] | None]] = {
    "resumo": ("Resumo", []),
    "trilha": ("Trilha", ["--trilha"]),
    "revisoes": ("Revisões", ["--revisoes"]),
    "replay": ("Replay", None),
}


@dataclass
class EraJob:
    """Os comandos de uma auditoria com o codigo da epoca, rodando ou ja rodados."""

    commit: str
    commands: tuple[tuple[str, ...], ...]
    state: str = "trabalhando"  # trabalhando, pronto, falhou
    outputs: dict[tuple[str, ...], tuple[int, str]] = field(default_factory=dict)
    error: str | None = None


class Era:
    """As auditorias com o codigo da epoca deste painel. A trilha de uma execucao de formato anterior nao cresce, entao o
    resultado vale ate o painel ser reiniciado."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.jobs: dict[tuple[str, tuple[tuple[str, ...], ...]], EraJob] = {}
        self.lock = threading.Lock()

    def job(self, commit: str, commands: list[list[str]]) -> EraJob:
        key = (commit, tuple(tuple(command) for command in commands))
        with self.lock:
            found = self.jobs.get(key)
            if found is None or found.state == "falhou":
                found = self.jobs[key] = EraJob(commit, key[1])
                threading.Thread(target=self._run, args=(found,), name=f"epoca-{commit[:12]}", daemon=True).start()
        return found

    def _run(self, job: EraJob) -> None:
        try:
            folder = arquivo.prepare(job.commit)
            for command in job.commands:
                job.outputs[command] = arquivo.capture(folder, job.commit, list(command), self.home)
            job.state = "pronto"
        except (arquivo.ArchivedCodeError, OSError, subprocess.SubprocessError) as error:
            job.state, job.error = "falhou", f"Não foi possível preparar o código do commit {job.commit[:12]}: {error}"


def _commands(run_id: str, parts: list[str]) -> list[list[str]]:
    commands = []
    for part in parts:
        options = PARTS[part][1]
        commands.append(["replay", run_id] if options is None else ["auditar", run_id, *options])
    return commands


def routes(panel: Panel) -> list[Route]:
    home = panel.home
    era = Era(home)

    def show(request: Request, template: str, job: EraJob, run_id: str | None, parts: list[str], **values: Any) -> Response:
        sections = [
            (part, PARTS[part][0], job.outputs.get(tuple(command)))
            for part, command in zip(parts, _commands(run_id or "", parts), strict=True)
        ]
        return panel.render(request, template, values.pop("ctx", None), job=job, run_id=run_id, secoes=sections, **values)

    # --- execucao de formato anterior na estacao atual -------------------------------------

    async def da_epoca(request: Request) -> Response:
        ctx = panel.context(request)
        run_id = request.path_params["run_id"]
        trail = SqliteTrail(home / "trilha.sqlite", home / "evidencias")
        try:
            run = trail.get_run(run_id)
        except NotFoundError as error:
            raise Redirect(f"/auditoria?nao_encontrada={run_id}") from error
        problem = arquivo.format_error(trail, run_id)
        if problem is None:
            raise Redirect(f"/auditoria/{run_id}")  # esta versao le a execucao: as telas de sempre
        found = arquivo.run_commit(trail, run_id, home)
        parts = ["resumo", "revisoes", "replay"]
        if found is None:
            return panel.render(
                request,
                "epoca.html",
                ctx,
                job=None,
                run=run,
                run_id=run_id,
                secoes=[],
                formato=str(problem).splitlines()[0],
                sem_commit=True,
            )
        commit, modified = found
        job = era.job(commit, _commands(run_id, parts))
        return show(request, "epoca.html", job, run_id, parts, ctx=ctx, run=run, formato=str(problem).splitlines()[0], alterado=modified)

    # --- estacao arquivada: sem cadastro de usuarios, so leitura ---------------------------

    def archived_commit() -> str:
        if station_kind(home) != "arquivada":
            raise Redirect("/")
        commit = arquivo.station_commit(home)
        if commit is None:
            raise Redirect("/arquivada?sem_codigo=1")
        return commit

    async def arquivada(request: Request) -> Response:
        if station_kind(home) != "arquivada":
            raise Redirect("/")
        commit = arquivo.station_commit(home)
        if commit is None:
            return panel.render(request, "arquivada.html", job=None, execucoes=[], commit=None)
        job = era.job(commit, [["execucao", "listar"]])
        listed = job.outputs.get(("execucao", "listar"))
        runs = [LISTED.match(line).groups() for line in (listed[1] if listed and listed[0] == 0 else "").splitlines() if LISTED.match(line)]  # type: ignore[union-attr]
        return panel.render(request, "arquivada.html", job=job, execucoes=runs, commit=commit, listagem=listed)

    async def arquivada_execucao(request: Request) -> Response:
        commit = archived_commit()
        run_id = request.path_params["run_id"]
        if not RUN_ID.fullmatch(run_id):
            raise Redirect("/arquivada")
        parts = list(PARTS)
        job = era.job(commit, _commands(run_id, parts))
        return show(request, "arquivada_execucao.html", job, run_id, parts, commit=commit)

    return [
        Route("/auditoria/{run_id}/codigo-da-epoca", da_epoca),
        Route("/arquivada", arquivada),
        Route("/arquivada/{run_id}", arquivada_execucao),
    ]
