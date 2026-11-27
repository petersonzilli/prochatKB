"""O que todos os comandos usam: os grupos, o papel declarado, as saidas de erro e a estacao."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any

import typer
import yaml
from typer.core import TyperGroup

from aopkb.core import history
from aopkb.core.contracts import Contracts
from aopkb.core.errors import AopkbError, NotFoundError
from aopkb.executor import Refused, RunReport
from aopkb.station.horario import local, localize
from aopkb.station.station import Station
from aopkb.station.valores import read_value

EXIT_USAGE, EXIT_COMPILE, EXIT_REFUSED, EXIT_WAITING, EXIT_FAILED = 1, 2, 3, 4, 5

BEFORE_COMMAND: list[Callable[[list[str]], None]] = []  # a conferencia da sessao (sessao.py) se registra aqui


class _Root(TyperGroup):
    """O grupo raiz: antes de qualquer comando, roda `BEFORE_COMMAND` com os argumentos dele."""

    def resolve_command(self, ctx: Any, args: list[str]) -> Any:  # o Context do click que o typer embute
        for hook in BEFORE_COMMAND:
            hook(list(args))
        return super().resolve_command(ctx, args)


app = typer.Typer(
    cls=_Root,
    no_args_is_help=True,
    add_completion=False,
    help="Base de conhecimento procedural (AOPs). Entre com `aopkb entrar` antes dos outros comandos.",
)
execucao = typer.Typer(no_args_is_help=True, help="Acompanha execucoes.")
gateway = typer.Typer(no_args_is_help=True, help="Controla o servico do gateway.")
catalogo = typer.Typer(no_args_is_help=True, help="Catalogos, mantidos por Engenharia.")
integracao = typer.Typer(no_args_is_help=True, help="Integracoes, fora de uma execucao.")
controlado = typer.Typer(no_args_is_help=True, help="Modo controlado.")
agente = typer.Typer(no_args_is_help=True, help="Agentes que atendem os nos de modelo, mantidos por Engenharia.")
segredo = typer.Typer(no_args_is_help=True, help="Segredos da estacao, mantidos por Engenharia.")
proposta = typer.Typer(no_args_is_help=True, help="Propostas de revisao: da intervencao a decisao do arquiteto.")
aop = typer.Typer(no_args_is_help=True, help="Autoria e publicacao de AOPs, para o arquiteto.")
estacao = typer.Typer(no_args_is_help=True, help="Backup, restauracao e conferencia da estacao.")
for _group, _name in (
    (aop, "aop"),
    (estacao, "estacao"),
    (execucao, "execucao"),
    (gateway, "gateway"),
    (catalogo, "catalogo"),
    (integracao, "integracao"),
    (controlado, "controlado"),
    (segredo, "segredo"),
    (agente, "agente"),
    (proposta, "proposta"),
):
    app.add_typer(_group, name=_name)

Papel = Annotated[
    str | None, typer.Option("--papel", help="O papel ativo do ato, entre os do usuario: operador, arquiteto, engenharia ou auditoria.")
]
Json = Annotated[bool, typer.Option("--json", help="Saida em JSON.")]


def fail(message: str, code: int) -> typer.Exit:
    typer.echo(message, err=True)
    return typer.Exit(code)


def pairs(items: list[str], option: str, *, contracts: Contracts | None = None, types: dict[str, str] | None = None) -> dict[str, Any]:
    """`campo=valor`, lido pelo tipo do campo (D-77). `@arquivo` le o valor de um arquivo.

    Texto, CNPJ, UF, data, duracao e valor de enumeracao ficam como foram escritos. Numero, logico, registro,
    lista e campo sem tipo conhecido sao lidos como YAML: `3`, `verdadeiro`, `{cnpj: ...}`, `[1, 2]`.
    O tipo vem de `types` (o contrato de uma integracao) ou do catalogo de campos.
    """
    values: dict[str, Any] = {}
    for item in items:
        name, separator, text = item.partition("=")
        if not separator or not name:
            raise fail(f"{option} espera campo=valor, recebido: {item}", EXIT_USAGE)
        try:
            if text.startswith("@"):
                text = Path(text[1:]).read_text(encoding="utf-8").rstrip("\n")
            values[name] = read_value(name, text, contracts=contracts, types=types)
        except (OSError, yaml.YAMLError) as error:
            raise fail(f"{option} {name}: {error}", EXIT_USAGE) from error
    return values


def render_report(report: RunReport, station: Station) -> str:
    run = report.run
    lines = [
        f"Execucao {run.run_id} · {run.aop}.v{run.version} · {report.status}" + (f" · {report.outcome}" if report.outcome else ""),
        f"Modo: {run.data_mode} · Iniciada por: {run.actor.usuario} ({run.actor.papel}) · {local(run.started_at)}",
    ]
    events = station.trail.events(run.run_id)
    for call in station.trail.calls(run.run_id):
        indent = "  " if call.parent_call_id else ""
        status = history.call_status(events, call.call_id)
        outcome = history.call_outcome(events, call.call_id)
        lines += [
            "",
            f"{indent}Chamada {call.call_id} · {call.aop.split('/')[1]}.v{call.version} · {status.replace('_', ' ')}"
            + (f" · {outcome}" if outcome else ""),
        ]
        for item in report.waiting:
            if item.call_id != call.call_id:
                continue
            where = f"linha {item.line}" + (f" · {item.line_text}" if item.line_text else f" · passo {item.step_id}")
            lines.append(f"{indent}  {where}")
            if item.status == "aguardando_resposta":
                lines.append(f"{indent}  pergunta: {item.data['question']}")
                lines += [f"{indent}  {path}: {value}" for path, value in item.data["show"].items()]
                lines.append(
                    f"{indent}  campos: {', '.join(item.data['fields'])} · alcada: {item.data['alcada']}"
                    f" · prazo: ate {local(item.data['deadline'])}"
                )
            elif item.status == "aguardando_assistencia":
                lines.append(f"{indent}  o navegador aguarda o operador: {item.data.get('reason')} · {item.data.get('url')}")
            else:
                lines.append(f"{indent}  motivo: " + ", ".join(f"{k}={v}" for k, v in item.data.items()))
    if report.failure:
        lines += ["", f"Falha: {report.failure['error']} · {report.failure['message']}"]
    if report.status == "concluida":
        lines += ["", "Saidas:", json.dumps(report.outputs, ensure_ascii=False, indent=2)]
        if report.partial:
            lines.append(f"Resultado parcial em: {', '.join(report.partial)}")
    hints = []
    for item in report.waiting:
        if item.status == "aguardando_resposta":
            fields = " ".join(f"--campo {name}=..." for name in item.data["fields"])
            hints.append(f"  aopkb responder {run.run_id} {item.call_id} --papel {item.data['role']} {fields}")
        elif item.status == "aguardando_retomada":
            hints.append(f"  aopkb retomar {run.run_id} {item.call_id} --papel operador")
        elif item.status == "aguardando_assistencia":
            hints.append(
                f"  resolva na janela do navegador e rode: aopkb assistir {run.run_id} {item.call_id} --concluido --papel operador"
            )
    if hints:
        lines += ["", "Para continuar:", *hints]
    if report.driven_elsewhere:
        lines += [
            "",
            "Outro comando conduz esta execucao agora. O que este comando gravou ja esta na trilha, "
            f"e ele segue a partir dali. Acompanhe com: aopkb execucao ver {run.run_id}",
        ]
    return "\n".join(lines)


def finish(report: RunReport, station: Station, as_json: bool) -> None:
    station.release_browser()
    if station.stepper is not None:
        station.stepper.flush(report.run.run_id)  # o que o ultimo passo mostrado fez
    if as_json:
        data = asdict(report)
        data["run"] = report.run.model_dump(mode="json")
        typer.echo(json.dumps(localize(data), ensure_ascii=False, default=str))
    else:
        typer.echo(render_report(report, station))
    if report.status == "aguardando":
        raise typer.Exit(EXIT_WAITING)
    if report.status == "falhou":
        raise typer.Exit(EXIT_FAILED)


def open_station(*, step_by_step: bool = False) -> Station:
    try:
        station = Station()
    except AopkbError as error:
        raise fail(str(error), EXIT_USAGE) from error
    if step_by_step:
        from aopkb.station.passo import ExecutionStepper, Navigator

        station.observe(ExecutionStepper(station.trail, Navigator()))
    return station


def guard(coro: Any) -> Any:
    from aopkb.station.passo import Leave

    try:
        return asyncio.run(coro)
    except Leave as stop:
        typer.echo(
            f"\nParou a pedido. Nada foi perdido: a execucao continua com `aopkb retomar {stop.run_id} --papel operador`"
            " (com --passo-a-passo, se quiser seguir passo a passo)."
        )
        raise typer.Exit(EXIT_WAITING) from None
    except Refused as error:
        raise fail(f"ato recusado: {error}", EXIT_REFUSED) from error
    except NotFoundError as error:
        raise fail(str(error), EXIT_USAGE) from error
