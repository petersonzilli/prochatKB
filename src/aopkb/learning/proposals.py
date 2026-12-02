"""Proposals (learning §5-§6), phase 1a: from interventions and manually completed cases,
curated, decided by each change's owner and linked to the version that serves them.
Learning never changes the base (R4)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from aopkb.core import jsonutil
from aopkb.core.errors import AopkbError, Refused
from aopkb.core.events import Actor, Event
from aopkb.trail.store import utcnow

OWNER = {"aop": "arquiteto", "vocabulario": "arquiteto", "fonte": "arquiteto", "teste": "arquiteto",
         "integracao": "engenharia", "roteiro": "engenharia", "skill": "engenharia",
         "guardrail": "politica", "regra": "politica", "supervisao": "politica", "resposta": "politica",
         "politica_conversa": "canal"}
INTERVENTIONS = ("answer_accepted", "local_adjustment", "retry_requested", "assistance_finished", "interrupt_expired")


class Proposals:
    def __init__(self, station: Any) -> None:
        self.st = station
        self.trail = station.trail

    # -- reading ----------------------------------------------------------------------------------
    def get(self, pid: str) -> dict[str, Any]:
        rows = self.trail.select("SELECT * FROM propostas WHERE proposta_id=?", (pid,))
        if not rows:
            raise AopkbError(f"proposta não encontrada: {pid}")
        p = jsonutil.loads(rows[0]["data"])
        p["proposta_id"], p["aberta_em"] = pid, rows[0]["at"]
        p["historico"] = [dict(e, data=jsonutil.loads(e["data"] or "{}"), actor=jsonutil.loads(e["actor"] or "{}"))
                          for e in self.trail.select("SELECT * FROM proposta_eventos WHERE proposta_id=? ORDER BY id", (pid,))]
        state = "aberta"
        decisions: dict[int, dict[str, Any]] = {}
        pubs = []
        for e in p["historico"]:
            if e["type"] == "estado":
                state = e["data"]["para"]
            elif e["type"] == "decisao":
                decisions[int(e["data"]["mudanca"])] = {**e["data"], "por": e["actor"]}
            elif e["type"] == "publicacao":
                pubs.append(e["data"])
            elif e["type"] == "edicao":
                m = p["mudancas"][int(e["data"]["mudanca"]) - 1]
                m.update(e["data"]["campos"])
                m["editada_por"] = e["actor"]
                decisions.pop(int(e["data"]["mudanca"]), None)   # an edit voids the change's decision
                if state == "aprovada":
                    state = "em_revisao"
        for i, m in enumerate(p["mudancas"], 1):
            m["estado"] = decisions.get(i, {}).get("decisao", "pendente")
            m["decisao"] = decisions.get(i)
            if m["tipo"] == "skill" and m["estado"] == "aprovada":
                m["aprovada_pelo_pedido"] = True
        p["estado"], p["publicacoes"] = state, pubs
        return p

    def list(self, state: str | None = None, mine: Actor | None = None) -> list[dict[str, Any]]:
        out = []
        for r in self.trail.select("SELECT proposta_id FROM propostas ORDER BY seq"):
            p = self.get(r["proposta_id"])
            if state and p["estado"] != state:
                continue
            if mine and p["autor"].get("user") != mine.user:
                continue
            out.append(p)
        return out

    def _event(self, pid: str, type_: str, actor: Actor, data: dict[str, Any]) -> None:
        self.trail.insert("proposta_eventos", {"proposta_id": pid, "at": utcnow(), "type": type_,
                                               "actor": jsonutil.dumps(actor.to_obj()), "data": jsonutil.dumps(data)})

    # -- opening ------------------------------------------------------------------------------------
    def open_from_run(self, run_id: str, call_id: str, actor: Actor, *, step: str | None = None, ocorrido: str | None = None,
                      solucao: str | None = None, aplica_se_a: str | None = None, mudanca: str | None = None) -> str:
        if actor.role != "operador":
            raise Refused("abrir uma proposta pede o papel operador", "papel")
        from aopkb.harness.process import ProcessHarness

        calls = ProcessHarness(self.st).subtree(run_id, call_id)
        events = self.trail.events(run_id)
        cands = [e for e in events if e.type in INTERVENTIONS and e.call_id in calls and (step is None or e.step_id == step)]
        if not cands:
            raise AopkbError(f"não há intervenção em {call_id} para originar uma proposta")
        ev = cands[-1]
        started = next(e for e in events if e.type == "call_started" and e.call_id == ev.call_id)
        aop, version = started.data["aop"], started.data["version"]
        rev = self.trail.get_revision(ev.revision_id or started.revision_id)
        bp = rev.blueprint if rev else None
        stp = bp.step(ev.step_id) if bp and ev.step_id else None
        line = stp.line if stp else ev.line
        draft = self._draft(events, ev, bp, stp)
        origins = [{"execucao": run_id, "chamada": ev.call_id, "evento": ev.event_id, "tipo": ev.type}]
        if ev.type == "answer_accepted":
            ans = next((e for e in events if e.event_id == ev.data.get("answer")), None)
            if ans:
                origins.append({"execucao": run_id, "chamada": ans.call_id, "evento": ans.event_id, "tipo": ans.type})
        data = {
            "dominio_de_aprendizado": "procedimental",
            "aop": aop, "versao": version, "passo": ev.step_id, "linha": line,
            "origens": origins,
            "ocorrido": ocorrido or draft["ocorrido"], "solucao": solucao or draft["solucao"],
            "aplicabilidade": aplica_se_a or draft["aplica_se_a"],
            "mudancas": [{"artefato": f"aop:{aop}", "tipo": "aop", "dono": OWNER["aop"], "domain": aop.split(".", 1)[0],
                          "diff": mudanca or draft["mudanca"], "justificativa": draft["justificativa"]}],
            "testes": [], "impacto": {}, "autor": actor.to_obj(),
        }
        seq = self.trail.next_seq("propostas")
        pid = f"P-{seq:04d}"
        self.trail.insert("propostas", {"proposta_id": pid, "seq": seq, "at": utcnow(), "data": jsonutil.dumps(data)})
        self._event(pid, "estado", actor, {"para": "aberta"})
        self.trail.append(Event("learning_event_captured", run_id=run_id, call_id=ev.call_id, step_id=ev.step_id,
                                actor=actor.to_obj(), data={"proposta": pid, "origem": ev.type}))
        return pid

    def _draft(self, events: list[Event], ev: Event, bp: Any, step: Any) -> dict[str, str]:
        out = {"ocorrido": f"Intervenção ({ev.type}) no passo {ev.step_id}.", "solucao": "", "aplica_se_a": "",
               "mudanca": "", "justificativa": "Decisão tomada pela operação no caso."}
        if ev.type == "answer_accepted":
            ans = next((e for e in events if e.event_id == ev.data.get("answer")), None)
            values = (ans.data.get("values") if ans else {}) or {}
            out["solucao"] = "Resposta da operação: " + ", ".join(f"{k} = {v}" for k, v in values.items())
            # a decision at a choice's `outro`: propose adding the value to the case
            sw = self._enclosing_switch(bp, ev.step_id) if bp else None
            if sw is not None:
                taken = next((e for e in events if e.type == "branch_taken" and e.call_id == ev.call_id and e.step_id == sw.id), None)
                value = taken.data.get("value") if taken else None
                chosen = next((v for k, v in values.items() if k.endswith("_escolhido")), None) or next(iter(values.values()), "")
                target = next((s.writes[0] for b in sw.branches for s in b.body if s.kind == "action" and s.op == "assign"),
                              "resultado")
                out["ocorrido"] = (f"A escolha da linha {sw.line} ({sw.by}) recebeu {value!r}, sem caso; a operação decidiu "
                                   f"{chosen}.")
                out["aplica_se_a"] = f"Casos em que {sw.by} = {value}."
                out["mudanca"] = (f"Na escolha da linha {sw.line}, acrescentar o caso:\n"
                                  f"    quando \"{value}\":\n      {target} = {chosen}")
        elif ev.type == "local_adjustment":
            out["ocorrido"] = f"Ajuste local da instrução na linha {ev.line}."
            out["solucao"] = ev.data.get("after", "")
            out["mudanca"] = f"Linha {ev.line}: instrucao: \"{ev.data.get('after', '')}\""
            out["justificativa"] = ev.data.get("justification", "")
        return out

    @staticmethod
    def _enclosing_switch(bp: Any, step_id: str | None) -> Any:
        from aopkb.core.blueprint import walk
        if not step_id:
            return None
        for s in walk(bp.body):
            if s.kind == "switch" and step_id.startswith(s.id + "."):
                return s
        return None

    def open_manual(self, run_id: str, actor: Actor, ocorrido: str, solucao: str, aplica_se_a: str) -> str:
        if actor.role != "operador":
            raise Refused("abrir uma proposta pede o papel operador", "papel")
        run = self.trail.run_row(run_id)
        if run is None:
            raise AopkbError(f"execução não encontrada: {run_id}")
        data = {"dominio_de_aprendizado": "procedimental", "aop": run["aop"], "versao": run["version"], "passo": None,
                "linha": None, "origens": [{"execucao": run_id, "tipo": "caso_manual"}], "ocorrido": ocorrido,
                "solucao": solucao, "aplicabilidade": aplica_se_a,
                "mudancas": [{"artefato": f"aop:{run['aop']}", "tipo": "aop", "dono": "arquiteto",
                              "domain": run["aop"].split(".", 1)[0], "diff": "", "justificativa": solucao}],
                "testes": [], "impacto": {}, "autor": actor.to_obj()}
        seq = self.trail.next_seq("propostas")
        pid = f"P-{seq:04d}"
        self.trail.insert("propostas", {"proposta_id": pid, "seq": seq, "at": utcnow(), "data": jsonutil.dumps(data)})
        self._event(pid, "estado", actor, {"para": "aberta"})
        return pid

    # -- curation and decision -------------------------------------------------------------------------
    def forward(self, pid: str, actor: Actor) -> None:
        if actor.role != "operador":
            raise Refused("encaminhar pede o papel operador", "papel")
        p = self.get(pid)
        if p["estado"] not in ("aberta", "devolvida"):
            raise AopkbError(f"{pid} está {p['estado']}; só uma proposta aberta ou devolvida é encaminhada")
        self._event(pid, "estado", actor, {"para": "em_curadoria"})
        self._event(pid, "estado", actor, {"para": "em_revisao"})

    def decide(self, pid: str, actor: Actor, decision: str, justification: str, change: int | None = None) -> str:
        if decision not in ("aprovada", "mantida_individual", "rejeitada"):
            raise AopkbError("decisão: aprovada, mantida_individual ou rejeitada")
        if not justification.strip():
            raise AopkbError("a justificativa é obrigatória")
        p = self.get(pid)
        if p["estado"] != "em_revisao":
            raise AopkbError(f"{pid} está {p['estado']}; decide-se uma proposta em revisão")
        author = p["autor"]
        opener = (author.get("gerado_por") or {}).get("user")
        if (author.get("user") and author.get("user") == actor.user) or (opener and opener == actor.user):
            raise Refused("ninguém decide uma proposta que abriu ou escreveu", "segregacao")
        if actor.kind != "usuario":
            raise Refused("só uma pessoa decide uma proposta; o agente nunca decide", "segregacao")
        if author.get("kind") == "agente" and decision == "aprovada":
            val = [e for e in p["historico"] if e["type"] == "validacao"]
            if not val or not val[-1]["data"].get("ok"):
                raise Refused("a proposta ainda não passou na validação (aopkb proposta validar)", "validacao")
        idxs = [change] if change else [i for i, m in enumerate(p["mudancas"], 1) if m["dono"] == actor.role]
        if not idxs:
            raise Refused(f"o papel {actor.role} não é dono de nenhuma mudança de {pid}", "papel")
        for i in idxs:
            m = p["mudancas"][i - 1]
            if m["dono"] != actor.role:
                raise Refused(f"a mudança {i} pertence a {m['dono']}; o papel ativo é {actor.role}", "papel")
            if m["tipo"] == "skill" and decision == "aprovada" and not m.get("aprovada_pelo_pedido"):
                raise Refused(f"a mudança {i} é o pedido {m.get('mudanca_id')}: aprove-o com aopkb mudanca aprovar", "fluxo")
            if decision == "mantida_individual" and m["dono"] != "arquiteto":
                raise Refused("só o arquiteto mantém um caso individual", "papel")
            self._event(pid, "decisao", actor, {"mudanca": i, "decisao": decision, "justificativa": justification})
        p = self.get(pid)
        states = [m["estado"] for m in p["mudancas"]]
        if decision == "rejeitada":
            self._event(pid, "estado", actor, {"para": "rejeitada"})
        elif decision == "mantida_individual":
            self._event(pid, "estado", actor, {"para": "mantida_individual"})
        elif all(s == "aprovada" for s in states):
            self._event(pid, "estado", actor, {"para": "aprovada"})
        return self.get(pid)["estado"]

    def return_to_investigation(self, pid: str, actor: Actor, question: str) -> None:
        p = self.get(pid)
        if p["estado"] != "em_revisao":
            raise AopkbError(f"{pid} está {p['estado']}")
        self._event(pid, "estado", actor, {"para": "devolvida", "pergunta": question})

    def check_publishable(self, pids: list[str], bp: Any) -> None:
        for pid in pids:
            p = self.get(pid)
            if p["estado"] not in ("aprovada", "publicada"):
                raise Refused(f"{pid} está {p['estado']}; só uma mudança aprovada é citada numa publicação", "proposta")
            if not any(m["artefato"] == f"aop:{bp.aop}" and m["estado"] == "aprovada" for m in p["mudancas"]):
                raise Refused(f"{pid} não tem mudança aprovada para {bp.aop}", "proposta")

    def mark_published(self, pids: list[str], ref: str, commit: str, actor: Actor) -> None:
        for pid in pids:
            self.complete_publication(pid, [{"versao": ref, "commit": commit}], actor)

    def complete_publication(self, pid: str, artifacts: Sequence[dict[str, str]], actor: Actor) -> None:
        proposal = self.get(pid)
        missing = [artifact for artifact in artifacts if artifact not in proposal["publicacoes"]]
        for artifact in missing:
            self._event(pid, "publicacao", actor, artifact)
        if missing or proposal["estado"] != "publicada":
            self._event(pid, "estado", actor, {"para": "publicada"})


def record_change_request_decision(props: Proposals, cid: str, actor: Actor, decision: str, justification: str) -> str | None:
    """A technical owner's decision on a change request is the decision of the matching change of its proposal."""
    for p in props.list():
        for i, m in enumerate(p["mudancas"], 1):
            if m.get("mudanca_id") == cid:
                props._event(p["proposta_id"], "decisao", actor, {"mudanca": i, "decisao": decision,
                                                                   "justificativa": justification, "pedido": cid})
                q = props.get(p["proposta_id"])
                if q["estado"] == "em_revisao" and all(c["estado"] == "aprovada" for c in q["mudancas"]):
                    props._event(p["proposta_id"], "estado", actor, {"para": "aprovada"})
                if decision == "rejeitada":
                    props._event(p["proposta_id"], "estado", actor, {"para": "rejeitada"})
                return p["proposta_id"]
    return None
