"""Conversation commands (cli.md §7): the dialogue in the terminal, the attendant, approved answers and
conversation policies."""

from __future__ import annotations

import asyncio
import os
import statistics
from collections.abc import AsyncIterator
from contextlib import aclosing
from pathlib import Path
from typing import Any

import typer

from .common import USAGE, ctx, fail, guard, out_json, show_time

PAPEL = typer.Option(None, "--papel", help="Papel ativo entre os papéis do usuário.")
JSON = typer.Option(False, "--json", help="Saída em JSON.")
SEE_ALL = ("operador", "atendente", "auditoria", "canal", "politica")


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


async def _dialogue_async(c: Any, conv: Any, cv: str, turnos: Path | None, pump_first: bool) -> None:
    from aopkb.harness.conversation.channels import MacVoice, TextChannel
    from aopkb.harness.conversation.confirmation_code import code_input
    from aopkb.harness.conversation.presentation import ChannelInput
    from aopkb.harness.conversation.session import ConversationSession, file_inputs

    current = conv.state(cv)
    channel_name = current.channel
    pace = conv.policies(current).get("apresentacao", "segundos_por_palavra", 0.035)
    scripted = turnos is not None
    live_voice = not scripted and channel_name == "voz"
    channel: MacVoice | TextChannel
    if live_voice:
        model = Path(os.environ.get("AOPKB_WHISPER_MODEL") or c.st.home / "cache" / "whisper" / "ggml-base.bin")
        if not model.is_file():
            fail(f"modelo de voz ausente em {model}. Defina AOPKB_WHISPER_MODEL ou instale o arquivo no cache.")
        channel = MacVoice(model, microphone=os.environ.get("AOPKB_MICROFONE", ":0"))
        typer.echo("Preparando a voz do atendimento…")
        await channel.prepare()
    else:
        channel = TextChannel(float(pace) if turnos is None else 0.0, lambda text: typer.echo(text, nl=False))

    mic_ready = False
    ready_message = "Microfone ativo · Pode falar."

    def code_pending() -> bool:
        return conv.pending(conv.state(cv)).kind == "codigo"

    def voice_status(message: str) -> None:
        typer.secho(f"Voz · {message}", fg=typer.colors.BRIGHT_CYAN, bold=True, err=True)

    def output_status(active: bool) -> None:
        if active:
            voice_status("Banco respondendo…")
        elif mic_ready:
            voice_status(ready_message)

    session = ConversationSession(conv, cv, channel.play, on_output=output_status if live_voice else None)

    async def turns(source: AsyncIterator[ChannelInput]) -> AsyncIterator[ChannelInput]:
        nonlocal mic_ready
        async for item in source:
            if live_voice:
                if item.kind == "ready":
                    mic_ready = True
                    if session.stream.pending is None or session.stream.pending.done():
                        voice_status(ready_message)
                    continue
                if item.kind == "transcribing":
                    voice_status("Transcrevendo…")
                    continue
                if item.kind == "onset":
                    voice_status("Ouvindo…")
            if item.kind == "final":
                if scripted:
                    text = item.text
                    masked = code_input(text, spoken=channel_name == "voz" and code_pending()) is not None
                    typer.echo(f"cliente> {'[código de confirmação]' if masked else text}")
                elif item.text in ("/encerrar", "/sair"):
                    if item.text == "/encerrar":
                        conv.end(cv, c.actor)
                        typer.echo(f"{cv} encerrada")
                    return
                elif live_voice:
                    voice_status("Entendendo seu pedido…" if item.text else "Nenhuma fala reconhecida.")
            yield item
            if live_voice and item.kind == "final" and session.stream.pending is None:
                voice_status(ready_message)

    if not scripted:
        typer.echo("Use /sair para deixar a conversa aberta ou /encerrar para concluí-la." if channel_name == "chat"
                   else "Use Ctrl-C para deixar a conversa aberta.")
    if turnos is not None:
        source = file_inputs(turnos)
    elif isinstance(channel, MacVoice):
        source = channel.inputs(code_pending=code_pending)
    else:
        source = channel.inputs()
    try:
        async with aclosing(source):
            await session.run(turns(source), scripted=scripted, resume=pump_first)
    finally:
        if isinstance(channel, MacVoice):
            await channel.close()


def _dialogue(c: Any, conv: Any, cv: str, turnos: Path | None, pump_first: bool = False) -> None:
    asyncio.run(_dialogue_async(c, conv, cv, turnos, pump_first))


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
        if canal not in ("chat", "voz"):
            fail("canal deve ser chat ou voz")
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
                              "execucao": d.get("execucao"), **({"origem": d["origem"]} if d.get("origem") else {})})
            elif e.type in ("focus_changed", "goal_recovery_offered", "goal_recovery_chosen", "handoff_requested",
                            "attendant_message", "derivation_computed", "confirmation_code_checked",
                            "confirmation_code_dropped", "terms_question_answered", "circumvention_refused",
                            "presentation_started", "presentation_delivered", "presentation_interrupted",
                            "conversation_state_changed"):
                lines.append({"em": e.at, "quem": e.type, "dados": d if full else _mask(d)})
        measurements = [e.data for e in conv.events(cv) if e.type == "channel_measurement"]
        findings: list[dict[str, Any]] = []
        for row in c.st.trail.conversation_runs(cv):
            if row["aop"] == "contas.cobrancas/investigar_cobranca":
                values = conv.final_state(row["run_id"])
                findings += values.get("achados") or []
                if values.get("testemunho"):
                    findings.append(values["testemunho"])
        out = {"medicoes": measurements, "achados": findings if full else _mask(findings), "conversa": cv, "cliente": cs.customer, "canal": cs.channel, "estado": cs.status, "foco": cs.stack,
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
                origins = {"escolha_local": "escolha local", "confirmacao_local": "confirmação local"}
                origin = origins.get(x.get("origem"), x["execucao"])
                typer.echo(f"  {'':22}   ato {x['ato']}" + (f" → {x['aop']}" if x.get("aop") else "") + f" ({origin})")
            else:
                typer.echo(f"  {'':22}   {x['quem']}: {x['dados']}")
        for finding in out["achados"]:
            typer.echo(f"  {finding['origem']} · {finding['referencia']} · {finding['descricao']}")
        for measurement in out["medicoes"]:
            typer.echo(f"  {measurement['canal']} · {measurement['medida']} · {measurement['ms']} ms")
        typer.echo(f"Instâncias: {', '.join(cs.instances) or 'nenhuma'}")
        for x in out["contexto"]:
            typer.echo(f"  contexto {x['id']} · {x['campo']} · {x['origem'].get('aop')} · {x['valor']}")

    @conversa.command("latencias")
    @guard
    def conversa_latencias(papel: str = PAPEL, json_: bool = JSON) -> None:
        """Resume as medições de apresentação por canal."""
        c = ctx(papel)
        groups: dict[tuple[str, str], list[int]] = {}
        for row in c.st.trail.conversations():
            for event in c.st.trail.conversation_events(row["conversation_id"]):
                if event.type == "channel_measurement":
                    key = (event.data["canal"], event.data["medida"])
                    groups.setdefault(key, []).append(event.data["ms"])
        rows = [{"canal": canal, "medida": measure, "amostras": len(values), "mediana_ms": statistics.median(values)}
                for (canal, measure), values in sorted(groups.items())]
        if json_:
            return out_json(rows)
        for row in rows:
            typer.echo(f"{row['canal']} · {row['medida']} · {row['mediana_ms']} ms ({row['amostras']} amostras)")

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
        from aopkb.knowledge.answers import Answers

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
        from aopkb.knowledge.answers import Answers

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
        from aopkb.knowledge.answers import read_versions

        c = ctx(papel)
        root = c.st.base / "politicas_conversa"
        for channel in sorted(p.name for p in root.iterdir() if p.is_dir()) if root.exists() else []:
            for name, versions in sorted(read_versions(root / channel, "politica").items()):
                typer.echo(f"{channel}/{name.split('.', 1)[-1]} · {name}.v{versions[-1][0]} · versões {', '.join(str(v[0]) for v in versions)}")

    @politica.command("ver")
    @guard
    def politica_ver(ref: str, papel: str = PAPEL) -> None:
        import yaml

        from aopkb.knowledge.answers import read_versions

        c = ctx(papel)
        channel, _, rest = ref.partition("/")
        name, _, v = rest.partition(".v")
        versions = read_versions(c.st.base / "politicas_conversa" / channel, "politica").get(f"{channel}.{name}")
        if not versions:
            fail(f"política não encontrada: {ref}")
        assert versions is not None
        chosen = next((x for x in versions if v.isdigit() and x[0] == int(v)), versions[-1])
        typer.echo(yaml.safe_dump(chosen[2], allow_unicode=True, sort_keys=False).rstrip())
