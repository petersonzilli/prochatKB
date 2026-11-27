"""Comandos da estacao e de Engenharia: pasta, backup, gateway, catalogos, integracoes, agentes e segredos."""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer

from aopkb.adapters import agents
from aopkb.browser import Secrets
from aopkb.catalog.loader import load_catalog, problems
from aopkb.core.errors import AopkbError
from aopkb.core.records import Actor
from aopkb.gateway import server
from aopkb.gateway.controlado import Switches
from aopkb.learning import ProposalError
from aopkb.station import backup
from aopkb.station.horario import local, localize
from aopkb.station.resumo import station_state
from aopkb.station.servicos import BACKUP_ROLES, CATALOG_OWNERS, CatalogRefused, publish_catalogs, test_agent, test_integration
from aopkb.station.station import Station, home_dir, initialize, publication_order, seed_dir
from aopkb.users import ROLES

from .comum import (
    EXIT_FAILED,
    EXIT_REFUSED,
    EXIT_USAGE,
    Papel,
    agente,
    app,
    catalogo,
    controlado,
    estacao,
    fail,
    gateway,
    integracao,
    open_station,
    pairs,
    segredo,
)
from .sessao import acting, ask_new_password, ask_password, guarded, role_of, store

PrimeiroUsuario = Annotated[str | None, typer.Option("--primeiro-usuario", help="O primeiro usuario da estacao. A senha e pedida sem eco.")]


def _first_user(home: Path, usuario: str | None, papeis: tuple[str, ...]) -> str | None:
    """Cria o primeiro usuario, se a estacao ainda nao tem nenhum (D-86). Devolve o nome dele, ou None se ja havia."""
    users = store(home)
    try:
        if users.users():
            return None
        name = usuario or typer.prompt("Primeiro usuario, de engenharia")
        senha = ask_new_password("Senha do primeiro usuario")
        guarded(lambda: users.create(name, name, papeis, senha, por=name, trocar_senha=False))
        return name
    finally:
        users.close()


@app.command()
def iniciar(primeiro_usuario: PrimeiroUsuario = None) -> None:
    """Cria a pasta da estacao, a base Git com os catalogos e as AOPs iniciais, o conjunto controlado e o primeiro usuario."""
    home = home_dir()
    try:
        created = initialize(home, seed_dir())
    except (AopkbError, OSError) as error:
        raise fail(str(error), EXIT_USAGE) from error
    first = _first_user(home, primeiro_usuario, ("engenharia",))
    typer.echo(f"Estacao em {home}")
    typer.echo("  base/: " + ("criada, com o primeiro commit" if created["base"] else "ja existia, mantida"))
    typer.echo("  controlado/: " + ("criado" if created["controlado"] else "ja existia, mantido"))
    typer.echo("  rascunhos/: " + ("criados, com as AOPs de exemplo" if created["rascunhos"] else "ja existiam, mantidos"))
    typer.echo("  usuarios: " + (f"criado o primeiro, {first}, com o papel engenharia" if first else "ja existiam, mantidos"))
    typer.echo("Entre com: aopkb entrar. Engenharia cria os outros usuarios com: aopkb usuario criar")


@app.command()
def demonstracao(
    pasta: Annotated[Path, typer.Argument(help="Pasta nova, ou vazia, para a estacao de demonstracao.")],
    copiar_segredos: Annotated[
        bool, typer.Option("--copiar-segredos", help="Copia os segredos da estacao em uso, para a parte ao vivo.")
    ] = False,
    primeiro_usuario: PrimeiroUsuario = None,
    papel: Papel = None,
) -> None:
    """Cria uma estacao limpa para demonstracao, com as AOPs iniciais publicadas pelo arquiteto. Nao toca a estacao em uso.

    O primeiro usuario da estacao de demonstracao tem os quatro papeis, para conduzir a demonstracao inteira."""
    pasta = pasta.expanduser().resolve()
    if pasta.exists() and any(pasta.iterdir()):
        raise fail(f"a pasta {pasta} ja tem conteudo. Use uma pasta nova: a demonstracao comeca do zero.", EXIT_USAGE)
    if pasta == home_dir().resolve():
        raise fail("a estacao de demonstracao nao pode ser a estacao em uso", EXIT_USAGE)
    secrets = home_dir() / "segredos.yaml"
    if copiar_segredos and not secrets.exists():
        raise fail(f"a estacao em uso nao tem segredos em {secrets}", EXIT_USAGE)
    if copiar_segredos:
        acting(papel, allowed=("engenharia",))  # os segredos da estacao em uso sao de Engenharia
    try:
        initialize(pasta, seed_dir())
        first = _first_user(pasta, primeiro_usuario, ROLES)
        station = Station(pasta)
        architect = Actor(usuario=first or "", papel="arquiteto")
        published = [
            station.studio.publish(station.studio.draft_path(name), architect).ref for name in publication_order(pasta / "rascunhos")
        ]
    except (AopkbError, OSError) as error:
        raise fail(str(error), EXIT_USAGE) from error
    if copiar_segredos:
        shutil.copy2(secrets, pasta / "segredos.yaml")
        (pasta / "segredos.yaml").chmod(0o600)
    typer.echo(f"Estacao de demonstracao em {pasta}")
    for ref in published:
        typer.echo(f"  publicada: {ref}")
    if copiar_segredos:
        typer.echo("  segredos: copiados da estacao em uso")
    typer.echo(f"  usuario: {first}, com os papeis {', '.join(ROLES)}")
    typer.echo("Para usar nesta sessao do terminal:")
    typer.echo(f"  export AOPKB_HOME={pasta}")
    typer.echo("  aopkb entrar")


@app.command()
def estado() -> None:
    """Mostra a pasta da estacao, as AOPs publicadas, as execucoes aguardando e as propostas abertas."""
    state = station_state(open_station())
    typer.echo(f"Estacao em {state.home}")
    typer.echo(f"AOPs publicadas: {len(state.published)}")
    for ref in state.published:
        typer.echo(f"  {ref}")
    typer.echo("Execucoes aguardando: " + (", ".join(state.waiting_runs) or "nenhuma"))
    typer.echo("Propostas abertas: " + (", ".join(f"{pid} ({estado})" for pid, estado in state.open_proposals) or "nenhuma"))
    last = state.last_backup
    typer.echo("Ultimo backup: " + (f"{last.data['arquivo']} em {local(last.at)}" if last else "nenhum"))
    for item in state.restores:
        typer.echo(f"Restaurada em {local(item.at)} de {item.data['arquivo']}, feito na maquina {item.data['maquina_de_origem']}")


@gateway.command("iniciar")
def gateway_iniciar() -> None:
    info = server.start(home_dir())
    typer.echo(f"gateway no ar em {server.url_of(info['port'])} (pid {info['pid']})")


@gateway.command("parar")
def gateway_parar() -> None:
    typer.echo("gateway parado" if server.stop(home_dir()) else "o gateway nao estava no ar")


@gateway.command("estado")
def gateway_estado() -> None:
    info = server.status(home_dir())
    if not info:
        typer.echo("o gateway nao esta no ar")
        raise typer.Exit(EXIT_USAGE)
    typer.echo(f"gateway no ar em {server.url_of(info['port'])} (pid {info['pid']})")
    typer.echo("integracoes: " + ", ".join(info["integracoes"]))
    typer.echo("falhas ligadas: " + (", ".join(info["falhas_ligadas"]) or "nenhuma"))


@catalogo.command("validar")
def catalogo_validar() -> None:
    """Confere a consistencia dos catalogos e dos roteiros."""
    try:
        found = problems(load_catalog(home_dir() / "base" / "catalogos"))
    except AopkbError as error:
        raise fail(str(error), EXIT_USAGE) from error
    if found:
        raise fail("catalogos inconsistentes:\n- " + "\n- ".join(found), EXIT_USAGE)
    typer.echo("catalogos consistentes")


@catalogo.command("publicar")
def catalogo_publicar(
    mensagem: Annotated[str, typer.Option("--mensagem")],
    proposta: Annotated[list[str], typer.Option("--proposta", help="Proposta atendida, como a revisao de um roteiro. Pode repetir.")] = [],  # noqa: B006
    papel: Papel = None,
) -> None:
    """Faz o commit das mudancas de catalogo no repositorio `base/`. Cada papel publica os catalogos que mantem."""
    actor = acting(papel, allowed=tuple(CATALOG_OWNERS))
    catalogo_validar()
    try:
        commit, mine, others = publish_catalogs(home_dir(), actor, mensagem, tuple(proposta))
    except CatalogRefused as error:
        raise fail(f"ato recusado: {error}", EXIT_REFUSED) from error
    except (AopkbError, ProposalError) as error:
        raise fail(str(error), EXIT_USAGE) from error
    if commit is None:
        typer.echo("nada a publicar: os catalogos nao mudaram")
        return
    typer.echo(f"catalogos publicados no commit {commit[:7]}: {', '.join(mine)}")
    for item in proposta:
        typer.echo(f"Proposta {item} atendida pelo commit {commit[:7]}.")
    if others:
        typer.echo(f"ficaram sem publicar, por serem de outro papel: {', '.join(others)}")


@integracao.command("testar")
def integracao_testar(
    nome: Annotated[str, typer.Argument(metavar="INTEGRACAO")],
    entrada: Annotated[list[str], typer.Option("--entrada", help="campo=valor. Pode repetir.")] = [],  # noqa: B006
    modo: Annotated[str, typer.Option("--modo", help="ao_vivo ou controlado.")] = "controlado",
    instrucao: Annotated[str | None, typer.Option("--instrucao")] = None,
    papel: Papel = None,
) -> None:
    """Aciona uma integracao fora de uma execucao e mostra a observacao. Nada vai para a trilha."""
    actor = acting(papel, allowed=("engenharia",))
    station = open_station()
    try:
        spec = station.catalog.contracts.integration(nome)
    except KeyError as error:
        raise fail(str(error.args[0]), EXIT_USAGE) from error
    inputs = pairs(entrada, "--entrada", contracts=station.catalog.contracts, types=spec.inputs)
    try:
        observation = test_integration(station, actor, nome, inputs, modo, instrucao)
    except ValueError as error:
        raise fail(str(error), EXIT_USAGE) from error
    typer.echo(json.dumps(localize(observation.model_dump(mode="json")), ensure_ascii=False, indent=2))
    if observation.result != "ok":
        raise typer.Exit(EXIT_FAILED)


@controlado.command("falha")
def controlado_falha(
    recurso: Annotated[str, typer.Argument(metavar="RECURSO")],
    ligar: Annotated[bool, typer.Option("--ligar/--desligar")] = True,
    papel: Papel = None,
) -> None:
    """Liga ou desliga o interruptor de falha: o recurso fica sem resposta no modo controlado."""
    acting(papel, allowed=("engenharia",))
    Switches(home_dir() / "controlado_falhas.json").set(recurso, ligar)
    typer.echo(f"interruptor de falha de `{recurso}`: " + ("ligado" if ligar else "desligado"))


@agente.command("listar")
def agente_listar() -> None:
    """Mostra o agente de cada integracao de modelo e quais agentes estao instalados."""
    try:
        catalog = load_catalog(home_dir() / "base" / "catalogos")
    except AopkbError as error:
        raise fail(str(error), EXIT_USAGE) from error
    choice = catalog.agents
    typer.echo(f"agente padrao: {choice.padrao}")
    for name, spec in catalog.contracts.integrations.items():
        if spec.via == "modelo":
            typer.echo(f"  {name}: {choice.agent_for(name)}")
    for name in agents.AGENTS:
        model = f" · modelo {choice.modelos[name]}" if name in choice.modelos else ""
        typer.echo(f"{name}: {'instalado' if agents.available(name) else 'nao encontrado'}{model}")


@agente.command("testar")
def agente_testar(nome: Annotated[str, typer.Argument(metavar="AGENTE")], papel: Papel = None) -> None:
    """Envia uma pergunta fixa ao agente, ao vivo, e confere se a resposta e o JSON pedido. Nada vai para a trilha."""
    acting(papel, allowed=("engenharia",))
    if nome not in agents.AGENTS:
        raise fail(f"agente desconhecido: {nome} (conhecidos: {', '.join(agents.AGENTS)})", EXIT_USAGE)
    try:
        ok, seconds, detail = test_agent(home_dir(), nome)
    except AopkbError as error:
        raise fail(str(error), EXIT_USAGE) from error
    if not ok:
        raise fail(f"{nome}: nao respondeu como pedido em {seconds:.0f}s. {detail}", EXIT_FAILED)
    typer.echo(f"{nome}: respondeu como pedido em {seconds:.0f}s")


@segredo.command("definir")
def segredo_definir(
    nome: Annotated[str, typer.Argument(help="Nome do segredo, como citado em `entrada` no catalogo de recursos.")],
    conta: Annotated[str, typer.Option("--conta", help="Usuario ou e-mail da conta no site.")],
    papel: Papel = None,
) -> None:
    """Guarda a credencial com que a estacao entra em um site. A senha vem de AOPKB_SEGREDO_SENHA ou e pedida, sem eco."""
    acting(papel, allowed=("engenharia",))
    senha = os.environ.get("AOPKB_SEGREDO_SENHA") or typer.prompt("Senha", hide_input=True)
    Secrets(home_dir() / "segredos.yaml").set(nome, conta, senha)
    typer.echo(f"Segredo `{nome}` guardado na estacao, para a conta {conta}.")


@segredo.command("listar")
def segredo_listar() -> None:
    """Mostra o nome e a conta de cada segredo. Nunca a senha."""
    store = Secrets(home_dir() / "segredos.yaml")
    for nome in store.names():
        typer.echo(f"{nome}: {(store.get(nome) or {}).get('usuario', 'incompleto')}")


def _passphrase(confirm: bool) -> str:
    return os.environ.get("AOPKB_FRASE_SENHA") or typer.prompt("Frase-senha dos segredos", hide_input=True, confirmation_prompt=confirm)


@estacao.command("backup")
def estacao_backup(
    destino: Annotated[Path, typer.Option("--destino", help="Pasta onde o arquivo do backup e gravado, fora da estacao.")],
    sem_segredos: Annotated[bool, typer.Option("--sem-segredos", help="Deixa os segredos fora do backup.")] = False,
    papel: Papel = None,
) -> None:
    """Gera um backup da estacao: trilha, evidencias, base, rascunhos e, cifrados, os segredos."""
    actor = acting(papel, allowed=BACKUP_ROLES)
    home = home_dir()
    with_secrets = (home / "segredos.yaml").exists() and not sem_segredos
    try:
        made = backup.create(
            home,
            destino.expanduser(),
            actor=actor,
            now=datetime.now().astimezone(),
            passphrase=_passphrase(confirm=True) if with_secrets else None,
        )
    except AopkbError as error:
        raise fail(str(error), EXIT_USAGE) from error
    manifest, counts = made.manifest, made.manifest["contagens"]
    typer.echo(f"Backup gravado em {made.path}")
    typer.echo(
        f"  manifesto {made.digest[:16]} · {len(manifest['arquivos'])} arquivos · base no commit {(manifest['base_commit'] or '-')[:10]}"
    )
    typer.echo(
        f"  {counts['execucoes']} execucoes, {counts['eventos']} eventos, {counts['evidencias']} evidencias, "
        f"{counts['revisoes']} revisoes, {counts['propostas']} propostas, {counts['aops_publicadas']} AOPs publicadas"
    )
    diverge = [run for run, item in manifest["replay"].items() if not item["confere"]]
    typer.echo(
        f"  replay: {len(manifest['replay']) - len(diverge)} de {len(manifest['replay'])} execucoes conferem"
        + (f" (nao conferem: {', '.join(diverge)})" if diverge else "")
    )
    if manifest["evidencias_com_problema"]:
        typer.echo(f"  atencao: {len(manifest['evidencias_com_problema'])} evidencias da estacao faltam ou nao conferem", err=True)
    typer.echo("  segredos: " + ("cifrados com a frase-senha" if manifest["segredos"] else "fora do backup"))
    typer.echo("Ficam fora: o perfil do Chrome, os logins dos agentes e o CNPJota (que tem `cnpjota backup`).")


@estacao.command("backup-automatico")
def estacao_backup_automatico(
    destino: Annotated[Path | None, typer.Option("--destino", help="Pasta dos backups automaticos, fora da estacao.")] = None,
    intervalo_horas: Annotated[int, typer.Option("--intervalo-horas", help="De quantas em quantas horas.")] = 24,
    desligar: Annotated[bool, typer.Option("--desligar", help="Desliga o backup automatico.")] = False,
    papel: Papel = None,
) -> None:
    """Liga, muda ou desliga o backup automatico, que o painel faz enquanto esta aberto. Sem opcoes, mostra como esta (PL-07)."""
    home = home_dir()
    if desligar or destino is not None:
        actor = acting(papel, allowed=BACKUP_ROLES)
        if desligar:
            backup.disable_auto(home)
        else:
            try:
                backup.configure_auto(home, destino, intervalo_horas, actor)  # type: ignore[arg-type]
            except AopkbError as error:
                raise fail(str(error), EXIT_USAGE) from error
    config, state = backup.auto_config(home), backup.auto_state(home)
    if config is None:
        typer.echo("Backup automatico: desligado.")
        return
    typer.echo(
        f"Backup automatico: a cada {config.intervalo_horas} h, em {config.destino}, ligado por {config.por.usuario} "
        f"({config.por.papel}). Roda enquanto o painel esta aberto, sem os segredos."
    )
    if state:
        typer.echo(
            f"Ultima tentativa: {state['resultado']} em {state['em']}"
            + (f" · {state['arquivo']}" if state.get("arquivo") else "")
            + (f" · {state['motivo']}" if state.get("motivo") else "")
        )


@estacao.command("restaurar")
def estacao_restaurar(
    arquivo: Annotated[Path, typer.Argument(help="O arquivo .tar.gz gerado por `estacao backup`.")],
    sem_segredos: Annotated[bool, typer.Option("--sem-segredos", help="Nao restaura os segredos, mesmo que o backup os tenha.")] = False,
    papel: Papel = None,
) -> None:
    """Restaura um backup em uma estacao vazia (AOPKB_HOME). Confere tudo antes, e grava o ato na cadeia de custodia.

    Quem restaura entra com um usuario do proprio backup, de operador ou engenharia (D-86)."""
    if papel is not None and papel not in BACKUP_ROLES:
        raise fail(f"ato recusado: o papel `{papel}` nao pode fazer isto (papeis: {', '.join(BACKUP_ROLES)})", EXIT_REFUSED)

    def authorize(stage: Path) -> Actor:
        users = store(stage)
        try:
            name = os.environ.get("AOPKB_USUARIO") or typer.prompt("Usuario do backup")
            user = guarded(lambda: users.authenticate(name, ask_password()))
        finally:
            users.close()
        return role_of(user, papel, allowed=BACKUP_ROLES)  # type: ignore[arg-type]

    try:
        restored = backup.restore(
            arquivo.expanduser(),
            home_dir(),
            authorize=authorize,
            now=datetime.now().astimezone(),
            seed=seed_dir(),
            passphrase=None if sem_segredos else lambda: _passphrase(confirm=False),
        )
    except AopkbError as error:
        raise fail(f"restauracao recusada: {error}", EXIT_USAGE) from error
    manifest, counts = restored.manifest, restored.manifest["contagens"]
    typer.echo(f"Estacao restaurada em {restored.home}")
    typer.echo(f"  backup de {manifest['criado_em']}, da maquina {manifest['maquina']} · manifesto {restored.digest[:16]}")
    typer.echo(
        f"  conferidos: {len(manifest['arquivos'])} arquivos pelo hash, {counts['evidencias']} evidencias, o repositorio base/ "
        f"e o replay de {len(manifest['replay'])} execucoes"
    )
    typer.echo("  segredos: " + ("restaurados" if restored.secrets else "nao restaurados"))
    for run_id, statuses in restored.waiting.items():
        typer.echo(f"  {run_id} aguarda: {', '.join(item.replace('_', ' ') for item in statuses)}")
        if "aguardando_assistencia" in statuses:
            typer.echo("    a janela do navegador nao veio junto: o operador age de novo na janela antes de `assistir`")
    typer.echo("Confira esta maquina com: aopkb estacao conferir")


@estacao.command("conferir")
def estacao_conferir() -> None:
    """Confere se esta maquina tem o que a estacao precisa: trilha, base, catalogos, agentes, Chrome, segredos e servicos locais."""
    checks = backup.readiness(home_dir())
    for check in checks:
        typer.echo(f"{'ok ' if check.ok else 'FALTA'}  {check.item}: {check.detail}")
    missing = sum(1 for check in checks if not check.ok)
    typer.echo("Tudo pronto." if not missing else f"{missing} item(ns) a resolver.")
    if missing:
        raise typer.Exit(EXIT_USAGE)


PAINEL_PORTA = 8795


@app.command()
def painel(
    porta: Annotated[int, typer.Option("--porta", help="A porta local do painel.")] = PAINEL_PORTA,
    sem_navegador: Annotated[bool, typer.Option("--sem-navegador", help="So sobe o servidor, sem abrir o navegador.")] = False,
) -> None:
    """Abre o painel web local, so em 127.0.0.1, no navegador desta maquina (D-87). O painel tem a propria entrada."""
    import socket
    import threading
    import webbrowser

    import uvicorn

    from aopkb.painel import create_app
    from aopkb.station import registro

    url = f"http://127.0.0.1:{porta}/"
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", porta)) == 0:
            raise fail(f"a porta {porta} ja esta em uso: o painel pode estar aberto em {url}. Ou use --porta.", EXIT_USAGE)
    if not sem_navegador:
        threading.Timer(1.0, webbrowser.open, (url,)).start()
    typer.echo(f"Painel em {url} · Ctrl+C encerra.")
    registro.start(home_dir())  # o que as tarefas em segundo plano do painel fazem fica em aopkb.log (A-10)
    uvicorn.run(create_app(home_dir()), host="127.0.0.1", port=porta, log_level="warning")
