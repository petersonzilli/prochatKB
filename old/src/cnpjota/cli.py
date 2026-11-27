"""Linha de comando do CNPJota: `ingerir`, `conta criar`, `servir`, `no-ar`, `parar`, `situacao`, `backup` e `restaurar`."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer

from . import DEFAULT_PORT, HOST, backup, home_dir, service
from .accounts import Accounts
from .db import Database
from .ingest import Ingestion
from .site import SiteConfig, create_app

app = typer.Typer(help="CNPJota: site local de consulta de CNPJ, sobre a base aberta da Receita Federal.", no_args_is_help=True)
conta = typer.Typer(help="Contas de acesso ao site.", no_args_is_help=True)
app.add_typer(conta, name="conta")


def _database() -> Path:
    return home_dir() / "cnpjota.sqlite"


def _accounts() -> Accounts:
    return Accounts(home_dir() / "contas.sqlite")


@app.command()
def ingerir(
    pasta: Annotated[Path, typer.Argument(help="Pasta de um retrato mensal, com os zips da Receita Federal.")],
    uf: Annotated[list[str] | None, typer.Option(help="Ingerir só estas UFs. Sem a opção, o Brasil inteiro.")] = None,
) -> None:
    """Monta o banco do site a partir dos arquivos da Receita Federal. Pode ser retomado se for interrompido."""
    try:
        totals = Ingestion(pasta, _database(), ufs=uf or (), log=typer.echo).run()
    except (FileNotFoundError, ValueError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo(f"Banco pronto em {_database()}: " + ", ".join(f"{key} {value}" for key, value in totals.items()))


@conta.command("criar")
def conta_criar(email: str) -> None:
    """Cria uma conta, ou troca a senha de uma conta que já existe. A senha vem de CNPJOTA_SENHA ou é pedida."""
    password = os.environ.get("CNPJOTA_SENHA") or typer.prompt("Senha", hide_input=True, confirmation_prompt=True)
    _accounts().create(email, password)
    typer.echo(f"Conta pronta: {email.strip().lower()}")


@conta.command("listar")
def conta_listar() -> None:
    """Mostra os e-mails das contas."""
    for email in _accounts().emails():
        typer.echo(email)


@app.command()
def situacao() -> None:
    """Mostra o retrato ingerido e as contas."""
    try:
        meta = Database(_database()).meta()
    except FileNotFoundError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo(f"Banco: {_database()}")
    typer.echo(f"Retrato: {meta.get('retrato')} · UFs: {meta.get('ufs') or 'Brasil'} · concluído em {meta.get('concluida_em')}")
    typer.echo(f"Contas: {', '.join(_accounts().emails()) or 'nenhuma'}")


@app.command()
def servir(
    porta: Annotated[int, typer.Option(help="Porta local do site.")] = int(os.environ.get("CNPJOTA_PORTA", DEFAULT_PORT)),
    verificacao_apos: Annotated[int, typer.Option(help="Páginas vistas até a verificação de acesso. 0 desliga.")] = int(
        os.environ.get("CNPJOTA_VERIFICACAO_APOS", "60")
    ),
    itens_por_pagina: Annotated[int, typer.Option(help="Empresas por página do diretório.")] = 30,
    aviso: Annotated[str, typer.Option(help="Início de caminho, como /empresas/, que mostra uma página de novidades antes da pedida. Vazio desliga.")] = "",
    substituir: Annotated[bool, typer.Option(help="Para o CNPJota que já estiver no ar nesta porta e sobe este no lugar.")] = False,
) -> None:
    """Serve o site em http://cnpjota.localhost:<porta>, só na interface local. Recusa subir sobre outro CNPJota (D-115)."""
    import uvicorn

    try:
        database = Database(_database())
    except FileNotFoundError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    found = service.probe(porta)
    if found.state == "ocupada":
        typer.echo(f"A porta {porta} está ocupada por um programa que não é o CNPJota. Nada foi parado.", err=True)
        raise typer.Exit(2)
    if found.state == "no_ar" and found.info is not None:
        if not substituir:
            for line in service.describe(found.info, HOST):
                typer.echo(line, err=True)
            typer.echo("Já há um CNPJota nesta porta. Pare-o com `cnpjota parar` ou suba este com `--substituir`.", err=True)
            raise typer.Exit(1)
        _stop(porta)
    typer.echo(f"CNPJota em http://{HOST}:{porta}")
    config = SiteConfig(page_size=itens_por_pagina, check_after=verificacao_apos, notice=aviso, port=porta)
    uvicorn.run(create_app(database, _accounts(), config), host="127.0.0.1", port=porta, log_level="warning")


_PORTA = Annotated[int, typer.Option(help="Porta local do site.")]
_PORTA_PADRAO = int(os.environ.get("CNPJOTA_PORTA", DEFAULT_PORT))


@app.command("no-ar")
def no_ar(porta: _PORTA = _PORTA_PADRAO) -> None:
    """Diz se há um CNPJota no ar nesta porta e com que configuração. Sai com 0 no ar, 1 livre, 2 outro programa."""
    found = service.probe(porta)
    if found.state == "livre":
        typer.echo(f"Nenhum CNPJota no ar na porta {porta}.")
        raise typer.Exit(1)
    if found.state == "ocupada" or found.info is None:
        typer.echo(f"A porta {porta} está ocupada por um programa que não é o CNPJota.")
        raise typer.Exit(2)
    for line in service.describe(found.info, HOST):
        typer.echo(line)


def _stop(porta: int) -> None:
    result, found = service.stop(porta)
    if result == "nada_no_ar":
        typer.echo(f"Nenhum CNPJota no ar na porta {porta}.")
    elif result == "ocupada":
        typer.echo(f"A porta {porta} está ocupada por um programa que não é o CNPJota. Nada foi parado.", err=True)
        raise typer.Exit(2)
    elif result == "nao_parou":
        typer.echo(f"O CNPJota (PID {found.info and found.info.get('pid')}) não liberou a porta {porta} a tempo.", err=True)
        raise typer.Exit(1)
    else:
        typer.echo(f"CNPJota parado (PID {found.info and found.info.get('pid')}). A porta {porta} está livre.")


@app.command()
def parar(porta: _PORTA = _PORTA_PADRAO) -> None:
    """Para o CNPJota no ar nesta porta. Nunca para outro programa."""
    _stop(porta)


@app.command("backup")
def backup_command(destino: Annotated[Path, typer.Option("--destino", help="Pasta onde o arquivo do backup e gravado.")]) -> None:
    """Grava as contas e o nome do retrato ingerido. O banco de CNPJ nao vai: ele e remontado com `ingerir`."""
    try:
        snapshot = Database(_database()).meta()
    except FileNotFoundError:
        snapshot = {}
    try:
        path = backup.create(home_dir(), destino.expanduser(), now=datetime.now().astimezone(), snapshot=snapshot)
    except backup.BackupError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo(f"Backup das contas em {path}")
    typer.echo(f"Retrato ingerido: {snapshot.get('retrato') or 'nenhum'}. Leve tambem a pasta do retrato, para remontar o banco.")


@app.command()
def restaurar(arquivo: Annotated[Path, typer.Argument(help="O arquivo gerado por `cnpjota backup`.")]) -> None:
    """Restaura as contas numa pasta sem contas e diz qual retrato ingerir."""
    try:
        manifest = backup.restore(arquivo.expanduser(), home_dir())
    except backup.BackupError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo(f"Contas restauradas em {home_dir() / backup.ACCOUNTS}: {', '.join(_accounts().emails()) or 'nenhuma'}")
    if manifest.get("retrato"):
        ufs = f" --uf {' --uf '.join(manifest['ufs'].split(','))}" if manifest.get("ufs") else ""
        typer.echo(f"Monte o banco com: cnpjota ingerir data/cnpj/years-months/{manifest['retrato']}{ufs}")


def main() -> None:
    app()
