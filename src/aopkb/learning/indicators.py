"""Indicators computed from the trail, without test executions (learning §13)."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from aopkb.station.access import Access

INTERVENTIONS = ("answer_accepted", "local_adjustment", "retry_requested", "assistance_finished", "authorization_granted")


def _t(iso: str | None) -> datetime | None:
    return datetime.fromisoformat(iso) if iso else None


def compute(station: Any, aop: str | None = None, since: str | None = None, *, access: Access | None = None) -> dict[str, Any]:
    per: dict[str, dict[str, Any]] = defaultdict(lambda: {"execucoes": 0, "sem_lacuna": 0, "lacunas": 0, "extensoes": 0,
                                                          "intervencoes": defaultdict(int), "trabalho_manual_s": 0.0,
                                                          "tratamento_excecao_s": []})
    gaps_first: dict[str, str] = {}
    runs = access.runs() if access else station.trail.runs()
    for run in runs:
        if run["test"] or (aop and run["aop"] != aop) or (since and run["at"] < since):
            continue
        key = f"{run['aop']}.v{run['version']}"
        evs = station.trail.events(run["run_id"])
        d = per[key]
        d["execucoes"] += 1
        gaps = [e for e in evs if e.type == "gap_detected"]
        exts = [e for e in evs if e.type == "extension_applied" and e.data.get("kind") == "extensao"]
        d["lacunas"] += len(gaps)
        d["extensoes"] += len(exts)
        if not gaps and not exts:
            d["sem_lacuna"] += 1
        for g in gaps:
            sig = str(g.data.get("integration"))
            gaps_first.setdefault(sig, g.at or "")
        for e in evs:
            if e.type in INTERVENTIONS:
                d["intervencoes"][f"linha {e.line}"] += 1
        opened = {(e.call_id, e.step_id, e.iteration): e for e in evs if e.type in ("interrupt_opened", "authorization_requested")}
        for e in evs:
            if e.type in ("answer_accepted", "authorization_closed"):
                o = opened.get((e.call_id, e.step_id, e.iteration))
                if o and o.at and e.at:
                    d["trabalho_manual_s"] += (_t(e.at) - _t(o.at)).total_seconds()  # type: ignore[operator]
        for g in gaps:
            closed = [e for e in evs if e.type in ("authorization_closed", "step_paused") and (e.event_id or 0) > (g.event_id or 0)]
            if closed and g.at and closed[0].at:
                d["tratamento_excecao_s"].append((_t(closed[0].at) - _t(g.at)).total_seconds())  # type: ignore[operator]
    from aopkb.learning.proposals import Proposals

    props = [p for p in Proposals(station).list() if access is None or access.sees_proposal(p)]
    outcomes: dict[str, int] = defaultdict(int)
    learning = []
    for p in props:
        outcomes[p["estado"]] += 1
        pubs = [e for e in p["historico"] if e["type"] == "publicacao"]
        if pubs:
            sigs = [str(o.get("integracao")) for o in p["origens"] if o.get("integracao")]
            first = min((gaps_first.get(s, "") for s in sigs), default=None)
            learning.append({"proposta": p["proposta_id"], "aberta_em": p["aberta_em"], "publicada_em": pubs[-1]["at"],
                             "lacunas": sigs,
                             "dias_proposta_ate_publicacao": round(((_t(pubs[-1]["at"]) - _t(p["aberta_em"])).total_seconds()  # type: ignore[operator]
                                                                    / 86400), 3), "primeira_ocorrencia": first})
    recurrence = 0
    for run in runs:
        if run["test"]:
            continue
        for g in [e for e in station.trail.events(run["run_id"]) if e.type == "gap_detected"]:
            served = [x for x in learning if x["publicada_em"] < (g.at or "") and str(g.data.get("integration")) in x["lacunas"]]
            if served:
                recurrence += 1
    out = {}
    for key, d in per.items():
        out[key] = {"execucoes": d["execucoes"],
                    "cobertura_publicada": round(d["sem_lacuna"] / d["execucoes"], 3) if d["execucoes"] else None,
                    "frequencia_de_lacunas": round(d["lacunas"] / d["execucoes"], 3) if d["execucoes"] else None,
                    "extensoes": d["extensoes"], "intervencoes": dict(d["intervencoes"]),
                    "trabalho_manual_por_caso_s": round(d["trabalho_manual_s"] / d["execucoes"], 1) if d["execucoes"] else 0,
                    "tratamento_de_excecao_s": d["tratamento_excecao_s"]}
    return {"por_aop": out, "recorrencia": recurrence, "propostas": dict(outcomes), "aprendizado": learning}


def report(ind: dict[str, Any]) -> str:
    lines = ["# Indicadores", "", "| AOP | Execuções | Cobertura publicada | Lacunas por execução | Extensões | Trabalho manual por caso |",
             "|---|---|---|---|---|---|"]
    for key, d in sorted(ind["por_aop"].items()):
        lines.append(f"| {key} | {d['execucoes']} | {d['cobertura_publicada']} | {d['frequencia_de_lacunas']} | {d['extensoes']} | "
                     f"{d['trabalho_manual_por_caso_s']} s |")
    lines += ["", f"Recorrência de lacunas já servidas por publicação: {ind['recorrencia']}", "",
              "Propostas por estado: " + ", ".join(f"{k}: {v}" for k, v in sorted(ind["propostas"].items())), ""]
    if ind["aprendizado"]:
        lines += ["| Proposta | Aberta em | Publicada em | Dias até publicar |", "|---|---|---|---|"]
        for x in ind["aprendizado"]:
            lines.append(f"| {x['proposta']} | {x['aberta_em']} | {x['publicada_em']} | {x['dias_proposta_ate_publicacao']} |")
    return "\n".join(lines) + "\n"
