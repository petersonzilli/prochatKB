"""As telas da auditoria (U-4: J-U1 a J-U7): encontrar, resumo, trilha, revisoes, evidencias e replay.

Tudo so le a trilha e as evidencias: as telas nao dependem do repositorio `base/` (INT-59, INT-60). As leituras sao as
de `leitura.py`, as mesmas do `aopkb auditar`, e o replay e o de `aopkb replay`. Qualquer papel audita.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import urlencode

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from aopkb.core import history
from aopkb.core.blueprint import STEP_KINDS
from aopkb.core.errors import NotFoundError
from aopkb.core.records import EventType
from aopkb.replay import ReplayError
from aopkb.station import arquivo
from aopkb.station.leitura import Reader, short
from aopkb.station.station import replay_run
from aopkb.trail import SqliteTrail

from .nucleo import Panel, Redirect

TEXT_MEDIA = ("application/json", "application/xml", "application/yaml")


@dataclass
class _Cached:
    events: int
    report: Any


def routes(panel: Panel) -> list[Route]:
    home = panel.home
    replays: dict[str, _Cached] = {}  # o replay e deterministico: refeito so se a trilha da execucao cresceu

    def trail() -> SqliteTrail:
        return SqliteTrail(home / "trilha.sqlite", home / "evidencias")

    def reader_of(request: Request) -> Reader:
        run_id = request.path_params["run_id"]
        try:
            return Reader(trail(), run_id)
        except NotFoundError as error:
            raise Redirect(f"/auditoria?nao_encontrada={run_id}") from error

    def page(request: Request, name: str, reader: Reader, aba: str, **values: Any) -> Response:
        ctx = panel.context(request)
        error = arquivo.format_error(reader.trail, reader.run_id)
        formato = None
        if error is not None:
            formato = str(error).splitlines()[0]
        return panel.render(
            request, name, ctx, run=reader.run, aba=aba, formato=formato, estado=history.run_status(reader.events, reader.calls), **values
        )

    # --- J-U1 · encontrar ---------------------------------------------------------------

    async def lista(request: Request) -> Response:
        ctx = panel.context(request)
        params = request.query_params
        aop, estado, quem = params.get("aop", ""), params.get("estado", ""), params.get("quem", "")
        de, ate = params.get("de", ""), params.get("ate", "")
        com_intervencao = params.get("intervencao") == "1"
        source = trail()
        runs = sorted(source.list_runs(), key=lambda run: run.started_at, reverse=True)
        rows = []
        for run in runs:
            events, calls = source.events(run.run_id), source.calls(run.run_id)
            status = history.run_status(events, calls)
            day = run.started_at.astimezone().date()
            if (aop and run.aop != aop) or (estado and status != estado) or (quem and run.actor.usuario != quem):
                continue
            if (de and day < date.fromisoformat(de)) or (ate and day > date.fromisoformat(ate)):
                continue
            interventions = history.interventions(events)
            if com_intervencao and not interventions:
                continue
            rows.append({"run": run, "status": status, "calls": len(calls), "intervencoes": len(interventions)})
        return panel.render(
            request,
            "auditoria_lista.html",
            ctx,
            rows=rows,
            aops=sorted({r.aop for r in runs}),
            usuarios=sorted({r.actor.usuario for r in runs}),
            estados=("em_andamento", "aguardando", "concluida", "falhou"),
            filtro={"aop": aop, "estado": estado, "quem": quem, "de": de, "ate": ate, "intervencao": com_intervencao},
        )

    # --- J-U2 a J-U5 ----------------------------------------------------------------------

    async def resumo(request: Request) -> Response:
        reader = reader_of(request)
        return page(request, "auditoria_resumo.html", reader, "resumo", resumo=reader.summary())

    async def trilha(request: Request) -> Response:
        reader = reader_of(request)
        chamada, tipo = request.query_params.get("chamada") or None, request.query_params.get("tipo") or None
        return page(
            request,
            "auditoria_trilha.html",
            reader,
            "trilha",
            linhas=reader.event_rows(chamada, tipo),
            chamadas=[call.call_id for call in reader.calls],
            tipos=[kind.value for kind in EventType],
            filtro_chamada=chamada or "",
            filtro_tipo=tipo or "",
        )

    async def revisoes(request: Request) -> Response:
        reader = reader_of(request)
        return page(request, "auditoria_revisoes.html", reader, "revisoes", revisoes=reader.revisions())

    async def evidencias(request: Request) -> Response:
        reader = reader_of(request)
        return page(request, "auditoria_evidencias.html", reader, "evidencias", itens=reader.evidence())

    async def evidencia(request: Request) -> Response:
        reader = reader_of(request)
        found = reader.find_evidence(request.path_params["digest"])
        if len(found) != 1:
            return page(
                request,
                "auditoria_evidencias.html",
                reader,
                "evidencias",
                itens=reader.evidence(),
                erro=f"{len(found)} evidências desta execução começam com {request.path_params['digest']}.",
            )
        item, event = found[0]
        content = reader.trail.read_evidence(item.sha256)
        texto = None
        if item.media_type.startswith("text/") or item.media_type in TEXT_MEDIA:
            texto = content.decode("utf-8", errors="replace")  # mostrado como texto, nunca como pagina (inclusive HTML capturado)
        return page(
            request,
            "auditoria_evidencia.html",
            reader,
            "evidencias",
            item=item,
            evento=event,
            texto=texto,
            imagem=item.media_type.startswith("image/"),
            caminho=home / "evidencias" / item.sha256[:2] / item.sha256,
        )

    async def conteudo(request: Request) -> Response:
        """So imagens, como captura de tela, saem como conteudo: o resto a tela mostra como texto."""
        panel.context(request)
        reader = reader_of(request)
        found = reader.find_evidence(request.path_params["digest"])
        if len(found) != 1 or not found[0][0].media_type.startswith("image/"):
            return Response("nao encontrado", status_code=404, media_type="text/plain")
        item = found[0][0]
        return Response(reader.trail.read_evidence(item.sha256), media_type=item.media_type)

    # --- J-U6 e J-U7 · replay ---------------------------------------------------------------

    async def replay(request: Request) -> Response:
        reader = reader_of(request)
        run_id = reader.run_id
        cached = replays.get(run_id)
        if cached is None or cached.events != len(reader.events):
            try:
                # Fora do laco do servidor: o replay roda o executor com o proprio laco. Nao contata nada (INT-60).
                report = await run_in_threadpool(lambda: replay_run(trail(), run_id, home))  # a trilha nasce na thread que a usa
            except ReplayError as error:
                return page(request, "auditoria_replay.html", reader, "replay", erro=str(error), comando=f"aopkb replay {run_id}")
            cached = replays[run_id] = _Cached(len(reader.events), report)
        report = cached.report
        steps = list(report.steps)
        params = request.query_params
        resumir = [kind for kind in params.get("resumir", "").split(",") if kind in STEP_KINDS]
        checked = sum(1 for step in steps if step.status != "em_aberto")
        base = {
            "replay": report,
            "passos": steps,
            "conferidos": checked,
            "resumir": resumir,
            "tipos": STEP_KINDS,
            "presentes": [kind for kind in STEP_KINDS if any(step.kind == kind for step in steps)],
            "short": short,
        }
        if "passo" not in params:
            return page(request, "auditoria_replay.html", reader, "replay", **base, atual=None)
        start = _int(params.get("de"), 0)
        if params.get("passo") == "fim":
            return page(request, "auditoria_replay.html", reader, "replay", **base, atual=None, passagem=steps[start:], fim=True)
        index = _target(steps, start, params.get("passo", ""), resumir)
        if index is None:
            return page(
                request,
                "auditoria_replay.html",
                reader,
                "replay",
                **base,
                atual=None,
                passagem=steps[start:],
                fim=True,
                aviso=f"Nenhum passo à frente com “{params.get('passo')}”.",
            )
        step = steps[index]
        revision = report.revisions.get(step.revision_id or "")

        def link(passo: Any, de: int, kinds: list[str]) -> str:
            query = {"passo": passo, "de": de}
            if kinds:
                query["resumir"] = ",".join(kinds)
            return f"/auditoria/{run_id}/replay?{urlencode(query)}"

        toggles = {
            kind: link(index, index, [k for k in resumir if k != kind] if kind in resumir else [*resumir, kind])
            for kind in base["presentes"]
        }
        return page(
            request,
            "auditoria_replay.html",
            reader,
            "replay",
            **base,
            atual=step,
            indice=index,
            revisao=revision,
            passagem=steps[start:index],
            proximo=link("proximo", index + 1, resumir),
            ate={kind: link(kind, index + 1, resumir) for kind in base["presentes"]},
            fim_link=link("fim", index + 1, resumir),
            alternar=toggles,
            linha_base=f"/auditoria/{run_id}/replay",
            de_linha=index + 1,
        )

    return [
        Route("/auditoria", lista),
        Route("/auditoria/{run_id}", resumo),
        Route("/auditoria/{run_id}/trilha", trilha),
        Route("/auditoria/{run_id}/revisoes", revisoes),
        Route("/auditoria/{run_id}/evidencias", evidencias),
        Route("/auditoria/{run_id}/evidencias/{digest}", evidencia),
        Route("/auditoria/{run_id}/evidencias/{digest}/conteudo", conteudo),
        Route("/auditoria/{run_id}/replay", replay),
    ]


def _int(value: str | None, default: int) -> int:
    try:
        return max(0, int(value or default))
    except ValueError:
        return default


def _target(steps: list[Any], start: int, wanted: str, resumir: list[str]) -> int | None:
    """O proximo passo a mostrar em detalhe, a partir de `start` (D-78): o proximo que nao esta resumido, o proximo de um
    tipo, o da linha ou o de um passo. `wanted` e `proximo`, um tipo, um numero de linha, um passo (`p2.3`) ou um indice."""
    for index in range(start, len(steps)):
        step = steps[index]
        if wanted in ("proximo", ""):
            if step.kind not in resumir:
                return index
        elif wanted in STEP_KINDS:
            if step.kind == wanted:
                return index
        elif wanted.startswith("linha"):
            if str(step.line) == wanted.removeprefix("linha").strip():
                return index
        elif wanted.startswith("p"):
            if step.step_id == wanted:
                return index
        elif wanted.isdigit():
            return int(wanted) if int(wanted) < len(steps) else None
    return None
