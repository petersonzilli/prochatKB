"""Domain visibility for authenticated station interfaces."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from aopkb.core.errors import AopkbError, Refused
from aopkb.core.events import Actor, Event
from aopkb.core.ids import domain_of
from aopkb.users.store import User

if TYPE_CHECKING:
    from .station import Station


class Access:
    def __init__(self, station: Station, user: User, actor: Actor) -> None:
        self.station, self.user, self.actor = station, user, actor

    @property
    def station_wide(self) -> bool:
        return self.actor.domain is None and self.actor.role in self.user.grants

    def in_domain(self, domain: str) -> bool:
        return self.actor.domain in (None, domain) and self.user.can_operate_in(self.actor.role or "", domain)

    def refuse(self, act: str, reason: str, run_id: str | None = None) -> Refused:
        data = {"act": act, "reason": reason}
        if run_id is not None:
            data["execucao"] = run_id
        self.station.trail.append(Event("act_refused", actor=self.actor.to_obj(), data=data))
        return Refused(reason, "dominio")

    def require_station_wide(self, act: str) -> None:
        if not self.station_wide:
            raise self.refuse(act, f"{act} exige um papel com acesso à estação inteira")

    def acting_in(self, domain: str, act: str) -> Actor:
        if not self.in_domain(domain):
            raise self.refuse(act, f"{act} exige uma concessão no domínio {domain}")
        return replace(self.actor, domain=domain)

    def engineering(self, act: str, domain: str | None = None) -> Actor:
        active = self.actor.domain
        if domain is None:
            domain = active
        if domain is None:
            scopes = self.user.domains_for("engenharia")
            if "engenharia" in self.user.grants:
                domain = "comum"
            elif len(scopes) == 1:
                domain = scopes[0]
            else:
                raise AopkbError(f"escolha o domínio ativo com --dominio ({', '.join(scopes)})")
        grant = "engenharia" if domain == "comum" else f"engenharia@{domain}"
        if self.actor.role != "engenharia" or not self.user.active or grant not in self.user.grants or active not in (None, domain):
            raise self.refuse(act, f"{act} exige a concessão {grant} no escopo ativo")
        return replace(self.actor, domain=domain)

    def runs(self) -> list[dict[str, Any]]:
        if not self.station_wide and self.actor.domain is None:
            scopes = self.user.domains_for(self.actor.role or "")
            if len(scopes) > 1:
                raise AopkbError(f"escolha o domínio ativo com --dominio ({', '.join(scopes)})")
        return [row for row in self.station.trail.runs() if self.in_domain(run_domain(row))]

    def run(self, run_id: str, act: str) -> dict[str, Any]:
        row = self.station.trail.run_row(run_id)
        if row is not None and self.in_domain(run_domain(row)):
            return row
        if row is None and self.station_wide:
            raise AopkbError(f"execução não encontrada: {run_id}")
        raise self.refuse(act, "execução fora do domínio ativo ou sem acesso", run_id if row else None)

    def run_evidence(self, run_id: str, digest: str) -> None:
        self.run(run_id, "ler evidência")
        if not any(digest in event.evidence for event in self.station.trail.events(run_id)):
            raise self.refuse("ler evidência", "a evidência não está vinculada à execução", run_id)

    def sees_proposal(self, proposal: dict[str, Any]) -> bool:
        if self.station_wide:
            return True
        if self.actor.role == "engenharia":
            return any(change["dono"] == "engenharia" and self.in_domain(change.get("domain") or "comum")
                       for change in proposal["mudancas"])
        curation = proposal.get("dominio_curadoria")
        if curation and self.actor.role == "arquiteto":
            return self.in_domain(curation)
        domain = proposal.get("dominio_origem") or curation
        if domain is None and proposal.get("aop"):
            domain = domain_of(proposal["aop"])
        if domain is not None:
            return self.in_domain(domain)
        return any(change.get("domain") and change["dono"] == self.actor.role and self.in_domain(change["domain"])
                   for change in proposal["mudancas"])

    def proposal(self, proposal: dict[str, Any]) -> None:
        if not self.sees_proposal(proposal):
            raise self.refuse("consultar proposta", "proposta fora do domínio ativo ou sem acesso")

    def proposal_evidence(self, proposal: dict[str, Any], digest: str) -> None:
        self.proposal(proposal)
        linked = set(proposal.get("evidencias") or ())
        linked.update(event["data"].get("evidencia") for event in proposal["historico"] if event["type"] == "validacao")
        if digest not in linked:
            raise self.refuse("ler evidência da proposta", "a evidência não está vinculada à proposta")


def run_domain(row: dict[str, Any]) -> str:
    return row.get("domain") or domain_of(row["aop"])
