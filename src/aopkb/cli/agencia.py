"""Agency, change-request and learning commands (cli §6, §5, §8)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import typer
import yaml

from aopkb.core import history
from aopkb.core.events import Event

from .common import USAGE, ctx, fail, fmt_value, guard, out_json, show_time

PAPEL = typer.Option(None, "--papel", help="Papel ativo entre os papéis do usuário.")
JSON = typer.Option(False, "--json", help="Saída em JSON.")


def _subtree(st: Any, run_id: str, call_id: str) -> set[str]:
    from aopkb.harness.process import ProcessHarness
    return ProcessHarness(st).subtree(run_id, call_id)


def _gap(st: Any, run_id: str, call_id: str, events: list[Event], *, declared: bool = False) -> tuple[list[Event], Event]:
    """Events at the address of the gap in the call's subtree; with `declared`, also a declared plan node's."""
    calls = _subtree(st, run_id, call_id)
    gaps = [e for e in events if e.type in ("gap_detected", "diagnosis_started") and e.call_id in calls]
    if not gaps:
        auth = [e for e in events if e.type == "authorization_requested" and e.call_id in calls]
        if auth:
            gap_addr = tuple(auth[-1].data.get("gap") or ())
            gaps = [e for e in events if (e.call_id, e.step_id, e.iteration) == gap_addr and e.type in ("gap_detected", "diagnosis_started")]
    if not gaps and declared:
        gaps = [e for e in events if e.type == "plan_requested" and e.call_id in calls]
    if not gaps:
        fail(f"não há lacuna nem diagnóstico em {call_id}" + (" nem plano declarado" if declared else ""))
    g = gaps[0]
    return [e for e in events if e.address == g.address], g


def print_plan(st: Any, run_id: str, call_id: str, revision: int | None = None) -> None:
    from aopkb.station.reading import line_of

    events = st.trail.events(run_id)
    evs, gap = _gap(st, run_id, call_id, events, declared=True)
    cls = next((e for e in evs if e.type == "failure_classified"), None)
    text = line_of(st, gap.revision_id, gap.line)
    started = next((e for e in events if e.type == "call_started" and e.call_id == gap.call_id), None)
    name = started.data["aop"].rsplit("/", 1)[1] + f".v{started.data['version']}" if started else ""
    if gap.type == "plan_requested":
        typer.echo(f"Plano declarado · {run_id} · {gap.call_id} {name}\n  objetivo: {gap.data.get('objetivo')}")
    else:
        typer.echo(f"Lacuna · {run_id} · {gap.call_id} {name} · linha {gap.line}\n  {text}")
    if cls:
        typer.echo(f"  classificação: {cls.data['class'].replace('_', ' ')} · {cls.data['rule']}")
    diag = next((e for e in evs if e.type == "diagnosis_finished"), None)
    if diag:
        d = diag.data["diagnostico"]
        typer.echo(f"\nDiagnóstico ({'conclusivo' if d['conclusivo'] else 'não conclusivo'})")
        for i, h in enumerate(d["hipoteses"], 1):
            typer.echo(f"  H{i} · {h['descricao']}   evidências: {len(h['evidencias'])}")
        tiers = diag.data["por_camada"]
        typer.echo(f"  Investigação: {len(diag.data['acoes'])} ações ({' · '.join(f'{k}: {v}' for k, v in sorted(tiers.items()))}) · "
                   f"{diag.data['duracao']}s · {diag.data['chamadas_de_modelo']} chamadas de modelo")
    plan, failed = history.plan_revisions(evs, revision)
    if revision is not None and plan is None and failed is None:
        fail(f"revisão {revision} não encontrada em {call_id}")
    if plan is None:
        if failed:
            typer.echo(f"\nRevisão {failed.data['revisao']} rejeitada na compilação.\n{failed.data.get('erros', '')}")
        else:
            typer.echo("\nNenhum plano cabe no teto.")
        return
    d = plan.data
    if failed and (failed.event_id or 0) > (plan.event_id or 0):
        typer.echo(f"\nRevisão {failed.data['revisao']} rejeitada na compilação. "
                   f"Última revisão compilada: {d['revisao']}.\n{failed.data.get('erros', '')}")
    sp = d["ponto"]
    typer.echo(f"\nPlano · revisão {d['revisao']} · substitui {sp['call']} linha {sp.get('linha')} ({sp.get('texto') or ''})")
    for i, line in enumerate((d["texto"] or "").split("\n"), 1):
        if line.strip():
            typer.echo(f"  {i:>2} | {line}")
    eff = d["efeitos"]
    used = sorted({c for c in d["teto"] if c in (d["texto"] or "")})
    typer.echo(f"  capacidades usadas: {', '.join(used)} (teto: {len(d['teto'])})")
    w = eff["escritas"]
    typer.echo(f"  efeitos: {len(w)} escrita(s) ({', '.join(x['integracao'] + (', idempotente' if x['idempotente'] else '') for x in w) or '-'}) · "
               f"{'efeitos irreversíveis: ' + ', '.join(eff['irreversiveis']) if eff['irreversiveis'] else 'nenhum efeito irreversível'}")
    sig = d["assinatura"]
    typer.echo(f"  assinatura: FNF-{sig['fnf']} +{'+'.join(sig['extensions'])} · IA {sig['ai_level']} · "
               f"limites: {d['limites'].get('machine_time')} de máquina")
    typer.echo(f"  a AOP oficial não muda; vale só para {sp['call']} nesta execução")
    addr = (sp["call"], sp["step"], sp.get("iteration", ""))
    auth = [e for e in events if e.type == "authorization_requested" and e.address == addr
            and e.data.get("revision_id") == d["revision_id"]]
    if auth:
        a = auth[-1]
        rejected = {e.data.get("ato") for e in events if e.type == "authorization_rejected" and e.address == addr}
        grants = [e for e in events if e.type == "authorization_granted" and e.call_id == a.call_id
                  and (e.address == addr or e.step_id is None) and (e.event_id or 0) > (a.event_id or 0)
                  and e.data.get("revisao") in (None, d["revisao"]) and e.event_id not in rejected]
        done = {(g.actor or {}).get("role") for g in grants}
        missing = [r for r in a.data.get("roles", []) if r not in done]
        if a.data.get("mode") != "all" and any(r in done for r in a.data.get("roles", [])):
            missing = []
        sep = " + " if a.data.get("mode") == "all" else ", "
        typer.echo(f"\nAlçada {a.data.get('alcada')}: {sep.join(a.data.get('roles', []))} · "
                   + (f"faltam: {', '.join(missing)}" if missing else "autorizações completas"))
        for g in grants:
            typer.echo(f"  autorizado por {(g.actor or {}).get('user')} ({(g.actor or {}).get('role')}) · {g.data.get('justificativa')}"
                       + (f" · acordo {g.data.get('acordo')}" if g.data.get("acordo") else ""))
        if missing and any(e.event_id == a.event_id for e, _ in history.open_items(events)):
            typer.echo(f"  aopkb plano autorizar {run_id} {call_id} --papel {missing[0]} --justificativa \"...\"")


def register(app: typer.Typer) -> None:
    lacuna = typer.Typer(no_args_is_help=True, help="Lacunas e diagnósticos.")
    plano = typer.Typer(no_args_is_help=True, help="Planos e autorizações pontuais.")
    mudanca = typer.Typer(no_args_is_help=True, help="Pedidos de mudança de habilidades.")
    aprendizado = typer.Typer(no_args_is_help=True, help="Análise periódica de rastros.")
    app.add_typer(lacuna, name="lacuna")
    app.add_typer(plano, name="plano")
    app.add_typer(mudanca, name="mudanca")
    app.add_typer(aprendizado, name="aprendizado")

    from .operacao import _after_act

    @lacuna.command("ver")
    @guard
    def lacuna_ver(run_id: str, call_id: str, papel: str = PAPEL, json_: bool = JSON) -> None:
        c = ctx(papel)
        c.access.run(run_id, "consultar lacuna")
        evs, gap = _gap(c.st, run_id, call_id, c.st.trail.events(run_id))
        if json_:
            return out_json([e.__dict__ for e in evs])
        cls = next((e for e in evs if e.type == "failure_classified"), None)
        typer.echo(f"Lacuna em {gap.call_id} · passo {gap.step_id} · linha {gap.line}")
        if cls:
            typer.echo(f"  classificação: {cls.data['class']} · {cls.data['rule']}")
            for r in cls.data.get("reasons", []):
                typer.echo(f"    tentativa: {r}")
        for e in evs:
            if e.type == "investigation_action_executed":
                typer.echo(f"  {e.data['n']:>2} · camada {e.data['camada']} · {e.data['acao']} · {e.data['resumo']}")
            elif e.type == "investigation_action_checked" and not e.data["aprovada"]:
                typer.echo(f"  {e.data['n']:>2} · recusada · {e.data['motivo']}")
        diag = next((e for e in evs if e.type == "diagnosis_finished"), None)
        if diag:
            d = diag.data["diagnostico"]
            typer.echo(f"Diagnóstico ({'conclusivo' if d['conclusivo'] else 'não conclusivo'}): {d['lacuna']}")
            for i, h in enumerate(d["hipoteses"], 1):
                typer.echo(f"  H{i} · {h['descricao']}")
                for ev in h["evidencias"]:
                    typer.echo(f"     evidência {ev['sha256'][:12]} · {ev['tipo']} · {ev['trecho'][:100]}")
            for s in d["proximos_passos"]:
                typer.echo(f"  próximo passo: {s}")

    @lacuna.command("diagnosticar")
    @guard
    def lacuna_diagnosticar(run_id: str, call_id: str, orientacao: str = typer.Option(None, "--orientacao"),
                            papel: str = PAPEL) -> None:
        from aopkb.harness.process import ProcessHarness
        c = ctx(papel, roles=("operador",), act="diagnosticar lacuna")
        c.acting_on(run_id, "diagnosticar lacuna")
        ProcessHarness(c.st).diagnose_gap(run_id, call_id, c.actor, orientacao)
        _after_act(c, run_id)

    @plano.command("ver")
    @guard
    def plano_ver(run_id: str, call_id: str, revisao: int = typer.Option(None, "--revisao"), papel: str = PAPEL) -> None:
        c = ctx(papel)
        c.access.run(run_id, "consultar plano")
        print_plan(c.st, run_id, call_id, revisao)

    @plano.command("revisar")
    @guard
    def plano_revisar(run_id: str, call_id: str, pedido: str = typer.Option(..., "--pedido"), papel: str = PAPEL) -> None:
        from aopkb.harness.process import ProcessHarness
        c = ctx(papel, roles=("operador", "gerente"), act="pedir revisão de plano")
        c.acting_on(run_id, "pedir revisão de plano")
        ProcessHarness(c.st).request_revision(run_id, call_id, c.actor, pedido)
        try:
            _after_act(c, run_id)
        except typer.Exit:
            pass
        print_plan(c.st, run_id, call_id)

    @plano.command("autorizar")
    @guard
    def plano_autorizar(run_id: str, call_id: str, justificativa: str = typer.Option(..., "--justificativa"),
                        acordo: str = typer.Option(None, "--acordo"), papel: str = PAPEL) -> None:
        from aopkb.harness.process import ProcessHarness
        c = ctx(papel)
        c.acting_on(run_id, "autorizar plano")
        ProcessHarness(c.st).authorize(run_id, call_id, c.actor, justificativa, acordo)
        _after_act(c, run_id)

    @plano.command("recusar")
    @guard
    def plano_recusar(run_id: str, call_id: str, justificativa: str = typer.Option(..., "--justificativa"),
                      papel: str = PAPEL) -> None:
        from aopkb.harness.process import ProcessHarness
        c = ctx(papel)
        c.acting_on(run_id, "recusar plano")
        ProcessHarness(c.st).authorize(run_id, call_id, c.actor, justificativa, refuse=True)
        _after_act(c, run_id)

    # -- change requests -------------------------------------------------------------------------------------
    def _crs(c: Any) -> Any:
        from aopkb.skills.changes import ChangeRequests
        return ChangeRequests(c.st.trail, c.st.skills, c.st.sandbox)

    @mudanca.command("listar")
    @guard
    def mudanca_listar(papel: str = PAPEL) -> None:
        c = ctx(papel)
        for d in _crs(c).list():
            if c.access.in_domain(d["skill"].split("/", 1)[0]):
                typer.echo(f"{d['mudanca_id']} · {d['skill']} v{d['versao']} (de {d['base']}) · {d['estado']} · proposta {d['proposta'] or '-'}")

    @mudanca.command("ver")
    @guard
    def mudanca_ver(cid: str, papel: str = PAPEL) -> None:
        c = ctx(papel)
        d = _crs(c).get(cid)
        c.access.acting_in(d["skill"].split("/", 1)[0], "consultar mudança")
        typer.echo(f"{cid} · {d['skill']} v{d['versao']} · ramo {d['ramo']} · {d['estado']}\n  {d['motivo']}")
        if d["testes"]:
            for t in d["testes"]["testes"]:
                typer.echo(f"  {'ok   ' if t['ok'] else 'FALHA'} {t['teste']}")
        typer.echo(_crs(c).diff(cid))

    @mudanca.command("testar")
    @guard
    def mudanca_testar(cid: str, papel: str = PAPEL) -> None:
        c = ctx(papel)
        crs = _crs(c)
        domain = crs.get(cid)["skill"].split("/", 1)[0]
        actor = (c.access.engineering("testar mudança", domain) if c.access.actor.role == "engenharia"
                 else c.access.acting_in(domain, "testar mudança"))
        res = asyncio.run(crs.test(cid, actor))
        for t in res["testes"]:
            typer.echo(f"{'ok   ' if t['ok'] else 'FALHA'} {t['teste']}" + (f" · {t.get('erro')}" if not t["ok"] else ""))
        if not res["ok"]:
            raise typer.Exit(USAGE)

    @mudanca.command("aprovar")
    @guard
    def mudanca_aprovar(cid: str, justificativa: str = typer.Option(..., "--justificativa"), papel: str = PAPEL) -> None:
        from aopkb.learning.proposals import Proposals, record_change_request_decision
        c = ctx(papel, roles=("engenharia",), act="aprovar mudança")
        crs = _crs(c)
        actor = c.access.engineering("aprovar mudança", crs.get(cid)["skill"].split("/", 1)[0])
        tag = asyncio.run(crs.approve(cid, actor, justificativa))
        pid = record_change_request_decision(Proposals(c.st), cid, actor, "aprovada", justificativa)
        typer.echo(f"{cid} aprovado · versão {tag}" + (f" · decisão registrada em {pid}" if pid else ""))

    @mudanca.command("recusar")
    @guard
    def mudanca_recusar(cid: str, justificativa: str = typer.Option(..., "--justificativa"), papel: str = PAPEL) -> None:
        from aopkb.learning.proposals import Proposals, record_change_request_decision
        c = ctx(papel, roles=("engenharia",), act="recusar mudança")
        crs = _crs(c)
        actor = c.access.engineering("recusar mudança", crs.get(cid)["skill"].split("/", 1)[0])
        crs.refuse(cid, actor, justificativa)
        record_change_request_decision(Proposals(c.st), cid, actor, "rejeitada", justificativa)
        typer.echo(f"{cid} recusado")

    # -- learning --------------------------------------------------------------------------------------------
    proposta = next(g.typer_instance for g in app.registered_groups if g.name == "proposta")

    @proposta.command("gerar")
    @guard
    def proposta_gerar(execucao: str = typer.Option(None, "--execucao"), chamada: str = typer.Option(None, "--chamada"),
                       conversa: str = typer.Option(None, "--conversa"), papel: str = PAPEL) -> None:
        from aopkb.learning.candidates import Candidates
        from aopkb.learning.proposals import Proposals

        from .operacao import _print_proposal
        c = ctx(papel, roles=("operador",), act="gerar proposta")
        from aopkb.studio.studio import Studio

        studio = Studio(c.st)
        check = studio.check_text
        if conversa:
            c.access.require_station_wide("gerar proposta de conversa")
            cands = Candidates(c.st, fit_recovery_time=studio.fit_recovery_time)
            pids = asyncio.run(cands.generate_from_conversation(conversa, c.actor, check_aop=check))  # type: ignore[arg-type]
            if not pids and not cands.failures:
                typer.echo(f"{conversa} não tem recuperação de objetivo nem resposta de atendente sem proposta.")
            for pid in pids:
                _print_proposal(Proposals(c.st).get(pid))
            for f in cands.failures:
                typer.echo(f"Sem candidato: {f}", err=True)
            if cands.failures:
                raise typer.Exit(1)
            return
        if not (execucao and chamada):
            fail("informe --execucao e --chamada, ou --conversa")
        assert execucao is not None
        c.acting_on(execucao, "gerar proposta")
        pid = asyncio.run(Candidates(c.st).generate_from_run(execucao, chamada, c.actor, check_aop=check))  # type: ignore[arg-type]
        _print_proposal(Proposals(c.st).get(pid))

    @proposta.command("editar")
    @guard
    def proposta_editar(pid: str, mudanca: int = typer.Option(..., "--mudanca"), aplicar: bool = typer.Option(False, "--aplicar"),
                        papel: str = PAPEL) -> None:
        from aopkb.learning.proposals import Proposals
        c = ctx(papel)
        props = Proposals(c.st)
        p = props.get(pid)
        c.access.proposal(p)
        m = p["mudancas"][mudanca - 1]
        assert c.actor is not None
        if m["dono"] != c.actor.role:
            fail(f"a mudança {mudanca} pertence a {m['dono']}", 3)
        actor = props.curation_actor(p, c.actor, m.get("domain"))
        ext = ".aop" if m["tipo"] == "aop" else ".yaml"
        path = c.st.drafts / f"{pid}-mudanca-{mudanca}{ext}"
        if not aplicar:
            content = m.get("texto") or m.get("novo") or yaml.safe_dump(m.get("arquivos") or {}, allow_unicode=True)
            path.write_text(content, encoding="utf-8")
            typer.echo(f"Edite {path} e depois: aopkb proposta editar {pid} --mudanca {mudanca} --aplicar")
            return
        content = path.read_text(encoding="utf-8")
        fields: dict[str, Any] = {}
        if m["tipo"] == "aop":
            from aopkb.compiler.compiler import compile_text
            from aopkb.studio.coordinated import catalog_with
            from aopkb.studio.studio import CandidateSource
            res = compile_text(content, catalog_with(c.st, p["mudancas"]), CandidateSource(c.st.registry, c.st.trail))
            if res.blueprint is None:
                fail("a edição não compila:\n" + res.render(), 2)
            fields = {"texto": res.text}
        elif "arquivo" in m:
            fields = {"novo": content}
        else:
            fields = {"arquivos": yaml.safe_load(content)}
        props._event(pid, "edicao", actor, {"mudanca": mudanca, "campos": fields})
        typer.echo(f"Mudança {mudanca} de {pid} atualizada; valide de novo: aopkb proposta validar {pid}")

    @proposta.command("validar")
    @guard
    def proposta_validar(pid: str, papel: str = PAPEL, json_: bool = JSON) -> None:
        from aopkb.learning.proposals import Proposals
        from aopkb.studio.coordinated import _summary, validate
        c = ctx(papel)
        c.access.proposal(Proposals(c.st).get(pid))
        report = asyncio.run(validate(c.st, pid, c.actor))
        if json_:
            return out_json(report)
        s = _summary(report)
        typer.echo(f"Validação de {pid}: {'ok' if report['ok'] else 'FALHOU'}")
        typer.echo(f"  compilação: {s['compilacao']} · catálogo: {s['catalogo']} · regressão: {s['regressao']}")
        for x in s["skills"]:
            typer.echo(f"  sandbox: {x}")
        for x in s["contrafactual"]:
            typer.echo(f"  replay contrafactual: {x}")
        for comp in report["compilacao"]:
            if not comp["ok"]:
                typer.echo(f"  não compila: {comp['aop']}\n{comp['erros']}", err=True)
        for r in report["regressao"]:
            if not r["ok"]:
                typer.echo(f"  caso falhou: {r['aop']} {r['caso']}: {r['detalhe']}", err=True)
        if not report["ok"]:
            raise typer.Exit(USAGE)

    @proposta.command("publicar")
    @guard
    def proposta_publicar(pid: str, papel: str = PAPEL) -> None:
        from aopkb.learning.proposals import Proposals
        from aopkb.studio.coordinated import publish
        c = ctx(papel)
        c.access.proposal(Proposals(c.st).get(pid))
        done = asyncio.run(publish(c.st, pid, c.actor))
        typer.echo(f"Publicação coordenada de {pid}:")
        for d in done:
            typer.echo(f"  {d['artefato']} · {d.get('versao') or ''} · commit {(d.get('commit') or '')[:10]}"
                       + (f" · por {d['por']}" if d.get("por") else ""))
            for h in d.get("homologacoes", []):
                typer.echo(f"    homologação {h['chamador']} → v{h['resolvida']}: {'ok' if h['ok'] else 'falhou'}")

    @aprendizado.command("analisar")
    @guard
    def aprendizado_analisar(desde: str = typer.Option(None, "--desde"), papel: str = PAPEL) -> None:
        c = ctx(papel)
        groups: dict[tuple[str, int | None, str], list[str]] = {}
        for run in c.access.runs():
            if run["test"] or (desde and run["at"] < desde):
                continue
            for e in c.st.trail.events(run["run_id"]):
                if e.type in ("answer_accepted", "gap_detected", "local_adjustment"):
                    groups.setdefault((run["aop"], e.line, e.type), []).append(run["run_id"])
        recurring = {k: v for k, v in groups.items() if len(v) >= 2}
        for (aop, line, kind), runs in sorted(recurring.items(), key=lambda x: -len(x[1])):
            typer.echo(f"{aop} · linha {line} · {kind} · {len(runs)} ocorrências ({', '.join(sorted(set(runs))[:5])})")
        pids = []
        if c.actor and c.actor.role == "operador" and c.access.station_wide:
            from aopkb.learning.candidates import Candidates
            from aopkb.learning.proposals import Proposals

            from .operacao import _print_proposal
            pids = asyncio.run(Candidates(c.st).generate_from_analysis(desde, c.actor))
            for pid in pids:
                _print_proposal(Proposals(c.st).get(pid))
        if not recurring and not pids:
            typer.echo("Nenhum padrão recorrente desde a data.")

    @app.command()
    @guard
    def indicadores(aop: str = typer.Option(None, "--aop"), relatorio: Path = typer.Option(None, "--relatorio"),
                    papel: str = PAPEL, json_: bool = JSON) -> None:
        """Indicadores e relatório, sem execuções de teste."""
        from aopkb.learning.indicators import compute, report
        c = ctx(papel)
        ind = compute(c.st, aop, access=c.access)
        if relatorio:
            relatorio.write_text(report(ind), encoding="utf-8")
            if not json_:
                typer.echo(f"Relatório gravado: {relatorio}")
        if json_:
            return out_json(ind)
        typer.echo(report(ind))


__all__ = ["fmt_value", "history", "print_plan", "register", "show_time"]
