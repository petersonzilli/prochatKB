"""Validation and coordinated publication of a proposal's change set (learning §7, §9).

Validation runs in a temporary copy of the station with every change applied: the
changed AOPs and every impacted AOP compile, the catalog validates, the skill's tests
run in the sandbox, the regression cases of impacted AOPs run in controlled mode, and
the origin case is replayed counterfactually. Nothing is committed until every change
is approved; then each artifact is committed in dependency order by its approving owner."""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

import httpx

from aopkb.catalog.loader import validate as validate_catalog
from aopkb.compiler.compiler import compile_text
from aopkb.core import jsonutil
from aopkb.core.errors import AopkbError, Refused
from aopkb.core.events import Actor
from aopkb.language.printer import print_text
from aopkb.learning.proposals import Proposals
from aopkb.registry.publication import Publisher

from .studio import CandidateSource, Studio

ORDER = {"skill": 0, "integracao": 1, "roteiro": 1, "vocabulario": 2, "fonte": 2, "guardrail": 2, "supervisao": 2,
         "resposta": 2, "politica_conversa": 2, "teste": 3, "aop": 4}
FILE_KINDS = ("teste", "resposta", "politica_conversa")  # changes that add whole files


def _copy_station(src: Any, dest: Path) -> None:
    dest.mkdir(parents=True)
    for d in ("base", "skills", "controlado", "rascunhos"):
        if (src.home / d).exists():
            shutil.copytree(src.home / d, dest / d, symlinks=True)
    for d in ("evidencias", "sandbox", "manual", "conducao", "cache"):
        (dest / d).mkdir(exist_ok=True)
    a = sqlite3.connect(src.home / "trilha.sqlite")
    b = sqlite3.connect(dest / "trilha.sqlite")
    a.backup(b)
    a.close()
    b.close()


def catalog_with(station: Any, changes: list[dict[str, Any]]) -> Any:
    """The catalog with a proposal's catalog changes applied, to compile one of its AOPs as it will be published:
    an AOP edited in a proposal may use a field the same proposal adds to the vocabulary."""
    from aopkb.catalog.loader import load

    with tempfile.TemporaryDirectory(prefix="aopkb-catalogo-") as tmp:
        root = Path(tmp) / "catalogos"
        shutil.copytree(station.base / "catalogos", root)
        for m in changes:
            if "arquivo" in m and str(m["arquivo"]).startswith("catalogos/"):
                (Path(tmp) / m["arquivo"]).write_text(m["novo"], encoding="utf-8")
        return load(root)

def _apply(st: Any, changes: list[dict[str, Any]], skill_branches: dict[str, str]) -> list[Any]:
    """Applies the change set to a station folder. Returns the candidate blueprints' drafts."""
    drafts = []
    for m in sorted(changes, key=lambda c: ORDER.get(c["tipo"], 9)):
        if m["tipo"] == "skill":
            from aopkb.skills.changes import tag_branch_copy
            d = skill_branches[m["mudanca_id"]]
            tag_branch_copy(st.home / "skills", d["ramo"], f"{d['skill']}@{d['versao']}")
        elif "arquivo" in m:
            (st.base / m["arquivo"]).write_text(m["novo"], encoding="utf-8")
        elif m["tipo"] in FILE_KINDS:
            for rel, content in m["arquivos"].items():
                path = st.base / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
        elif m["tipo"] == "aop":
            name = m["aop"].rsplit("/", 1)[1]
            (st.drafts / f"{name}.aop").write_text(m["texto"], encoding="utf-8")
            drafts.append(name)
    return drafts


def _file_problems(st: Any, changes: list[dict[str, Any]], cat: Any) -> list[str]:
    """Approved answers cite existing sources and contain their mandatory passages; a conversation policy renders
    confirmations only with modelo_fixo (catalogs §13)."""
    import yaml

    out = []
    for m in changes:
        for rel, content in (m.get("arquivos") or {}).items() if m["tipo"] in ("resposta", "politica_conversa") else []:
            try:
                data = yaml.safe_load(content) or {}
            except yaml.YAMLError as exc:
                out.append(f"{rel}: YAML inválido: {exc}")
                continue
            if m["tipo"] == "resposta":
                text = " ".join(str(data.get("texto") or "").split())
                for t in data.get("trechos_literais") or []:
                    if " ".join(str(t).split()) not in text:
                        out.append(f"{rel}: o trecho obrigatório não está no texto: {str(t)[:60]}")
                for f in data.get("fontes") or []:
                    if f not in cat.sources:
                        out.append(f"{rel}: fonte desconhecida: {f}")
                if data.get("parafrase", "proibida") not in ("permitida", "proibida"):
                    out.append(f"{rel}: parafrase é permitida ou proibida")
            else:
                conf = (data.get("renderizacao") or {}).get("confirmacoes")
                if conf not in (None, "modelo_fixo"):
                    out.append(f"{rel}: confirmações só se renderizam com modelo_fixo")
    return out


async def validate(station: Any, pid: str, actor: Actor) -> dict[str, Any]:
    from aopkb.gateway.app import create_app
    from aopkb.skills.changes import ChangeRequests
    from aopkb.station.station import Station

    props = Proposals(station)
    p = props.get(pid)
    crs = ChangeRequests(station.trail, station.skills, station.sandbox)
    branches = {m["mudanca_id"]: crs.get(m["mudanca_id"]) for m in p["mudancas"] if m["tipo"] == "skill"}
    report: dict[str, Any] = {"compilacao": [], "catalogo": [], "skills": [], "regressao": [], "contrafactual": [], "ok": True}
    with tempfile.TemporaryDirectory(prefix="aopkb-validacao-") as tmp:
        home = Path(tmp) / "estacao"
        _copy_station(station, home)
        tst = Station(home, gateway_transport=httpx.ASGITransport(app=create_app(home)), browser="http", failure_delay=0)
        try:
            drafts = _apply(tst, p["mudancas"], branches)
            cat = tst.catalog()
            problems = validate_catalog(cat, functions_in_code=tst.functions.names(), skill_exists=tst.skills.exists)
            report["catalogo"] = problems + _file_problems(tst, p["mudancas"], cat)
            for cid, d in branches.items():
                res = await tst.sandbox.test(f"{d['skill']}@{d['versao']}")
                report["skills"].append({"pedido": cid, "ok": res.ok, "testes": res.tests})
            studio = Studio(tst)
            candidates = []
            for name in drafts:
                res = studio.compile(name)
                blocked = Studio(station).policy_problems(res) if res.blueprint is not None else ""
                report["compilacao"].append({"aop": name, "ok": res.blueprint is not None and not blocked,
                                             "erros": blocked or res.render()})
                if res.blueprint is not None:
                    candidates.append(res.blueprint)
            src = CandidateSource(tst.registry, tst.trail, candidates)
            for bp in tst.registry.all_latest():
                if any(c.aop == bp.aop for c in candidates):
                    continue
                res = compile_text(print_text(bp)[0], cat, src, published=[b for b in tst.registry.all_latest() if b.aop != bp.aop],
                                   distinct=tst.registry.distinct_codes())
                report["compilacao"].append({"aop": bp.ref, "ok": res.blueprint is not None, "erros": res.render()})
            impacted = {a.rsplit(".v", 1)[0] for imp in p["impacto"].values() for a in imp.get("aops", [])}
            impacted |= {c.aop for c in candidates}
            for aop in sorted(impacted):
                bp = next((c for c in candidates if c.aop == aop), None) or tst.registry.get(aop, tst.registry.latest(aop) or 0)
                if bp is None:
                    continue
                for case in await studio.run_cases(bp, src, actor):
                    report["regressao"].append({"aop": bp.ref, "caso": case.case, "ok": case.ok, "detalhe": case.detail})
            report["contrafactual"] = await counterfactual(station, tst, p, src, actor)
        finally:
            tst.close()
    report["ok"] = (not report["catalogo"] and all(c["ok"] for c in report["compilacao"]) and all(s["ok"] for s in report["skills"])
                    and all(r["ok"] for r in report["regressao"])
                    and all(c["resultado"] in ("melhorou", "igual") for c in report["contrafactual"]))
    ev = station.trail.put_evidence(jsonutil.dumps(report, indent=1).encode(), kind="validacao", media_type="application/json",
                                    label=f"validação de {pid}")
    props._event(pid, "validacao", actor, {"ok": report["ok"], "evidencia": ev.sha256, "resumo": _summary(report)})
    return report


async def counterfactual(station: Any, tst: Any, p: dict[str, Any], src: Any, actor: Actor) -> list[dict[str, Any]]:
    """The origin cases run again with the candidate, in controlled mode, and are compared with the record."""
    from aopkb.harness.process import ProcessHarness

    out = []
    for origin in [o for o in p["origens"] if o.get("tipo") == "extensao"]:
        events = station.trail.events(origin["execucao"])
        started = next(e for e in events if e.type == "call_started" and e.call_id == origin["chamada"])
        recorded = next((e.data.get("outcome") for e in events if e.type == "call_finished" and e.call_id == origin["chamada"]), None)
        inputs = {k: v["v"] for k, v in started.data["inputs"].items()}
        aop, version = started.data["aop"], started.data["version"]
        bp = src.get(aop, version)
        h = ProcessHarness(tst, poll_interval=0.02)
        rep = await h.start(aop, version, inputs, actor, mode="controlado", supervision="excecao", test=True, source=src,
                            resolutions=src.resolutions(bp))
        evs = tst.trail.events(rep.run_id)
        gap = any(e.type == "gap_detected" for e in evs)
        if rep.state == "concluida" and rep.outcome == "concluido" and not gap:
            result, why = "melhorou", "resolvido sem agência"
        elif rep.outcome == recorded:
            result, why = "igual", "mesmo desfecho"
        else:
            result, why = "diferente", f"desfecho {rep.outcome or rep.state}, gravado {recorded}"
        out.append({"execucao": origin["execucao"], "chamada": origin["chamada"], "aop": f"{aop}.v{version}",
                    "gravado": recorded, "com_candidato": rep.outcome or rep.state, "lacuna": gap, "resultado": result,
                    "motivo": why, "observacoes": "ações sem gravação executadas em modo controlado"})
    return out


def _summary(r: dict[str, Any]) -> dict[str, Any]:
    return {"compilacao": f"{sum(c['ok'] for c in r['compilacao'])}/{len(r['compilacao'])}",
            "catalogo": "válido" if not r["catalogo"] else f"{len(r['catalogo'])} problema(s)",
            "skills": [f"{s['pedido']}: {'ok' if s['ok'] else 'falha'}" for s in r["skills"]],
            "regressao": f"{sum(x['ok'] for x in r['regressao'])}/{len(r['regressao'])}",
            "contrafactual": [f"{c['execucao']} {c['chamada']}: {c['resultado']} ({c['motivo']})" for c in r["contrafactual"]]}


async def publish(station: Any, pid: str, actor: Actor) -> list[dict[str, Any]]:
    """Coordinated publication: joint validation, then one commit per artifact in dependency order,
    each by the owner who approved it."""
    props = Proposals(station)
    p = props.get(pid)
    approvers = {(m["decisao"] or {}).get("por", {}).get("user") for m in p["mudancas"]}
    if actor.user not in approvers:
        raise Refused("publica a proposta quem aprovou alguma de suas mudanças", "papel")
    if p["estado"] != "aprovada":
        raise AopkbError(f"{pid} está {p['estado']}; publica-se uma proposta aprovada")
    report = await validate(station, pid, actor)
    if not report["ok"]:
        raise AopkbError(f"a validação conjunta falhou; nada foi publicado: {_summary(report)}")
    pub = Publisher(station.registry)
    done = []
    for m in sorted(p["mudancas"], key=lambda c: ORDER.get(c["tipo"], 9)):
        who = (m["decisao"] or {}).get("por") or {}
        owner = Actor("usuario", user=who.get("user"), role=who.get("role"))
        if m["tipo"] == "skill":
            tag = next((e["data"].get("tag") for e in _cr(station, m["mudanca_id"])["historico"] if e["data"].get("tag")), None)
            if tag is None:
                raise AopkbError(f"o pedido {m['mudanca_id']} não foi aprovado e etiquetado")
            done.append({"artefato": m["artefato"], "versao": tag, "commit": station.skills.git.run("rev-list", "-n", "1", tag)})
        elif "arquivo" in m:
            if (station.base / m["arquivo"]).read_text(encoding="utf-8") == m["novo"]:
                done.append({"artefato": m["artefato"], "commit": station.registry.git.last_commit_of(m["arquivo"]),
                             "por": owner.user, "ja_publicado": True})   # a retry after a partial publication
                continue
            (station.base / m["arquivo"]).write_text(m["novo"], encoding="utf-8")
            commit = pub.commit_files([m["arquivo"]], f"{m['tipo']}: {m['artefato']}", user=owner.user or "",
                                      role=owner.role or "", kind=m["tipo"], ref=m["artefato"], proposals=[pid])
            done.append({"artefato": m["artefato"], "commit": commit, "por": owner.user})
        elif m["tipo"] in FILE_KINDS:
            for rel, content in m["arquivos"].items():
                path = station.base / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            commit = pub.commit_files(list(m["arquivos"]), f"{m['tipo']}: {m['artefato']}", user=owner.user or "",
                                      role=owner.role or "", kind=m["tipo"], ref=m["artefato"], proposals=[pid])
            done.append({"artefato": m["artefato"], "commit": commit, "por": owner.user})
        elif m["tipo"] == "aop":
            name = m["aop"].rsplit("/", 1)[1]
            (station.drafts / f"{name}.aop").write_text(m["texto"], encoding="utf-8")
            res = await Studio(station).publish(name, owner, proposals=[pid], via_proposal=True)
            done.append({"artefato": m["artefato"], "versao": res.blueprint.ref, "commit": res.commit, "por": owner.user,
                         "homologacoes": res.homologations})
    for d in done:
        props._event(pid, "publicacao", actor, {"versao": d.get("versao") or d["artefato"], "commit": d.get("commit") or ""})
    props._event(pid, "estado", actor, {"para": "publicada"})
    return done


def _cr(station: Any, cid: str) -> dict[str, Any]:
    from aopkb.skills.changes import ChangeRequests
    return ChangeRequests(station.trail, station.skills, station.sandbox).get(cid)
