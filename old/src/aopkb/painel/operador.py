"""As telas do operador (U-3: J-O1 a J-O10): executar, acompanhar, responder, assistir, retomar, ajustar, propostas e indicadores.

Cada ato chama a mesma rotina da linha de comando, com o usuario da sessao e o papel ativo. Os atos que movem uma
execucao rodam em segundo plano (`conducao`), e a tela da execucao acompanha.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import yaml
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from aopkb.core import history
from aopkb.core.blueprint import ActionStep, walk
from aopkb.core.errors import AopkbError, NotFoundError
from aopkb.core.ids import AOP_NAME_RE, AopRef
from aopkb.core.records import EventType
from aopkb.learning import ALVOS, ProposalError, from_intervention, from_manual_case
from aopkb.learning import indicators as pilot_indicators
from aopkb.station.passo import AJUDA
from aopkb.station.resumo import role_of_pending
from aopkb.station.servicos import pilot_report
from aopkb.station.station import Station
from aopkb.station.valores import TEXT_TYPES, read_value, type_of
from aopkb.studio import AdjustmentRefused
from aopkb.studio.adjustment import effective_revision

from .conducao import Job, landing
from .nucleo import Context, Panel, Redirect, sentence

# De onde uma proposta parte, na tela da execucao, quando a chamada teve mais de uma intervencao (INT-51).
ORIGEM = {
    EventType.ANSWER_ACCEPTED: "da resposta",
    EventType.LOCAL_ADJUSTMENT: "do ajuste local",
    EventType.ASSISTANCE_FINISHED: "do ato na janela",
    EventType.RETRY_REQUESTED: "do pedido de retomada",
}

OPERADOR = ("operador",)
ESTADOS_DA_EXECUCAO = ("em_andamento", "aguardando", "concluida", "falhou")


def _field_spec(station: Station, name: str) -> dict[str, Any]:
    """Como o painel pede um campo: o tipo, o significado e, numa enumeracao, as opcoes (D-77)."""
    contracts = station.catalog.contracts
    tipo = type_of(name, contracts=contracts) or ""
    base = tipo.removesuffix("?")
    definition = contracts.types.get(base)
    field = contracts.fields.get(name)
    return {
        "name": name,
        "tipo": tipo or "sem tipo no catálogo",
        "significado": field.significado if field else "",
        "opcoes": list(definition.enum) if definition is not None and definition.enum else None,
        "longo": base not in TEXT_TYPES and not (definition is not None and definition.enum),
        "opcional": tipo.endswith("?"),
    }


def _values(station: Station, names: list[str], data: dict[str, str]) -> tuple[dict[str, Any], dict[str, str]]:
    """Os valores do formulario, lidos pelo tipo do campo, e os erros por campo."""
    values: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for name in names:
        text = data.get(f"campo_{name}", "")
        if text == "" and _field_spec(station, name)["opcional"]:
            continue
        try:
            values[name] = read_value(name, text, contracts=station.catalog.contracts)
        except yaml.YAMLError as error:
            errors[name] = f"não se lê: {str(error).splitlines()[0]}"
    return values, errors


def routes(panel: Panel) -> list[Route]:
    conductor = panel.conductor
    assert conductor is not None

    def need(request: Request, ctx: Context, roles: tuple[str, ...], ato: str) -> Response | None:
        if ctx.papel in roles:
            return None
        return panel.refused(request, ctx, ato, f"o papel ativo é {ctx.papel}", roles)

    async def launched(job: Job) -> Response:
        return RedirectResponse(await landing(job), status_code=303)

    # --- J-O1 · executar ---------------------------------------------------------

    async def executar(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, OPERADOR, "executar uma AOP")) is not None:
            return refused
        station = panel.station()
        latest: dict[str, Any] = {}
        for entry in station.registry.entries():
            current = latest.get(entry.ref.aop)
            if current is None or entry.ref.version > current.ref.version:
                latest[entry.ref.aop] = entry
        aops = []
        for entry in sorted(latest.values(), key=lambda item: item.ref.aop):
            blueprint = station.registry.get(entry.ref).blueprint()
            aops.append({"aop": entry.ref.aop, "versao": entry.ref.version, "descricao": blueprint.description, "nome": blueprint.name})
        chosen = request.query_params.get("aop")
        form_data: dict[str, Any] = {}
        if chosen:
            try:
                ref = station.source.latest(chosen) if AOP_NAME_RE.match(chosen) else AopRef.parse(chosen)
                blueprint = station.registry.get(ref).blueprint()
            except (ValueError, NotFoundError) as error:
                return panel.render(request, "executar.html", ctx, aops=aops, erro=sentence(error), status=404)
            form_data = {
                "ref": str(ref),
                "aop": ref.aop,
                "versoes": station.registry.versions(ref.aop),
                "versao": ref.version,
                "descricao": blueprint.description,
                "campos": [_field_spec(station, name) for name in blueprint.contract.inputs],
            }
        if request.method == "GET":
            return panel.render(request, "executar.html", ctx, aops=aops, escolhida=form_data, valores={}, erros={})
        data = await panel.form(request)
        modo = data.get("modo", "controlado")
        if not form_data or modo not in ("controlado", "ao_vivo"):
            return panel.render(
                request,
                "executar.html",
                ctx,
                aops=aops,
                escolhida=form_data,
                valores=data,
                erros={},
                status=400,
                erro="Escolha a AOP e o modo.",
            )
        ref = AopRef(form_data["aop"], int(data.get("versao") or form_data["versao"]))
        values, errors = _values(station, [field["name"] for field in form_data["campos"]], data)
        if errors:
            return panel.render(request, "executar.html", ctx, aops=aops, escolhida=form_data, valores=data, erros=errors, status=400)
        actor = ctx.actor
        job = conductor.launch(
            "executar",
            actor,
            lambda s: s.executor.start(ref, values, actor, data_mode=modo),  # type: ignore[arg-type]
            step_by_step=data.get("passo_a_passo") == "1",
        )
        return await launched(job)

    async def conducao(request: Request) -> Response:
        ctx = panel.context(request)
        job = conductor.get(request.path_params["job_id"])
        if job is None:
            return panel.render(request, "erro.html", ctx, status=404, erro="Esta condução não existe mais: o painel foi reiniciado.")
        if job.run_id and job.state != "recusado":
            raise Redirect(f"/execucoes/{job.run_id}")
        return panel.render(request, "conducao.html", ctx, job=job)

    async def passo(request: Request) -> Response:
        """J-O9: o comando do passo a passo, o mesmo de `--passo-a-passo`."""
        ctx = panel.context(request)
        data = await panel.form(request)
        job = conductor.get(request.path_params["job_id"])
        if job is None or job.actor.usuario != ctx.user.usuario:
            return panel.refused(request, ctx, "conduzir este passo a passo", "ele foi iniciado por outra pessoa ou não existe mais")
        comando = data.get("comando", "")
        if comando == "outro":
            comando = data.get("texto", "").strip()
        conductor.command(job.job_id, comando)
        await asyncio.sleep(0.2)  # o proximo passo costuma chegar logo
        return RedirectResponse(f"/execucoes/{job.run_id}" if job.run_id else f"/conducoes/{job.job_id}", status_code=303)

    # --- J-O2 · acompanhar ---------------------------------------------------------

    async def execucoes(request: Request) -> Response:
        ctx = panel.context(request)
        station = panel.station()
        trail = station.trail
        estado, aop = request.query_params.get("estado") or "", request.query_params.get("aop") or ""
        meu_papel = request.query_params.get("meu_papel") == "1"
        rows = []
        for run in sorted(trail.list_runs(), key=lambda item: item.started_at, reverse=True):
            events, calls = trail.events(run.run_id), trail.calls(run.run_id)
            status = history.run_status(events, calls)
            if (estado and status != estado) or (aop and run.aop != aop):
                continue
            if meu_papel:
                report = station.executor.report(run.run_id)
                if not any(role_of_pending(item.status, item.data) == ctx.papel for item in report.waiting):
                    continue
            rows.append({"run": run, "status": status, "calls": len(calls)})
        aops = sorted({run.aop for run in trail.list_runs()})
        return panel.render(
            request,
            "execucoes.html",
            ctx,
            rows=rows,
            estados=ESTADOS_DA_EXECUCAO,
            aops=aops,
            filtro_estado=estado,
            filtro_aop=aop,
            meu_papel=meu_papel,
        )

    def _report(station: Station, run_id: str) -> Any:
        try:
            return station.executor.report(run_id)
        except NotFoundError as error:
            raise Redirect("/execucoes?nao_encontrada=" + run_id) from error

    async def execucao(request: Request) -> Response:
        ctx = panel.context(request)
        station = panel.station()
        run_id = request.path_params["run_id"]
        report = _report(station, run_id)
        events = station.trail.events(run_id)
        origins: dict[str, dict[str, tuple[str, int | None]]] = {}  # chamada -> passo -> (o que houve, linha), na ordem da trilha
        for event in history.interventions(events):
            origins.setdefault(event.call_id or "", {})[event.step_id or ""] = (ORIGEM.get(event.type, "da intervenção"), event.line)
        calls, all_calls = [], station.trail.calls(run_id)
        for call in all_calls:
            waiting = [item for item in report.waiting if item.call_id == call.call_id]
            calls.append(
                {
                    "call": call,
                    "status": history.call_status(events, call.call_id),
                    "outcome": history.call_outcome(events, call.call_id),
                    "waiting": waiting,
                    "depth": _depth(call, all_calls),
                    "origens": origins.get(call.call_id, {}),
                }
            )
        job = conductor.of_run(run_id)
        return panel.render(
            request,
            "execucao.html",
            ctx,
            report=report,
            calls=calls,
            job=job,
            ajuda=AJUDA,
            saidas=json.dumps(report.outputs, ensure_ascii=False, indent=2) if report.outputs else "",
        )

    # --- J-O3 a J-O6 · pendencias ----------------------------------------------------

    def _pending(station: Station, run_id: str, call_id: str) -> tuple[Any, Any]:
        report = _report(station, run_id)
        item = next((item for item in report.waiting if item.call_id == call_id), None)
        return report, item

    async def chamada(request: Request) -> Response:
        ctx = panel.context(request)
        station = panel.station()
        run_id, call_id = request.path_params["run_id"], request.path_params["call_id"]
        report, item = _pending(station, run_id, call_id)
        events = station.trail.events(run_id)
        attempts = [event for event in events if event.call_id == call_id and event.type is EventType.ATTEMPT_FINISHED]
        campos = (
            [_field_spec(station, name) for name in item.data.get("fields", [])] if item and item.status == "aguardando_resposta" else []
        )
        same_window = [other.call_id for other in report.waiting if other.status == "aguardando_assistencia" and other.call_id != call_id]
        return panel.render(
            request,
            "chamada.html",
            ctx,
            report=report,
            item=item,
            call_id=call_id,
            campos=campos,
            tentativas=attempts[-10:],
            mesma_janela=same_window,
            valores={},
            erros={},
            job=conductor.of_run(run_id),
        )

    async def responder(request: Request) -> Response:
        """J-O3 e J-O6: a resposta a uma interrupcao, inclusive o retorno do processo manual. A alcada e conferida pelo executor."""
        ctx = panel.context(request)
        data = await panel.form(request)
        station = panel.station()
        run_id, call_id = request.path_params["run_id"], request.path_params["call_id"]
        report, item = _pending(station, run_id, call_id)
        if item is None or item.status != "aguardando_resposta":
            raise Redirect(f"/execucoes/{run_id}/chamadas/{call_id}")
        values, errors = _values(station, list(item.data.get("fields", [])), data)
        if errors:
            campos = [_field_spec(station, name) for name in item.data.get("fields", [])]
            return panel.render(
                request,
                "chamada.html",
                ctx,
                report=report,
                item=item,
                call_id=call_id,
                campos=campos,
                tentativas=[],
                mesma_janela=[],
                valores=data,
                erros=errors,
                job=None,
                status=400,
            )
        actor = ctx.actor  # o executor confere a alcada e recusa com o motivo; a recusa fica na trilha (INT-45)
        job = conductor.launch(
            "responder",
            actor,
            lambda s: s.executor.answer(run_id, call_id, actor, values),
            run_id=run_id,
            step_by_step=data.get("passo_a_passo") == "1",
        )
        return await _after(job, run_id)

    async def _after(job: Job, run_id: str) -> Response:
        for _ in range(40):  # um ato recusado volta logo, e a tela mostra a recusa
            if not job.active:
                break
            await asyncio.sleep(0.025)
        if job.state == "recusado":
            return RedirectResponse(f"/conducoes/{job.job_id}", status_code=303)
        return RedirectResponse(f"/execucoes/{run_id}", status_code=303)

    async def assistir(request: Request) -> Response:
        """J-O4: o operador terminou de agir na janela do navegador. Sem chamada, libera todas as que aguardam a janela."""
        ctx = panel.context(request)
        if (refused := need(request, ctx, OPERADOR, "liberar a janela do navegador")) is not None:
            return refused
        data = await panel.form(request)
        run_id, call_id = request.path_params["run_id"], request.path_params["call_id"]
        actor = ctx.actor
        todas = data.get("todas") == "1"

        async def work(station: Station) -> Any:
            if not todas:
                return await station.executor.assist(run_id, call_id, actor)
            report = None
            for waiting in [item.call_id for item in station.executor.report(run_id).waiting if item.status == "aguardando_assistencia"]:
                still = [item.call_id for item in station.executor.report(run_id).waiting if item.status == "aguardando_assistencia"]
                if waiting in still:  # uma chamada liberada antes ja pode ter seguido
                    report = await station.executor.assist(run_id, waiting, actor)
            return report or station.executor.report(run_id)

        job = conductor.launch("assistir", actor, work, run_id=run_id, step_by_step=data.get("passo_a_passo") == "1")
        return await _after(job, run_id)

    async def retomar(request: Request) -> Response:
        """J-O5: tenta de novo um passo pausado, ou, sem chamada, continua a execucao depois de um reinicio."""
        ctx = panel.context(request)
        if (refused := need(request, ctx, OPERADOR, "retomar uma execução")) is not None:
            return refused
        data = await panel.form(request)
        run_id, call_id = request.path_params["run_id"], request.path_params.get("call_id")
        actor = ctx.actor
        job = conductor.launch(
            "retomar",
            actor,
            lambda s: s.executor.retry(run_id, call_id, actor) if call_id else s.executor.resume(run_id),
            run_id=run_id,
            step_by_step=data.get("passo_a_passo") == "1",
        )
        return await _after(job, run_id)

    # --- J-O7 · ajuste local ---------------------------------------------------------

    def _adjustable(station: Station, run_id: str, call_id: str) -> tuple[Any, list[dict[str, Any]]]:
        """A revisao em vigor na chamada e os passos ajustaveis que ainda nao comecaram."""
        events = station.trail.events(run_id)
        revision = effective_revision(station.trail, events, call_id)
        if revision is None:
            return None, []
        started = {event.step_id for event in events if event.call_id == call_id and event.type is EventType.STEP_STARTED}
        steps = [
            {"linha": step.line, "passo": step.id, "instrucao": step.instruction, "alcada": step.adjustable_by}
            for step in walk(revision.blueprint().body)
            if isinstance(step, ActionStep) and step.adjustable_by and step.instruction and step.id not in started
        ]
        return revision, steps

    async def ajustar(request: Request) -> Response:
        ctx = panel.context(request)
        station = panel.station()
        run_id, call_id = request.path_params["run_id"], request.path_params["call_id"]
        _report(station, run_id)
        revision, steps = _adjustable(station, run_id, call_id)
        page = {
            "run_id": run_id,
            "call_id": call_id,
            "linhas": revision.aop_text.splitlines() if revision else [],
            "passos": steps,
            "candidatas": {step["linha"] for step in steps},
        }
        if request.method == "GET":
            return panel.render(request, "ajustar.html", ctx, **page, valores={"linha": request.query_params.get("linha", "")})
        data = await panel.form(request)
        try:
            line = int(data.get("linha", ""))
            event = station.studio.adjust(
                station.trail,
                run_id=run_id,
                call_id=call_id,
                line=line,
                instruction=data.get("instrucao", ""),
                justificativa=data.get("justificativa", ""),
                actor=ctx.actor,
                now=datetime.now(UTC),
            )
        except ValueError:
            return panel.render(request, "ajustar.html", ctx, **page, valores=data, erro="Escolha a linha do passo.", status=400)
        except AdjustmentRefused as error:
            return panel.render(request, "ajustar.html", ctx, **page, valores=data, erro=f"Ajuste recusado: {sentence(error)}", status=403)
        return panel.render(request, "ajustado.html", ctx, run_id=run_id, call_id=call_id, evento=event)

    # --- J-O8 · propostas ------------------------------------------------------------

    async def propostas(request: Request) -> Response:
        ctx = panel.context(request)
        from aopkb.learning import ESTADOS

        estado = request.query_params.get("estado") or None
        items = panel.station().proposals.list(estado)
        return panel.render(request, "propostas.html", ctx, items=items, estados=ESTADOS, filtro_estado=estado or "")

    async def proposta(request: Request) -> Response:
        ctx = panel.context(request)
        station = panel.station()
        try:
            item = station.proposals.get(request.path_params["proposta_id"])
        except (ProposalError, AopkbError) as error:
            return panel.render(request, "erro.html", ctx, status=404, erro=sentence(error))
        grupo = [other for other in station.proposals.list("aberta") if other.proposta_id != item.proposta_id and other.aop == item.aop]
        return panel.render(
            request,
            "proposta.html",
            ctx,
            item=item,
            grupo=grupo,
            mudanca=item.mudanca_sugerida.get("texto") or json.dumps(item.mudanca_sugerida, ensure_ascii=False),
        )

    async def proposta_nova(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, OPERADOR, "abrir uma proposta")) is not None:
            return refused
        station = panel.station()
        params = request.query_params
        run_id, call_id, manual = params.get("execucao", ""), params.get("chamada") or None, params.get("manual") == "1"
        try:
            draft = (
                from_manual_case(station.trail, run_id)
                if manual
                else from_intervention(station.trail, run_id, call_id or "", params.get("passo") or None)
            )
        except (ProposalError, AopkbError) as error:
            return panel.render(request, "erro.html", ctx, status=400, erro=f"Não dá para abrir a proposta: {sentence(error)}")
        mudanca = draft.mudanca_sugerida.get("texto") or json.dumps(draft.mudanca_sugerida, ensure_ascii=False)
        page: dict[str, Any] = {
            "draft": draft,
            "alvos": ALVOS,
            "run_id": run_id,
            "call_id": call_id,
            "passo": params.get("passo") or None,
            "manual": manual,
            "mudanca": mudanca,
        }
        if request.method == "GET":
            return panel.render(request, "proposta_nova.html", ctx, **page)
        data = await panel.form(request)
        given = {key: data.get(key, "").strip() for key in ("ocorrido", "solucao", "aplica_se_a", "alvo")}
        changes: dict[str, Any] = {key: value for key, value in given.items() if value}
        draft = replace(draft, **changes)
        if data.get("mudanca", "").strip() and data.get("mudanca", "").strip() != mudanca:
            draft = replace(draft, mudanca_sugerida={"tipo": "texto", "texto": data["mudanca"].strip()})
        try:
            opened = station.proposals.open(draft, ctx.actor)
        except (ProposalError, AopkbError) as error:
            return panel.render(request, "proposta_nova.html", ctx, **page, erro=sentence(error), status=400)
        return RedirectResponse(f"/propostas/{opened.proposta_id}?aberta=1", status_code=303)

    async def encaminhar(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, OPERADOR, "encaminhar uma proposta")) is not None:
            return refused
        await panel.form(request)
        group = tuple(request.state.lists.get("agrupar", []))
        proposta_id = request.path_params["proposta_id"]
        try:
            panel.station().proposals.forward(proposta_id, ctx.actor, group=group)
        except (ProposalError, AopkbError) as error:
            return panel.refused(request, ctx, f"encaminhar {proposta_id}", sentence(error).rstrip("."))
        return RedirectResponse(f"/propostas/{proposta_id}", status_code=303)

    # --- J-O10 · indicadores ---------------------------------------------------------

    def _indicators(station: Station, aop: str | None) -> dict[str, Any]:
        def latest(name: str) -> Any:
            try:
                return station.registry.get(station.registry.latest(name)).blueprint()
            except NotFoundError:
                return None

        return pilot_indicators(station.trail, station.proposals, aop=aop, latest=latest)

    async def indicadores(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, ("operador", "arquiteto", "auditoria"), "ver os indicadores")) is not None:
            return refused
        aop = request.query_params.get("aop") or None
        station = panel.station()
        return panel.render(
            request,
            "indicadores.html",
            ctx,
            dados=_indicators(station, aop),
            filtro_aop=aop or "",
            aops=sorted({run.aop for run in station.trail.list_runs()}),
        )

    async def relatorio(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, ("operador", "arquiteto", "auditoria"), "baixar o relatório")) is not None:
            return refused
        aop = request.query_params.get("aop") or None
        station = panel.station()
        text = pilot_report(_indicators(station, aop), station.proposals.list(None), aop)
        name = f"relatorio-piloto-{datetime.now().astimezone():%Y%m%d-%H%M}.md"
        return Response(text, media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    return [
        Route("/executar", executar, methods=["GET", "POST"]),
        Route("/conducoes/{job_id}", conducao),
        Route("/conducoes/{job_id}/passo", passo, methods=["POST"]),
        Route("/execucoes", execucoes),
        Route("/execucoes/{run_id}", execucao),
        Route("/execucoes/{run_id}/retomar", retomar, methods=["POST"]),
        Route("/execucoes/{run_id}/chamadas/{call_id}", chamada),
        Route("/execucoes/{run_id}/chamadas/{call_id}/responder", responder, methods=["POST"]),
        Route("/execucoes/{run_id}/chamadas/{call_id}/assistir", assistir, methods=["POST"]),
        Route("/execucoes/{run_id}/chamadas/{call_id}/retomar", retomar, methods=["POST"]),
        Route("/execucoes/{run_id}/chamadas/{call_id}/ajustar", ajustar, methods=["GET", "POST"]),
        Route("/propostas", propostas),
        Route("/propostas/nova", proposta_nova, methods=["GET", "POST"]),
        Route("/propostas/{proposta_id}", proposta),
        Route("/propostas/{proposta_id}/encaminhar", encaminhar, methods=["POST"]),
        Route("/indicadores", indicadores),
        Route("/indicadores/relatorio.md", relatorio),
    ]


def _depth(call: Any, calls: list[Any]) -> int:
    by_id = {item.call_id: item for item in calls}
    depth, parent = 0, call.parent_call_id
    while parent and parent in by_id and depth < 20:
        depth, parent = depth + 1, by_id[parent].parent_call_id
    return depth
