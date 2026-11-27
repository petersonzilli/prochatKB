"""Comandos de auditoria: leem so a trilha e as evidencias."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import asdict
from typing import Annotated, Any

import typer

from aopkb.core.errors import NotFoundError, TrailError
from aopkb.replay import ReplayError
from aopkb.station import arquivo
from aopkb.station.horario import local, localize
from aopkb.station.leitura import Reader, short
from aopkb.station.passo import Leave, Navigator
from aopkb.station.station import home_dir, replay_run
from aopkb.trail import SqliteTrail

from .comum import (
    EXIT_FAILED,
    EXIT_USAGE,
    Json,
    app,
    fail,
)

CodigoAtual = Annotated[bool, typer.Option("--codigo-atual", help="Usa este codigo, sem preparar o codigo que gravou a execucao.")]


def _trail(args: list[str], current: bool) -> SqliteTrail:
    """So a trilha: a auditoria e o replay nao dependem do repositorio `base/` (INT-59, INT-60).

    Uma trilha de esquema anterior, de estacao arquivada, e lida pelo codigo de `arquivo.yaml` (D-83)."""
    home = home_dir()
    if not (home / "trilha.sqlite").exists():
        raise fail(f"trilha nao encontrada em {home}", EXIT_USAGE)
    try:
        return SqliteTrail(home / "trilha.sqlite", home / "evidencias")
    except TrailError as error:
        commit = arquivo.station_commit(home)
        if commit and not current:
            _delegate(commit, args, why=f"A trilha de {home} esta num esquema que esta versao nao le ({error})")
        hint = (
            f" Estacao arquivada: o codigo e o do commit {commit[:12]} (arquivo.yaml)."
            if commit
            else " Se a estacao foi arquivada, o arquivo.yaml dela diz o commit do codigo (D-81, D-83)."
        )
        raise fail(f"a trilha de {home} nao pode ser lida por esta versao: {error}.{hint}", EXIT_USAGE) from error


def _with_recording_code(trail: SqliteTrail, run_id: str, args: list[str], current: bool) -> None:
    """Uma execucao de formato que esta versao nao le e auditada pelo codigo que a gravou (D-83)."""
    if current or (error := arquivo.format_error(trail, run_id)) is None:
        return
    found = arquivo.run_commit(trail, run_id, home_dir())
    if found:
        commit, modified = found
        _delegate(
            commit,
            args,
            modified=modified,
            why=f"A execucao {run_id} foi gravada num formato que esta versao nao le ({str(error).splitlines()[0]})",
        )


@app.command()
def auditar(
    execucao_id: Annotated[str, typer.Argument(metavar="EXECUCAO")],
    trilha: Annotated[bool, typer.Option("--trilha", help="Lista os eventos, com a linha da AOP.")] = False,
    chamada: Annotated[str | None, typer.Option("--chamada", help="Com --trilha: so os eventos desta chamada.")] = None,
    revisoes: Annotated[bool, typer.Option("--revisoes", help="As revisoes efetivas e os passos de cada uma.")] = False,
    evidencia: Annotated[str | None, typer.Option("--evidencia", help="Abre uma evidencia, pelo hash ou pelo inicio dele.")] = None,
    as_json: Json = False,
    codigo_atual: CodigoAtual = False,
) -> None:
    """Audita uma execucao a partir da trilha. So le."""
    args = [
        "auditar",
        execucao_id,
        *(["--trilha"] if trilha else []),
        *(["--chamada", chamada] if chamada else []),
        *(["--revisoes"] if revisoes else []),
        *(["--evidencia", evidencia] if evidencia else []),
        *(["--json"] if as_json else []),
    ]
    trail = _trail(args, codigo_atual)
    try:
        reader = Reader(trail, execucao_id)
    except NotFoundError as error:
        raise fail(str(error), EXIT_USAGE) from error
    _with_recording_code(trail, execucao_id, args, codigo_atual)
    if evidencia:
        _show_evidence(trail, reader, evidencia)
    elif trilha:
        _show_trail(reader, chamada)
    elif revisoes:
        _show_revisions(reader, as_json)
    else:
        _show_summary(reader, as_json)


def _show_evidence(trail: SqliteTrail, reader: Reader, evidencia: str) -> None:
    found = reader.find_evidence(evidencia)
    if len(found) != 1:
        raise fail(f"{len(found)} evidencias desta execucao comecam com `{evidencia}`", EXIT_USAGE)
    item, _ = found[0]
    digest = item.sha256
    content = trail.read_evidence(digest)
    typer.echo(f"{digest} · {item.kind} · {item.media_type} · {item.size} bytes" + (f" · {item.label}" if item.label else ""))
    if item.media_type.startswith("text/") or item.media_type == "application/json":
        typer.echo(content.decode("utf-8", errors="replace"))
    else:
        typer.echo(f"arquivo: {home_dir() / 'evidencias' / digest[:2] / digest}")


def _show_trail(reader: Reader, chamada: str | None) -> None:
    for row in reader.event_rows(chamada):
        event = row["event"]
        typer.echo(
            f"{event.event_id:>5}  {local(event.at, '%d/%m %H:%M:%S')}  {event.call_id or '-':<5}  {event.type.value:<20}"
            + (f"  {row['linha']}" if row["linha"] else "")
            + (f" · {row['quem']}" if row["quem"] else "")
        )
        if row["navegador"]:
            typer.echo(f"{'':>46}{row['navegador']}")


def _show_revisions(reader: Reader, as_json: bool) -> None:
    data = reader.revisions()
    if as_json:
        typer.echo(
            json.dumps(localize([{k: v for k, v in entry.items() if k != "rotulo"} for entry in data]), ensure_ascii=False, indent=2)
        )
        return
    for entry in data:
        typer.echo(entry["rotulo"])
        if "ajuste" in entry:
            fix = entry["ajuste"]
            typer.echo(
                f"  ajuste local de {fix['usuario']} ({fix['papel']}), alcada {fix['alcada']}, em {fix['em']}, "
                f"na chamada {fix['chamada']}, a partir do passo {fix['a_partir_do_passo']}"
            )
            typer.echo(f"  justificativa: {fix['justificativa']}")
            typer.echo("\n".join("  " + line for line in entry["diferenca"]))
        by_call: dict[str, list[str]] = {}
        for step in entry["passos"]:
            by_call.setdefault(step["chamada"], []).append(f"{step['passo']} (linha {step['linha']})")
        for call_id, steps_of in by_call.items():
            typer.echo(f"  {call_id}: " + ", ".join(steps_of))
        if not entry["passos"]:
            typer.echo("  nenhum passo concluido com esta revisao")


def _show_summary(reader: Reader, as_json: bool) -> None:
    run = reader.run
    summary = reader.summary()
    status, code, limits, unreadable_format = summary["estado"], summary["codigo"], summary["limites"], summary["formato_ilegivel"]
    if as_json:
        typer.echo(
            json.dumps(
                localize(
                    {k: v if k != "revisoes" else [{x: y for x, y in r.items() if x != "rotulo"} for r in v] for k, v in summary.items()}
                ),
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    typer.echo(
        f"Execucao {run.run_id} · {run.aop}.v{run.version} · {status}" + (f" · {summary['desfecho']}" if summary["desfecho"] else "")
    )
    typer.echo(
        f"Modo: {run.data_mode}"
        + (" · execucao de teste" if run.test else "")
        + f" · Iniciada por: {run.actor.usuario} ({run.actor.papel}) · {local(run.started_at)} · {summary['chamadas']} chamadas"
    )
    if code:
        typer.echo(
            f"Codigo: versao {code.get('version')} · commit {(code.get('commit') or 'desconhecido')[:12]}"
            + (" · com alteracoes nao commitadas" if code.get("modified") else "")
            + " · formatos "
            + ", ".join(f"{key} {value}" for key, value in (code.get("formats") or {}).items())
        )
    else:
        typer.echo("Codigo: nao registrado (execucao anterior a D-82)")
    if unreadable_format:
        typer.echo(f"Formato: {unreadable_format}")
    typer.echo("Revisoes efetivas:")
    for item in summary["revisoes"]:
        typer.echo(f"  {item['rotulo']} · {item['passos']} passos")
    typer.echo("Intervencoes:" + ("" if summary["intervencoes"] else " nenhuma"))
    for item in summary["intervencoes"]:
        typer.echo(
            f"  {item['tipo']} · {item['chamada']} passo {item['passo']} (linha {item['linha']}) · {item['usuario']} ({item['papel']}) · {item['em']}"
        )
    typer.echo(
        "Limites declarados: "
        + ("ilegiveis nesta versao" if unreadable_format else "")
        + ", ".join(f"{key}={value}" for key, value in limits.items() if value is not None)
    )
    use = summary["consumo"]
    typer.echo(
        f"Consumo: {use['tentativas']} tentativas, {use['chamadas_de_modelo']} chamadas de modelo, "
        f"{use['tempo_de_maquina_ms'] / 1000:.1f}s de maquina; modelo: {use['modelo']['enviados']} caracteres enviados e "
        f"{use['modelo']['recebidos']} recebidos; outras integracoes: {use['outras_integracoes']['enviados']} enviados e "
        f"{use['outras_integracoes']['recebidos']} recebidos"
    )
    typer.echo("Custodia: " + ("gravada nesta estacao, sem restauracao depois" if not summary["custodia"] else "restaurada de backup"))
    for item in summary["custodia"]:
        typer.echo(
            f"  {item['arquivo']} · manifesto {item['manifesto'][:16]} · feito em {item['backup_criado_em']} na maquina "
            f"{item['maquina_de_origem']} · restaurado em {item['restaurada_em']} na maquina {item['maquina']} por "
            f"{item['por']['usuario']} ({item['por']['papel']})"
        )
    typer.echo(f"Mais: aopkb auditar {run.run_id} --trilha | --revisoes | --evidencia <hash>  ·  aopkb replay {run.run_id}")


@app.command("replay")
def replay_command(
    execucao_id: Annotated[str, typer.Argument(metavar="EXECUCAO")],
    passo_a_passo: Annotated[bool, typer.Option("--passo-a-passo", help="Para a cada passo. Digite ? para os comandos.")] = False,
    verificar: Annotated[bool, typer.Option("--verificar", help="So o resultado. Sai com erro se houver divergencia.")] = False,
    as_json: Json = False,
    codigo_atual: CodigoAtual = False,
) -> None:
    """Reaplica a logica sobre as observacoes gravadas. Nao contata sistemas, sites nem modelos."""
    args = [
        "replay",
        execucao_id,
        *(["--passo-a-passo"] if passo_a_passo else []),
        *(["--verificar"] if verificar else []),
        *(["--json"] if as_json else []),
    ]
    trail = _trail(args, codigo_atual)
    try:
        trail.get_run(execucao_id)
        _with_recording_code(trail, execucao_id, args, codigo_atual)
        report = replay_run(trail, execucao_id, home_dir())
    except (NotFoundError, ReplayError) as error:
        raise fail(str(error), EXIT_USAGE) from error
    if as_json:
        data = {
            "execucao": report.run_id,
            "estado_gravado": report.recorded_status,
            "estado_refeito": report.replayed_status,
            "confere": report.ok,
            "divergencias": report.divergences,
            "passos": [asdict(step) for step in report.steps],
        }
        typer.echo(json.dumps(localize(data), ensure_ascii=False, indent=2, default=str))
    elif not verificar:
        navigator = Navigator() if passo_a_passo else None
        try:
            for step in report.steps:
                if navigator is not None and not navigator.wants_detail(step.kind, step.step_id, step.line):
                    # De passagem: uma linha, com o que importa para saber se confere.
                    typer.echo(
                        f"  · {step.call_id} · {step.aop.split('/')[1]} · passo {step.step_id} · {step.kind} · linha {step.line}: "
                        f"{step.line_text or ''} · {step.status}"
                    )
                    continue
                _show_step(report, step)
                if navigator is not None:
                    navigator.ask()
        except Leave:
            typer.echo("Parou a pedido.")
    checked = sum(1 for step in report.steps if step.status != "em_aberto")
    if not as_json:
        if report.ok:
            typer.echo(f"Replay de {report.run_id}: {checked} passos refeitos, todos conferem. Estado: {report.recorded_status}.")
        else:
            typer.echo(f"Replay de {report.run_id}: {len(report.divergences)} divergencias em {checked} passos refeitos.")
            for item in report.divergences:
                typer.echo(f"  - {item}")
        if report.other_versions:
            typer.echo(f"{len(report.other_versions)} passos com calculo de outra versao, conferidos pelo valor gravado:")
            for item in report.other_versions:
                typer.echo(f"  - {item}")
    if verificar and not report.ok:
        raise typer.Exit(EXIT_FAILED)


def _show_step(report: Any, step: Any) -> None:
    """Um passo do replay em detalhe: a linha da AOP, o que leu, decidiu, tentou e gravou, e se confere."""
    revision = report.revisions.get(step.revision_id or "")
    typer.echo(
        f"{step.call_id} · {step.aop.split('/')[1]}.v{step.version} · revisao {(step.revision_id or '')[:12]}"
        f" ({revision.origin if revision else '?'}) · passo {step.step_id} · {step.kind}"
        + (f" · iteracao {step.iteration}" if step.iteration else "")
    )
    for number, text in step.context:
        typer.echo(f"  {'>' if number == step.line else ' '} {number:>3}  {text}")
    if step.reads:
        typer.echo(f"    leu: {short(step.reads)}")
    if step.decision:
        typer.echo(f"    decisao: {short({k: v for k, v in step.decision.items() if k != 'reads'})}")
    for attempt in step.attempts:
        proof = ", ".join(item[:12] for item in attempt["evidence"]) or "sem evidencias"
        typer.echo(
            f"    tentativa {attempt['attempt']}: {attempt['result']}"
            + (f" ({attempt['reason']})" if attempt["reason"] else "")
            + f" · evidencias: {proof}"
        )
    for act in step.interventions:
        extra = {key: act[key] for key in ("values", "justificativa", "alcada") if key in act}
        typer.echo(
            f"    intervencao: {act['type']} de {act['usuario']} ({act['papel']}), em {act['at']}" + (f" · {short(extra)}" if extra else "")
        )
    if step.writes:
        typer.echo(f"    gravou: {short(step.writes)}")
    if step.ended:
        typer.echo(f"    encerrou a chamada como: {step.ended}")
    typer.echo(f"    {step.status}" + (f": {step.difference}" if step.difference else ""))


def _delegate(commit: str, args: list[str], *, modified: bool = False, why: str) -> None:
    """Roda o comando com o codigo do commit e sai com o codigo de saida dele. Volta sem fazer nada se nao puder."""
    if os.environ.get(arquivo.GUARD):
        return  # ja e o codigo preparado: nao prepara outro
    try:
        folder = arquivo.prepare(commit)
    except (arquivo.ArchivedCodeError, OSError, subprocess.SubprocessError) as error:
        typer.echo(f"Nao foi possivel preparar o codigo do commit {commit[:12]}: {error}", err=True)
        return
    typer.echo(
        f"{why}. Usando o codigo do commit {commit[:12]}, em {folder}"
        + (" (a execucao foi gravada com alteracoes nao commitadas, que esse codigo nao tem)" if modified else "")
        + ".",
        err=True,
    )
    raise typer.Exit(arquivo.run(folder, commit, args))
