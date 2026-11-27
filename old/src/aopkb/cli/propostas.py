"""Propostas de revisao e indicadores do piloto."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Any

import typer

from aopkb.core.errors import AopkbError, NotFoundError
from aopkb.learning import Proposal, ProposalError, from_intervention, from_manual_case
from aopkb.learning import indicators as pilot_indicators
from aopkb.station.horario import local, localize
from aopkb.station.servicos import pilot_report

from .comum import (
    EXIT_REFUSED,
    EXIT_USAGE,
    Json,
    Papel,
    app,
    fail,
    open_station,
    proposta,
)
from .sessao import acting

# --- propostas e indicadores -------------------------------------------------


def _show_proposal(item: Proposal) -> None:
    typer.echo(
        f"{item.proposta_id}  {item.estado}  alvo: {item.alvo}  {item.aop}.v{item.versao}"
        + (f" passo {item.passo} (linha {item.linha})" if item.passo else "")
    )
    typer.echo(f"  ocorrido: {item.ocorrido}")
    typer.echo(f"  solucao: {item.solucao}")
    typer.echo(f"  aplica-se a: {item.aplica_se_a}")
    typer.echo(f"  mudanca sugerida: {item.mudanca_sugerida.get('texto') or json.dumps(item.mudanca_sugerida, ensure_ascii=False)}")
    typer.echo(f"  autor: {item.autor.usuario} ({item.autor.papel}), em {local(item.criada_em)}")
    for origin in item.origens:
        where = " ".join(part for part in (origin.execucao, origin.chamada, f"evento {origin.evento}" if origin.evento else "") if part)
        typer.echo(
            f"  origem: {origin.tipo} em {where}"
            + (f", evidencias: {', '.join(e[:12] for e in origin.evidencias)}" if origin.evidencias else "")
        )
    decision = item.decisao
    if decision:
        typer.echo(f"  decisao: {decision.estado}, por {decision.por.usuario}: {decision.justificativa}")
    for published in item.publicacoes:
        what = f"{published['aop']}.v{published['versao']}" if "aop" in published else "catalogos " + ", ".join(published["catalogo"])
        typer.echo(f"  publicacao: {what} no commit {published['commit'][:10]}")


def _proposal(action: Any) -> Any:
    try:
        return action()
    except ProposalError as error:
        raise fail(str(error), EXIT_REFUSED) from error
    except AopkbError as error:
        raise fail(str(error), EXIT_USAGE) from error


@proposta.command("abrir")
def proposta_abrir(
    execucao_id: Annotated[str, typer.Option("--execucao")],
    chamada: Annotated[str | None, typer.Option("--chamada", help="A chamada em que houve a intervencao.")] = None,
    passo: Annotated[str | None, typer.Option("--passo")] = None,
    manual: Annotated[bool, typer.Option("--manual", help="A partir de um caso concluido manualmente.")] = False,
    ocorrido: Annotated[str | None, typer.Option("--ocorrido")] = None,
    solucao: Annotated[str | None, typer.Option("--solucao")] = None,
    aplica_se_a: Annotated[str | None, typer.Option("--aplica-se-a")] = None,
    alvo: Annotated[
        str | None, typer.Option("--alvo", help="escolha, etapa, contrato_de_integracao, roteiro, vocabulario ou guardrail.")
    ] = None,
    mudanca: Annotated[str | None, typer.Option("--mudanca", help="A mudanca sugerida, em texto, no lugar da inicial.")] = None,
    as_json: Json = False,
    papel: Papel = None,
) -> None:
    """Abre uma proposta a partir de uma intervencao ou de um caso concluido manualmente. Nao altera nenhuma AOP."""
    actor = acting(papel, allowed=("operador",))
    station = open_station()
    if manual == (chamada is not None):
        raise fail("informe --chamada, para uma intervencao, ou --manual, para um caso concluido manualmente.", EXIT_USAGE)
    draft = _proposal(
        lambda: (
            from_manual_case(station.trail, execucao_id) if manual else from_intervention(station.trail, execucao_id, chamada or "", passo)
        )
    )
    given = {"ocorrido": ocorrido, "solucao": solucao, "aplica_se_a": aplica_se_a, "alvo": alvo}
    draft = replace(draft, **{name: value for name, value in given.items() if value is not None})
    if mudanca is not None:
        draft = replace(draft, mudanca_sugerida={"tipo": "texto", "texto": mudanca.strip()})
    opened = _proposal(lambda: station.proposals.open(draft, actor))
    if as_json:
        typer.echo(json.dumps(localize(opened.as_dict()), ensure_ascii=False, indent=2))
    else:
        _show_proposal(opened)


@proposta.command("listar")
def proposta_listar(estado: Annotated[str | None, typer.Option("--estado")] = None) -> None:
    for item in open_station().proposals.list(estado):
        change = item.mudanca_sugerida.get("texto") or item.mudanca_sugerida.get("tipo", "")
        typer.echo(f"{item.proposta_id}  {item.estado:<18}  {item.alvo:<8}  {item.aop}.v{item.versao}  {change}")


@proposta.command("ver")
def proposta_ver(proposta_id: Annotated[str, typer.Argument(metavar="PROPOSTA")], as_json: Json = False) -> None:
    item = _proposal(lambda: open_station().proposals.get(proposta_id))
    if as_json:
        typer.echo(json.dumps(localize(item.as_dict()), ensure_ascii=False, indent=2))
    else:
        _show_proposal(item)


@proposta.command("encaminhar")
def proposta_encaminhar(
    proposta_id: Annotated[str, typer.Argument(metavar="PROPOSTA")],
    agrupar: Annotated[list[str], typer.Option("--agrupar", help="Proposta com a mesma mudanca, juntada a esta. Pode repetir.")] = [],  # noqa: B006
    papel: Papel = None,
) -> None:
    """Curadoria de Operacoes: passa a proposta a `em_curadoria`, juntando casos semelhantes."""
    actor = acting(papel, allowed=("operador",))
    _show_proposal(_proposal(lambda: open_station().proposals.forward(proposta_id, actor, group=tuple(agrupar))))


@proposta.command("decidir")
def proposta_decidir(
    proposta_id: Annotated[str, typer.Argument(metavar="PROPOSTA")],
    decisao: Annotated[str, typer.Option("--decisao", help="aprovada, mantida_individual ou rejeitada.")],
    justificativa: Annotated[str, typer.Option("--justificativa")],
    papel: Papel = None,
) -> None:
    """Registra a decisao do arquiteto. Aprovar nao publica: a publicacao e outro ato."""
    actor = acting(papel)
    _show_proposal(_proposal(lambda: open_station().proposals.decide(proposta_id, decisao, justificativa, actor)))


@app.command()
def indicadores(
    aop_id: Annotated[str | None, typer.Option("--aop")] = None,
    relatorio: Annotated[Path | None, typer.Option("--relatorio", help="Grava o relatorio do piloto em um arquivo Markdown.")] = None,
    as_json: Json = False,
) -> None:
    """Indicadores do piloto, calculados da trilha."""
    station = open_station()

    def latest(name: str) -> Any:
        try:
            return station.registry.get(station.registry.latest(name)).blueprint()
        except NotFoundError:
            return None

    data = pilot_indicators(station.trail, station.proposals, aop=aop_id, latest=latest)
    if relatorio:
        relatorio.write_text(pilot_report(data, station.proposals.list(None), aop_id), encoding="utf-8")
        typer.echo(f"Relatorio do piloto gravado em {relatorio}")
        return
    if as_json:
        typer.echo(json.dumps(localize(data), ensure_ascii=False, indent=2))
        return
    typer.echo(f"Execucoes consideradas: {data['execucoes']} (execucoes de teste ficam de fora)")
    typer.echo("Onde ha intervencao:")
    for row in data["intervencoes"]:
        typer.echo(f"  {row['aop']}.v{row['versao']} passo {row['passo']} (linha {row['linha']}): {row['quantidade']}")
    typer.echo("Trabalho manual por execucao:")
    for run_id, seconds in data["trabalho_manual_por_execucao_segundos"].items():
        typer.echo(f"  {run_id}: {seconds:.0f}s")
    typer.echo(f"Perguntas repetidas: {len(data['perguntas_repetidas'])}")
    for row in data["perguntas_repetidas"]:
        typer.echo(
            f'  {row["execucao"]} {row["chamada"]}: escolha conforme {row["escolha"]} com "{row["valor"]}", ja respondida em {row["respondida_em"]}'
        )
    corrections = data["correcoes_de_encaminhamento"]
    typer.echo(f"Propostas rejeitadas: {', '.join(corrections['propostas_rejeitadas']) or 'nenhuma'}")
    typer.echo(f"Decisoes contra regra publicada: {len(corrections['decisoes_contra_regra_publicada'])}")
    for row in corrections["decisoes_contra_regra_publicada"]:
        typer.echo(
            f'  {row["execucao"]} {row["chamada"]}: "{row["valor"]}" foi para {row["escolhido"]}, e a regra publicada diz {row["regra_publicada"]}'
        )
