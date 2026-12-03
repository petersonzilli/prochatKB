"""The `aopkb` command line (spec cli.md). Translates; holds no business rules."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import typer
import yaml

from aopkb.core import history
from aopkb.core.errors import AopkbError
from aopkb.core.events import Actor
from aopkb.core.ids import parse_ref
from aopkb.station.station import Station
from aopkb.station.values import parse_value

from . import operacao  # noqa: F401  (registers operation commands)
from .common import (
    COMPILE,
    OK,
    USAGE,
    ctx,
    fail,
    guard,
    out_json,
    password,
    select_domain,
    show_time,
    station,
)

app = typer.Typer(no_args_is_help=True, add_completion=False, help="AOPKB: procedimentos operacionais agênticos.")
estacao = typer.Typer(no_args_is_help=True, help="Estação: conferência, backup e restauração.")
gateway = typer.Typer(no_args_is_help=True, help="Serviço do gateway.")
usuario = typer.Typer(no_args_is_help=True, help="Usuários da estação.")
aop = typer.Typer(no_args_is_help=True, help="Autoria e publicação de AOPs.")
teste = typer.Typer(no_args_is_help=True, help="Casos de regressão.")
catalogo = typer.Typer(no_args_is_help=True, help="Catálogos.")
integracao = typer.Typer(no_args_is_help=True, help="Integrações.")
modelo = typer.Typer(no_args_is_help=True, help="Recursos de modelo.")
segredo = typer.Typer(no_args_is_help=True, help="Segredos do domínio ativo.")
navegador = typer.Typer(no_args_is_help=True, help="Perfil de navegador do domínio ativo.")
controlado = typer.Typer(no_args_is_help=True, help="Modo controlado.")
skill = typer.Typer(no_args_is_help=True, help="Habilidades de código.")
for name, sub in (("estacao", estacao), ("gateway", gateway), ("usuario", usuario), ("aop", aop), ("teste", teste),
                  ("catalogo", catalogo), ("integracao", integracao), ("modelo", modelo), ("segredo", segredo),
                  ("controlado", controlado), ("skill", skill), ("navegador", navegador)):
    app.add_typer(sub, name=name)
operacao.register(app)
from . import agencia  # noqa: E402

agencia.register(app)
from . import conversa  # noqa: E402

conversa.register(app)

PAPEL = typer.Option(None, "--papel", help="Papel ativo entre os papéis do usuário.")
JSON = typer.Option(False, "--json", help="Saída em JSON.")


@app.callback()
def active_domain(context: typer.Context, dominio: str | None = typer.Option(None, "--dominio", help="Domínio ativo do comando.")) -> None:
    context.with_resource(select_domain(dominio))


@app.command()
@guard
def cockpit(porta: int = typer.Option(8766, "--porta", min=1024, max=65535)) -> None:
    """Abre o servidor local do Cockpit."""
    import uvicorn

    from aopkb.cli.common import require_station
    from aopkb.cockpit.app import create_app

    st = station()
    require_station(st)
    typer.echo(f"Cockpit em http://127.0.0.1:{porta}")
    uvicorn.run(create_app(lambda: Station(st.home)), host="127.0.0.1", port=porta, log_level="warning")


# ======================================================================================
# station
# ======================================================================================
@app.command()
@guard
def iniciar(primeiro_usuario: str = typer.Option(None, "--primeiro-usuario")) -> None:
    """Cria a estação a partir da semente."""
    from aopkb.station.lifecycle import iniciar as do

    st = station()
    pwd = None
    if primeiro_usuario and (not (st.home / "usuarios.sqlite").exists() or st.users.count() == 0):
        pwd = password("AOPKB_SENHA_NOVA", f"Senha de {primeiro_usuario}: ", confirm=True)
    out = do(st, primeiro_usuario, pwd)
    typer.echo(f"Estação em {out['estacao']}")
    for c in out["criado"]:
        typer.echo(f"  criado: {c}")
    if out.get("primeiro_usuario"):
        typer.echo(f"  primeiro usuário: {out['primeiro_usuario']['usuario']} ({', '.join(out['primeiro_usuario']['papeis'])})")


@app.command()
@guard
def estado(papel: str = PAPEL, json_: bool = JSON) -> None:
    """Resumo da estação."""
    from aopkb.station.lifecycle import estado as do

    c = ctx(papel)
    out = do(c.st, access=c.access)
    if json_:
        return out_json(out)
    typer.echo(f"Estação {out['estacao']}")
    typer.echo(f"AOPs publicadas: {len(out['aops_publicadas'])}")
    for a in out["aops_publicadas"]:
        typer.echo(f"  {a}")
    typer.echo(f"Execuções: {out['execucoes']} · aguardando: {len(out['aguardando'])}")
    for w in out["aguardando"]:
        typer.echo(f"  {w['execucao']} {w['chamada']} · {w['quem']} · {w['motivo']}")
    typer.echo(f"Propostas abertas: {len(out['propostas_abertas'])}")
    for p in out["propostas_abertas"]:
        typer.echo(f"  {p['proposta']} · {p['estado']} · {p['aop']}")
    typer.echo(f"Custódia: {len(out['custodia'])} registro(s)")
    for k in out["custodia"]:
        typer.echo(f"  {k['type']} · {show_time(k['at'])} · {k['data'].get('arquivo')}")


@estacao.command("nova")
@guard
def estacao_nova(pasta: Path, primeiro_usuario: str = typer.Option("eng", "--primeiro-usuario")) -> None:
    """Cria uma estação limpa e mínima numa pasta nova ou vazia: catálogos, habilidades e um usuário de engenharia."""
    from aopkb.station.lifecycle import nova as do

    folder = pasta.expanduser().resolve()
    pwd = password("AOPKB_SENHA_NOVA", f"Senha de {primeiro_usuario}: ", confirm=True)
    out = do(folder, primeiro_usuario, pwd)
    typer.echo(f"Estação mínima em {out['estacao']}")
    for c in out["criado"]:
        typer.echo(f"  criado: {c}")
    typer.echo(f"  primeiro usuário: {primeiro_usuario} (engenharia)")
    typer.echo(f"Para usá-la: export AOPKB_HOME={folder}")


@estacao.command("demo")
@guard
def estacao_demo(pasta: Path, publicar: bool = typer.Option(False, "--publicar", help="Publica todas as AOPs da semente."),
                 copiar_segredos: bool = typer.Option(False, "--copiar-segredos")) -> None:
    """Cria uma estação limpa pronta para as demonstrações: semente, usuários do roteiro e, com --publicar, as AOPs."""
    from aopkb.station.lifecycle import demo as do

    source = None
    if copiar_segredos:
        c = ctx(roles=("engenharia",), act="copiar segredos", station_wide=True)
        source = c.st
    folder = pasta.expanduser().resolve()
    pwd = password("AOPKB_SENHA_NOVA", "Senha dos usuários da demonstração: ", confirm=True)
    out = do(folder, pwd, publish=publicar, secrets_from=source)
    typer.echo(f"Estação de demonstração em {out['estacao']}")
    typer.echo("  usuários: " + ", ".join(f"{u['usuario']} ({', '.join(u['papeis'])})" for u in out["usuarios"]))
    for p in out["publicadas"]:
        typer.echo(f"  publicada: {p}")
    typer.echo(f"Para usá-la: export AOPKB_HOME={folder}")


@estacao.command("conferir")
@guard
def estacao_conferir(papel: str = PAPEL, json_: bool = JSON) -> None:
    """Confere o que a estação precisa."""
    from aopkb.station.lifecycle import conferir

    c = ctx(papel, act="conferir estação", station_wide=True)
    checks = conferir(c.st)
    if json_:
        out_json(checks)
    else:
        for k in checks:
            typer.echo(f"{k['estado']:7s} {k['item']}" + (f" · {k['detalhe']}" if k["detalhe"] else ""))
    if any(k["estado"] != "pronto" for k in checks):
        raise typer.Exit(USAGE)


@estacao.command("backup")
@guard
def estacao_backup(destino: Path = typer.Option(..., "--destino"), sem_segredos: bool = typer.Option(False, "--sem-segredos"),
                   papel: str = PAPEL) -> None:
    """Backup da estação, fora dela."""
    from aopkb.station.backup import backup

    c = ctx(papel, roles=("operador", "engenharia"), act="backup", station_wide=True)
    phrase = None if sem_segredos or not c.st.secrets_file.exists() else password("AOPKB_FRASE_SENHA", "Frase-senha dos segredos: ")
    out = backup(c.st, destino.expanduser(), user=c.actor.user or "", secrets=not sem_segredos, passphrase=phrase)  # type: ignore[union-attr]
    typer.echo(f"Backup gravado: {out}")


@estacao.command("restaurar")
@guard
def estacao_restaurar(arquivo: Path, sem_segredos: bool = typer.Option(False, "--sem-segredos")) -> None:
    """Restaura um backup numa estação vazia."""
    from aopkb.station.backup import restore

    st = station()
    user = os.environ.get("AOPKB_USUARIO") or typer.prompt("Usuário do backup")
    pwd = password("AOPKB_SENHA", "Senha: ")
    phrase = None if sem_segredos else os.environ.get("AOPKB_FRASE_SENHA")
    info = restore(arquivo.expanduser(), st.home, username=user, password=pwd, secrets=not sem_segredos, passphrase=phrase)
    typer.echo(f"Restaurado em {st.home} · verificações: {info['verificacoes']} · segredos: {'sim' if info['segredos'] else 'não'}")


@gateway.command("iniciar")
@guard
def gateway_iniciar(papel: str = PAPEL) -> None:
    from aopkb.gateway.server import ensure

    c = ctx(papel, roles=("engenharia",), act="gateway", station_wide=True)
    typer.echo(f"Gateway no ar em {ensure(c.st.home)}")


@gateway.command("parar")
@guard
def gateway_parar(papel: str = PAPEL) -> None:
    from aopkb.gateway.server import stop

    c = ctx(papel, roles=("engenharia",), act="gateway", station_wide=True)
    typer.echo("Gateway parado" if stop(c.st.home) else "Gateway não estava no ar")


@gateway.command("estado")
@guard
def gateway_estado(papel: str = PAPEL) -> None:
    from aopkb.gateway.server import state

    c = ctx(papel)
    info = state(c.st.home)
    typer.echo(f"Gateway {'no ar' if info and info.get('no_ar') else 'fora do ar'}" +
               (f" · porta {info['porta']} · PID {info['pid']}" if info else ""))


# ======================================================================================
# users and session
# ======================================================================================
@app.command()
@guard
def entrar(usuario_: str = typer.Argument(None, metavar="USUARIO")) -> None:
    """Abre a sessão da linha de comando."""
    st = station()
    from aopkb.cli.common import require_station, session_file

    require_station(st)
    name = usuario_ or os.environ.get("AOPKB_USUARIO") or typer.prompt("Usuário")
    pwd = password("AOPKB_SENHA", "Senha: ")
    user = st.users.authenticate(name, pwd, allow_must_change=True)
    if user.must_change:
        new = password("AOPKB_SENHA_NOVA", "Senha nova: ", confirm=True)
        st.users.change_password(name, pwd, new)
    token = st.users.open_session(name, "cli")
    session_file(st).write_text(json.dumps({"token": token}))
    os.chmod(session_file(st), 0o600)
    typer.echo(f"Sessão aberta: {name} ({', '.join(user.roles)})")


@app.command()
@guard
def sair() -> None:
    """Encerra a sessão."""
    st = station()
    from aopkb.cli.common import session_file

    path = session_file(st)
    if path.exists():
        st.users.end_session(json.loads(path.read_text())["token"])
        path.unlink()
    typer.echo("Sessão encerrada")


@app.command()
@guard
def quem() -> None:
    """Usuário, papéis e validade da sessão."""
    st = station()
    from aopkb.cli.common import session_file

    path = session_file(st)
    token = json.loads(path.read_text())["token"] if path.exists() else None
    user = st.users.session(token) if token else None
    if user is None:
        fail("sem sessão aberta", USAGE)
    assert user is not None and token
    exp = st.users.session_expiry(token)
    typer.echo(f"{user.username} ({user.display_name}) · papéis: {', '.join(user.roles)} · sessão até "
               f"{show_time(exp.isoformat()) if exp else '-'}")


@app.command()
@guard
def senha() -> None:
    """Troca a própria senha."""
    st = station()
    from aopkb.cli.common import session_file

    path = session_file(st)
    user = st.users.session(json.loads(path.read_text())["token"]) if path.exists() else None
    if user is None:
        fail("sem sessão aberta", USAGE)
    assert user is not None
    old = password("AOPKB_SENHA", "Senha atual: ")
    new = password("AOPKB_SENHA_NOVA", "Senha nova: ", confirm=True)
    st.users.change_password(user.username, old, new)
    typer.echo("Senha trocada")


@usuario.command("listar")
@guard
def usuario_listar(papel: str = PAPEL, json_: bool = JSON) -> None:
    c = ctx(papel)
    users = c.st.users.list()
    if json_:
        return out_json([u.__dict__ for u in users])
    for u in users:
        typer.echo(f"{u.username:10s} {'ativo' if u.active else 'inativo':8s} {', '.join(u.grants)}")


@usuario.command("ver")
@guard
def usuario_ver(nome: str, papel: str = PAPEL) -> None:
    c = ctx(papel)
    u = c.st.users.get(nome)
    if u is None:
        fail(f"usuário desconhecido: {nome}")
    assert u is not None
    typer.echo(f"{u.username} · {u.display_name} · {'ativo' if u.active else 'inativo'} · papéis: {', '.join(u.grants)}")
    for h in c.st.users.history(nome):
        typer.echo(f"  {show_time(h['at'])} · {h['action']} · por {h['actor']} · {h['data'] or ''}")


def _check_grant_domains(st: Station, grants: list[str]) -> None:
    domains = {grant.partition("@")[2] for grant in grants if "@" in grant}
    if domains and (unknown := domains - st.catalog().domains.keys()):
        fail(f"domínios desconhecidos: {', '.join(sorted(unknown))}")


@usuario.command("criar")
@guard
def usuario_criar(nome: str, com_papel: list[str] = typer.Option(..., "--com-papel", help="Concessão de papel, por exemplo operador@transacional."),
                  nome_exibicao: str = typer.Option(None, "--nome"),
                  papel: str = PAPEL) -> None:
    c = ctx(papel, roles=("engenharia",), act="criar usuário", station_wide=True)
    _check_grant_domains(c.st, com_papel)
    pwd = password("AOPKB_SENHA_NOVA", f"Senha inicial de {nome}: ", confirm=True)
    c.st.users.create(nome, com_papel, pwd, by=c.actor.user or "", display_name=nome_exibicao)  # type: ignore[union-attr]
    typer.echo(f"Usuário criado: {nome} ({', '.join(com_papel)}); troca a senha no primeiro acesso")


@usuario.command("papeis")
@guard
def usuario_papeis(nome: str, com_papel: list[str] = typer.Option(..., "--com-papel", help="Concessão de papel, por exemplo operador@transacional."),
                   papel: str = PAPEL) -> None:
    c = ctx(papel, roles=("engenharia",), act="papéis de usuário", station_wide=True)
    _check_grant_domains(c.st, com_papel)
    c.st.users.set_roles(nome, com_papel, by=c.actor.user or "")  # type: ignore[union-attr]
    typer.echo(f"Papéis de {nome}: {', '.join(com_papel)}")


@usuario.command("redefinir-senha")
@guard
def usuario_redefinir(nome: str, papel: str = PAPEL) -> None:
    c = ctx(papel, roles=("engenharia",), act="redefinir senha", station_wide=True)
    pwd = password("AOPKB_SENHA_NOVA", f"Senha inicial de {nome}: ", confirm=True)
    c.st.users.reset_password(nome, pwd, by=c.actor.user or "")  # type: ignore[union-attr]
    typer.echo(f"Senha de {nome} redefinida; troca no primeiro acesso")


@usuario.command("desativar")
@guard
def usuario_desativar(nome: str, papel: str = PAPEL) -> None:
    c = ctx(papel, roles=("engenharia",), act="desativar usuário", station_wide=True)
    c.st.users.set_active(nome, False, by=c.actor.user or "")  # type: ignore[union-attr]
    typer.echo(f"{nome} desativado")


@usuario.command("reativar")
@guard
def usuario_reativar(nome: str, papel: str = PAPEL) -> None:
    c = ctx(papel, roles=("engenharia",), act="reativar usuário", station_wide=True)
    c.st.users.set_active(nome, True, by=c.actor.user or "")  # type: ignore[union-attr]
    typer.echo(f"{nome} reativado")


@usuario.command("recuperar")
@guard
def usuario_recuperar(nome: str) -> None:
    """Sem sessão, pelo dono da pasta da estação: redefine a senha de engenharia."""
    st = station()
    if st.home.stat().st_uid != os.getuid():
        fail("só o dono da pasta da estação recupera o acesso", 3)
    pwd = password("AOPKB_SENHA_NOVA", f"Senha nova de {nome}: ", confirm=True)
    st.users.recover(nome, pwd, by=f"dono da pasta ({os.getlogin() if hasattr(os, 'getlogin') else 'local'})")
    typer.echo(f"{nome} recuperado; troca a senha no próximo acesso")


# ======================================================================================
# authoring
# ======================================================================================
def _studio(c: Any) -> Any:
    from aopkb.studio.studio import Studio
    return Studio(c.st)


def _print_compile(res: Any) -> None:
    for p in res.errors:
        typer.echo(p.render(), err=True)
        typer.echo("", err=True)
    for p in res.findings:
        typer.echo("achado (nega a extensão): " + p.render())
        typer.echo("")
    if res.blueprint is not None:
        bp = res.blueprint
        sig = bp.signature
        typer.echo(f"{bp.ref} compila · FNF-{sig['fnf']} · extensões {'+'.join(sig['extensions']) or 'nenhuma'} · "
                   f"IA {sig['ai_level']}" + (f" · agência emergente até {sig['emergent_ai_level']}" if sig.get("emergent_ai_level") else ""))
        lc = bp.limits_computed
        typer.echo(f"  pior caso: {lc.get('machine_time')} de máquina · {lc.get('human_wait')} de espera · "
                   f"{lc.get('model_calls')} chamadas de modelo (tetos: {bp.limits_declared})")


@aop.command("rascunhar")
@guard
def aop_rascunhar(instrucoes: Path = typer.Option(..., "--instrucoes"), dominio: str = typer.Option(..., "--dominio"),
                  nome: str = typer.Option(..., "--nome"), resposta: list[str] = typer.Option([], "--resposta"),
                  modo: str = typer.Option("ao_vivo", "--modo"), papel: str = PAPEL) -> None:
    """Rascunho a partir de instruções em linguagem natural."""
    c = ctx(papel, roles=("arquiteto",), act="rascunhar")
    out = asyncio.run(_studio(c).draft_from_instructions(instrucoes.read_text(encoding="utf-8"), dominio, nome, resposta,
                                                          c.actor, mode=modo))
    if out["perguntas"]:
        typer.echo("O assistente precisa de respostas antes de escrever (use --resposta, na ordem):")
        for i, q in enumerate(out["perguntas"], 1):
            typer.echo(f"  {i}. {q}")
        raise typer.Exit(4)
    typer.echo(f"Rascunho salvo: {out['rascunho']}")
    if not out["compila"]:
        typer.echo(out["erros"], err=True)
        raise typer.Exit(COMPILE)


@aop.command("abrir")
@guard
def aop_abrir(ref: str, nova_versao: bool = typer.Option(False, "--nova-versao"), papel: str = PAPEL) -> None:
    """Gera o Português Estruturado de uma versão publicada em rascunhos/."""
    c = ctx(papel)
    path = _studio(c).open_version(ref, new_version=nova_versao)
    typer.echo(f"Rascunho: {path}")


@aop.command("compilar")
@guard
def aop_compilar(rascunho: str, papel: str = PAPEL) -> None:
    c = ctx(papel)
    res = _studio(c).compile(rascunho)
    _print_compile(res)
    if res.blueprint is None:
        raise typer.Exit(COMPILE)


@aop.command("comparar")
@guard
def aop_comparar(rascunho: str, papel: str = PAPEL) -> None:
    c = ctx(papel)
    out = _studio(c).compare(rascunho)
    if out["diff"]:
        typer.echo(out["diff"])
    typer.echo(f"Comparado com {out['origem'] or 'nada'}:")
    for line in out["resumo"]:
        typer.echo(f"  {line}")


@aop.command("testar")
@guard
def aop_testar(rascunho: str, entrada: list[str] = typer.Option([], "--entrada"), caso: str = typer.Option(None, "--caso"),
               papel: str = PAPEL) -> None:
    """Execução de teste do candidato (nunca conta como caso)."""
    c = ctx(papel)
    vocab = c.st.catalog().vocab
    inputs = _inputs(entrada, None, vocab)
    rep = asyncio.run(_studio(c).test(rascunho, inputs, c.actor, case=caso, access=c.access))
    from .operacao import print_report
    print_report(c.st, rep)


def _inputs(entrada: list[str], entradas: Path | None, vocab: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if entradas:
        data = yaml.safe_load(entradas.read_text(encoding="utf-8"))
        out.update(data or {})
    for item in entrada:
        if "=" not in item:
            fail(f"entrada fora do formato campo=valor: {item}")
        k, v = item.split("=", 1)
        out[k] = parse_value(k, v, vocab, Path.cwd())
    return out


@aop.command("publicar")
@guard
def aop_publicar(rascunho: str, proposta: list[str] = typer.Option([], "--proposta"),
                 abrir_dependentes: bool = typer.Option(False, "--abrir-dependentes"), papel: str = PAPEL,
                 dominio: str | None = typer.Option(None, "--dominio", help="Domínio ativo. Por padrão, o dono da AOP.")) -> None:
    c = ctx(papel, roles=("arquiteto",), act="publicar AOP")
    assert c.actor is not None
    if dominio is not None and c.actor.domain not in (None, dominio):
        fail("informe o mesmo domínio nas duas opções --dominio")
    c.actor.domain = dominio or c.actor.domain
    res = asyncio.run(_studio(c).publish(rascunho, c.actor, proposals=proposta, open_dependents=abrir_dependentes))
    bp = res.blueprint
    typer.echo(f"Publicada {bp.ref} · commit {res.commit[:10]} · FNF-{bp.signature['fnf']} "
               f"+{'+'.join(bp.signature['extensions'])} · IA {bp.signature['ai_level']}")
    if res.compatible is not None:
        typer.echo("  compatível com a versão anterior" if res.compatible else "  incompatível: " + "; ".join(res.incompatibility))
    for case in res.cases:
        typer.echo(f"  caso {case.case}: {case.detail}")
    for h in res.homologations:
        typer.echo(f"  homologação: {h['chamador']} → {h['chamada']}.v{h['resolvida']}: {'ok' if h['ok'] else 'falhou'}"
                   + (f" ({h.get('detalhe')})" if h.get("detalhe") else ""))
    for d in res.dependents_opened:
        typer.echo(f"  rascunho de dependente: {d}")
    if proposta:
        typer.echo(f"  propostas servidas: {', '.join(proposta)}")


@aop.command("distinto")
@guard
def aop_distinto(codigo: str, justificativa: str = typer.Option(..., "--justificativa"), papel: str = PAPEL) -> None:
    c = ctx(papel, roles=("arquiteto",), act="declarar par distinto")
    _studio(c).distinct(codigo, justificativa, c.actor)
    typer.echo(f"Fragmento {codigo} declarado distinto")


@aop.command("listar")
@guard
def aop_listar(papel: str = PAPEL, json_: bool = JSON) -> None:
    c = ctx(papel)
    rows = c.st.registry.rows()
    if json_:
        return out_json([{k: r[k] for k in ("aop", "version", "commit_ref", "signature", "shared")} for r in rows])
    for r in rows:
        sig = json.loads(r["signature"])
        typer.echo(f"{r['aop']}.v{r['version']:<3} FNF-{sig['fnf']} +{'+'.join(sig['extensions'])} IA {sig['ai_level']} "
                   f"{'compartilhada ' if r['shared'] else ''}commit {r['commit_ref'][:10]} · {r['publisher']} · {show_time(r['at'])}")


@aop.command("ver")
@guard
def aop_ver(ref: str, blueprint: bool = typer.Option(False, "--blueprint"), papel: str = PAPEL) -> None:
    c = ctx(papel)
    r = parse_ref(ref)
    row = c.st.registry.row(r.aop, r.version)
    if row is None:
        fail(f"versão não publicada: {ref}")
    assert row is not None
    typer.echo(row["blueprint"] if blueprint else row["text"])


@aop.command("dependentes")
@guard
def aop_dependentes(ref: str, papel: str = PAPEL) -> None:
    c = ctx(papel)
    r = parse_ref(ref)
    deps = c.st.registry.dependents(r.aop, r.version)
    if not deps:
        typer.echo("Nenhum chamador")
    for d in deps:
        typer.echo(f"{'  ' * (d['depth'] - 1)}{d['aop']}.v{d['version']} · {d['mode']} ({d['calls']})"
                   + (" · direto" if d["direct"] else " · transitivo"))


@aop.command("homologacoes")
@guard
def aop_homologacoes(aop_id: str = typer.Argument(..., metavar="AOP"), papel: str = PAPEL) -> None:
    c = ctx(papel)
    rows = c.st.registry.homologations(aop_id)
    if not rows:
        typer.echo("Nenhuma homologação")
    for h in rows:
        typer.echo(f"{h['caller']}.v{h['caller_version']} → {h['callee']}.v{h['resolved']} · {'ok' if h['ok'] else 'falhou'} · "
                   f"casos: {', '.join(json.loads(h['cases'])) or 'nenhum'} · {h['detail']} · {show_time(h['at'])}")


@aop.command("maturidade")
@guard
def aop_maturidade(papel: str = PAPEL, json_: bool = JSON) -> None:
    c = ctx(papel)
    card = c.st.registry.maturity()
    if json_:
        return out_json(card)
    typer.echo("Cartão de maturidade")
    for a in card["aops"]:
        typer.echo(f"  {a['aop']}.v{a['versao']}: FNF-{a['fnf']} +{'+'.join(a['extensoes'])} IA {a['ia']}"
                   + (f" · emergente {a['ia_emergente']}" if a["ia_emergente"] else "")
                   + (f" · chama {', '.join(a['chamadas'])}" if a["chamadas"] else "") + f" · {a['commit']}")
    typer.echo(f"Por FNF: {card['por_fnf']} · extensões: {card['por_extensao']} · IA: {card['por_ia']} · agência: {card['emergente']}")
    for s in card["compartilhadas"]:
        typer.echo(f"  compartilhada {s['aop']} · chamadores: {', '.join(s['chamadores']) or 'nenhum'}")


@app.command()
@guard
def impacto(alvo: str, papel: str = PAPEL) -> None:
    """Impacto de um campo, tipo, integração, skill, guardrail, fonte ou recurso (tipo:nome)."""
    c = ctx(papel)
    kind, _, name = alvo.partition(":")
    out = c.st.registry.impact(kind, name, c.st.catalog())
    typer.echo(f"Impacto de {alvo}:")
    for a in out["aops"]:
        typer.echo(f"  AOP {a}")
    for i in out["integracoes"]:
        typer.echo(f"  integração {i}")


@teste.command("listar")
@guard
def teste_listar(aop_id: str = typer.Argument(..., metavar="AOP"), papel: str = PAPEL) -> None:
    c = ctx(papel)
    for path, case in _studio(c).cases(aop_id):
        typer.echo(f"{case.get('caso')} · {path.relative_to(c.st.base)}")


@teste.command("ver")
@guard
def teste_ver(aop_id: str = typer.Argument(..., metavar="AOP"), papel: str = PAPEL) -> None:
    c = ctx(papel)
    for path, _ in _studio(c).cases(aop_id):
        typer.echo(f"# {path.relative_to(c.st.base)}\n{path.read_text(encoding='utf-8')}")


@teste.command("rodar")
@guard
def teste_rodar(aop_id: str = typer.Argument(..., metavar="AOP"), papel: str = PAPEL) -> None:
    from aopkb.studio.studio import CandidateSource

    c = ctx(papel)
    v = c.st.registry.latest(aop_id)
    bp = c.st.registry.get(aop_id, v) if v else None
    if bp is None:
        fail(f"AOP não publicada: {aop_id}")
    assert bp is not None
    actor = c.access.acting_in(bp.domain, "rodar testes da AOP")
    results = asyncio.run(_studio(c).run_cases(bp, CandidateSource(c.st.registry, c.st.trail), actor))
    for r in results:
        typer.echo(f"{'ok   ' if r.ok else 'FALHA'} {r.case}: {r.detail}" + (f" ({r.run_id})" if r.run_id else ""))
    if any(not r.ok for r in results):
        raise typer.Exit(USAGE)


# ======================================================================================
# catalogs, integrations, models, secrets, skills
# ======================================================================================
@catalogo.command("validar")
@guard
def catalogo_validar(papel: str = PAPEL) -> None:
    from aopkb.catalog.loader import validate

    c = ctx(papel)
    problems = validate(c.st.catalog(), functions_in_code=c.st.functions.names(), skill_exists=c.st.skills.exists)
    for p in problems:
        typer.echo(f"- {p}", err=True)
    if problems:
        raise typer.Exit(USAGE)
    typer.echo("Catálogos válidos")


@catalogo.command("publicar")
@guard
def catalogo_publicar(mensagem: str = typer.Option(..., "--mensagem"), proposta: list[str] = typer.Option([], "--proposta"),
                      papel: str = PAPEL) -> None:
    """Publica os arquivos de catálogo que o papel ativo possui, depois da validação e da regressão de impacto."""
    c = ctx(papel)
    result = asyncio.run(_studio(c).publish_catalog(mensagem, c.actor, proposals=proposta))
    typer.echo(f"Publicado: {', '.join(result.files)} · commit {result.commit[:10]}")
    if result.other_files:
        typer.echo(f"  não publicados (outro dono): {', '.join(result.other_files)}")



@integracao.command("testar")
@guard
def integracao_testar(nome: str, entrada: list[str] = typer.Option([], "--entrada"), modo: str = typer.Option("controlado", "--modo"),
                      instrucao: str = typer.Option(None, "--instrucao"), papel: str = PAPEL) -> None:
    """Executa uma integração fora de qualquer execução; nada vai para a trilha."""
    from aopkb.core.ports import ActionRequest

    c = ctx(papel, roles=("engenharia",), act="testar integração")
    cat = c.st.catalog()
    spec = cat.integrations.get(nome)
    if spec is None:
        fail(f"integração desconhecida: {nome}")
    assert spec is not None
    actor = c.access.engineering("testar integração", spec.domain)
    inputs = _inputs(entrada, None, cat.vocab)
    from aopkb.core.durations import to_seconds
    req = ActionRequest(integration=spec, inputs=inputs, timeout=float(to_seconds(spec.prazo)),
                        idempotency_key=f"teste:{nome}:{time.time()}", data_mode=modo, actor=actor,
                        instruction=instrucao, scope=[spec.recurso],
                        output_schema={k: str(v) for k, v in spec.saidas.items()})
    obs = asyncio.run(c.st.ports()[spec.via].invoke(req))
    typer.echo(f"{obs.result}" + (f" · {obs.reason}" if obs.reason else ""))
    if obs.output is not None:
        out_json(obs.output)


@modelo.command("listar")
@guard
def modelo_listar(papel: str = PAPEL) -> None:
    c = ctx(papel)
    cat = c.st.catalog()
    for name, m in cat.models.items():
        typer.echo(f"{name}: agente {m.agente} · modelo {m.modelo or 'padrão do agente'} · classes: {', '.join(m.classes)}")
    typer.echo(f"por integração: {cat.model_by_integration} · controlado: {cat.model_controlled}")


@modelo.command("testar")
@guard
def modelo_testar(recurso: str, papel: str = PAPEL) -> None:
    from aopkb.core.contracts import IntegrationSpec
    from aopkb.core.ports import ActionRequest
    from aopkb.core.types import parse_type

    c = ctx(papel, roles=("engenharia",), act="testar modelo", station_wide=True)
    cat = c.st.catalog()
    m = cat.models.get(recurso)
    if m is None:
        fail(f"recurso de modelo desconhecido: {recurso}")
    port = c.st.model_port()
    spec = IntegrationSpec(name="modelo.teste", via="modelo", efeito="model", acesso="leitura", recurso="modelo",
                           saidas={"resposta": parse_type("Texto")})
    req = ActionRequest(integration=spec, inputs={"pergunta": "Responda 'ok'."}, timeout=60, idempotency_key="teste",
                        data_mode="ao_vivo", actor=c.actor, instruction="Responda {\"resposta\": \"ok\"}.",  # type: ignore[arg-type]
                        output_schema={"resposta": "Texto"})
    obs = asyncio.run(port.ask(m, req))  # type: ignore[arg-type]
    typer.echo(f"{recurso}: {obs.result}" + (f" · {obs.reason}" if obs.reason else f" · {obs.output}"))


@segredo.command("definir")
@guard
def segredo_definir(nome: str, conta: str = typer.Option(None, "--conta"), papel: str = PAPEL) -> None:
    c = ctx(papel, roles=("engenharia",), act="definir segredo")
    owner = c.access.actor.domain
    if owner is None and "engenharia" in c.access.user.grants:
        owner = c.st.credentials().owner(nome, None)
    actor = c.access.engineering("definir segredo", owner)
    value = password("AOPKB_SEGREDO_SENHA", f"Valor do segredo {nome}: ")
    c.st.set_secret(nome, value, conta, domain=actor.domain)
    typer.echo(f"Segredo {nome} definido" + (f" para {conta}" if conta else ""))


@segredo.command("listar")
@guard
def segredo_listar(papel: str = PAPEL) -> None:
    c = ctx(papel, roles=("engenharia",), act="listar segredos")
    actor = c.access.engineering("listar segredos")
    for name, secret in c.st.secrets(actor.domain or "comum").items():
        typer.echo(f"{name}" + (f" · conta {secret['conta']}" if secret.get("conta") else ""))


@navegador.command("perfil")
@guard
def navegador_perfil(papel: str = PAPEL) -> None:
    c = ctx(papel, roles=("engenharia",), act="consultar perfil de navegador")
    actor = c.access.engineering("consultar perfil de navegador")
    driver = c.st.browser_driver(actor.domain or "comum")
    state = "em uso" if driver.running() else "parado" if driver.profile.is_dir() else "a criar"
    typer.echo(f"{actor.domain} · {state} · {driver.profile}")


@navegador.command("parar")
@guard
def navegador_parar(papel: str = PAPEL) -> None:
    c = ctx(papel, roles=("engenharia",), act="parar navegador")
    actor = c.access.engineering("parar navegador")
    c.st.browser_driver(actor.domain or "comum").stop()
    typer.echo(f"Navegador de {actor.domain} parado")


@controlado.command("falha")
@guard
def controlado_falha(recurso: str, ligar: bool = typer.Option(False, "--ligar"), desligar: bool = typer.Option(False, "--desligar"),
                     papel: str = PAPEL) -> None:
    import httpx

    c = ctx(papel, roles=("engenharia",), act="chave de falha", station_wide=True)
    if ligar == desligar:
        fail("use --ligar ou --desligar")
    url = c.st.gateway_url()
    with httpx.Client(transport=None) as client:
        r = client.post(f"{url}/v1/controlado/falha", json={"nome": recurso, "ligar": ligar})
    typer.echo(f"Falhas ligadas: {', '.join(k for k, v in r.json()['falhas'].items() if v) or 'nenhuma'}")


@controlado.command("relogio")
@guard
def controlado_relogio(definir: str = typer.Option(None, "--definir", help="Instante ISO 8601, como 2026-12-02T22:10-03:00."),
                       papel: str = PAPEL) -> None:
    """Fixa (ou, sem --definir, devolve ao dos dados) o relógio do modo controlado."""
    import httpx

    c = ctx(papel, roles=("engenharia", "operador"), act="relógio do modo controlado", station_wide=True)
    with httpx.Client(transport=None) as client:
        r = client.post(f"{c.st.gateway_url()}/v1/controlado/relogio", json={"agora": definir})
    typer.echo(f"Relógio controlado: {r.json()['relogio']}" + (" (fixado)" if definir else ""))


@controlado.command("codigo")
@guard
def controlado_codigo(cliente: str = typer.Option(..., "--cliente"), papel: str = PAPEL) -> None:
    """O último código de confirmação forte enviado ao app simulado do cliente, no modo controlado."""
    import httpx

    c = ctx(papel)
    with httpx.Client(transport=None) as client:
        r = client.get(f"{c.st.gateway_url()}/v1/controlado/codigo", params={"cliente": cliente})
    if r.status_code != 200:
        fail(r.json().get("motivo", "sem código"))
    typer.echo(r.json()["codigo"])


@skill.command("listar")
@guard
def skill_listar(papel: str = PAPEL) -> None:
    c = ctx(papel)
    for v in c.st.skills.versions():
        if c.access.in_domain(v.partition("/")[0]):
            typer.echo(v)


@skill.command("ver")
@guard
def skill_ver(ref: str, papel: str = PAPEL) -> None:
    c = ctx(papel)
    c.access.acting_in(ref.partition("/")[0], "consultar habilidade")
    if "@" not in ref:
        ref = [v for v in c.st.skills.versions() if v.startswith(ref + "@")][-1]
    typer.echo(yaml.safe_dump(c.st.skills.manifest(ref), allow_unicode=True))
    for f in c.st.skills.files(ref):
        typer.echo(f"  {f}")


@skill.command("testar")
@guard
def skill_testar(ref: str, entrada: list[str] = typer.Option([], "--entrada"), papel: str = PAPEL) -> None:
    c = ctx(papel)
    domain = ref.partition("/")[0]
    if c.access.actor.role == "engenharia":
        c.access.engineering("testar habilidade", domain)
    else:
        c.access.acting_in(domain, "testar habilidade")
    if "@" not in ref:
        ref = [v for v in c.st.skills.versions() if v.startswith(ref + "@")][-1]
    if entrada:
        inputs = {k: v for k, v in (e.split("=", 1) for e in entrada)}
        res = asyncio.run(c.st.sandbox.run(ref, inputs))
        typer.echo(f"{'ok' if res.ok else 'falha'} · {res.outputs or res.error}")
    else:
        res = asyncio.run(c.st.sandbox.test(ref))
        for t in res.tests:
            typer.echo(f"{'ok   ' if t['ok'] else 'FALHA'} {t['teste']}" + (f" · {t.get('erro')}" if not t["ok"] else ""))
        if res.error:
            typer.echo(res.error, err=True)
    if not res.ok:
        raise typer.Exit(USAGE)


def main() -> None:
    try:
        app()
    except KeyboardInterrupt:
        sys.exit(130)


__all__ = ["Actor", "AopkbError", "OK", "Station", "app", "history", "main"]
