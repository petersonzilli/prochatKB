"""Indicators computed from the trail, without test executions (learning §13)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import datetime
from functools import cache
from typing import TYPE_CHECKING, Any

from aopkb.core.events import Event
from aopkb.core.ids import domain_of

if TYPE_CHECKING:
    from aopkb.station.access import Access

INTERVENTIONS = ("answer_accepted", "local_adjustment", "retry_requested", "assistance_finished", "authorization_granted")

type SharedUsage = dict[str, dict[str, dict[str, int]]]


def _t(iso: str | None) -> datetime | None:
    return datetime.fromisoformat(iso) if iso else None


class _Summary:
    def __init__(self) -> None:
        self.per: dict[str, dict[str, Any]] = defaultdict(lambda: {"execucoes": 0, "sem_lacuna": 0, "lacunas": 0, "extensoes": 0,
                                                                   "intervencoes": defaultdict(int), "trabalho_manual_s": 0.0,
                                                                   "tratamento_excecao_s": []})
        self.gaps_first: dict[str, str] = {}
        self.recorded_gaps: list[tuple[str, str]] = []

    def add(self, run: dict[str, Any], evs: list[Event], *, include_aop: bool) -> None:
        gaps = [e for e in evs if e.type == "gap_detected"]
        self.recorded_gaps.extend((str(g.data.get("integration")), g.at or "") for g in gaps)
        if not include_aop:
            return
        key = f"{run['aop']}.v{run['version']}"
        d = self.per[key]
        d["execucoes"] += 1
        exts = [e for e in evs if e.type == "extension_applied" and e.data.get("kind") == "extensao"]
        d["lacunas"] += len(gaps)
        d["extensoes"] += len(exts)
        if not gaps and not exts:
            d["sem_lacuna"] += 1
        for g in gaps:
            sig = str(g.data.get("integration"))
            self.gaps_first.setdefault(sig, g.at or "")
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

    def summarize(self, props: list[dict[str, Any]]) -> dict[str, Any]:
        outcomes: dict[str, int] = defaultdict(int)
        learning = []
        for p in props:
            outcomes[p["estado"]] += 1
            pubs = [e for e in p["historico"] if e["type"] == "publicacao"]
            if pubs:
                sigs = [str(o.get("integracao")) for o in p["origens"] if o.get("integracao")]
                first = min((self.gaps_first.get(s, "") for s in sigs), default=None)
                learning.append({"proposta": p["proposta_id"], "aberta_em": p["aberta_em"], "publicada_em": pubs[-1]["at"],
                                 "lacunas": sigs,
                                 "dias_proposta_ate_publicacao": round(((_t(pubs[-1]["at"]) - _t(p["aberta_em"])).total_seconds()  # type: ignore[operator]
                                                                        / 86400), 3), "primeira_ocorrencia": first})
        recurrence = sum(any(x["publicada_em"] < at and integration in x["lacunas"] for x in learning)
                         for integration, at in self.recorded_gaps)
        out = {}
        for key, d in self.per.items():
            out[key] = {"execucoes": d["execucoes"],
                        "cobertura_publicada": round(d["sem_lacuna"] / d["execucoes"], 3) if d["execucoes"] else None,
                        "frequencia_de_lacunas": round(d["lacunas"] / d["execucoes"], 3) if d["execucoes"] else None,
                        "extensoes": d["extensoes"], "intervencoes": dict(d["intervencoes"]),
                        "trabalho_manual_por_caso_s": round(d["trabalho_manual_s"] / d["execucoes"], 1) if d["execucoes"] else 0,
                        "tratamento_de_excecao_s": d["tratamento_excecao_s"]}
        return {"por_aop": out, "recorrencia": recurrence, "propostas": dict(outcomes), "aprendizado": learning}


def _add_shared_usage(
    usage: SharedUsage,
    events: list[Event],
    aop: str | None,
    shared: Callable[[str], bool],
    *,
    target_allowed: Callable[[str], bool] | None = None,
) -> None:
    starts = {e.call_id: e for e in events if e.type == "call_started"}
    counted: set[tuple[str, str]] = set()
    for child in starts.values():
        parent = starts.get(child.data.get("parent_call"))
        # Loops and instance extensions also start frames. Only an AOP call counts.
        if parent is None or child.data.get("item") is not None or child.data.get("extension"):
            continue
        while parent is not None and (parent.data.get("extension") or parent.data.get("item") is not None):
            parent = starts.get(parent.data.get("parent_call"))
        if parent is None:
            continue
        target = child.data["aop"]
        if (aop and target != aop) or (target_allowed and not target_allowed(target)):
            continue
        if not child.revision_id or not shared(child.revision_id):
            continue
        caller = domain_of(parent.data["aop"])
        ref = f"{target}.v{child.data['version']}"
        counts = usage.setdefault(ref, {}).setdefault(caller, {"chamadas": 0, "execucoes": 0})
        counts["chamadas"] += 1
        if (ref, caller) not in counted:
            counts["execucoes"] += 1
            counted.add((ref, caller))


def compute(station: Any, aop: str | None = None, since: str | None = None, *, access: Access | None = None) -> dict[str, Any]:
    from aopkb.learning.proposals import Proposals

    trail = station.trail

    @cache
    def shared(revision_id: str) -> bool:
        revision = trail.get_revision(revision_id)
        return revision is not None and revision.blueprint.shared

    total = _Summary()
    by_domain: defaultdict[str, _Summary] = defaultdict(_Summary)
    usage: SharedUsage = {}
    runs = access.runs() if access is not None else trail.runs()
    visible_ids: set[str] = set()
    for row in runs:
        if row["test"]:
            continue
        visible_ids.add(row["run_id"])
        events = trail.events(row["run_id"])
        domain = row.get("domain") or domain_of(row["aop"])
        in_period = since is None or row["at"] >= since
        include_aop = in_period and (aop is None or row["aop"] == aop)
        total.add(row, events, include_aop=include_aop)
        by_domain[domain].add(row, events, include_aop=include_aop)
        if in_period:
            _add_shared_usage(usage, events, aop, shared)
    if access is not None and not access.station_wide:
        # Domain-scoped users also see aggregate calling-domain counts for shared AOPs owned by their active domain.
        for row in trail.runs():
            if row["test"] or row["run_id"] in visible_ids or (since is not None and row["at"] < since):
                continue
            _add_shared_usage(usage, trail.events(row["run_id"]), aop, shared,
                              target_allowed=lambda target: access.in_domain(domain_of(target)))

    proposals = [p for p in Proposals(station).list()
                 if (access is None or access.sees_proposal(p)) and (aop is None or p.get("aop") == aop)]
    proposals_by_domain: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in proposals:
        candidates = (p.get("dominio_origem"), p.get("dominio_curadoria"), domain_of(p["aop"]) if p.get("aop") else None)
        domain = next((d for d in candidates if d and (access is None or access.in_domain(d))), None)
        if domain:
            proposals_by_domain[domain].append(p)

    totals = total.summarize(proposals)
    domains = sorted(d for d in by_domain.keys() | proposals_by_domain.keys()
                     if by_domain[d].per or proposals_by_domain[d])
    totals["por_dominio"] = {domain: by_domain[domain].summarize(proposals_by_domain[domain]) for domain in domains}
    totals["uso_compartilhado"] = {ref: dict(sorted(callers.items())) for ref, callers in sorted(usage.items())}
    return totals


def _details(ind: dict[str, Any]) -> list[str]:
    lines = ["| AOP | Execuções | Cobertura publicada | Lacunas por execução | Extensões | Trabalho manual por caso |",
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
    return lines


def report(ind: dict[str, Any]) -> str:
    lines = ["# Indicadores", "", *_details(ind)]
    if ind.get("por_dominio"):
        lines += ["", "## Indicadores por domínio", ""]
        for domain, metrics in sorted(ind["por_dominio"].items()):
            lines += [f"### {domain}", "", *_details(metrics), ""]
    if ind.get("uso_compartilhado"):
        lines += ["", "## Uso de AOPs compartilhadas", "",
                  "| AOP compartilhada | Domínio chamador | Chamadas | Execuções com chamadas |",
                  "|---|---|---|---|"]
        for ref, callers in sorted(ind["uso_compartilhado"].items()):
            for caller, counts in sorted(callers.items()):
                lines.append(f"| {ref} | {caller} | {counts['chamadas']} | {counts['execucoes']} |")
    return "\n".join(lines) + "\n"
