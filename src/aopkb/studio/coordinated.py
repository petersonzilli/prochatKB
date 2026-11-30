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
from dataclasses import dataclass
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


@dataclass(frozen=True)
class Change:
    kind: str
    artifact: str
    data: dict[str, Any]
    files: dict[str, str]
    draft: str | None

    def write_files(self, base: Path) -> None:
        for rel, text in self.files.items():
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")


def ordered_changes(changes: list[dict[str, Any]]) -> list[Change]:
    result = []
    for data in sorted(changes, key=lambda change: ORDER.get(change["tipo"], 9)):
        kind = data["tipo"]
        files = {data["arquivo"]: data["novo"]} if "arquivo" in data else data["arquivos"] if kind in FILE_KINDS else {}
        draft = data["aop"].rsplit("/", 1)[1] if kind == "aop" else None
        result.append(Change(kind, data["artefato"], data, files, draft))
    return result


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
        for change in ordered_changes(changes):
            for rel, text in change.files.items():
                if rel.startswith("catalogos/"):
                    path = Path(tmp) / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(text, encoding="utf-8")
        return load(root)


def _write_draft(st: Any, change: Change, draft: str) -> None:
    (st.drafts / f"{draft}.aop").write_text(change.data["texto"], encoding="utf-8")


def _apply(st: Any, changes: list[Change], skill_branches: dict[str, dict[str, Any]]) -> list[str]:
    """Apply the change set to the validation station and return its draft names."""
    drafts = []
    for change in changes:
        if change.kind == "skill":
            from aopkb.skills.changes import tag_branch_copy

            branch = skill_branches[change.data["mudanca_id"]]
            tag_branch_copy(st.home / "skills", branch["ramo"], f"{branch['skill']}@{branch['versao']}")
        elif change.files:
            change.write_files(st.base)
        elif change.draft is not None:
            _write_draft(st, change, change.draft)
            drafts.append(change.draft)
    return drafts


def _file_problems(changes: list[Change], cat: Any) -> list[str]:
    """Approved answers cite existing sources and contain their mandatory passages; a conversation policy renders
    confirmations only with modelo_fixo (catalogs §13)."""
    import yaml

    out = []
    for change in changes:
        if change.kind not in ("resposta", "politica_conversa"):
            continue
        for rel, content in change.files.items():
            try:
                data = yaml.safe_load(content) or {}
            except yaml.YAMLError as exc:
                out.append(f"{rel}: YAML inválido: {exc}")
                continue
            if change.kind == "resposta":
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
    proposal = Proposals(station).get(pid)
    return await _validate(station, proposal, ordered_changes(proposal["mudancas"]), actor)


async def _validate(station: Any, p: dict[str, Any], changes: list[Change], actor: Actor) -> dict[str, Any]:
    from aopkb.gateway.app import create_app
    from aopkb.skills.changes import ChangeRequests
    from aopkb.station.station import Station

    props = Proposals(station)
    pid = p["proposta_id"]
    crs = ChangeRequests(station.trail, station.skills, station.sandbox)
    skill_ids = [change.data["mudanca_id"] for change in changes if change.kind == "skill"]
    branches = {cid: crs.get(cid) for cid in skill_ids}
    report: dict[str, Any] = {"compilacao": [], "catalogo": [], "skills": [], "regressao": [], "contrafactual": [], "ok": True}
    with tempfile.TemporaryDirectory(prefix="aopkb-validacao-") as tmp:
        home = Path(tmp) / "estacao"
        _copy_station(station, home)
        tst = Station(home, gateway_transport=httpx.ASGITransport(app=create_app(home)), browser="http", failure_delay=0)
        try:
            drafts = _apply(tst, changes, branches)
            cat = tst.catalog()
            problems = validate_catalog(cat, functions_in_code=tst.functions.names(), skill_exists=tst.skills.exists)
            report["catalogo"] = problems + _file_problems(changes, cat)
            for cid, d in branches.items():
                result = await tst.sandbox.test(f"{d['skill']}@{d['versao']}")
                report["skills"].append({"pedido": cid, "ok": result.ok, "testes": result.tests})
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
            published = tst.registry.all_latest()
            for published_bp in published:
                if any(c.aop == published_bp.aop for c in candidates):
                    continue
                res = compile_text(print_text(published_bp)[0], cat, src, published=[b for b in published if b.aop != published_bp.aop],
                                   distinct=tst.registry.distinct_codes())
                report["compilacao"].append({"aop": published_bp.ref, "ok": res.blueprint is not None, "erros": res.render()})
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
    pub = Publisher(station.registry)
    with pub.locked():
        return await _publish(station, pid, actor, pub)


async def _publish(station: Any, pid: str, actor: Actor, pub: Publisher) -> list[dict[str, Any]]:
    props = Proposals(station)
    p = props.get(pid)
    changes = ordered_changes(p["mudancas"])
    approvers = {(change.data["decisao"] or {}).get("por", {}).get("user") for change in changes}
    if actor.user not in approvers:
        raise Refused("publica a proposta quem aprovou alguma de suas mudanças", "papel")
    if p["estado"] != "aprovada":
        raise AopkbError(f"{pid} está {p['estado']}; publica-se uma proposta aprovada")
    report = await _validate(station, p, changes, actor)
    if not report["ok"]:
        raise AopkbError(f"a validação conjunta falhou; nada foi publicado: {_summary(report)}")
    current = props.get(pid)
    if current["estado"] != "aprovada" or current["mudancas"] != p["mudancas"]:
        raise AopkbError(f"{pid} mudou durante a validação; confirme o conjunto aprovado e tente novamente")
    studio = Studio(station)
    done: list[dict[str, Any]] = []
    for change in changes:
        who = (change.data["decisao"] or {}).get("por") or {}
        owner = Actor("usuario", user=who.get("user"), role=who.get("role"))
        if change.kind == "skill":
            cid = change.data["mudanca_id"]
            tag = next((e["data"]["tag"] for e in _cr(station, cid)["historico"] if e["data"].get("tag")), None)
            if tag is None:
                raise AopkbError(f"o pedido {cid} não foi aprovado e etiquetado")
            commit = station.skills.git.run("rev-list", "-n", "1", tag)
            done.append({"artefato": change.artifact, "versao": tag, "commit": commit})
        elif change.files:
            done.append(_publish_files(station, pub, change, owner, pid))
        elif change.draft is not None:
            _write_draft(station, change, change.draft)
            res = await studio.publish(change.draft, owner, proposals=[pid], via_proposal=True)
            done.append({"artefato": change.artifact, "versao": res.blueprint.ref, "commit": res.commit, "por": owner.user,
                         "homologacoes": res.homologations})
    for artifact in done:
        published = {"versao": artifact.get("versao") or artifact["artefato"], "commit": artifact.get("commit") or ""}
        if published not in p["publicacoes"]:
            props._event(pid, "publicacao", actor, published)
    props._event(pid, "estado", actor, {"para": "publicada"})
    return done


def _publish_files(station: Any, pub: Publisher, change: Change, owner: Actor, pid: str) -> dict[str, Any]:
    user, role = owner.user or "", owner.role or ""
    message = f"{change.kind}: {change.artifact}"
    full = pub.file_message(message, user, role, [pid])
    commit = pub.find_commit(change.files, full, user)
    if commit is not None:
        # The Git commit can outlive an interrupted write to the publication index.
        pub.record_publication(change.kind, change.artifact, commit, user, role, [pid], full)
        return {"artefato": change.artifact, "commit": commit, "por": owner.user, "ja_publicado": True}
    change.write_files(station.base)
    if "arquivo" in change.data and pub.includes_files(pub.git.head(), change.files):
        prior = pub.git.last_commit_of(change.data["arquivo"])
        return {"artefato": change.artifact, "commit": prior, "por": owner.user, "ja_publicado": True}
    commit = pub.commit_files(list(change.files), message, user=user, role=role, kind=change.kind,
                              ref=change.artifact, proposals=[pid])
    return {"artefato": change.artifact, "commit": commit, "por": owner.user}


def _cr(station: Any, cid: str) -> dict[str, Any]:
    from aopkb.skills.changes import ChangeRequests
    return ChangeRequests(station.trail, station.skills, station.sandbox).get(cid)
