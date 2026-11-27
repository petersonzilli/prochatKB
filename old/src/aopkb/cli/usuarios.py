"""Entrada, sessao e administracao de usuarios (D-86, INT-64 a INT-67, docs/users-experiences.md, secao 10)."""

from __future__ import annotations

import json
import os
from typing import Annotated

import typer

from aopkb.station.horario import local, localize
from aopkb.station.station import home_dir
from aopkb.users import ROLES

from .comum import EXIT_REFUSED, EXIT_USAGE, Json, Papel, app, fail
from .sessao import (
    CHANNEL,
    SESSION_FILE,
    USERS_FILE,
    acting,
    ask_new_password,
    ask_password,
    current_session,
    guarded,
    save_session,
    store,
)

usuario = typer.Typer(no_args_is_help=True, help="Usuarios da estacao, administrados por Engenharia.")
app.add_typer(usuario, name="usuario")

Nome = Annotated[str, typer.Argument(metavar="USUARIO")]
Papeis = Annotated[
    list[str], typer.Option("--com-papel", help="Um papel do usuario. Repita para varios: operador, arquiteto, engenharia, auditoria.")
]
ADMIN = ("engenharia",)


@app.command()
def entrar(nome: Annotated[str | None, typer.Argument(metavar="USUARIO", help="Padrao: perguntado.")] = None) -> None:
    """Abre a sessao da linha de comando. A senha e pedida sem eco, ou vem de AOPKB_SENHA."""
    home = home_dir()
    if not (home / USERS_FILE).exists():
        raise fail(f"a estacao em {home} nao tem usuarios. Crie o primeiro com: aopkb iniciar", EXIT_USAGE)
    users = store(home)
    try:
        name = nome or os.environ.get("AOPKB_USUARIO") or typer.prompt("Usuario")
        current = ask_password()
        user = guarded(lambda: users.authenticate(name, current))
        if user.trocar_senha:  # a senha inicial e trocada no primeiro acesso (D-86)
            typer.echo("Esta e a senha inicial. Escolha a sua.")
            user = guarded(lambda: users.change_password(name, current, ask_new_password()))
        session = users.open_session(user.usuario, CHANNEL)
    finally:
        users.close()
    save_session(home, session.token)
    typer.echo(f"Sessao aberta: {user.usuario} · papeis: {', '.join(user.papeis)}")


@app.command()
def sair() -> None:
    """Encerra a sessao da linha de comando."""
    home = home_dir()
    path = home / SESSION_FILE
    if path.exists():
        try:
            token = json.loads(path.read_text(encoding="utf-8"))["token"]
            users = store(home)
            try:
                users.close_session(token)
            finally:
                users.close()
        except (OSError, ValueError, KeyError):
            pass
        path.unlink(missing_ok=True)
    typer.echo("Sessao encerrada.")


@app.command()
def quem(as_json: Json = False) -> None:
    """Mostra o usuario da sessao, os papeis e quando a sessao expira."""
    user, until = current_session(touch=False)
    if as_json:
        typer.echo(
            json.dumps(
                localize({"usuario": user.usuario, "nome": user.nome, "papeis": list(user.papeis), "expira_em": until}), ensure_ascii=False
            )
        )
        return
    typer.echo(
        f"{user.usuario} ({user.nome}) · papeis: {', '.join(user.papeis)} · sessao ate {local(until)}"
        + (" · troque a senha inicial: aopkb senha" if user.trocar_senha else "")
    )


@app.command()
def senha() -> None:
    """Troca a propria senha. A atual vem de AOPKB_SENHA e a nova de AOPKB_SENHA_NOVA, ou sao pedidas sem eco."""
    user, _ = current_session()
    users = store()
    try:
        guarded(lambda: users.change_password(user.usuario, ask_password("Senha atual"), ask_new_password()))
    finally:
        users.close()
    typer.echo("Senha trocada.")


# --- administracao, por Engenharia (INT-66) --------------------------------------


@usuario.command("listar")
def usuario_listar(as_json: Json = False) -> None:
    """Lista os usuarios, com papeis, situacao e ultima entrada."""
    users = store()
    try:
        found = users.users()
    finally:
        users.close()
    if as_json:
        typer.echo(
            json.dumps(
                localize(
                    [
                        {
                            "usuario": u.usuario,
                            "nome": u.nome,
                            "papeis": list(u.papeis),
                            "ativo": u.ativo,
                            "trocar_senha": u.trocar_senha,
                            "ultima_entrada": u.ultima_entrada,
                        }
                        for u in found
                    ]
                ),
                ensure_ascii=False,
            )
        )
        return
    for user in found:
        typer.echo(
            f"{user.usuario} · {user.nome} · {', '.join(user.papeis)} · {'ativo' if user.ativo else 'desativado'}"
            + f" · ultima entrada: {local(user.ultima_entrada) if user.ultima_entrada else 'nunca'}"
        )


@usuario.command("ver")
def usuario_ver(nome: Nome) -> None:
    """Mostra um usuario e o historico das mudancas no cadastro dele. Nunca a senha."""
    users = store()
    try:
        user = guarded(lambda: users.get(nome))
        history = users.history(nome)
    finally:
        users.close()
    typer.echo(f"{user.usuario} · {user.nome} · {', '.join(user.papeis)} · {'ativo' if user.ativo else 'desativado'}")
    for entry in history:
        details = "; ".join(f"{key}: {', '.join(value) if isinstance(value, list) else value}" for key, value in entry.dados.items())
        typer.echo(f"  {local(entry.em)} · {entry.por} · {entry.ato.replace('_', ' ')}" + (f" · {details}" if details else ""))


@usuario.command("criar")
def usuario_criar(
    nome: Nome,
    papeis: Papeis,
    nome_completo: Annotated[str, typer.Option("--nome", help="Nome para exibicao.")] = "",
    papel: Papel = None,
) -> None:
    """Cria um usuario com uma senha inicial, que ele troca no primeiro acesso. A senha vem de AOPKB_SENHA_NOVA ou e pedida."""
    actor = acting(papel, allowed=ADMIN)
    users = store()
    try:
        user = guarded(lambda: users.create(nome, nome_completo or nome, papeis, ask_new_password("Senha inicial"), por=actor.usuario))
    finally:
        users.close()
    typer.echo(f"Usuario {user.usuario} criado com os papeis {', '.join(user.papeis)}. A senha inicial e trocada no primeiro acesso.")


@usuario.command("papeis")
def usuario_papeis(nome: Nome, papeis: Papeis, papel: Papel = None) -> None:
    """Define os papeis de um usuario: os de --com-papel, e so eles."""
    actor = acting(papel, allowed=ADMIN)
    users = store()
    try:
        user = guarded(lambda: users.set_roles(nome, papeis, por=actor.usuario))
    finally:
        users.close()
    typer.echo(f"Usuario {user.usuario}: papeis {', '.join(user.papeis)}.")


@usuario.command("redefinir-senha")
def usuario_redefinir_senha(nome: Nome, papel: Papel = None) -> None:
    """Define uma senha inicial nova e encerra as sessoes do usuario. A senha vem de AOPKB_SENHA_NOVA ou e pedida."""
    actor = acting(papel, allowed=ADMIN)
    users = store()
    try:
        guarded(lambda: users.reset_password(nome, ask_new_password("Senha inicial"), por=actor.usuario))
    finally:
        users.close()
    typer.echo(f"Senha de {nome} redefinida. A senha inicial e trocada no proximo acesso.")


@usuario.command("desativar")
def usuario_desativar(nome: Nome, papel: Papel = None) -> None:
    """Desativa um usuario e encerra as sessoes dele. O usuario nao e apagado: a trilha cita o nome dele."""
    actor = acting(papel, allowed=ADMIN)
    users = store()
    try:
        guarded(lambda: users.set_active(nome, False, por=actor.usuario))
    finally:
        users.close()
    typer.echo(f"Usuario {nome} desativado.")


@usuario.command("reativar")
def usuario_reativar(nome: Nome, papel: Papel = None) -> None:
    """Reativa um usuario desativado."""
    actor = acting(papel, allowed=ADMIN)
    users = store()
    try:
        guarded(lambda: users.set_active(nome, True, por=actor.usuario))
    finally:
        users.close()
    typer.echo(f"Usuario {nome} reativado.")


@usuario.command("recuperar")
def usuario_recuperar(nome: Nome) -> None:
    """Redefine a senha sem sessao, quando ninguem de engenharia consegue entrar. So o dono da pasta da estacao roda (D-86)."""
    home = home_dir()
    if not (home / USERS_FILE).exists():
        raise fail(f"a estacao em {home} nao tem usuarios", EXIT_USAGE)
    if (home / USERS_FILE).stat().st_uid != os.getuid():
        raise fail("ato recusado: so o dono da pasta da estacao recupera uma senha", EXIT_REFUSED)
    users = store(home)
    try:
        guarded(lambda: users.reset_password(nome, ask_new_password("Senha inicial"), por="recuperacao local", ato="senha_recuperada"))
    finally:
        users.close()
    typer.echo(f"Senha de {nome} redefinida pela recuperacao local. A senha inicial e trocada no proximo acesso.")


__all__ = ["ROLES", "usuario"]
