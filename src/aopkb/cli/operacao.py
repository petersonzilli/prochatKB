"""Operation, learning and audit commands (cli §6, §8, §9)."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any

import typer

from aopkb.core import history
from aopkb.core.ids import REF_RE, domain_of
from aopkb.core.ports import StepView
from aopkb.station.reading import audit_revisions, audit_summary, audit_trail, line_of, run_view
from aopkb.station.values import parse_value

from .common import FAILED, REFUSED, USAGE, WAITING, ctx, fail, fmt_value, guard, money, out_json, show_time

PAPEL = typer.Option(None, "--papel", help="Papel ativo entre os papéis do usuário.")
JSON = typer.Option(False, "--json", help="Saída em JSON.")
CLASSES = ("api", "navegador", "arquivo", "modelo", "busca", "agente", "calculo", "pergunta", "confirmacao", "chamada",
           "decisao", "laco", "controle")


# --- output ----------------------------------------------------------------------------------------


def print_report(st: Any, rep: Any, as_json: bool = False) -> None:
    view = run_view(st, rep.run_id)
    if as_json:
        out_json(view)
    else:
        actor = view["ator"] or {}
        typer.echo(f"Execução {view['execucao']} · {view['aop']}.v{view['versao']} · {view['estado']}"
                   + (" · teste" if view["teste"] else ""))
        typer.echo(f"Modo: {view['modo']} · Supervisão: {view['supervisao']} · Iniciada por: {actor.get('user') or actor.get('customer')}"
                   f" ({actor.get('role', '')}) · {show_time(view['inicio'])}")
        if view["resolucoes"]:
            typer.echo("Chamadas compatíveis: " + ", ".join(f"{k.split('>')[1]}.v{v}" for k, v in view["resolucoes"].items()))
        for call in view["chamadas"]:
            depth = _depth(view["chamadas"], call)
            item = f" · item {call['item'] + 1}" if call["item"] is not None else ""
            fim = f" · {call['desfecho']}" if call["desfecho"] else ""
            typer.echo(f"{'  ' * depth}Chamada {call['chamada']} · {call['aop'].rsplit('/', 1)[1]}.v{call['versao']}{item} · "
                       f"{call['estado']}{fim}")
            if call["linha"] and call["estado"] != "concluida":
                typer.echo(f"{'  ' * depth}  linha {call['linha']} · {call['texto']}")
        if view["desfecho"]:
            typer.echo(f"Desfecho: {view['desfecho']}")
            for k, v in view["saidas"].items():
                typer.echo(f"  {k}: {fmt_value(v)}")
        print_pending(view["pendencias"])
        if rep.error:
            typer.echo(f"Erro: {rep.error}", err=True)
        if getattr(rep, "conducted_elsewhere", False):
            typer.echo("A execução segue no comando que a conduz.")
    if view["estado"] == "aguardando":
        raise typer.Exit(WAITING)
    if view["estado"] == "falhou":
        raise typer.Exit(FAILED)


def _depth(calls: list[dict[str, Any]], call: dict[str, Any]) -> int:
    parents = {c["chamada"]: c["pai"] for c in calls}
    d, p = 0, call["pai"]
    while p:
        d += 1
        p = parents.get(p)
    return d


def print_pending(pending: list[dict[str, Any]]) -> None:
    if not pending:
        return
    typer.echo("Pendências:")
    for p in pending:
        until = f" · até {show_time(p['until'])}" if p.get("until") else ""
        typer.echo(f"  {p['call_id']} · {p['state']} · linha {p['line']} · {p['who']}{until}")
        typer.echo(f"    {p['reason']}")
        data = p.get("data") or {}
        shown = data.get("show") or {}
        quote_amounts = {}
        for field in data.get("quotes") or {}:
            fee = shown.get(f"{field}.tarifa")
            quote_amounts[f"{field}.tarifa"] = ("Tarifa", fee)
            quote_amounts[f"{field}.total"] = ("Total debitado", fee)
        for k, v in shown.items():
            if k in quote_amounts:
                label, fee = quote_amounts[k]
                if fee:
                    typer.echo(f"    {label}: {money(v)}")
            else:
                typer.echo(f"    {k}: {fmt_value(v)}")
        if data.get("choices"):
            for i, c in enumerate(data["choices"], 1):
                typer.echo(f"    {i}) {fmt_value(c)}")
        typer.echo(f"    {p['command']}")


# --- follow mode and interactive gates ----------------------------------------------------------------


class FollowObserver:
    """Shows each step before it runs, records nothing (process-harness §5)."""

    def __init__(self) -> None:
        self.until: str | None = None
        self.summarize: set[str] = set()
        self.detail: set[str] = set()
        self.off = False

    async def before_step(self, view: StepView) -> None:
        if self.off:
            return
        if self.until is not None:
            reached = (self.until.isdigit() and view.line >= int(self.until)) or self.until in (view.step_id, view.klass)
            if not reached:
                if view.klass in self.summarize:
                    typer.echo(f"  · {view.call_id} linha {view.line} · {view.text}")
                return
            self.until = None
        if view.klass in self.summarize and view.klass not in self.detail:
            typer.echo(f"  · {view.call_id} linha {view.line} · {view.text}")
            return
        typer.echo(f"\n{view.call_id} · {view.aop.rsplit('/', 1)[1]}.v{view.version} · linha {view.line} · {view.klass}")
        typer.echo(f"  {view.text}")
        for k, v in view.reads.items():
            typer.echo(f"  lê {k}: {fmt_value(v)}")
        if not sys.stdin.isatty():
            return
        while True:
            cmd = (await asyncio.to_thread(input, "[Enter | ate <linha|passo|classe> | resumir <classe> | detalhar <classe> | fim | sair] ")).strip()
            if not cmd:
                return
            word, _, arg = cmd.partition(" ")
            if word == "ate" and arg:
                self.until = arg
                return
            if word == "resumir" and arg in CLASSES:
                self.summarize.add(arg)
                self.detail.discard(arg)
                return
            if word == "detalhar" and arg in CLASSES:
                self.detail.add(arg)
                return
            if word == "fim":
                self.off = True
                return
            if word == "sair":
                raise SystemExit(WAITING)


async def conduct_interactive(st: Any, harness: Any, rep: Any, actor: Any, interactive: bool) -> Any:
    """In an interactive terminal, the conducting command shows each gate and waits (process-harness §4.4)."""
    while interactive and rep.state == "aguardando":
        gates = [p for p in rep.pending if p.state == "aguardando_liberacao"]
        if not gates or len(gates) != len(rep.pending):
            return rep
        g = gates[0]
        d = g.data
        typer.echo(f"\nSupervisão · {g.call_id} · linha {g.line} · {d.get('klass')}\n  {d.get('text')}")
        for k, v in (d.get("reads") or {}).items():
            typer.echo(f"  lê {k}: {fmt_value(v)}")
        cmd = (await asyncio.to_thread(input, "[Enter libera | ate <linha|passo|classe> | modo <preset> | parar] ")).strip()
        if cmd == "parar":
            return rep
        if cmd.startswith("modo "):
            harness.change_mode(rep.run_id, cmd[5:].strip(), actor)
            if cmd[5:].strip() in ("excecao", "autonomo"):
                harness.release(rep.run_id, g.call_id, actor)
        elif cmd.startswith("ate "):
            harness.release(rep.run_id, g.call_id, actor, until=cmd[4:].strip())
        else:
            harness.release(rep.run_id, g.call_id, actor)
        rep = await harness.conduct(rep.run_id)
    return rep


def _harness(st: Any, follow: bool = False) -> Any:
    from aopkb.harness.process import ProcessHarness

    return ProcessHarness(st, observer=FollowObserver() if follow else None)


def _after_act(c: Any, run_id: str, act_event: Any = None, follow: bool = False, as_json: bool = False) -> None:
    h = _harness(c.st, follow)
    rep = asyncio.run(h.conduct(run_id))
    if rep.conducted_elsewhere and act_event is not None:
        for _ in range(10):
            time.sleep(0.5)
            verdicts = [e for e in c.st.trail.events(run_id) if e.type in ("answer_rejected", "answer_accepted")
                        and e.data.get("answer") == act_event.event_id]
            if verdicts:
                if verdicts[-1].type == "answer_rejected":
                    fail(f"resposta recusada: {verdicts[-1].data.get('reason')}", REFUSED)
                break
    else:
        rej = [e for e in c.st.trail.events(run_id) if e.type == "answer_rejected" and act_event is not None
               and e.data.get("answer") == act_event.event_id]
        if rej:
            typer.echo(f"Resposta recusada: {rej[-1].data.get('reason')}", err=True)
            print_report(c.st, rep, as_json)
            raise typer.Exit(REFUSED)
    rep = asyncio.run(conduct_interactive(c.st, h, rep, c.actor, sys.stdin.isatty() and not as_json))
    print_report(c.st, rep, as_json)


# --- registration --------------------------------------------------------------------------------------


def _audit_conversation(st: Any, cv: str, as_json: bool) -> None:
    """A conversation's events in order, then each instance it started with its outcome."""
    if st.trail.conversation_row(cv) is None:
        fail(f"conversa não encontrada: {cv}")
    events = st.trail.conversation_events(cv)
    runs = st.trail.conversation_runs(cv)
    out = {"conversa": cv, "eventos": [{"evento": e.event_id, "tipo": e.type, "em": e.at, "ator": e.actor, "dados": e.data,
                                         "evidencias": e.evidence} for e in events],
           "instancias": [{"execucao": r["run_id"], "aop": r["aop"], "versao": r["version"],
                           "estado": history.run_state(st.trail.events(r["run_id"])),
                           "desfecho": next((e.data.get("outcome") for e in st.trail.events(r["run_id"]) if e.type == "run_finished"), None)}
                          for r in runs]}
    if as_json:
        return out_json(out)
    typer.echo(f"Conversa {cv}: {len(events)} eventos · {len(runs)} instâncias")
    for e in out["eventos"]:
        d = e["dados"]
        brief = d.get("texto") or d.get("ato") or d.get("acao") or d.get("para") or ""
        extra = {k: v for k, v in d.items() if k in ("aop", "execucao", "desfecho", "entregue", "valido", "opcao", "resultado")}
        typer.echo(f"{e['evento']:>5} {show_time(e['em'])} {e['tipo']:26s} {brief} {extra if extra else ''}".rstrip())
    typer.echo("Instâncias:")
    for r in out["instancias"]:
        typer.echo(f"  {r['execucao']} · {r['aop']}.v{r['versao']} · {r['estado']}" + (f" · {r['desfecho']}" if r["desfecho"] else ""))


def _print_evidence(st: Any, digest: str) -> None:
    row = st.trail.evidence_row(digest)
    if row is None:
        fail(f"evidência desconhecida: {digest}")
    assert row is not None
    if row["media_type"].startswith(("text/", "application/json")):
        typer.echo(st.trail.read_evidence(digest).decode("utf-8", "replace"))
    else:
        typer.echo(f"{row['kind']} · {row['media_type']} · {row['size']} bytes · {st.trail.evidence_path(digest)}")


def register(app: typer.Typer) -> None:
    execucao = typer.Typer(no_args_is_help=True, help="Execuções.")
    proposta = typer.Typer(no_args_is_help=True, help="Propostas de aprendizado.")
    app.add_typer(execucao, name="execucao")
    app.add_typer(proposta, name="proposta")

    @app.command()
    @guard
    def executar(aop: str, entrada: list[str] = typer.Option([], "--entrada"), entradas: Path = typer.Option(None, "--entradas"),
                 lote: Path = typer.Option(None, "--lote"), modo: str = typer.Option("controlado", "--modo"),
                 supervisao: str = typer.Option(None, "--supervisao"), acompanhar: bool = typer.Option(False, "--acompanhar"),
                 papel: str = PAPEL, json_: bool = JSON) -> None:
        """Inicia uma execução (ou uma por linha do lote) e a conduz até terminar ou aguardar."""
        from aopkb.harness.process import MissingInputs

        c = ctx(papel, roles=("operador",), act="executar")
        if modo not in ("ao_vivo", "controlado"):
            fail("modo: ao_vivo ou controlado")
        m = REF_RE.match(aop)
        aop_id, version = (m["aop"], int(m["version"])) if m else (aop, None)
        c.actor = c.access.acting_in(domain_of(aop_id), "executar")
        vocab = c.st.catalog().vocab
        h = _harness(c.st, acompanhar)
        if sys.stdin.isatty() and not json_:
            def ask(name: str, cands: list[Any]) -> Any:
                typer.echo(f"Falta {name}. Candidatos:")
                for i, cand in enumerate(cands, 1):
                    typer.echo(f"  {i}) {fmt_value(cand)}")
                n = int(typer.prompt("Escolha", type=int))
                return cands[n - 1]
            h.ask = ask
        if lote:
            rows = h.read_batch(lote)
            rows = [{k: parse_value(k, str(v), vocab) for k, v in r.items()} for r in rows]
            results = asyncio.run(h.batch(aop_id, version, rows, c.actor, mode=modo, supervision=supervisao))
            waiting = False
            for i, r in enumerate(results, 1):
                if isinstance(r, Exception):
                    typer.echo(f"linha {i}: erro · {r}")
                    continue
                pend = "; ".join(f"{p.call_id} {p.state}" for p in r.pending)
                typer.echo(f"linha {i}: {r.run_id} · {r.state} · {r.outcome or '-'}" + (f" · {pend}" if pend else ""))
                waiting = waiting or r.state == "aguardando"
            raise typer.Exit(WAITING if waiting else 0)
        inputs: dict[str, Any] = {}
        if entradas:
            import yaml
            inputs.update(yaml.safe_load(entradas.read_text(encoding="utf-8")) or {})
        for item in entrada:
            k, _, v = item.partition("=")
            inputs[k] = parse_value(k, v, vocab, Path.cwd())
        try:
            rep = asyncio.run(h.start(aop_id, version, inputs, c.actor, mode=modo, supervision=supervisao))
        except MissingInputs as exc:
            fail(str(exc), USAGE)
        rep = asyncio.run(conduct_interactive(c.st, h, rep, c.actor, sys.stdin.isatty() and not json_))
        print_report(c.st, rep, json_)

    @execucao.command("listar")
    @guard
    def execucao_listar(aguardando: bool = typer.Option(False, "--aguardando"), meu_papel: bool = typer.Option(False, "--meu-papel"),
                        papel: str = PAPEL, json_: bool = JSON) -> None:
        c = ctx(papel)
        rows = []
        for run in c.access.runs():
            events = c.st.trail.events(run["run_id"])
            state = history.run_state(events)
            pend = history.pending(events)
            if aguardando and state != "aguardando":
                continue
            if meu_papel and not any(c.actor.role in p.who or p.who == c.actor.role for p in pend):  # type: ignore[union-attr]
                continue
            rows.append({"execucao": run["run_id"], "aop": f"{run['aop']}.v{run['version']}", "estado": state,
                         "conversa": run["conversation_id"], "teste": run["test"], "inicio": run["at"],
                         "pendencias": len(pend)})
        if json_:
            return out_json(rows)
        for r in rows:
            typer.echo(f"{r['execucao']} · {r['aop']} · {r['estado']}" + (" · teste" if r["teste"] else "")
                       + (f" · {r['pendencias']} pendência(s)" if r["pendencias"] else "") + f" · {show_time(r['inicio'])}")

    @execucao.command("ver")
    @guard
    def execucao_ver(run_id: str, papel: str = PAPEL, json_: bool = JSON) -> None:
        c = ctx(papel)
        from aopkb.executor.engine import RunReport

        c.access.run(run_id, "consultar execução")
        try:
            print_report(c.st, RunReport(run_id, history.run_state(c.st.trail.events(run_id))), json_)
        except typer.Exit as e:
            if e.exit_code not in (WAITING, FAILED):
                raise

    @execucao.command("pendencias")
    @guard
    def execucao_pendencias(run_id: str, papel: str = PAPEL, json_: bool = JSON) -> None:
        c = ctx(papel)
        c.access.run(run_id, "consultar pendências")
        pend = [p.__dict__ for p in history.pending(c.st.trail.events(run_id))]
        if json_:
            return out_json(pend)
        if not pend:
            typer.echo("Nada aguarda")
        print_pending(pend)

    @app.command()
    @guard
    def responder(run_id: str, call_id: str, campo: list[str] = typer.Option(..., "--campo"), acompanhar: bool = typer.Option(False, "--acompanhar"),
                  papel: str = PAPEL, json_: bool = JSON) -> None:
        """Responde uma pergunta; confere a alçada; retoma."""
        c = ctx(papel)
        c.acting_on(run_id, "responder")
        vocab = c.st.catalog().vocab
        values = {}
        for item in campo:
            k, _, v = item.partition("=")
            values[k] = parse_value(k, v, vocab, Path.cwd())
        ev = _harness(c.st).answer(run_id, call_id, c.actor, values)
        _after_act(c, run_id, ev, acompanhar, json_)

    @app.command()
    @guard
    def confirmar(run_id: str, call_id: str, recusar: bool = typer.Option(False, "--recusar"),
                  aberto: str | None = typer.Option(None, "--aberto"), papel: str = PAPEL) -> None:
        """Confirmação explícita do operador como solicitante."""
        c = ctx(papel)
        c.acting_on(run_id, "confirmar")
        _harness(c.st).confirm(run_id, call_id, c.actor, refuse=recusar, opening=aberto)
        _after_act(c, run_id)

    @app.command()
    @guard
    def avancar(run_id: str, call_id: str = typer.Argument(None), ate: str = typer.Option(None, "--ate"),
                acompanhar: bool = typer.Option(False, "--acompanhar"), papel: str = PAPEL) -> None:
        """Libera passos aguardando supervisão."""
        c = ctx(papel, roles=("operador",), act="liberar passo")
        c.acting_on(run_id, "liberar passo")
        _harness(c.st).release(run_id, call_id, c.actor, until=ate)
        _after_act(c, run_id, follow=acompanhar)

    @app.command()
    @guard
    def supervisao(run_id: str, modo: str = typer.Option(..., "--modo"), papel: str = PAPEL) -> None:
        """Muda o modo de supervisão da execução, dentro da política."""
        c = ctx(papel)
        c.acting_on(run_id, "alterar supervisão")
        ev = _harness(c.st).change_mode(run_id, modo, c.actor)
        typer.echo(f"Supervisão: {ev.data['from']} → {ev.data['to']}")

    @app.command()
    @guard
    def retomar(run_id: str, call_id: str = typer.Argument(None), acompanhar: bool = typer.Option(False, "--acompanhar"),
                papel: str = PAPEL) -> None:
        """Repete um passo pausado, ou continua depois de um reinício."""
        c = ctx(papel, roles=("operador",), act="retomar")
        c.acting_on(run_id, "retomar")
        _harness(c.st).retry(run_id, call_id, c.actor)
        _after_act(c, run_id, follow=acompanhar)

    @app.command()
    @guard
    def assistir(run_id: str, call_id: str = typer.Argument(None), concluido: bool = typer.Option(False, "--concluido"),
                 acompanhar: bool = typer.Option(False, "--acompanhar"), papel: str = PAPEL) -> None:
        """O operador terminou de agir na janela do navegador."""
        c = ctx(papel, roles=("operador",), act="liberar janela")
        c.acting_on(run_id, "liberar janela")
        if not concluido:
            fail("use --concluido quando terminar de agir na janela")
        _harness(c.st).assisted(run_id, call_id, c.actor)
        _after_act(c, run_id, follow=acompanhar)

    @app.command()
    @guard
    def ajustar(run_id: str, call_id: str, linha: int = typer.Option(..., "--linha"), instrucao: str = typer.Option(..., "--instrucao"),
                justificativa: str = typer.Option(..., "--justificativa"), papel: str = PAPEL) -> None:
        """Ajuste local da instrução de um passo ajustável pendente; só registra."""
        from aopkb.studio.studio import Studio

        c = ctx(papel)
        c.acting_on(run_id, "ajustar")
        ev = Studio(c.st).adjust(run_id, call_id, linha, instrucao, justificativa, c.actor)
        typer.echo(f"Ajuste registrado em {ev.call_id} a partir do passo {ev.step_id} (linha {ev.line}) · revisão {ev.data['revision_id'][:12]}")
        typer.echo(f"  antes:  {ev.data['before']}\n  depois: {ev.data['after']}")
        typer.echo(f"Continue com: aopkb retomar {run_id}")

    # -- proposals --------------------------------------------------------------------------------
    def _props(c: Any) -> Any:
        from aopkb.learning.proposals import Proposals
        return Proposals(c.st)

    @proposta.command("abrir")
    @guard
    def proposta_abrir(execucao: str = typer.Option(..., "--execucao"), chamada: str = typer.Option(None, "--chamada"),
                       passo: str = typer.Option(None, "--passo"), manual: bool = typer.Option(False, "--manual"),
                       ocorrido: str = typer.Option(None, "--ocorrido"), solucao: str = typer.Option(None, "--solucao"),
                       aplica_se_a: str = typer.Option(None, "--aplica-se-a"), mudanca: str = typer.Option(None, "--mudanca"),
                       papel: str = PAPEL) -> None:
        c = ctx(papel, roles=("operador",), act="abrir proposta")
        c.acting_on(execucao, "abrir proposta")
        if manual:
            if not (ocorrido and solucao and aplica_se_a):
                fail("um caso manual pede --ocorrido, --solucao e --aplica-se-a")
            pid = _props(c).open_manual(execucao, c.actor, ocorrido, solucao, aplica_se_a)  # type: ignore[arg-type]
        else:
            if not chamada:
                fail("informe --chamada (ou --manual)")
            pid = _props(c).open_from_run(execucao, chamada, c.actor, step=passo, ocorrido=ocorrido, solucao=solucao,
                                          aplica_se_a=aplica_se_a, mudanca=mudanca)
        _print_proposal(_props(c).get(pid))

    @proposta.command("listar")
    @guard
    def proposta_listar(estado: str = typer.Option(None, "--estado"), minhas: bool = typer.Option(False, "--minhas"),
                        papel: str = PAPEL, json_: bool = JSON) -> None:
        c = ctx(papel)
        props = [p for p in _props(c).list(estado, c.actor if minhas else None, reviewer=c.actor) if c.access.sees_proposal(p)]
        if json_:
            return out_json(props)
        for p in props:
            destination = f" · curadoria {p['dominio_curadoria']}" if p.get("dominio_curadoria") else ""
            typer.echo(f"{p['proposta_id']} · {p['estado']} · {_target(p)} · {_author(p)} · {show_time(p['aberta_em'])}{destination}")

    @proposta.command("ver")
    @guard
    def proposta_ver(pid: str, papel: str = PAPEL, json_: bool = JSON,
                     evidencia: str | None = typer.Option(None, "--evidencia", help="Abre uma evidência vinculada à proposta.")) -> None:
        c = ctx(papel)
        p = _props(c).get(pid)
        if evidencia:
            c.access.proposal_evidence(p, evidencia)
            return _print_evidence(c.st, evidencia)
        c.access.proposal(p)
        if json_:
            return out_json(p)
        _print_proposal(p)

    @proposta.command("encaminhar")
    @guard
    def proposta_encaminhar(pid: str, papel: str = PAPEL) -> None:
        c = ctx(papel, roles=("operador",), act="encaminhar proposta")
        c.access.proposal(_props(c).get(pid))
        _props(c).forward(pid, c.actor)
        typer.echo(f"{pid} em revisão pelos donos de cada mudança")

    @proposta.command("decidir")
    @guard
    def proposta_decidir(pid: str, decisao: str = typer.Option(..., "--decisao"), justificativa: str = typer.Option(..., "--justificativa"),
                         mudanca: int = typer.Option(None, "--mudanca"), papel: str = PAPEL) -> None:
        c = ctx(papel)
        c.access.proposal(_props(c).get(pid))
        state = _props(c).decide(pid, c.actor, decisao, justificativa, mudanca)
        typer.echo(f"{pid}: decisão {decisao} registrada · estado {state}")

    @proposta.command("devolver")
    @guard
    def proposta_devolver(pid: str, pergunta: str = typer.Option(..., "--pergunta"), papel: str = PAPEL) -> None:
        c = ctx(papel)
        c.access.proposal(_props(c).get(pid))
        _props(c).return_to_investigation(pid, c.actor, pergunta)
        typer.echo(f"{pid} devolvida")

    # -- audit ---------------------------------------------------------------------------------------
    @app.command()
    @guard
    def auditar(run_id: str = typer.Argument(None), conversa: str = typer.Option(None, "--conversa"),
                trilha: bool = typer.Option(False, "--trilha"), chamada: str = typer.Option(None, "--chamada"),
                classe: str = typer.Option(None, "--classe"), revisoes: bool = typer.Option(False, "--revisoes"),
                agencia: bool = typer.Option(False, "--agencia"), evidencia: str = typer.Option(None, "--evidencia"),
                papel: str = PAPEL, json_: bool = JSON) -> None:
        """Auditoria de uma execução, ou de uma conversa com --conversa: só lê a trilha e as evidências."""
        c = ctx(papel)
        st = c.st
        if conversa:
            c.access.require_station_wide("auditar conversa")
            return _audit_conversation(st, conversa, json_)
        if not run_id:
            fail("informe a execução, ou --conversa <CV>")
        if evidencia:
            c.access.run_evidence(run_id, evidencia)
            return _print_evidence(st, evidencia)
        c.access.run(run_id, "auditar execução")
        if trilha:
            evs = audit_trail(st, run_id, chamada, classe)
            if json_:
                return out_json(evs)
            for e in evs:
                where = f"{e['chamada'] or ''} {e['passo'] or ''}{('#' + e['iteracao']) if e['iteracao'] else ''}".strip()
                who = (e["ator"] or {}).get("user") or (e["ator"] or {}).get("kind")
                typer.echo(f"{e['evento']:>5} {show_time(e['em'])} {e['tipo']:22s} {where:14s} {who}"
                           + (f"\n        linha {e['linha']} · {e['texto']}" if e["texto"] else "")
                           + (f"\n        {_short(e['dados'])}" if e["dados"] else ""))
            return
        if revisoes:
            revs = audit_revisions(st, run_id)
            if json_:
                return out_json(revs)
            for r in revs:
                typer.echo(f"{r['revisao'][:12]} · {r['aop']} · {r['origem']}" + (f" · commit {r['commit'][:10]}" if r["commit"] else "")
                           + (f" · base {r['base'][:12]}" if r["base"] else ""))
                for s in r["passos"]:
                    typer.echo(f"    {s['chamada']} {s['passo']} linha {s['linha']}")
                for a in r["ajuste"]:
                    typer.echo(f"    ajuste por {a['por'].get('user')} ({a['por'].get('role')}) · alçada {a['alcada']} · "
                               f"{a['justificativa']}\n      - {a['antes']}\n      + {a['depois']}")
            return
        s = audit_summary(st, run_id)
        if not c.access.station_wide:
            s["custodia"] = []
        if json_:
            return out_json(s)
        typer.echo(f"Auditoria {run_id} · {s['aop']}.v{s['versao']} · {s['estado']}" + (f" · {s['desfecho']}" if s["desfecho"] else ""))
        code = s.get("codigo") or {}
        typer.echo(f"Código: aopkb {code.get('pacote')} · commit {(code.get('commit') or '-')[:10]}"
                   + (" · com alterações locais" if code.get("alteracoes_locais") else ""))
        typer.echo(f"Contratos do catálogo (evidência): {s['contratos']}")
        if s["resolucoes"]:
            typer.echo("Chamadas compatíveis: " + ", ".join(f"{k} → v{v}" for k, v in s["resolucoes"].items()))
        typer.echo("Revisões efetivas:")
        for r in s["revisoes"]:
            typer.echo(f"  {r['revisao']} · {r['aop']} · {r['origem']}" + (f" · commit {r['commit']}" if r["commit"] else ""))
        t = s["totais"]
        typer.echo(f"Consumo: {t['tempo_maquina_s']:.1f}s de máquina · {t['tentativas']} tentativas · "
                   f"{t['chamadas_de_modelo']} chamadas de modelo · {t['tokens']} tokens")
        typer.echo(f"Intervenções: {len(s['intervencoes'])}")
        for e in s["intervencoes"]:
            who = (e["ator"] or {})
            typer.echo(f"  {show_time(e['em'])} · {e['tipo']} · {e['chamada']} linha {e['linha']} · {who.get('user')} ({who.get('role')})"
                       + (f" · {_short(e['dados'])}" if e["dados"] else ""))
        if s["agencia"] or agencia:
            typer.echo("Classificações e pausas:")
            for e in s["agencia"]:
                typer.echo(f"  {e['tipo']} · {e['chamada']} linha {e['linha']} · {_short(e['dados'])}")
        if s["custodia"]:
            typer.echo("Custódia da estação:")
            for k in s["custodia"]:
                typer.echo(f"  {k['type']} · {show_time(k['at'])} · {k['data'].get('arquivo')}")

    @app.command()
    @guard
    def replay(run_id: str = typer.Argument(None), verificar: bool = typer.Option(False, "--verificar"),
               acompanhar: bool = typer.Option(False, "--acompanhar"), conversa: str = typer.Option(None, "--conversa"),
               papel: str = PAPEL, json_: bool = JSON) -> None:
        """Reproduz a lógica da execução sobre o que foi gravado e compara passo a passo; com --conversa, reconstrói a
        conversa (turnos, comandos, admissões, foco) e reproduz cada execução que ela ligou."""
        from aopkb.replay.engine import replay as do

        c = ctx(papel)
        if conversa:
            c.access.require_station_wide("reproduzir conversa")
            from aopkb.replay.conversation import verify_conversation

            chk = asyncio.run(verify_conversation(c.st.trail, conversa, c.st.functions))
            if json_:
                out_json({"conversa": conversa, "confere": chk.matches, "problemas": chk.problems,
                          "execucoes": {r: res.matches for r, res in chk.runs.items()}})
            else:
                for p in chk.problems:
                    typer.echo(f"problema     {p}")
                for r, res in chk.runs.items():
                    typer.echo(f"{'confere' if res.matches else 'diverge':12s} {r}" + (f" · erro: {res.error}" if res.error else ""))
                typer.echo(f"Conversa {conversa}: {'confere' if chk.matches else 'diverge'} · {len(chk.runs)} execuções")
            if verificar and not chk.matches:
                raise typer.Exit(FAILED)
            return
        if not run_id:
            fail("informe a execução, ou --conversa <CV>")
        c.access.run(run_id, "reproduzir execução")
        res = asyncio.run(do(c.st.trail, run_id, c.st.functions, observer=FollowObserver() if acompanhar else None))
        if json_:
            out_json({"execucao": run_id, "confere": res.matches, "contagem": res.counts(), "erro": res.error,
                      "passos": [s.__dict__ for s in res.steps]})
        else:
            for s in res.steps:
                if verificar and s.status == "confere":
                    continue
                rev = None
                text = ""
                evs = [e for e in c.st.trail.events(run_id) if e.call_id == s.call_id and e.step_id == s.step_id and e.line]
                if evs:
                    rev, text = evs[0].revision_id, line_of(c.st, evs[0].revision_id, evs[0].line)
                del rev
                typer.echo(f"{s.status:12s} {s.call_id} {s.step_id}{('#' + s.iteration) if s.iteration else ''} linha {s.line} · {text}"
                           + (f"\n             {s.detail}" if s.detail else ""))
            typer.echo(f"Replay de {run_id}: {'confere' if res.matches else 'diverge'} · {res.counts()}"
                       + (f" · erro: {res.error}" if res.error else ""))
        if verificar and not res.matches:
            raise typer.Exit(FAILED)


def _short(d: dict[str, Any]) -> str:
    keep = {k: v for k, v in d.items() if k not in ("state", "show", "reads", "observation", "inputs", "writes", "types")}
    text = fmt_value(keep)
    return text if len(text) < 240 else text[:237] + "..."


def _target(p: dict[str, Any], full: bool = False) -> str:
    """What a proposal changes: the AOP and where in it, or the artifacts of its changes (an answer, a policy)."""
    if not p.get("aop"):
        return ", ".join(m["artefato"] for m in p["mudancas"]) or "sem mudanças"
    parts = [f"AOP {p['aop']}" + (f".v{p['versao']}" if p.get("versao") else "")]
    if full and p.get("passo"):
        parts.append(f"passo {p['passo']}")
    if p.get("linha"):
        parts.append(f"linha {p['linha']}")
    return " · ".join(parts)


def _author(p: dict[str, Any]) -> str:
    a = p["autor"]
    return f"agente, a pedido de {(a.get('gerado_por') or {}).get('user')}" if a.get("kind") == "agente" else str(a.get("user"))


def _print_proposal(p: dict[str, Any]) -> None:
    typer.echo(f"Proposta {p['proposta_id']} · {p['estado']} · {p['dominio_de_aprendizado']}")
    typer.echo(f"  {_target(p, full=True)}")
    if p.get("dominio_curadoria"):
        typer.echo(f"  Domínio de origem: {p['dominio_origem']} · Curadoria: {p['dominio_curadoria']}")
    typer.echo(f"  Ocorrido: {p['ocorrido']}")
    typer.echo(f"  Solução: {p['solucao']}")
    typer.echo(f"  Aplica-se a: {p['aplicabilidade']}")
    for i, m in enumerate(p["mudancas"], 1):
        typer.echo(f"  Mudança {i} · {m['artefato']} · dono {m['dono']} · {m['estado']}")
        for line in (m.get("diff") or "").split("\n"):
            typer.echo(f"      {line}")
    origins = ", ".join(f"{o.get('execucao')} {o.get('chamada', '')} ({o.get('tipo')})" for o in p["origens"])
    typer.echo(f"  Origens: {origins}")
    a = p["autor"]
    if a.get("kind") == "agente":
        by = a.get("gerado_por") or {}
        typer.echo(f"  Autor: agente ({a.get('modelo')}) · gerada a pedido de {by.get('user')} ({by.get('role')})")
    else:
        typer.echo(f"  Autor: {a.get('user')} ({a.get('role')})")
    for pub in p.get("publicacoes", []):
        typer.echo(f"  Publicada em {pub['versao']} · commit {pub['commit'][:10]}")
