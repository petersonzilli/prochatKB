"""Process harness (spec process-harness.md): supervision policy and gates,
input resolution, runs and batches, and the operator's acts on a run."""

from __future__ import annotations

import asyncio
import csv
import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from aopkb.core import history
from aopkb.core.errors import AopkbError, ContractError, Refused
from aopkb.core.events import Actor, Event
from aopkb.core.ports import ActionRequest, StepObserver, StepView
from aopkb.core.types import validate
from aopkb.executor.engine import Executor, RunReport

PRESETS = ("passo_a_passo", "supervisionado", "excecao", "autonomo")
STRICT = {"passo_a_passo": 3, "supervisionado": 2, "excecao": 1, "autonomo": 0}
CONTROL = ("return", "end", "checkpoint")


class SupervisionPolicy:
    """GatePolicy of the four presets (§4.2)."""

    def opens(self, view: StepView, mode: str) -> bool:
        if mode == "passo_a_passo":
            return True
        if view.kind in CONTROL:
            return False
        if mode == "supervisionado":
            return (view.writes_external or view.irreversible or view.klass in ("modelo", "agente")
                    or view.other_domain_call)
        return False


class MissingInputs(AopkbError):
    def __init__(self, missing: dict[str, list[Any]]) -> None:
        lines = []
        for name, cands in missing.items():
            lines.append(f"falta a entrada {name}" + (f"; candidatos: {', '.join(_label(c) for c in cands)}" if cands else ""))
        super().__init__("\n".join(lines))
        self.missing = missing


def _label(c: Any) -> str:
    if isinstance(c, dict):
        return str(c.get("apelido") or c.get("nome_exibicao") or c.get("id") or c)
    return str(c)


@dataclass
class ProcessHarness:
    station: Any
    observer: StepObserver | None = None
    ask: Callable[[str, list[Any]], Any] | None = None  # interactive choice
    poll_interval: float = 0.5
    gates: SupervisionPolicy = field(default_factory=SupervisionPolicy)
    tag: dict[str, Any] = field(default_factory=dict)   # recorded with every act (the conversation's command)

    # -- supervision ------------------------------------------------------------------------
    def default_mode(self, aop: str) -> str:
        sup = self.station.catalog().supervision.get(aop.split(".", 1)[0], {})
        return (sup.get("por_aop") or {}).get(aop, sup.get("padrao", "excecao"))

    def check_mode(self, aop: str, version: int, mode: str, actor: Actor) -> None:
        if mode not in PRESETS:
            raise AopkbError(f"modo de supervisão desconhecido: {mode}. Modos: {', '.join(PRESETS)}")
        default = self.default_mode(aop)
        if STRICT[mode] >= STRICT[default]:
            return
        sup = self.station.catalog().supervision.get(aop.split(".", 1)[0], {})
        if actor.role not in (sup.get("quem_pode_relaxar") or []):
            raise Refused(f"o modo {mode} é mais solto que o padrão {default} de {aop}; só "
                          f"{', '.join(sup.get('quem_pode_relaxar') or ['ninguém'])} pode relaxar", "supervisao")
        crit = ((sup.get("progressao") or {}).get(mode) or {}).get("exige") or {}
        need = int(crit.get("execucoes_sem_lacuna", 0))
        have = self.runs_without_gap(aop, version)
        if have < need:
            raise Refused(f"o modo {mode} exige {need} execuções sem lacuna de {aop}.v{version}; há {have}", "progressao")
        minimum = (sup.get("assinatura_minima") or {}).get(mode)
        if minimum:
            bp = self.station.registry.get(aop, version)
            ext = set(bp.signature.get("extensions", [])) if bp else set()
            if not set(minimum.get("extensoes") or []) <= ext:
                raise Refused(f"a assinatura de {aop}.v{version} não atende o mínimo do modo {mode}", "assinatura")

    def runs_without_gap(self, aop: str, version: int) -> int:
        n = 0
        for run in self.station.trail.runs():
            if run["aop"] != aop or run["version"] != version or run["test"]:
                continue
            evs = self.station.trail.events(run["run_id"])
            if any(e.type == "run_finished" for e in evs) and not any(e.type == "gap_detected" for e in evs):
                n += 1
        return n

    # -- inputs -----------------------------------------------------------------------------------
    async def resolve_inputs(self, bp: Any, inputs: dict[str, Any], actor: Actor, mode: str,
                             defer: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
        """Validates given inputs and resolves missing ones from their resolution source (a single candidate
        with `unica: usar`). With `defer`, what is still missing is left for the requester (§6 of the
        conversational harness) instead of refusing the start."""
        vocab = self.station.catalog().vocab
        meta: dict[str, Any] = {}
        for name, value in list(inputs.items()):
            if name not in bp.inputs:
                raise ContractError(f"{bp.ref} não tem a entrada {name}; entradas: {', '.join(bp.inputs)}")
            try:
                inputs[name] = validate(value, vocab.field_type(name), vocab, name)
            except ContractError as exc:
                raise ContractError(f"entrada inválida: {exc}") from exc
        missing: dict[str, list[Any]] = {}
        for name in bp.inputs:
            if name in inputs:
                continue
            fdef = vocab.fields.get(name)
            if fdef is not None and fdef.padrao is not None:
                continue      # the run takes the field's default at admission (executor §3.1)
            cands: list[Any] = []
            if fdef and fdef.resolucao:
                cands = await self.candidates(fdef.resolucao.candidatos, inputs, actor, mode)
                if len(cands) == 1 and fdef.resolucao.unica == "usar":
                    inputs[name] = validate(cands[0], fdef.tipo, vocab, name)
                    meta[name] = {"origin": {"kind": "resolucao", "integracao": fdef.resolucao.candidatos, "unica": True}}
                    continue
                if cands and self.ask is not None:
                    chosen = self.ask(name, cands)
                    inputs[name] = validate(chosen, fdef.tipo, vocab, name)
                    meta[name] = {"origin": {"kind": "resolucao", "integracao": fdef.resolucao.candidatos, "escolha": True}}
                    continue
            missing[name] = cands
        if missing and not defer:
            raise MissingInputs(missing)
        return inputs, meta

    async def candidates(self, integration: str, inputs: dict[str, Any], actor: Actor, mode: str) -> list[Any]:
        spec = self.station.catalog().integrations[integration]
        args = {k: inputs[k] for k in spec.entradas if k in inputs}
        if "cliente_id" in spec.entradas and "cliente_id" not in args and actor.customer:
            args["cliente_id"] = actor.customer
        if set(spec.entradas) - set(args):
            return []
        port = self.station.ports()[spec.via]
        obs = await port.invoke(ActionRequest(integration=spec, inputs=args, timeout=30, idempotency_key=f"resolucao:{integration}",
                                              data_mode=mode, actor=actor, scope=[spec.recurso]))
        if obs.result != "ok" or not obs.output:
            return []
        out = next(iter(obs.output.values()))
        return list(out or [])

    # -- runs ------------------------------------------------------------------------------------------
    def executor(self) -> Executor:
        return self.station.executor(gates=self.gates, observer=self.observer, poll_interval=self.poll_interval)

    async def start(self, aop: str, version: int | None, inputs: dict[str, Any], actor: Actor, *, mode: str = "controlado",
                    supervision: str | None = None, test: bool = False, source: Any = None,
                    resolutions: dict[str, int] | None = None, channel: str = "processo", defer: bool = False,
                    conversation_id: str | None = None, platform: bool = False) -> RunReport:
        """Starts a run: admission and conduction composed, so the caller receives the first wait or the outcome.
        `defer` leaves missing inputs for the requester; `platform` is for the harness's own instances (the
        conversational router), which no channel starts."""
        run_id = await self.admit(aop, version, inputs, actor, mode=mode, supervision=supervision, test=test, source=source,
                                  resolutions=resolutions, channel=channel, defer=defer, conversation_id=conversation_id,
                                  platform=platform)
        return await self.conduct(run_id, source=source)

    async def admit(self, aop: str, version: int | None, inputs: dict[str, Any], actor: Actor, *, mode: str = "controlado",
                    supervision: str | None = None, test: bool = False, source: Any = None,
                    resolutions: dict[str, int] | None = None, channel: str = "processo", defer: bool = False,
                    conversation_id: str | None = None, platform: bool = False,
                    admission: dict[str, Any] | None = None, every_instruction: bool = False) -> str:
        """Checks the channel, the supervision mode and the inputs, and admits the run without conducting it.
        A conversation's repeated admission of the same turn and command returns the run admitted first."""
        reg = self.station.registry
        if admission is not None and conversation_id:
            prior = self.station.executor(source=source or reg).admitted(conversation_id, admission)
            if prior is not None:
                return prior
        version = version or reg.latest(aop)
        if version is None and source is None:
            raise AopkbError(f"AOP não publicada: {aop}")
        src = source or reg
        bp = src.revision_for(aop, version).blueprint
        if channel not in bp.effective_channels and not platform:
            raise Refused(f"{bp.ref} não é iniciada pelo canal {channel}", "canal")
        sup = supervision or self.default_mode(aop)
        if not test:
            self.check_mode(aop, version, sup, actor)
        values, meta = await self.resolve_inputs(bp, dict(inputs), actor, mode, defer=defer)
        ex = self.station.executor(source=src, gates=self.gates, observer=self.observer, poll_interval=self.poll_interval)
        res = resolutions if resolutions is not None else reg.resolutions(bp)
        deferred = [i for i in bp.inputs if i not in values] if defer else None
        return ex.admit(aop=aop, version=version, inputs=values, actor=actor, data_mode=mode, supervision=sup,
                        resolutions=res, test=test, input_meta=meta, channel=channel, deferred=deferred,
                        conversation_id=conversation_id, admission=admission, every_instruction=every_instruction)

    async def conduct(self, run_id: str, source: Any = None) -> RunReport:
        ex = self.station.executor(source=source or self.station.registry, gates=self.gates, observer=self.observer,
                                   poll_interval=self.poll_interval)
        return await ex.conduct(run_id)

    async def batch(self, aop: str, version: int | None, rows: list[dict[str, Any]], actor: Actor, *, mode: str,
                    supervision: str | None) -> list[RunReport | Exception]:
        out: list[RunReport | Exception] = []
        for row in rows:
            try:
                out.append(await self.start(aop, version, row, actor, mode=mode, supervision=supervision))
            except AopkbError as exc:
                out.append(exc)
        return out

    @staticmethod
    def read_batch(path: Path) -> list[dict[str, Any]]:
        if path.suffix == ".jsonl":
            return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        with path.open(encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    # -- acts ------------------------------------------------------------------------------------------
    def subtree(self, run_id: str, call_id: str | None) -> set[str]:
        events = self.station.trail.events(run_id)
        parents = {e.call_id: e.data.get("parent_call") for e in events if e.type == "call_started"}
        if call_id is None:
            return set(parents)
        if call_id not in parents:
            raise AopkbError(f"chamada desconhecida em {run_id}: {call_id}")
        out = {call_id}
        changed = True
        while changed:
            changed = False
            for c, p in parents.items():
                if p in out and c not in out:
                    out.add(c)
                    changed = True
        return out

    def open_items(self, run_id: str, call_id: str | None, kind: str) -> list[Event]:
        calls = self.subtree(run_id, call_id)
        return [e for e, k in history.open_items(self.station.trail.events(run_id)) if k == kind and e.call_id in calls]

    def refuse(self, run_id: str, actor: Actor, act: str, reason: str, call_id: str | None = None) -> Refused:
        self.station.trail.append(Event("act_refused", run_id=run_id, call_id=call_id, actor=actor.to_obj(),
                                        data={"act": act, "reason": reason}))
        return Refused(reason)

    def execution_actor(self, run_id: str, actor: Actor, act: str, call_id: str | None = None) -> Actor:
        if actor.kind != "usuario" or actor.role not in ("operador", "gerente"):
            return actor
        row = self.station.trail.run_row(run_id)
        if row is None:
            raise AopkbError(f"execução não encontrada: {run_id}")
        domain = row.get("domain") or row["aop"].split(".", 1)[0]
        scoped = replace(actor, domain=actor.domain or domain)
        user = self.station.users.get(actor.user or "")
        if scoped.domain != domain or user is None or not user.active or not user.can_operate_in(actor.role, domain):
            raise self.refuse(run_id, scoped, act, f"{act} pede o papel {actor.role} no domínio da execução ({domain})", call_id)
        return scoped

    def record(self, run_id: str, type_: str, actor: Actor, item: Event | None, data: dict[str, Any],
               call_id: str | None = None) -> Event:
        ev = Event(type_, run_id=run_id, call_id=item.call_id if item else call_id, step_id=item.step_id if item else None,
                   iteration=item.iteration if item else "", line=item.line if item else None, actor=actor.to_obj(),
                   data={**data, **self.tag})
        return self.station.trail.append(ev)

    def opening(self, run_id: str, item: Event) -> str:
        return history.opening_ref(self.station.trail.events(run_id), item)

    def one_item(self, run_id: str, call_id: str, actor: Actor, act: str, items: list[Event]) -> Event:
        """The single open item a command names. Several open items under the named call are ambiguous: the act names
        the call of the one it means (executor §8.2, exact pending acts)."""
        if len(items) > 1:
            where = ", ".join(f"{e.call_id} (linha {e.line})" for e in items)
            raise self.refuse(run_id, actor, act, f"há {len(items)} itens abertos em {call_id}: {where}; indique a chamada",
                              call_id)
        return items[0]

    def answer(self, run_id: str, call_id: str, actor: Actor, values: dict[str, Any]) -> Event:
        actor = self.execution_actor(run_id, actor, "responder", call_id)
        items = self.open_items(run_id, call_id, "interrupt")
        if not items:
            raise self.refuse(run_id, actor, "responder", f"não há pergunta aberta em {call_id}", call_id)
        item = self.one_item(run_id, call_id, actor, "responder", items)
        level_roles = item.data.get("roles") or []
        to = item.data.get("to", "")
        if level_roles and actor.role not in level_roles:
            raise self.refuse(run_id, actor, "responder",
                              f"a alçada {item.data.get('alcada')} pede {', '.join(level_roles)}; o papel ativo é {actor.role}",
                              item.call_id)
        if not level_roles and to.startswith("role:") and actor.role != to[5:]:
            raise self.refuse(run_id, actor, "responder", f"a pergunta é para {to[5:]}; o papel ativo é {actor.role}", item.call_id)
        vocab = self.station.catalog().vocab
        typed = {}
        for k, v in values.items():
            try:
                typed[k] = validate(v, vocab.field_type(k), vocab, k) if k in vocab.fields else v
            except ContractError as exc:
                raise AopkbError(f"resposta inválida: {exc}") from exc
        return self.record(run_id, "answer_submitted", actor, item, {"values": typed, "aberto": self.opening(run_id, item)})

    def confirm(self, run_id: str, call_id: str, actor: Actor, refuse: bool = False, authenticated: bool | None = None,
                *, opening: str | None = None, presentation: str | None = None) -> Event:
        """A confirmation act. A signed-in operator is authenticated by the session; a customer only when the
        channel verified the strong confirmation (`authenticated`)."""
        items = self.open_items(run_id, call_id, "confirm")
        if not items:
            raise self.refuse(run_id, actor, "confirmar", f"não há confirmação aberta em {call_id}", call_id)
        item = self.one_item(run_id, call_id, actor, "confirmar", items)
        current = self.opening(run_id, item)
        if opening is not None and opening != current:
            raise self.refuse(run_id, actor, "confirmar", "a confirmação cita outra apresentação", item.call_id)
        auth = authenticated if authenticated is not None else actor.kind == "usuario"
        return self.record(run_id, "confirmation_refused" if refuse else "confirmation_given", actor, item,
                           {"authenticated": not refuse and auth, "aberto": current,
                            **({"apresentacao": presentation} if presentation else {})})

    def abandon(self, run_id: str, actor: Actor) -> Event:
        """The requester gives up a run that wrote nothing yet; it closes as `abandonada`."""
        events = self.station.trail.events(run_id)
        cat = self.station.catalog()
        writes = [e for e in events if e.type == "attempt_started"
                  and getattr(cat.integrations.get(e.data.get("integration", "")), "acesso", "") == "escrita"]
        if writes:
            raise self.refuse(run_id, actor, "abandonar", "a execução já começou a escrever; não pode ser abandonada")
        items = [e for e, _ in history.open_items(events)]
        item = items[0] if items else None
        # without an open item the run is running (or only admitted): it stops before its next step
        return self.record(run_id, "run_abandoned", actor, item, {"motivo": "o solicitante desistiu",
                                                                 **({} if item else {"ponto_seguro": True})})

    def release(self, run_id: str, call_id: str | None, actor: Actor, until: str | None = None, *,
                expected_event: int | None = None) -> list[Event]:
        items = self.open_items(run_id, call_id, "gate")
        if expected_event is not None:
            items = [e for e in items if e.call_id == call_id and e.event_id == expected_event]
            if not items:
                raise self.refuse(run_id, actor, "avançar", "A instrução exibida mudou. Atualize a execução.", call_id)
        if not items and not until:
            raise AopkbError("não há passo aguardando liberação")
        out = [self.record(run_id, "gate_released", actor, it, {"ate": until} if until else {}) for it in items]
        if until and not items:
            out.append(self.record(run_id, "gate_released", actor, None, {"ate": until}, call_id=call_id))
        return out

    def retry(self, run_id: str, call_id: str | None, actor: Actor) -> list[Event]:
        items = self.open_items(run_id, call_id, "pause")
        return [self.record(run_id, "retry_requested", actor, it, {"limit_released": True}) for it in items]

    def assisted(self, run_id: str, call_id: str | None, actor: Actor) -> list[Event]:
        items = self.open_items(run_id, call_id, "assist")
        if not items:
            raise AopkbError("nenhuma chamada aguarda o navegador")
        return [self.record(run_id, "assistance_finished", actor, it, {}) for it in items]

    # -- agency acts (process-harness §7) ----------------------------------------------------------
    def authorize(self, run_id: str, call_id: str, actor: Actor, justification: str, agreement: str | None = None,
                  refuse: bool = False, *, expected_event: int | None = None) -> Event:
        actor = self.execution_actor(run_id, actor, "autorizar plano", call_id)
        items = self.open_items(run_id, call_id, "authorize")
        if not items:
            raise self.refuse(run_id, actor, "autorizar plano", f"não há plano aguardando autorização em {call_id}", call_id)
        if expected_event is not None:
            items = [e for e in items if e.call_id == call_id and e.event_id == expected_event]
            if not items:
                raise self.refuse(run_id, actor, "autorizar plano", "o plano exibido mudou. Confira a revisão pendente.", call_id)
        item = items[0]
        roles = item.data.get("roles") or []
        if actor.role not in roles:
            raise self.refuse(run_id, actor, "autorizar plano",
                              f"a alçada {item.data.get('alcada')} pede {' + '.join(roles)}; o papel ativo é {actor.role}",
                              item.call_id)
        if not justification.strip():
            raise AopkbError("a justificativa é obrigatória")
        mine = [e for e in self.station.trail.events(run_id) if e.type == "authorization_granted" and e.call_id == item.call_id
                and e.step_id == item.step_id and (e.event_id or 0) > (item.event_id or 0) and (e.actor or {}).get("user") == actor.user]
        if mine and not refuse:
            raise self.refuse(run_id, actor, "autorizar plano", "a mesma pessoa não autoriza duas vezes", item.call_id)
        return self.record(run_id, "authorization_refused" if refuse else "authorization_granted", actor, item,
                           {"justificativa": justification, "acordo": agreement, "revisao": item.data.get("revisao"),
                            "alcada": item.data.get("alcada")})

    def request_revision(self, run_id: str, call_id: str, actor: Actor, request: str) -> Event:
        actor = self.execution_actor(run_id, actor, "revisar plano", call_id)
        items = self.open_items(run_id, call_id, "authorize")
        if not items:
            raise AopkbError(f"não há plano aguardando autorização em {call_id}")
        if not request.strip():
            raise AopkbError("descreva o pedido de revisão")
        return self.record(run_id, "plan_revision_requested", actor, items[0], {"pedido": request,
                                                                                "revisao": items[0].data.get("revisao")})

    def diagnose_gap(self, run_id: str, call_id: str, actor: Actor, guidance: str | None) -> Event:
        actor = self.execution_actor(run_id, actor, "diagnosticar lacuna", call_id)
        items = self.open_items(run_id, call_id, "pause") + self.open_items(run_id, call_id, "interrupt")
        if not items:
            raise AopkbError(f"não há chamada pausada ou aguardando resposta em {call_id}")
        paused = [i for i in items if i.data.get("class") != "violacao_de_controle"]
        if not paused:
            raise self.refuse(run_id, actor, "diagnosticar lacuna", "uma violação de controle nunca vai para a agência", call_id)
        return self.record(run_id, "gap_diagnosis_requested", actor, paused[0], {"orientacao": guidance})

    def change_mode(self, run_id: str, mode: str, actor: Actor) -> Event:
        run = self.station.trail.run_row(run_id)
        events = self.station.trail.events(run_id)
        current = run["supervision"]
        for e in events:
            if e.type == "supervision_changed":
                current = e.data["to"]
        try:
            self.check_mode(run["aop"], run["version"], mode, actor)
        except Refused as exc:
            raise self.refuse(run_id, actor, "supervisao", str(exc)) from exc
        return self.station.trail.append(Event("supervision_changed", run_id=run_id, actor=actor.to_obj(),
                                               data={"from": current, "to": mode}))


def run_sync(coro: Any) -> Any:
    return asyncio.run(coro)
