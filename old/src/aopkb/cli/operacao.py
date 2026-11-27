"""Comandos do operador: executar, acompanhar, responder, retomar, assistir e ajustar."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated

import typer

from aopkb.core import history
from aopkb.core.errors import NotFoundError
from aopkb.core.ids import AOP_NAME_RE, AopRef
from aopkb.station.horario import local, localize
from aopkb.studio import AdjustmentRefused

from .comum import (
    EXIT_REFUSED,
    EXIT_USAGE,
    Json,
    Papel,
    app,
    execucao,
    fail,
    finish,
    guard,
    open_station,
    pairs,
    render_report,
)
from .sessao import acting


@app.command()
def executar(
    aop: Annotated[str, typer.Argument(help="dominio.subdominio/nome, com ou sem .vN.")],
    entrada: Annotated[list[str], typer.Option("--entrada", help="campo=valor. Pode repetir.")] = [],  # noqa: B006
    modo: Annotated[str, typer.Option("--modo", help="ao_vivo ou controlado.")] = "controlado",
    passo_a_passo: Annotated[bool, typer.Option("--passo-a-passo", help="Para antes de cada passo. Digite ? para os comandos.")] = False,
    as_json: Json = False,
    papel: Papel = None,
) -> None:
    """Inicia uma execucao e roda ate concluir ou aguardar."""
    actor = acting(papel, allowed=("operador",))
    if modo not in ("ao_vivo", "controlado"):
        raise fail(f"modo desconhecido: {modo}", EXIT_USAGE)
    station = open_station(step_by_step=passo_a_passo)
    try:
        ref = station.source.latest(aop) if AOP_NAME_RE.match(aop) else AopRef.parse(aop)
    except (ValueError, NotFoundError) as error:
        raise fail(str(error), EXIT_USAGE) from error
    report = guard(station.executor.start(ref, pairs(entrada, "--entrada", contracts=station.catalog.contracts), actor, data_mode=modo))  # type: ignore[arg-type]
    finish(report, station, as_json)


@app.command()
def responder(
    execucao_id: Annotated[str, typer.Argument(metavar="EXECUCAO")],
    chamada: Annotated[str, typer.Argument(metavar="CHAMADA")],
    campo: Annotated[list[str], typer.Option("--campo", help="nome=valor. Pode repetir.")] = [],  # noqa: B006
    passo_a_passo: Annotated[bool, typer.Option("--passo-a-passo", help="Para antes de cada passo. Digite ? para os comandos.")] = False,
    as_json: Json = False,
    papel: Papel = None,
) -> None:
    """Responde a uma interrupcao. A alcada e os campos sao conferidos, e a execucao continua."""
    actor = acting(papel)
    station = open_station(step_by_step=passo_a_passo)
    report = guard(station.executor.answer(execucao_id, chamada, actor, pairs(campo, "--campo", contracts=station.catalog.contracts)))
    finish(report, station, as_json)


@app.command()
def retomar(
    execucao_id: Annotated[str, typer.Argument(metavar="EXECUCAO")],
    chamada: Annotated[str | None, typer.Argument(metavar="CHAMADA")] = None,
    passo_a_passo: Annotated[bool, typer.Option("--passo-a-passo", help="Para antes de cada passo. Digite ? para os comandos.")] = False,
    as_json: Json = False,
    papel: Papel = None,
) -> None:
    """Tenta de novo um passo pausado, ou continua uma execucao depois de um reinicio."""
    actor = acting(papel, allowed=("operador",))
    station = open_station(step_by_step=passo_a_passo)
    command = station.executor.retry(execucao_id, chamada, actor) if chamada else station.executor.resume(execucao_id)
    finish(guard(command), station, as_json)


@execucao.command("ver")
def execucao_ver(execucao_id: Annotated[str, typer.Argument(metavar="EXECUCAO")], as_json: Json = False) -> None:
    """Mostra o estado, as chamadas e as pendencias de uma execucao."""
    station = open_station()
    try:
        report = station.executor.report(execucao_id)
    except NotFoundError as error:
        raise fail(str(error), EXIT_USAGE) from error
    if as_json:
        data = asdict(report)
        data["run"] = report.run.model_dump(mode="json")
        typer.echo(json.dumps(localize(data), ensure_ascii=False, default=str))
    else:
        typer.echo(render_report(report, station))


@execucao.command("pendencias")
def execucao_pendencias(execucao_id: Annotated[str, typer.Argument(metavar="EXECUCAO")], as_json: Json = False) -> None:
    """Lista o que aguarda, de quem e ate quando."""
    station = open_station()
    try:
        report = station.executor.report(execucao_id)
    except NotFoundError as error:
        raise fail(str(error), EXIT_USAGE) from error
    if as_json:
        typer.echo(json.dumps(localize([asdict(item) for item in report.waiting]), ensure_ascii=False, default=str))
        return
    if not report.waiting:
        typer.echo(f"{execucao_id} · {report.status} · nada aguarda")
    for item in report.waiting:
        where = f"{item.call_id} · linha {item.line}"
        if item.status == "aguardando_resposta":
            typer.echo(
                f"{where} · resposta de {item.data['role']} (alcada {item.data['alcada']}) · ate "
                f"{local(item.data['deadline'])} · {item.data['question']}"
            )
        elif item.status == "aguardando_assistencia":
            typer.echo(f"{where} · o operador age na janela do navegador · {item.data.get('reason')}")
        else:
            typer.echo(f"{where} · {item.status.replace('_', ' ')} pelo operador")


@execucao.command("listar")
def execucao_listar(aguardando: Annotated[bool, typer.Option("--aguardando")] = False) -> None:
    """Lista as execucoes."""
    station = open_station()
    for run in station.trail.list_runs():
        status = history.run_status(station.trail.events(run.run_id), station.trail.calls(run.run_id))
        if aguardando and status != "aguardando":
            continue
        typer.echo(f"{run.run_id} · {run.aop}.v{run.version} · {status} · {run.actor.usuario} · {local(run.started_at)}")


@app.command()
def assistir(
    execucao_id: Annotated[str, typer.Argument(metavar="EXECUCAO")],
    chamada: Annotated[
        str | None, typer.Argument(metavar="[CHAMADA]", help="Sem ela, libera todas as chamadas que aguardam a janela.")
    ] = None,
    concluido: Annotated[bool, typer.Option("--concluido", help="O operador terminou de agir na janela.")] = False,
    passo_a_passo: Annotated[bool, typer.Option("--passo-a-passo", help="Para antes de cada passo. Digite ? para os comandos.")] = False,
    as_json: Json = False,
    papel: Papel = None,
) -> None:
    """Informa que o operador terminou de agir na janela do navegador.

    A janela e uma so: uma verificacao resolvida nela costuma liberar varias chamadas de uma vez.
    """
    actor = acting(papel, allowed=("operador",))
    if not concluido:
        raise fail("informe --concluido depois de agir na janela do navegador", EXIT_USAGE)
    station = open_station(step_by_step=passo_a_passo)
    if chamada is not None:
        finish(guard(station.executor.assist(execucao_id, chamada, actor)), station, as_json)
        return
    try:
        waiting = [item.call_id for item in station.executor.report(execucao_id).waiting if item.status == "aguardando_assistencia"]
    except NotFoundError as error:
        raise fail(str(error), EXIT_USAGE) from error
    if not waiting:
        raise fail(f"nenhuma chamada de {execucao_id} aguarda a janela do navegador", EXIT_USAGE)
    report = None
    for call_id in waiting:
        # Uma chamada liberada antes ja pode ter seguido. So libera a que ainda aguarda.
        still = [item.call_id for item in station.executor.report(execucao_id).waiting if item.status == "aguardando_assistencia"]
        if call_id in still:
            report = guard(station.executor.assist(execucao_id, call_id, actor))
    finish(report or station.executor.report(execucao_id), station, as_json)


@app.command()
def ajustar(
    execucao_id: Annotated[str, typer.Argument(metavar="EXECUCAO")],
    chamada: Annotated[str, typer.Argument(metavar="CHAMADA")],
    linha: Annotated[int, typer.Option("--linha", help="A linha em que o passo comeca, na revisao em vigor na chamada.")],
    instrucao: Annotated[str, typer.Option("--instrucao", help="A nova instrucao do passo.")],
    justificativa: Annotated[str, typer.Option("--justificativa")],
    as_json: Json = False,
    papel: Papel = None,
) -> None:
    """Faz um ajuste local em um passo pendente. Vale so para a chamada, e nada e publicado."""
    actor = acting(papel)
    station = open_station()
    try:
        event = station.studio.adjust(
            station.trail,
            run_id=execucao_id,
            call_id=chamada,
            line=linha,
            instruction=instrucao,
            justificativa=justificativa,
            actor=actor,
            now=datetime.now(UTC),
        )
    except AdjustmentRefused as error:
        raise fail(f"ato recusado: {error}", EXIT_REFUSED) from error
    except NotFoundError as error:
        raise fail(str(error), EXIT_USAGE) from error
    if as_json:
        typer.echo(json.dumps(localize(event.model_dump(mode="json")), ensure_ascii=False, indent=2))
        return
    typer.echo(f"Ajuste local registrado na chamada {chamada} de {execucao_id}, a partir do passo {event.step_id} (linha {linha}).")
    typer.echo(f"  revisao anterior: {event.data['previous_revision'][:12]} · revisao ajustada: {event.data['new_revision'][:12]}")
    typer.echo(f"  alcada: {event.data['alcada']} · por {actor.usuario} ({actor.papel}) · justificativa: {event.data['justificativa']}")
    typer.echo("Vale so para esta chamada. Nada foi publicado.")
    typer.echo(f"Para ver: aopkb auditar {execucao_id} --revisoes")
