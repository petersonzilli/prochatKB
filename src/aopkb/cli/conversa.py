"""Conversation commands (cli.md §7): the dialogue in the terminal, the attendant, approved answers and
conversation policies."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import typer

from .common import USAGE, ctx, fail, guard, out_json, show_time

PAPEL = typer.Option(None, "--papel", help="Papel ativo entre os papéis do usuário.")
JSON = typer.Option(False, "--json", help="Saída em JSON.")
SEE_ALL = ("operador", "atendente", "auditoria", "canal", "politica")
WAIT_MARKS = ("—", "-", "–", "...")


def _conv(c: Any) -> Any:
    from aopkb.harness.conversation import ConversationalHarness

    return ConversationalHarness(c.st, poll_interval=0.5)


def _mask(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _mask(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask(v) for v in value]
    text = str(value)
    return "***" if any(ch.isdigit() for ch in text) else text


def _say(lines: list[str]) -> None:
    for line in lines:
        typer.echo(f"banco> {line}")


async def _wait(conv: Any, cv: str, timeout: float = 900.0) -> None:
    """Waits while an attendant has the conversation or a task runs in the background, showing what reaches the
    customer."""
    if not (conv.waiting_attendant(cv) or conv.has_background(cv)):
        return
    if conv.waiting_attendant(cv):
        typer.echo("  (aguardando o atendente; Ctrl-C volta ao cliente)")
    end = time.monotonic() + timeout
    try:
        while time.monotonic() < end:
            await asyncio.sleep(0.3)
            if conv.waiting_attendant(cv):
                _say(await conv.pump(cv))
            else:
                _say(await conv.background(cv))
            if not (conv.waiting_attendant(cv) or conv.has_background(cv)):
                return
    except (KeyboardInterrupt, asyncio.CancelledError):
        typer.echo("")


async def _watch(conv: Any, cv: str) -> None:
    """While the customer types, what the background tasks produce reaches the terminal (§15.4)."""
    while True:
        await asyncio.sleep(0.3)
        if conv.has_background(cv):
            lines = await conv.background(cv)
            if lines:
                typer.echo("")
                _say(lines)
                typer.echo("cliente> ", nl=False)


async def _dialogue_async(c: Any, conv: Any, cv: str, turnos: Path | None) -> None:
    if turnos is not None:
        for raw in turnos.read_text(encoding="utf-8").splitlines():
            text = raw.strip()
            if text in WAIT_MARKS or not text:
                await _wait(conv, cv)
                continue
            typer.echo(f"cliente> {text}")
            _say(await conv.turn(cv, text))
            _say(await conv.background(cv))
        await _wait(conv, cv)          # a task still running ends before the command does
        return
    typer.echo("Digite as mensagens do cliente. /sair deixa a conversa aberta; /encerrar a encerra.")
    watcher = asyncio.create_task(_watch(conv, cv))
    try:
        while True:
            try:
                text = (await asyncio.to_thread(input, "cliente> ")).strip()
            except (EOFError, KeyboardInterrupt):
                typer.echo("")
                break
            if not text:
                continue
            if text == "/sair":
                break
            if text == "/encerrar":
                conv.end(cv, c.actor)
                typer.echo(f"{cv} encerrada")
                break
            _say(await conv.turn(cv, text))
            if conv.waiting_attendant(cv):
                await _wait(conv, cv)
    finally:
        watcher.cancel()


def _dialogue(c: Any, conv: Any, cv: str, turnos: Path | None, pump_first: bool = False) -> None:
    """The whole dialogue runs in one event loop, so a task conducted in the background lives across turns."""
    async def main() -> None:
        if pump_first:
            _say(await conv.pump(cv))
        await _dialogue_async(c, conv, cv, turnos)
    asyncio.run(main())


def register(app: typer.Typer) -> None:
    conversa = typer.Typer(no_args_is_help=True, help="Conversas com clientes (harness conversacional).")
    atendimento = typer.Typer(no_args_is_help=True, help="Atendimento humano das conversas.")
    resposta = typer.Typer(no_args_is_help=True, help="Respostas aprovadas.")
    politica = typer.Typer(no_args_is_help=True, help="Políticas de conversa dos canais.")
    app.add_typer(conversa, name="conversa")
    app.add_typer(atendimento, name="atendimento")
    app.add_typer(resposta, name="resposta")
    app.add_typer(politica, name="politica-conversa")

    @conversa.command("iniciar")
    @guard
    def conversa_iniciar(cliente: str = typer.Option(..., "--cliente"), canal: str = typer.Option("chat", "--canal"),
                         turnos: Path = typer.Option(None, "--turnos", help="Um turno do cliente por linha; '—' espera o atendente ou a tarefa em andamento."),
                         modo: str = typer.Option("ao_vivo", "--modo", help="ao_vivo (padrão) ou controlado."),
                         papel: str = PAPEL) -> None:
        """Abre uma conversa como o canal, para a identidade de um cliente, e conduz o diálogo no terminal."""
        c = ctx(papel)
        if modo not in ("ao_vivo", "controlado"):
            fail("modo deve ser ao_vivo ou controlado")
        conv = _conv(c)
        cv = conv.start(cliente, canal, c.actor, mode=modo)
        typer.echo(f"Conversa {cv} · cliente {cliente} · canal {canal} · modo {modo}")
        _dialogue(c, conv, cv, turnos)

    @conversa.command("continuar")
    @guard
    def conversa_continuar(cv: str, turnos: Path = typer.Option(None, "--turnos", help="Um turno do cliente por linha; '—' espera o atendente ou a tarefa em andamento."),
                           papel: str = PAPEL) -> None:
        """Retoma no terminal uma conversa aberta: entrega o que chegou (a resposta de um atendente) e segue o diálogo."""
        c = ctx(papel)
        conv = _conv(c)
        cs = conv.state(cv)
        if cs.status == "encerrada":
            fail(f"{cv} está encerrada")
        typer.echo(f"Conversa {cv} · cliente {cs.customer} · canal {cs.channel} · modo {cs.mode}")
        _dialogue(c, conv, cv, turnos, pump_first=True)

    @conversa.command("listar")
    @guard
    def conversa_listar(com_atendente: bool = typer.Option(False, "--com-atendente"), papel: str = PAPEL, json_: bool = JSON) -> None:
        from aopkb.harness.conversation.state import compute

        c = ctx(papel)
        conv = _conv(c)
        rows = []
        for r in c.st.trail.conversations():
            cs = compute(r["conversation_id"], conv.events(r["conversation_id"]))
            if com_atendente and cs.status != "com_atendente":
                continue
            rows.append({"conversa": r["conversation_id"], "cliente": r["customer"], "canal": r["channel"], "estado": cs.status,
                         "turnos": cs.turns, "instancias": len(cs.instances), "inicio": r["at"]})
        if json_:
            return out_json(rows)
        for x in rows:
            typer.echo(f"{x['conversa']} · {x['cliente']} · {x['canal']} · {x['estado']} · {x['turnos']} turnos · "
                       f"{x['instancias']} instâncias · {show_time(x['inicio'])}")

    @conversa.command("ver")
    @guard
    def conversa_ver(cv: str, papel: str = PAPEL, json_: bool = JSON) -> None:
        """Uma conversa: turnos, atos, instâncias e contexto (mascarados conforme o papel)."""
        c = ctx(papel)
        conv = _conv(c)
        cs = conv.state(cv)
        full = (c.actor.role if c.actor else "") in SEE_ALL
        lines = []
        for e in conv.events(cv):
            d = e.data
            if e.type == "turn_received":
                text = c.st.trail.read_evidence(e.evidence[0]).decode() if e.evidence else ""
                lines.append({"em": e.at, "quem": "cliente", "texto": text if full else _mask(text)})
            elif e.type == "turn_rendered":
                lines.append({"em": e.at, "quem": "banco", "texto": d.get("texto"), "modo": d.get("modo"),
                              "entregue": d.get("entregue")})
            elif e.type == "dialogue_routed":
                cmds = d.get("comandos") or []
                lines.append({"em": e.at, "quem": "roteador", "ato": ", ".join(str(c.get("ato")) for c in cmds),
                              "aop": ", ".join(str(c["aop"]) for c in cmds if c.get("aop")) or None,
                              "execucao": d.get("execucao")})
            elif e.type in ("focus_changed", "goal_recovery_offered", "goal_recovery_chosen", "handoff_requested",
                            "attendant_message", "derivation_computed", "confirmation_code_checked", "circumvention_refused",
                            "conversation_state_changed"):
                lines.append({"em": e.at, "quem": e.type, "dados": d if full else _mask(d)})
        out = {"conversa": cv, "cliente": cs.customer, "canal": cs.channel, "estado": cs.status, "foco": cs.stack,
               "instancias": cs.instances, "contexto": [{"id": x.id, "campo": x.campo, "origem": x.origem,
                                                          "valor": x.valor if full else _mask(x.valor)} for x in cs.context],
               "linhas": lines}
        if json_:
            return out_json(out)
        typer.echo(f"Conversa {cv} · cliente {cs.customer} · canal {cs.channel} · {cs.status}")
        for x in lines:
            if x["quem"] == "cliente":
                typer.echo(f"  {show_time(x['em'])} cliente> {x['texto']}")
            elif x["quem"] == "banco":
                typer.echo(f"  {show_time(x['em'])} banco>   {x['texto']}" + (f"   [{x['entregue']}]" if x.get("entregue") else ""))
            elif x["quem"] == "roteador":
                typer.echo(f"  {'':22}   ato {x['ato']}" + (f" → {x['aop']}" if x.get("aop") else "") + f" ({x['execucao']})")
            else:
                typer.echo(f"  {'':22}   {x['quem']}: {x['dados']}")
        typer.echo(f"Instâncias: {', '.join(cs.instances) or 'nenhuma'}")
        for x in out["contexto"]:
            typer.echo(f"  contexto {x['id']} · {x['campo']} · {x['origem'].get('aop')} · {x['valor']}")

    @conversa.command("encerrar")
    @guard
    def conversa_encerrar(cv: str, papel: str = PAPEL) -> None:
        c = ctx(papel)
        _conv(c).end(cv, c.actor)
        typer.echo(f"{cv} encerrada")

    # -- attendant -------------------------------------------------------------------------------------------
    @atendimento.command("pendencias")
    @guard
    def atendimento_pendencias(papel: str = PAPEL, json_: bool = JSON) -> None:
        c = ctx(papel, roles=("atendente",), act="ver pendências do atendimento")
        items = _conv(c).attendant_items()
        if json_:
            return out_json(items)
        if not items:
            typer.echo("Nenhuma conversa aguarda o atendente.")
        for i in items:
            typer.echo(f"{i['conversa']} · cliente {i['cliente']} · {i['execucao'] or '-'} {i['chamada'] or ''}")
            typer.echo(f"  {i['pergunta']}")
            for k, v in (i.get("mostrar") or {}).items():
                if isinstance(v, dict):
                    typer.echo(f"  {k}:")
                    for kk, vv in v.items():
                        typer.echo(f"    {kk}: {vv}")
                else:
                    typer.echo(f"  {k}: {v}")
            typer.echo(f"  aopkb atendimento responder {i['conversa']} --texto \"...\" --uso-do-rascunho usado|corrigido|descartado")

    @atendimento.command("responder")
    @guard
    def atendimento_responder(cv: str, chamada: str = typer.Argument(None), texto: str = typer.Option(..., "--texto"),
                              uso_do_rascunho: str = typer.Option(None, "--uso-do-rascunho"), papel: str = PAPEL) -> None:
        c = ctx(papel, roles=("atendente",), act="responder ao cliente")
        if uso_do_rascunho and uso_do_rascunho not in ("usado", "corrigido", "descartado"):
            fail("--uso-do-rascunho é usado, corrigido ou descartado", USAGE)
        asyncio.run(_conv(c).attendant_answer(cv, c.actor, texto, uso_do_rascunho, chamada))  # type: ignore[arg-type]
        typer.echo(f"Resposta registrada em {cv}; o terminal da conversa a entrega ao cliente.")

    @atendimento.command("devolver")
    @guard
    def atendimento_devolver(cv: str, papel: str = PAPEL) -> None:
        c = ctx(papel, roles=("atendente",), act="devolver a conversa")
        _conv(c).hand_back(cv, c.actor)  # type: ignore[arg-type]
        typer.echo(f"{cv} devolvida ao harness")

    # -- approved answers and policies -------------------------------------------------------------------------
    @resposta.command("listar")
    @guard
    def resposta_listar(papel: str = PAPEL, json_: bool = JSON) -> None:
        from aopkb.harness.conversation.policy import Answers

        c = ctx(papel)
        rows = Answers(c.st.base).listing()
        if json_:
            return out_json(rows)
        if not rows:
            typer.echo("Nenhuma resposta aprovada publicada.")
        for a in rows:
            typer.echo(f"{a['resposta']}.v{a.get('versao', 1)} · {a.get('pergunta_canonica', '')} · paráfrase "
                       f"{a.get('parafrase', 'proibida')} · canais {', '.join(a.get('canais') or [])}")

    @resposta.command("ver")
    @guard
    def resposta_ver(ref: str, papel: str = PAPEL, json_: bool = JSON) -> None:
        from aopkb.harness.conversation.policy import Answers

        c = ctx(papel)
        name, _, v = ref.partition(".v")
        a = Answers(c.st.base).get(name, int(v) if v.isdigit() else None)
        if a is None:
            fail(f"resposta aprovada não encontrada: {ref}")
        if json_:
            return out_json(a)
        assert a is not None
        typer.echo(f"{a['resposta']}.v{a.get('versao', 1)} · dono {a.get('dono')} · paráfrase {a.get('parafrase', 'proibida')}")
        typer.echo(f"  pergunta: {a.get('pergunta_canonica')}")
        typer.echo(f"  texto: {a.get('texto')}")
        for t in a.get("trechos_literais") or []:
            typer.echo(f"  trecho obrigatório: {t}")
        typer.echo(f"  fontes: {', '.join(a.get('fontes') or [])} · canais: {', '.join(a.get('canais') or [])}")

    @politica.command("listar")
    @guard
    def politica_listar(papel: str = PAPEL) -> None:
        from aopkb.harness.conversation.policy import _versions

        c = ctx(papel)
        root = c.st.base / "politicas_conversa"
        for channel in sorted(p.name for p in root.iterdir() if p.is_dir()) if root.exists() else []:
            for name, versions in sorted(_versions(root / channel, "politica").items()):
                typer.echo(f"{channel}/{name.split('.', 1)[-1]} · {name}.v{versions[-1][0]} · versões {', '.join(str(v[0]) for v in versions)}")

    @politica.command("ver")
    @guard
    def politica_ver(ref: str, papel: str = PAPEL) -> None:
        import yaml

        from aopkb.harness.conversation.policy import _versions

        c = ctx(papel)
        channel, _, rest = ref.partition("/")
        name, _, v = rest.partition(".v")
        versions = _versions(c.st.base / "politicas_conversa" / channel, "politica").get(f"{channel}.{name}")
        if not versions:
            fail(f"política não encontrada: {ref}")
        assert versions is not None
        chosen = next((x for x in versions if v.isdigit() and x[0] == int(v)), versions[-1])
        typer.echo(yaml.safe_dump(chosen[2], allow_unicode=True, sort_keys=False).rstrip())
