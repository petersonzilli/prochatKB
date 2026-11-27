"""Comandos do arquiteto: rascunho, compilacao, comparacao, teste e publicacao de AOPs."""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, cast

import typer

from aopkb.compiler import CompileError
from aopkb.core.errors import AopkbError
from aopkb.core.ids import AopRef
from aopkb.core.records import DataMode
from aopkb.language import AopSyntaxError, text_of
from aopkb.learning import ProposalError
from aopkb.station.horario import local
from aopkb.studio import NotAllowed

from .comum import (
    EXIT_COMPILE,
    EXIT_REFUSED,
    EXIT_USAGE,
    EXIT_WAITING,
    Json,
    Papel,
    aop,
    fail,
    finish,
    guard,
    open_station,
    pairs,
)
from .sessao import acting


def _authoring(action: Any) -> Any:
    """Roda um ato de autoria e traduz os erros em saida e codigo de saida."""
    try:
        return action()
    except ProposalError as error:
        raise fail(str(error), EXIT_REFUSED) from error
    except (AopSyntaxError, CompileError) as error:
        typer.echo("\n\n".join(str(problem) for problem in error.problems), err=True)
        raise typer.Exit(EXIT_COMPILE) from error
    except NotAllowed as error:
        raise fail(f"ato recusado: {error}", EXIT_REFUSED) from error
    except (ValueError, AopkbError) as error:
        raise fail(str(error), EXIT_USAGE) from error


def _signature(blueprint: Any) -> str:
    signature, limits = blueprint.signature, blueprint.limits.computed
    return (
        f"FNF-{signature.fnf} · busca de copias: {signature.fnf3_search} · extensoes: {'+'.join(signature.extensions) or 'nenhuma'}"
        f" · nivel de IA: {signature.ai_level}\n"
        f"Pior caso: {limits.machine_time} de maquina, {limits.human_wait} de espera humana, {limits.model_calls} chamadas de modelo"
    )


@aop.command("rascunhar")
def aop_rascunhar(
    instrucoes: Annotated[Path, typer.Option("--instrucoes", help="Arquivo com as instrucoes em linguagem natural.")],
    dominio: Annotated[str, typer.Option("--dominio", help="dominio.subdominio, como cadastro.empresas.")],
    nome: Annotated[str, typer.Option("--nome", help="Nome da AOP, em minusculas, sem espacos.")],
    resposta: Annotated[list[str], typer.Option("--resposta", help="Resposta a uma pergunta do assistente, na ordem. Pode repetir.")] = [],  # noqa: B006
    modo: Annotated[str, typer.Option("--modo", help="ao_vivo usa o modelo real; controlado, o modelo do modo controlado.")] = "controlado",
    papel: Papel = None,
) -> None:
    """Cria um rascunho a partir de instrucoes em linguagem natural. O assistente pode perguntar. Nada e publicado."""
    actor = acting(papel)
    if modo not in ("ao_vivo", "controlado"):
        raise fail(f"modo desconhecido: {modo}", EXIT_USAGE)
    try:
        text = instrucoes.read_text(encoding="utf-8")
    except OSError as error:
        raise fail(f"instrucoes: {error}", EXIT_USAGE) from error
    station = open_station()
    drafted = _authoring(
        lambda: asyncio.run(
            station.studio.draft(
                station.port("llm.rascunhar_aop"),
                instructions=text,
                domain=dominio,
                name=nome,
                actor=actor,
                answers=list(resposta),
                data_mode=cast("DataMode", modo),  # conferido acima
            )
        )
    )
    if drafted.questions:
        typer.echo(f"O assistente precisa de {len(drafted.questions)} resposta(s) antes de escrever {drafted.aop}:")
        for number, question in enumerate(drafted.questions, start=1):
            typer.echo(f"  {number}. {question}")
        typer.echo('Rode de novo com uma --resposta "..." para cada pergunta, na ordem.')
        raise typer.Exit(EXIT_WAITING)
    typer.echo(f"Rascunho de {drafted.aop} gravado em {drafted.path} ({drafted.rounds} chamada(s) de modelo).")
    if drafted.errors:
        typer.echo("O rascunho ainda nao compila. Corrija e rode `aopkb aop compilar`:", err=True)
        typer.echo("\n\n".join(drafted.errors), err=True)
        raise typer.Exit(EXIT_COMPILE)
    typer.echo(f"O rascunho compila. Nada foi publicado: revise e use `aopkb aop publicar {nome} --papel arquiteto`.")


@aop.command("compilar")
def aop_compilar(rascunho: Annotated[str, typer.Argument(help="Arquivo ou nome em rascunhos/.")]) -> None:
    """Compila um rascunho. Mostra os erros com linha e sugestao, ou a assinatura e os limites."""
    station = open_station()
    compiled = _authoring(lambda: station.studio.compile(station.studio.draft_path(rascunho)))
    typer.echo(f"{compiled.blueprint.ref} compilada. Rascunho regravado na forma canonica: {compiled.draft}")
    typer.echo(_signature(compiled.blueprint))


@aop.command("comparar")
def aop_comparar(rascunho: Annotated[str, typer.Argument()]) -> None:
    """Mostra a diferenca do rascunho para a versao publicada de origem."""
    station = open_station()
    diff, summary = _authoring(lambda: station.studio.compare(station.studio.draft_path(rascunho)))
    typer.echo("\n".join(summary))
    if diff:
        typer.echo("\n" + diff)


@aop.command("publicar")
def aop_publicar(
    rascunho: Annotated[str, typer.Argument()],
    proposta: Annotated[list[str], typer.Option("--proposta", help="Proposta atendida. Pode repetir.")] = [],  # noqa: B006
    abrir_dependentes: Annotated[
        bool, typer.Option("--abrir-dependentes", help="Abre um rascunho de quem chama a versao anterior, com a chamada atualizada.")
    ] = False,
    papel: Papel = None,
) -> None:
    """Publica um rascunho: grava o blueprint em um commit. So o arquiteto publica."""
    actor = acting(papel)
    station = open_station()
    published = _authoring(lambda: station.studio.publish(station.studio.draft_path(rascunho), actor, proposals=tuple(proposta)))
    typer.echo(f"{published.ref} publicada no commit {published.commit[:10]}")
    typer.echo(f"  {published.path}")
    if published.dependents:
        typer.echo("Quem chama a versao anterior continua nela. Para usar a nova, publique nova versao de:")
        for ref, direct in published.dependents:
            typer.echo(f"  {ref} ({'chama diretamente' if direct else 'chama indiretamente'})")
        if abrir_dependentes:
            for path in station.studio.open_dependents(published):
                typer.echo(f"Rascunho aberto, com a chamada atualizada: {path}")
            typer.echo("Nada foi publicado. Revise cada rascunho e publique com `aopkb aop publicar`.")
    for item in proposta:
        typer.echo(f"Proposta {item} atendida por {published.ref}.")


@aop.command("abrir")
def aop_abrir(
    referencia: Annotated[str, typer.Argument(metavar="AOP.vN")],
    nova_versao: Annotated[bool, typer.Option("--nova-versao", help="Ja abre com a proxima versao no cabecalho.")] = False,
) -> None:
    """Gera o portugues estruturado de uma versao publicada, em rascunhos/."""
    station = open_station()
    path = _authoring(lambda: station.studio.open(AopRef.parse(referencia), new_version=nova_versao))
    typer.echo(f"rascunho gerado em {path}")


@aop.command("ver")
def aop_ver(
    referencia: Annotated[str, typer.Argument(metavar="AOP.vN")],
    blueprint: Annotated[bool, typer.Option("--blueprint", help="Mostra o blueprint em vez do portugues estruturado.")] = False,
) -> None:
    """Mostra uma versao publicada."""
    station = open_station()
    revision = _authoring(lambda: station.registry.get(AopRef.parse(referencia)))
    typer.echo(revision.blueprint_yaml if blueprint else text_of(revision.blueprint()), nl=False)


@aop.command("listar")
def aop_listar() -> None:
    """Lista as AOPs e versoes publicadas, com assinatura e commit."""
    station = open_station()
    for entry in station.registry.entries():
        signature = entry.signature
        typer.echo(
            f"{entry.ref} · FNF-{signature['fnf']} +{'+'.join(signature['extensions'])} · IA {signature['ai_level']}"
            f" · commit {(entry.commit or 'sem commit')[:10]} · {local(entry.published_at)}"
        )


@aop.command("dependentes")
def aop_dependentes(referencia: Annotated[str, typer.Argument(metavar="AOP.vN")]) -> None:
    """Lista quem chama a versao, direta e indiretamente."""
    station = open_station()
    found = _authoring(lambda: station.registry.dependents(AopRef.parse(referencia)))
    if not found:
        typer.echo("nenhuma AOP publicada chama esta versao")
    for ref, direct in found:
        typer.echo(f"{ref} ({'diretamente' if direct else 'indiretamente'})")


@aop.command("distinto")
def aop_distinto(
    trecho: Annotated[str, typer.Argument(help="O codigo do trecho, mostrado no erro C302.")],
    justificativa: Annotated[str, typer.Option("--justificativa")],
    papel: Papel = None,
) -> None:
    """Declara distintos dois trechos apontados como copia exata."""
    actor = acting(papel)
    station = open_station()
    _authoring(lambda: station.studio.declare_distinct(trecho, justificativa, actor))
    typer.echo(f"trecho {trecho} declarado distinto")


@aop.command("testar")
def aop_testar(
    rascunho: Annotated[str, typer.Argument(help="Arquivo ou nome em rascunhos/.")],
    entrada: Annotated[list[str], typer.Option("--entrada", help="campo=valor. Pode repetir.")] = [],  # noqa: B006
    caso: Annotated[
        str | None, typer.Option("--caso", help="execucao/chamada gravada, como E-0001/C-03: as entradas dela, no modo dela.")
    ] = None,
    as_json: Json = False,
    papel: Papel = None,
) -> None:
    """Executa o candidato como execucao de teste: no modo controlado, ou com um caso gravado. Nada e publicado."""
    actor = acting(papel, allowed=("arquiteto",))
    station = open_station()
    compiled = _authoring(lambda: station.studio.compile(station.studio.draft_path(rascunho)))
    candidate = compiled.revision(datetime.now().astimezone())
    if caso and entrada:
        raise fail("use --caso ou --entrada, nao os dois.", EXIT_USAGE)
    if caso:  # PL-03: as entradas de uma chamada gravada, no modo em que ela rodou
        values, mode = _authoring(lambda: station.recorded_case(caso, compiled.blueprint.ref.aop))
    else:
        values, mode = pairs(entrada, "--entrada", contracts=station.catalog.contracts), "controlado"
    executor = station.candidate_executor(candidate)
    try:
        report = guard(executor.start(compiled.blueprint.ref, values, actor, data_mode=mode, test=True))
    finally:
        station.release_browser()
    typer.echo(
        f"Execucao de teste de {compiled.blueprint.ref} (candidato, nao publicado)"
        + (f", com as entradas de {caso}, no modo {mode}." if caso else ".")
    )
    finish(report, station, as_json)
