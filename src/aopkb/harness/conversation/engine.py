"""Conversational harness (spec conversational-harness.md): the same published AOPs in a dialogue.

Each customer turn is recorded, routed, acted on (answer, new intent, correction,
cancellation, confirmation, information, small talk) and rendered under the channel's policies. Instances
run through the process harness with deferred inputs; the conversation keeps its own events: turns,
routing, focus, context entries, derivations, goal recovery, handoff and renderings."""

from __future__ import annotations

import asyncio
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from aopkb.core import history, jsonutil
from aopkb.core.durations import to_seconds
from aopkb.core.errors import AopkbError, ContractError, Refused
from aopkb.core.events import Actor, Event
from aopkb.core.ports import ActionRequest
from aopkb.core.presentations import PRESENTATION_ENDS, confirmation_delivery, presentation_id, presentations
from aopkb.core.types import validate
from aopkb.harness.process import ProcessHarness
from aopkb.knowledge.answers import Answers
from aopkb.knowledge.aops import AopDoc, AopIndex

from .confirmation_code import code_input
from .policy import Policies, enumerate_options, fill, label, options
from .rewording import Rewriter
from .state import ConvState, Entry, compute

ROUTER = "atendimento.roteamento/rotear"
ANSWERS_AOP = "atendimento.duvidas/responder_duvida"
HARNESS = Actor("executor", name="conversa")
DONE = ("concluida", "abandonada", "falhou")
STOPWORDS = {"com", "que", "para", "por", "uma", "uns", "das", "dos", "the", "esse", "essa", "este", "esta", "pra", "pro",
             "mais", "menos", "meu", "minha", "sim", "nao"}
DEFAULT_TEXT = {
    "nao_entendi": "Não entendi. Pode dizer de outro jeito?", "nada_a_confirmar": "Não há nada para confirmar agora.",
    "aguarde": "Vou confirmar essa informação com um especialista, um instante.",
    "pedir_codigo": "Para confirmar, digite o código que enviei para o app do banco.",
    "codigo_invalido": "Esse código não confere ({motivo}). Digite o código que está no app.",
    "codigo_incompleto": "Diga o código completo de seis dígitos. Pode falar em pares ou em trios.",
    "cancelado": "Tudo bem, deixei de lado.", "nao_cancela": "Não dá para cancelar agora: a operação já começou.",
    "usar_unica": "Vou usar a {opcao}.", "espera": "Um instante: essa operação precisa de uma pessoa da equipe.",
    "valor_invalido": "Não consegui usar esse valor: {motivo}.", "contorno": "Não consigo fazer isso: o controle vale para o período.",
    "esclarecer_tarefa": "Você quer {opcoes}?",
    "data_precisa": "Para isso preciso da data e da hora exatas, como 03/12/2026 às 09:00.",
    "esclarecer_referencia": "De qual {campo}? {opcoes}?",
    "entrada_vencida": "Esse valor de {rotulo} é das {hora} e pode ter mudado. Peça uma nova consulta antes de usá-lo.",
}
MAX_COMMANDS = 4
POSITION = re.compile(r"\d|\b(primeir|segund|terceir|quart|quint|ultim|penultim|opcao|numero)")
ROUTER_CANDIDATES = 5   # AOPs retrieved for the router per message (§3.1)
# a position or number the customer said: only then may an option be taken by its number


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")


def _account_label(text: str, labels: list[str]) -> str | None:
    """Resolve a literal account choice against the labels the channel displayed."""
    said = " ".join(_plain(text.strip().removesuffix(".")).split())
    match = re.fullmatch(r"(?:da |a )?(conta [a-z]+(?: final [0-9]{4})?)", said)
    if match is None:
        return None
    name = match[1]
    found = []
    for label_text in labels:
        full = _plain(label_text)
        if name in (full, re.sub(r" final [0-9]{4}$", "", full)):
            found.append(label_text)
    return found[0] if len(found) == 1 else None


def _when(text: str) -> str | None:
    """A Brazilian date or date-time as the customer writes it ("03/12/2026 às 06:00") in ISO 8601, in the station's
    time zone; None when the text is not one (relative dates are asked again, never guessed)."""
    from datetime import datetime

    m = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})(?:\s*(?:às|as|a)?\s*(\d{1,2})(?::|h)(\d{2})?)?\s*", text)
    if not m:
        return None
    day, month, year, hour, minute = m.groups()
    if hour is None:
        return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"
    tz = datetime.now().astimezone().tzinfo
    return datetime(int(year), int(month), int(day), int(hour), int(minute or 0), tzinfo=tz).isoformat()


def _human(name: str) -> str:
    """A field path or enumeration value as words: `limite.disponivel_agora` → `disponivel agora`."""
    return name.rsplit(".", 1)[-1].replace("_", " ")


def _sentences(text: str) -> str:
    """Capital letter at the start of the text and after a sentence end (slots filled mid-template)."""
    text = text.strip()
    text = re.sub(r"([.?!]\s+)([a-zà-ú])", lambda m: m.group(1) + m.group(2).upper(), text)
    return text[:1].upper() + text[1:] if text else text


class AmbiguousRef(AopkbError):
    """A reference by field fits several context entries with different values: the customer says which."""

    def __init__(self, campo: str, entries: list[Entry]) -> None:
        super().__init__(f"mais de uma entrada para {campo}")
        self.campo, self.entries = campo, entries


class StaleRef(AopkbError):
    """A reference to an entry whose validity has passed: it is history, not a current input (CNV-15)."""

    def __init__(self, entry: Entry) -> None:
        super().__init__(f"{entry.campo} vencido")
        self.entry = entry


class ValueProblem(AopkbError):
    pass


@dataclass
class Say:
    texto: str
    modo: str = "literal"
    fonte: dict[str, Any] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Pend:
    kind: str  # entradas | escolha | pergunta | confirmacao | codigo | atendente | opcoes | espera | nenhuma
    run: str | None = None
    call: str | None = None
    step: str | None = None
    iteration: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    aop: str | None = None

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.run or "", self.call or "", self.step or "")

    @property
    def fields(self) -> list[str]:
        return list(self.data.get("fields") or [])


class ConversationalHarness:
    def __init__(self, station: Any, poll_interval: float = 0.5) -> None:
        self.st = station
        self.ph = ProcessHarness(station, poll_interval=poll_interval)
        self.poll = poll_interval
        self.commands: dict[tuple[str, int], int] = {}   # (conversation, turn) → admissions outside a command
        self.current: dict[str, str] = {}                 # conversation → id of the command being applied
        self.now = lambda: datetime.now(UTC)              # the conversation's clock, for the validity of entries
        self.bg: dict[str, asyncio.Task[Any]] = {}       # run → its conduction in the background (§15.4)
        self.bg_mark: dict[str, int] = {}                # run → its last event when that conduction ended
        self.bg_seen: dict[str, bool] = {}               # run → the end of its last conduction was presented
        self.locks: dict[str, asyncio.Lock] = {}         # conversation → one decision at a time

    # =================================================================================================
    # records
    # =================================================================================================
    def emit(self, cv: str, type_: str, data: dict[str, Any], actor: Actor | None = None,
             evidence: list[str] | None = None) -> Event:
        return self.st.trail.append(Event(type_, run_id=None, conversation_id=cv, actor=(actor or HARNESS).to_obj(),
                                          data=data, evidence=evidence or []))

    def events(self, cv: str) -> list[Event]:
        return self.st.trail.conversation_events(cv)

    def state(self, cv: str) -> ConvState:
        if self.st.trail.conversation_row(cv) is None:
            raise AopkbError(f"conversa não encontrada: {cv}")
        return compute(cv, self.events(cv))

    def customer(self, cs: ConvState) -> Actor:
        return Actor("cliente", customer=cs.customer)

    def policies(self, cs: ConvState) -> Policies:
        return Policies(self.st.base, cs.channel)

    def text(self, pol: Policies, section: str, key: str, **slots: Any) -> str:
        template = pol.get(section, key) or DEFAULT_TEXT.get(key, key)
        return fill(str(template), lambda p: slots[p] if p in slots else (_ for _ in ()).throw(KeyError(p)))

    # =================================================================================================
    # lifecycle
    # =================================================================================================
    def start(self, customer: str, channel: str, opener: Actor, mode: str = "ao_vivo") -> str:
        if not Policies(self.st.base, channel).used:
            raise AopkbError(f"o canal {channel} não tem política de conversa publicada")
        cv = self.st.trail.new_conversation(customer, channel)
        self.emit(cv, "conversation_started", {"cliente": customer, "canal": channel, "modo": mode,
                                              "aberta_por": opener.to_obj()}, actor=opener)
        return cv

    def end(self, cv: str, actor: Actor) -> None:
        cs = self.state(cv)
        if cs.status == "encerrada":
            raise Refused(f"{cv} já está encerrada", "estado")
        self.emit(cv, "conversation_state_changed", {"para": "encerrada"}, actor=actor)

    # =================================================================================================
    # a turn
    # =================================================================================================
    def lock(self, cv: str) -> asyncio.Lock:
        return self.locks.setdefault(cv, asyncio.Lock())

    async def turn(self, cv: str, text: str, turn_id: str | None = None) -> list[str]:
        """One customer turn. `turn_id` is the channel's identity of the message: a turn delivered again with the same
        identity resumes what was recorded for it and is never interpreted twice (S1D-05)."""
        async with self.lock(cv):
            return await self._turn(cv, text, turn_id)

    async def _turn(self, cv: str, text: str, turn_id: str | None = None) -> list[str]:
        cs = self.state(cv)
        if cs.status == "encerrada":
            raise Refused(f"{cv} está encerrada", "estado")
        if turn_id is not None:
            prior = next((e for e in self.events(cv) if e.type == "turn_received" and e.data.get("id") == turn_id), None)
            if prior is not None:
                return await self.redeliver(cv, prior, text)
        who = self.customer(cs)
        pend = self.pending(cs)
        code = code_input(text, spoken=cs.channel == "voz" and pend.kind == "codigo")
        challenge = (cs.code or {}).get("desafio") if code is not None and pend.kind == "codigo" else None
        recorded_text = "[código de confirmação]" if code is not None and (challenge or pend.data.get("quotes")) else text
        ev = self.st.trail.put_evidence(recorded_text.encode(), kind="turno", media_type="text/plain",
                                       label=f"{cv} turno {cs.turns + 1}")
        self.emit(cv, "turn_received", {"turno": cs.turns + 1, "id": turn_id or f"T{cs.turns + 1}", "classe": "pessoal",
                                         **({"desafio": challenge} if challenge else {})},
                  actor=who, evidence=[ev.sha256])
        cs.turns += 1
        pol = self.policies(cs)
        out: list[Say] = []
        if pend.kind == "codigo" and code is not None:
            out += await self.check_code(cv, cs, pend, code.digits)
        elif not (code is not None and pend.kind == "confirmacao" and pend.data.get("quotes")):
            out += await self.commands_of_turn(cv, cs, text, pend, pol)
        out += await self.advance(cv)
        return self.speak(cv, out)

    async def redeliver(self, cv: str, prior: Event, text: str) -> list[str]:
        """A turn delivered again: the commands recorded for it that were not applied yet are applied, without asking
        the router again; then the conversation presents what is pending now."""
        n = int(prior.data.get("turno") or 0)
        self.emit(cv, "turn_redelivered", {"turno": n, "id": prior.data.get("id")})
        cs = self.state(cv)
        cs.turns = n
        routed = next((e for e in self.events(cv) if e.type == "dialogue_routed" and e.data.get("turno") == n), None)
        out: list[Say] = []
        if routed is None:            # stopped before the routing was recorded: nothing was applied, interpret it now
            pend = self.pending(cs)
            challenge = prior.data.get("desafio")
            code = code_input(text, spoken=cs.channel == "voz" and (pend.kind == "codigo" or bool(challenge)))
            if code is not None or challenge:  # a code turn is checked once, never interpreted
                checked = any(e.type == "confirmation_code_checked" and e.data.get("turno") == n for e in self.events(cv))
                if (code is not None and pend.kind == "codigo" and challenge and not checked
                        and challenge == (cs.code or {}).get("desafio")):
                    out += await self.check_code(cv, cs, pend, code.digits)
            else:
                out += await self.commands_of_turn(cv, cs, text, pend, self.policies(cs))
        elif (routed.data.get("validacao") or {}).get("aceita"):
            done = self.applied(cv)
            accepted = list(routed.data.get("aceitos") or [])
            commands = list(routed.data.get("aplicar") or [])
            out += await self.apply(cv, n, list(zip(accepted, commands, strict=False)), routed.data.get("social"), text,
                                    skip=done)
        out += await self.advance(cv)
        return self.speak(cv, out)

    def applied(self, cv: str) -> set[str]:
        """Commands whose effect is on record: marked applied, or with a final act or admission carrying their identity.
        An abandon is not final: a correction or a cancellation goes on after it, and applying it again finishes it."""
        done = {str(e.data.get("comando")) for e in self.events(cv) if e.type == "command_applied"}
        for e in self.st.trail.events_where("conversation_id IS NULL AND run_id IN (SELECT run_id FROM runs WHERE "
                                            "conversation_id=?) AND type IN ('answer_submitted', 'confirmation_given', "
                                            "'confirmation_refused')", (cv,)):
            if e.data.get("comando"):
                done.add(str(e.data["comando"]))
        for e in self.st.trail.events_where("type='run_started' AND conversation_id=?", (cv,)):
            if (e.data.get("admission") or {}).get("comando"):
                done.add(str(e.data["admission"]["comando"]))
        return done

    def abandoned_by(self, cv: str, cid: str | None) -> str | None:
        """The run a command already abandoned, when it is applied again after a restart."""
        if cid is None:
            return None
        rows = self.st.trail.events_where("type='run_abandoned' AND run_id IN (SELECT run_id FROM runs WHERE "
                                          "conversation_id=?)", (cv,))
        return next((e.run_id for e in rows if e.data.get("comando") == cid), None)

    async def apply(self, cv: str, n: int, commands: list[tuple[str, dict[str, Any]]], social: str | None, text: str,
                    skip: set[str] | None = None) -> list[Say]:
        out: list[Say] = []
        for cid, cmd in commands:
            if skip and cid in skip:
                continue
            self.current[cv] = cid
            self.ph.tag = {"comando": cid}
            try:
                cs = self.state(cv)
                cs.turns = n
                out += await self.act(cv, cs, {**cmd, "social": social}, self.pending(cs), text)
            finally:
                self.current.pop(cv, None)
                self.ph.tag = {}
            self.emit(cv, "command_applied", {"turno": n, "comando": cid})
        return out

    async def commands_of_turn(self, cv: str, cs: ConvState, text: str, pend: Pend, pol: Policies) -> list[Say]:
        """Interpret, validate and record the whole command sequence before applying it (§15.1)."""
        rot: dict[str, Any] | None
        source = None
        if (account := self.offered_account(cv, text, pend)) is not None:
            router_run, view = None, self.router_view(cs, pend)
            rot = {"comandos": [{"ato": "resposta_pendente", "valores": [account]}]}
            source = "escolha_local"
        elif (confirmation := self.delivered_pix_confirmation(text, pend)) is not None:
            router_run, view = None, self.router_view(cs, pend)
            rot = {"comandos": [{"ato": "confirmacao", "confirmacao_local": confirmation}]}
            source = "confirmacao_local"
        else:
            router_run, view, rot = await self.route(cv, cs, text, pend)
        base = {"turno": cs.turns, "execucao": router_run, "pendencia": view}
        if source:
            base["origem"] = source
        if pend.kind == "escolha":   # the customer described the option instead of naming its number or position
            base["escolha_descrita"] = not POSITION.search(_plain(text))
        if rot is None:
            self.emit(cv, "dialogue_routed", {**base, "erro": "roteamento indisponível"})
            return [Say(self.text(pol, "conversa_social", "nao_entendi"))]
        commands, ignored, problem = self.validate(cs, rot, pend)
        ids = [f"T{cs.turns}.{i}" for i in range(1, len(commands) + 1)]
        social = rot.get("social")
        self.emit(cv, "dialogue_routed", {**base, "social": social, "comandos": rot.get("comandos") or [],
                                          "validacao": {"aceita": problem is None, "motivo": problem},
                                          "aceitos": [] if problem else ids, "aplicar": [] if problem else commands})
        if problem is not None:
            return [Say(self.text(pol, "conversa_social", "nao_entendi"))]
        out: list[Say] = []
        if social and any(c.get("ato") != "social" for c in commands):
            out.append(Say(self.text(pol, "conversa_social", social), fonte={"social": social}))
        for c, why in ignored:
            if c.get("ato") in ("confirmacao", "recusa"):
                self.emit(cv, "confirmation_ignored", {"motivo": why, "ato": c.get("ato")})
            else:
                self.emit(cv, "command_ignored", {"motivo": why, "comando": c})
        return out + await self.apply(cv, cs.turns, list(zip(ids, commands, strict=True)), social, text)

    def validate(self, cs: ConvState, rot: dict[str, Any], pend: Pend) -> tuple[
            list[dict[str, Any]], list[tuple[dict[str, Any], str]], str | None]:
        """Checks the sequence against the eligible AOPs and the agenda before any command applies. A confirmation
        or refusal combined with other commands is not a confirmation: it is dropped and the rest applies. A new
        intent the chosen recovery option already makes is dropped."""
        commands = [dict(c) for c in rot.get("comandos") or []]
        if not commands:
            return [], [], "nenhum comando"
        if len(commands) > MAX_COMMANDS:
            return [], [], f"mais de {MAX_COMMANDS} comandos"
        eligible = set(self.eligible())
        for i, c in enumerate(commands, 1):
            if c.get("alvo") and c["alvo"] not in cs.stack:
                return [], [], f"comando {i}: tarefa fora da agenda: {c['alvo']}"
            if c.get("ato") == "nova_intencao":
                cands = c.get("candidatos") or []
                if c.get("aop"):
                    if c["aop"] not in eligible:
                        return [], [], f"comando {i}: AOP não elegível para o canal: {c['aop']}"
                elif len(cands) < 2 or not set(cands) <= eligible:
                    return [], [], f"comando {i}: nova intenção sem AOP elegível"
        ignored: list[tuple[dict[str, Any], str]] = []
        if pend.kind == "opcoes":
            chosen = [v.get("opcao") for c in commands if c.get("ato") == "resposta_pendente"
                      for v in c.get("valores") or [] if v.get("opcao") is not None]
            option = next((o for o in (pend.data.get("opcoes") or []) if chosen and o.get("n") == chosen[0]), None)
            covered = {call["aop"] for call in (option or {}).get("chamadas") or []}
            ignored += [(c, "a opção escolhida já faz") for c in commands if c.get("ato") == "nova_intencao" and c.get("aop") in covered]
        if len(commands) > 1:
            ignored += [(c, "combinada com outro comando") for c in commands if c.get("ato") in ("confirmacao", "recusa")]
        if rot.get("social") and any(c.get("ato") not in ("social", "confirmacao", "recusa") for c in commands):
            ignored += [(c, "a mensagem social do turno é respondida uma vez") for c in commands if c.get("ato") == "social"]
        dropped = [id(c) for c, _ in ignored]
        return [c for c in commands if id(c) not in dropped], ignored, None

    async def pump(self, cv: str, *, quiet_wait: bool = True) -> list[str]:
        """Picks up acts recorded elsewhere (an attendant's answer) and renders what changed."""
        async with self.lock(cv):
            return self.speak(cv, await self.advance(cv, quiet_wait=quiet_wait))

    # -- long tasks in the background (§15.4) ----------------------------------------------------------
    def progress_cfg(self, cs: ConvState, run: str) -> dict[str, Any] | None:
        """The channel's progress policy for the run's AOP: a task it names is acknowledged and runs in the
        background."""
        row = self.st.trail.run_row(run) or {}
        cfg = self.policies(cs).get("progresso", str(row.get("aop") or ""))
        return dict(cfg) if isinstance(cfg, dict) else None

    def running(self, run: str) -> bool:
        task = self.bg.get(run)
        return task is not None and not task.done()

    def needs_conduct(self, run: str) -> bool:
        """Never conducted, or something was recorded for it since its last conduction ended (an answer)."""
        return run not in self.bg_mark or self.st.trail.last_event_id(run) > self.bg_mark[run]

    def spawn(self, run: str) -> None:
        async def conduct() -> None:
            try:
                await self.ph.conduct(run)
            finally:
                self.bg_mark[run] = self.st.trail.last_event_id(run)
        self.bg_seen[run] = False
        self.bg[run] = asyncio.create_task(conduct())

    def has_background(self, cv: str) -> bool:
        """A task of the conversation runs in the background, or ended and was not presented yet."""
        runs = set(self.state(cv).stack)
        return any(r in runs and (self.running(r) or not self.bg_seen.get(r, True)) for r in self.bg)

    def acknowledge(self, cv: str, cs: ConvState, run: str, cfg: dict[str, Any]) -> list[Say]:
        """Once per task, before its result: the understood goal and what happens next."""
        if any(e.type == "task_acknowledged" and e.data.get("execucao") == run for e in self.events(cv)):
            return []
        template = cfg.get("confirmacao")
        if not template:
            return []
        text = self.fill_values(str(template), self.given_inputs(run))
        self.emit(cv, "task_acknowledged", {"execucao": run, "aop": (self.st.trail.run_row(run) or {}).get("aop"),
                                            "texto": text})
        return [Say(text, fonte={"progresso": "confirmacao"})]

    def milestones(self, cv: str, cs: ConvState, run: str, cfg: dict[str, Any]) -> list[Say]:
        """The run's recorded checkpoints that the policy names, each reported once with its source event."""
        marks = cfg.get("marcos") or {}
        done = {e.data.get("evento") for e in self.events(cv) if e.type == "progress_reported"}
        out = []
        base = self.given_inputs(run)
        for e in self.st.trail.events(run):
            if e.type != "checkpoint" or e.event_id in done or e.data.get("name") not in marks:
                continue
            values = {**base, **{k: v["v"] for k, v in (e.data.get("state") or {}).items() if isinstance(v, dict) and "v" in v}}
            text = self.fill_values(str(marks[e.data["name"]]), values)
            self.emit(cv, "progress_reported", {"execucao": run, "marco": e.data["name"], "evento": e.event_id, "texto": text})
            out.append(Say(text, fonte={"progresso": e.data["name"]}))
        return out

    def loop_progress(self, run: str) -> tuple[int, int] | None:
        """Items finished and items in total of the loop the run is in, from its recorded calls."""
        events = self.st.trail.events(run)
        finished = {e.call_id for e in events if e.type == "call_finished"}
        loops: dict[tuple[Any, Any], list[str]] = {}
        for e in events:
            if e.type == "call_started" and e.data.get("item") is not None:
                loops.setdefault((e.data.get("parent_call"), e.data.get("step_id")), []).append(str(e.call_id))
        for calls in reversed(list(loops.values())):
            done = sum(1 for c in calls if c in finished)
            if done < len(calls):
                return done, len(calls)
        return None

    def status(self, cv: str, cs: ConvState, pol: Policies, run: str | None) -> list[Say]:
        """\"E aí?\": the state of the task asked about, from its record. A task that waits for the customer
        presents what it waits for again; a task in progress says how far it got."""
        if run is None or run not in cs.stack:
            text = self.text(pol, "conversa_social", "sem_tarefa")
            self.emit(cv, "status_reported", {"execucao": None, "estado": "nenhuma", "texto": text})
            return [Say(text, fonte={"estado": "nenhuma"})]
        state = history.run_state(self.st.trail.events(run), conducting=self.running(run))
        if state != "em_andamento":
            self.emit(cv, "status_reported", {"execucao": run, "estado": state})
            return []    # what it waits for is presented again
        cfg = self.progress_cfg(cs, run) or {}
        before = self.milestones(cv, cs, run, cfg) if cfg else []   # what was recorded first is said first
        progress = self.loop_progress(run)
        if progress is not None and cfg.get("andamento"):
            text = self.fill_values(str(cfg["andamento"]), {"feitos": progress[0], "total": progress[1]})
        else:
            text = self.text(pol, "conversa_social", "em_andamento")
        self.emit(cv, "status_reported", {"execucao": run, "estado": state, "texto": text,
                                          **({"feitos": progress[0], "total": progress[1]} if progress else {})})
        return before + [Say(text, fonte={"estado": state})]

    async def background(self, cv: str) -> list[str]:
        """What the background tasks produced since the last look: new milestones and, for a task whose conduction
        ended, its result or what it waits for. The channel calls it while a task runs."""
        async with self.lock(cv):
            cs = self.state(cv)
            out: list[Say] = []
            for run in list(cs.stack):
                cfg = self.progress_cfg(cs, run)
                if cfg is None or run not in self.bg:
                    continue
                out += self.milestones(cv, cs, run, cfg)
                if self.running(run) or self.bg_seen.get(run, True):
                    continue
                self.bg_seen[run] = True
                if run == cs.focus:
                    out += await self.advance(cv)
                elif history.run_state(self.st.trail.events(run)) in DONE:
                    out += await self.finish(cv, cs, run)     # off focus: the result, and the focus stays
                cs = self.state(cv)
            return self.speak(cv, out)

    def attach_presentations(self, cv: str) -> None:
        if not self.presentations_managed(cv):
            self.emit(cv, "presentation_mode", {"canal": self.state(cv).channel})

    def presentations_managed(self, cv: str) -> bool:
        return any(e.type == "presentation_mode" for e in self.events(cv))

    def presentation_receipt(self, pending: Pend) -> str | None:
        opening = pending.data.get("aberto")
        if not pending.run or not opening:
            return None
        receipt, _ = confirmation_delivery(self.st.trail.events(pending.run), opening)
        return receipt

    def speak(self, cv: str, out: list[Say]) -> list[str]:
        texts: list[str] = []
        managed = self.presentations_managed(cv)
        for s in out:
            if not s.texto:
                continue
            text = _sentences(s.texto)
            if texts and texts[-1] == text:   # two commands of a turn that end in the same message say it once
                continue
            rendered = self.emit(cv, "turn_rendered", {"texto": text, "modo": s.modo, "fonte": s.fonte,
                                                       "apresentar": managed, **s.extra})
            target = s.extra.get("confirmacao")
            if managed and target and target.get("aberto"):
                self.st.trail.append(Event("presentation_required", run_id=target["execucao"], conversation_id=cv,
                                            data={"id": presentation_id(rendered), "aberto": target["aberto"]}))
            texts.append(text)
        return texts

    # =================================================================================================
    # what the conversation waits for
    # =================================================================================================
    def pending(self, cs: ConvState) -> Pend:
        run = cs.focus
        if cs.clarify:
            return Pend("esclarecimento", data=cs.clarify)
        if cs.recovery and not (run and cs.pushed_at.get(run, 0) > cs.recovery_at):
            return Pend("opcoes", run=cs.recovery.get("execucao"), data=cs.recovery, aop=cs.recovery.get("aop"))
        if run is None:
            return Pend("nenhuma")
        events = self.st.trail.events(run)
        aop = self.st.trail.run_row(run)["aop"]
        items = history.pending(events)
        requester = [p for p in items if p.state == "aguardando_resposta" and p.data.get("to") == "requester"]
        confirms = [p for p in items if p.state == "aguardando_confirmacao"]
        others = [p for p in items if p not in requester and p not in confirms]
        for p in confirms:
            if (cs.code and cs.code.get("execucao") == run and cs.code.get("chamada") == p.call_id
                    and cs.code.get("passo") == p.step_id and cs.code.get("aberto") == p.data.get("aberto")):
                return Pend("codigo", run, p.call_id, p.step_id, p.iteration, p.data, aop)
            return Pend("confirmacao", run, p.call_id, p.step_id, p.iteration, p.data, self.call_aop(events, p.call_id) or aop)
        for p in requester:
            kind = "entradas" if p.data.get("entradas") else "escolha" if p.data.get("choices") else "pergunta"
            return Pend(kind, run, p.call_id, p.step_id, p.iteration, p.data, self.call_aop(events, p.call_id) or aop)
        for p in others:
            if p.state == "aguardando_resposta" and p.data.get("to") == "attendant":
                return Pend("atendente", run, p.call_id, p.step_id, p.iteration, p.data, aop)
        if others:
            p = others[0]
            return Pend("espera", run, p.call_id, p.step_id, p.iteration, p.data, aop)
        return Pend("nenhuma", run, aop=aop)

    @staticmethod
    def call_aop(events: list[Event], call_id: str | None) -> str | None:
        return next((e.data.get("aop") for e in events if e.type == "call_started" and e.call_id == call_id), None)

    def router_view(self, cs: ConvState, pend: Pend) -> dict[str, Any]:
        """What the conversation waits for, as the customer sees it: the question, the options with their labels and
        values, what a confirmation shows."""
        vocab = self.st.catalog().vocab
        typ = {f: str(vocab.fields[f].tipo) for f in pend.fields if f in vocab.fields}
        if pend.kind == "entradas":
            held = cs.held.get(pend.key, {})
            return {"tipo": "entradas", "aop": pend.aop, "campos": typ, "dados": held,
                    "faltam": [f for f in pend.fields if f not in held]}
        if pend.kind == "escolha":
            f = pend.fields[0] if pend.fields else None
            show = self.show(self.policies(cs), f) if f else None
            return {"tipo": "escolha", "aop": pend.aop, "campo": f, "pergunta": pend.data.get("question"), "opcoes": [
                {"n": i, "rotulo": label(c, show), "valor": c} for i, c in enumerate(pend.data.get("choices") or [], 1)]}
        if pend.kind == "pergunta":
            enums = {f: list(vocab.types[r.name].values) for f in pend.fields if f in vocab.fields
                     and (r := vocab.fields[f].tipo).name in vocab.types and vocab.types[r.name].kind == "enum"}
            opts = {f: [{"n": i, "rotulo": self.value_label(f, v), "valor": v} for i, v in enumerate(vs, 1)]
                    for f, vs in enums.items()}
            return {"tipo": "pergunta", "aop": pend.aop, "campos": typ, "pergunta": pend.data.get("question"),
                    "mostrar": pend.data.get("show") or {}, **({"opcoes": opts} if opts else {})}
        if pend.kind in ("confirmacao", "codigo"):
            return {"tipo": pend.kind, "aop": pend.aop, "mostrar": pend.data.get("show") or {}}
        if pend.kind == "nenhuma" and pend.run and self.running(pend.run):
            return {"tipo": "andamento", "aop": pend.aop, "execucao": pend.run}
        if pend.kind == "esclarecimento" and pend.data.get("tipo") == "referencia":
            by_id = {e.id: e for e in cs.context}
            return {"tipo": "esclarecimento", "de": "referencia", "campo": pend.data.get("campo"), "opcoes": [
                {"n": i, "entrada": x, "rotulo": self.entry_label(cs, by_id[x]) if x in by_id else x,
                 "valor": by_id[x].valor if x in by_id else None}
                for i, x in enumerate(pend.data.get("entradas") or [], 1)]}
        if pend.kind == "esclarecimento":
            return {"tipo": "esclarecimento", "de": "tarefa", "opcoes": list(pend.data.get("candidatos") or [])}
        if pend.kind == "opcoes":
            return {"tipo": "opcoes", "aop": pend.aop, "opcoes": [
                {"n": o["n"], "rotulo": o.get("rotulo"), "aops": [c["aop"] for c in o.get("chamadas") or []]}
                for o in pend.data.get("opcoes", [])]}
        return {"tipo": pend.kind}

    def agenda_view(self, cs: ConvState) -> list[dict[str, Any]]:
        """The conversation's tasks for the router: execution, AOP, name, inputs, focus and what each waits for."""
        out = []
        for run in cs.stack:
            row = self.st.trail.run_row(run) or {}
            items = history.pending(self.st.trail.events(run))
            waits = items[0].state if items else history.run_state(self.st.trail.events(run))
            out.append({"execucao": run, "aop": row.get("aop"), "nome": self.aop_name(str(row.get("aop") or "")),
                        "entradas": row.get("inputs") or {}, "foco": run == cs.focus, "espera": waits})
        return out

    # =================================================================================================
    # routing
    # =================================================================================================
    def eligible(self) -> list[str]:
        return sorted(bp.aop for bp in self.st.registry.all_latest()
                      if "conversa" in bp.effective_channels and bp.aop != ROUTER)

    def candidates(self, text: str) -> list[dict[str, Any]]:
        """The published AOPs most likely for the message (§3.1): at most ROUTER_CANDIDATES, ranked by the words
        they share with it; none for a message that names no task."""
        published = [bp for bp in self.st.registry.all_latest() if "conversa" in bp.effective_channels and bp.aop != ROUTER]
        index = AopIndex([AopDoc(bp.aop, bp.name, bp.description, (*bp.inputs, *bp.outputs)) for bp in published])
        by_aop = {bp.aop: bp for bp in published}
        return [{"aop": a, "nome": by_aop[a].name, "descricao": by_aop[a].description, "entradas": self.inputs_of(a)}
                for a in index.rank(text, ROUTER_CANDIDATES)]

    def inputs_of(self, aop: str) -> dict[str, str]:
        vocab = self.st.catalog().vocab
        bp = self.st.registry.get(aop, self.st.registry.latest(aop))
        return {i: str(vocab.fields[i].tipo) for i in (bp.inputs if bp else []) if i in vocab.fields and i != "cliente_id"}

    def offered_account(self, cv: str, text: str, pend: Pend) -> dict[str, Any] | None:
        """Return a literal choice tied to the last delivered question and the current wait."""
        if pend.kind not in ("entradas", "escolha", "pergunta"):
            return None
        events = self.events(cv)
        rendered = next((e for e in reversed(events) if e.type == "turn_rendered"), None)
        if rendered is None:
            return None
        offer = rendered.data.get("contas_oferecidas") or {}
        if offer.get("pendencia") != [*pend.key, pend.iteration] or offer.get("campo") not in pend.fields:
            return None
        chosen = _account_label(text, offer.get("rotulos") or [])
        if chosen is None:
            return None
        if rendered.data.get("apresentar") and presentation_id(rendered) not in presentations(events).delivered:
            return None
        return {"campo": offer["campo"], "texto": text, "rotulo_exibido": chosen}

    def delivered_pix_confirmation(self, text: str, pend: Pend) -> dict[str, Any] | None:
        """Bind a literal acceptance to a delivered Pix confirmation requiring a code."""
        if pend.kind != "confirmacao" or pend.aop != "pagamentos.pix/enviar_pix" or not pend.data.get("authenticate"):
            return None
        said = " ".join(text.strip().removesuffix(".").casefold().split())
        if said not in {"confirmo", "confirmo o pix", 'confirmo o "pix"', "confirmo o “pix”"}:
            return None
        receipt = self.presentation_receipt(pend)
        if not receipt:
            return None
        return {"execucao": pend.run, "aberto": pend.data.get("aberto"), "apresentacao": receipt}

    async def route(self, cv: str, cs: ConvState, text: str, pend: Pend) -> tuple[str | None, dict[str, Any], dict[str, Any] | None]:
        vocab = self.st.catalog().vocab
        entries = []
        for e in cs.context:
            ref = vocab.fields[e.campo].tipo if e.campo in vocab.fields else None
            tdef = vocab.types.get(ref.name) if ref is not None else None
            entries.append({"id": e.id, "entrada": e.campo, "tipo": str(ref) if ref else "?", "valor": e.valor,
                            "origem": (e.origem or {}).get("aop"), "execucao": (e.origem or {}).get("execucao"),
                            "em": e.em, "vigente": not self.expired(e),
                            **({"membros": {m: str(t) for m, t in tdef.members.items()}} if tdef and tdef.kind == "registro" else {})})
        pending_view = self.router_view(cs, pend)
        if self.presentations_managed(cv):
            last = next((event for event in reversed(self.events(cv))
                         if event.type in PRESENTATION_ENDS
                         and not event.data.get("descartada")), None)
            if last is not None:
                pending_view["ultima_apresentacao"] = {"estado": last.type, "parte": last.data.get("parte"),
                                                      "texto_entregue": last.data.get("texto_entregue")}
        inputs: dict[str, Any] = {"mensagem": text, "pendencia": pending_view,
                                  "aops_candidatas": self.candidates(text), "contexto": entries, "agenda": self.agenda_view(cs)}
        try:
            rep = await self.ph.start(ROUTER, None, inputs, self.customer(cs), mode=cs.mode, channel="conversa",
                                      conversation_id=cv, platform=True)
        except AopkbError:
            return None, inputs["pendencia"], None
        rot = (rep.outputs.get("roteamento") or {}).get("v") if rep.state == "concluida" else None
        return rep.run_id, inputs["pendencia"], rot

    # =================================================================================================
    # acts
    # =================================================================================================
    async def act(self, cv: str, cs: ConvState, rot: dict[str, Any], pend: Pend, text: str) -> list[Say]:
        pol = self.policies(cs)
        ato = rot.get("ato")
        if ato in ("confirmacao", "recusa") and rot.get("social"):
            # small talk is never a confirmation (CNV-07): "ok, valeu" restates what is pending
            self.emit(cv, "confirmation_ignored", {"motivo": "mensagem social", "social": rot.get("social")})
            return []
        mine = self.abandoned_by(cv, self.current.get(cv))
        if mine is not None:   # applied again after its abandon was recorded: finish it, never abandon twice
            if ato == "correcao":
                return await self.correct(cv, cs, rot, pol, resume=mine)
            if mine == cs.focus:
                return [Say(self.text(pol, "conversa_social", "cancelado"))]
            return await self.cancel_task(cv, cs, mine, pol, resume=True)
        target = rot.get("alvo")
        if target and target != cs.focus and pend.kind != "esclarecimento":
            if ato == "cancelamento":
                return await self.cancel_task(cv, cs, target, pol)
            cs.stack.remove(target)       # a command for another task brings it to the focus first
            cs.stack.append(target)
            self.emit(cv, "focus_changed", {"execucao": target, "acao": "retomada", "motivo": "alvo"})
            pend = self.pending(cs)
        try:
            if pend.kind == "esclarecimento" and ato in ("nova_intencao", "resposta_pendente", "cancelamento"):
                return await self.resolve_clarification(cv, cs, rot, pend, pol, text)
            if ato == "social":
                key = rot.get("social") or "nao_entendi"
                return [Say(self.text(pol, "conversa_social", key), fonte={"social": key})]
            if ato == "nova_intencao" and not rot.get("aop"):
                return self.clarify(cv, rot, pol)
            if ato == "nova_intencao":
                return await self.new_intent(cv, cs, rot, pol, text)
            if ato in ("resposta_pendente", "correcao"):
                if ato == "correcao" and pend.kind not in ("entradas", "pergunta", "escolha"):
                    return await self.correct(cv, cs, rot, pol)
                return await self.answer(cv, cs, rot, pend, pol, correcting=ato == "correcao")
            if ato in ("confirmacao", "recusa"):
                return await self.confirm(cv, cs, pend, ato == "recusa", pol, expected=rot.get("confirmacao_local"))
            if ato == "termos":
                return await self.terms(cv, cs, pend, pol)
            if ato == "informacao":
                return await self.start_instance(cv, cs, ANSWERS_AOP, {"pergunta": text}, "informacao")
            if ato == "estado":
                return self.status(cv, cs, pol, target or cs.focus)
            if ato == "repeticao":
                return []      # what is pending is presented again, under its own deadline
            if ato == "cancelamento":
                return await self.cancel(cv, cs, pend, pol)
        except AmbiguousRef as exc:
            return self.clarify_reference(cv, cs, rot, exc, pol)
        except StaleRef as exc:
            return [Say(self.text(pol, "conversa_social", "entrada_vencida", rotulo=self.entry_label(cs, exc.entry, full=True),
                                  hora=self.local_time(exc.entry.em)))]
        except ValueProblem as exc:
            return [Say(self.text(pol, "conversa_social", "valor_invalido", motivo=str(exc)))]
        return [Say(self.text(pol, "conversa_social", "nao_entendi"))]

    async def cancel_task(self, cv: str, cs: ConvState, run: str, pol: Policies, resume: bool = False) -> list[Say]:
        """Cancels a task that is not in focus, at its wait, if it attempted no write; the focus stays where it is."""
        if not resume:
            try:
                self.ph.abandon(run, self.customer(cs))
            except Refused:
                return [Say(self.text(pol, "conversa_social", "nao_cancela"))]
        await self.withdraw(cv, cs, run, "cancelado")
        return [Say(self.text(pol, "conversa_social", "cancelado"))]

    async def withdraw(self, cv: str, cs: ConvState, run: str, why: str) -> None:
        """Closes an abandoned run and takes it off the agenda; again after a restart, it adds nothing twice."""
        if history.run_state(self.st.trail.events(run)) not in DONE:
            await self.ph.conduct(run)       # the run closes as abandoned
        if run in cs.stack:
            self.emit(cv, "focus_changed", {"execucao": run, "acao": "retirada", "motivo": why})
            cs.stack.remove(run)

    # -- context entries -------------------------------------------------------------------------------
    def expired(self, e: Entry) -> bool:
        validity = self.st.catalog().vocab.validity_of(e.campo)
        if not validity or not e.em:
            return False
        return self.now() > datetime.fromisoformat(e.em) + timedelta(seconds=to_seconds(validity))

    def lookup(self, cs: ConvState, path: str) -> tuple[Entry, list[str]]:
        """The entry a reference names (by entry id, `E3.disponivel`, or by field, `saldo.disponivel`) and the rest of
        the path. A field that several entries hold with different values is ambiguous; an expired entry is stale."""
        head, *rest = path.split(".")
        found = [e for e in cs.context if e.id == head] or [e for e in cs.context if e.campo == head]
        if not found:
            raise KeyError(path)
        distinct: dict[str, Entry] = {}
        for e in found:                  # the latest entry for each distinct value
            distinct[jsonutil.dumps(e.valor)] = e
        if len(distinct) > 1:
            raise AmbiguousRef(head, list(distinct.values()))
        entry = found[-1]
        if self.expired(entry):
            raise StaleRef(entry)
        return entry, rest

    def entry_value(self, cs: ConvState, path: str) -> Any:
        entry, rest = self.lookup(cs, path)
        value = entry.valor
        for part in rest:
            if not isinstance(value, dict) or part not in value:
                raise KeyError(path)
            value = value[part]
        return value

    def entry_label(self, cs: ConvState, e: Entry, full: bool = False) -> str:
        """How an entry is told apart in a question: the inputs of the run that produced it (the balance's account)."""
        run = (e.origem or {}).get("execucao")
        given = [x for x in cs.context if (x.origem or {}).get("execucao") == run and (x.origem or {}).get("tipo") == "entrada"]
        name = label(given[0].valor) if given else label(e.valor)
        return f"{e.campo} da {name[:1].lower() + name[1:]}" if full else name

    def local_time(self, at: str | None) -> str:
        return datetime.fromisoformat(at).astimezone().strftime("%H:%M") if at else "?"

    def clarify_reference(self, cv: str, cs: ConvState, rot: dict[str, Any], exc: AmbiguousRef, pol: Policies) -> list[Say]:
        cmd = {k: v for k, v in rot.items() if k != "social"}
        labels = [self.entry_label(cs, e) for e in exc.entries]
        self.emit(cv, "clarification_requested", {"tipo": "referencia", "campo": exc.campo, "comando": cmd,
                                                  "entradas": [e.id for e in exc.entries]})
        shown = [labels[0]] + [x[:1].lower() + x[1:] for x in labels[1:]]
        return [Say(self.text(pol, "perguntas", "esclarecer_referencia", campo=exc.campo, opcoes=options(shown)))]

    async def resolve_reference(self, cv: str, cs: ConvState, rot: dict[str, Any], pend: Pend, pol: Policies,
                                text: str) -> list[Say]:
        data = pend.data
        ids = list(data.get("entradas") or [])
        if rot.get("ato") == "cancelamento":
            self.emit(cv, "clarification_resolved", {"escolha": None, "motivo": "cancelado"})
            return [Say(self.text(pol, "conversa_social", "cancelado"))]
        entries = [e for i in ids for e in cs.context if e.id == i]
        labels = [self.entry_label(cs, e) for e in entries]
        picks = [v.get("opcao") for v in rot.get("valores") or [] if v.get("opcao") is not None]
        said = " ".join(str(v.get("texto") or "") for v in rot.get("valores") or []) or text
        try:
            if picks and 1 <= int(picks[0]) <= len(entries):
                chosen = entries[int(picks[0]) - 1]
            else:
                chosen = entries[labels.index(self.match(said, labels))]
        except ValueProblem:
            return [Say(self.text(pol, "perguntas", "esclarecer_referencia", campo=data.get("campo"), opcoes=options(labels)))]
        self.emit(cv, "clarification_resolved", {"escolha": chosen.id, "campo": data.get("campo")})
        cs.clarify = None
        campo = str(data.get("campo"))

        def pin(path: Any) -> Any:      # the reference by field becomes a reference to the chosen entry
            if not isinstance(path, str):
                return path
            head, _, tail = path.partition(".")
            return chosen.id + ("." + tail if tail else "") if head == campo else path

        cmd = dict(data.get("comando") or {})
        values = []
        for v in cmd.get("valores") or []:
            v = dict(v, referencia=pin(v.get("referencia")))
            if v.get("derivacao"):
                d = dict(v["derivacao"])
                d["referencia"], d["parametro_referencia"] = pin(d.get("referencia")), pin(d.get("parametro_referencia"))
                v["derivacao"] = {k: x for k, x in d.items() if x is not None}
            values.append({k: x for k, x in v.items() if x is not None})
        cmd["valores"] = values
        cs = self.state(cv)
        return await self.act(cv, cs, cmd, self.pending(cs), text)

    def clarify(self, cv: str, rot: dict[str, Any], pol: Policies) -> list[Say]:
        """Several eligible AOPs fit and the customer did not say which: ask, keeping the values given (S1D-02)."""
        cands = list(rot.get("candidatos") or [])
        self.emit(cv, "clarification_requested", {"tipo": "tarefa", "candidatos": cands, "valores": rot.get("valores") or []})
        names = [self.aop_name(a) for a in cands]
        return [Say(self.text(pol, "perguntas", "esclarecer_tarefa",
                              opcoes=", ".join(names[:-1]) + " ou " + names[-1]), fonte={"esclarecimento": cands})]

    def aop_name(self, aop: str) -> str:
        bp = self.st.registry.get(aop, self.st.registry.latest(aop))
        name = bp.name if bp is not None else aop.rsplit("/", 1)[-1]
        return name[:1].lower() + name[1:]

    async def resolve_clarification(self, cv: str, cs: ConvState, rot: dict[str, Any], pend: Pend, pol: Policies,
                                    text: str) -> list[Say]:
        if pend.data.get("tipo") == "referencia":
            return await self.resolve_reference(cv, cs, rot, pend, pol, text)
        cands = list(pend.data.get("candidatos") or [])
        ato, aop = rot.get("ato"), rot.get("aop")
        values = list(pend.data.get("valores") or [])
        if ato == "cancelamento":
            self.emit(cv, "clarification_resolved", {"escolha": None, "motivo": "cancelado"})
            return [Say(self.text(pol, "conversa_social", "cancelado"))]
        if ato == "resposta_pendente":
            picks = [v.get("opcao") for v in rot.get("valores") or [] if v.get("opcao") is not None]
            said = " ".join(str(v.get("texto") or "") for v in rot.get("valores") or [])
            if picks and 1 <= int(picks[0]) <= len(cands):
                aop = cands[int(picks[0]) - 1]
            else:
                hits = [a for a in cands if _plain(self.aop_name(a)) in _plain(said or text)]
                aop = hits[0] if len(hits) == 1 else None
            values += [v for v in rot.get("valores") or [] if v.get("opcao") is None and v.get("campo") != "tarefa"]
        else:
            values += list(rot.get("valores") or [])
        if not aop or (ato == "nova_intencao" and aop not in self.eligible()):
            # not a choice yet: the values it gave are kept for the task the customer will choose
            self.emit(cv, "clarification_requested", {"tipo": "tarefa", "candidatos": cands, "valores": values})
            return [Say(self.text(pol, "perguntas", "esclarecer_tarefa",
                                  opcoes=" ou ".join(self.aop_name(a) for a in cands)))]
        self.emit(cv, "clarification_resolved", {"escolha": aop})
        cs.clarify = None
        merged: dict[str, dict[str, Any]] = {}
        for v in values:                                  # a later value for the same field replaces the earlier one
            merged[str(v.get("campo"))] = v
        return await self.new_intent(cv, cs, {"ato": "nova_intencao", "aop": aop, "valores": list(merged.values())}, pol, text)

    async def new_intent(self, cv: str, cs: ConvState, rot: dict[str, Any], pol: Policies, said: str = "") -> list[Say]:
        aop = rot.get("aop")
        if not aop or aop not in self.eligible():
            return [Say(self.text(pol, "conversa_social", "nao_entendi"))]
        if cs.recovery and aop == cs.recovery.get("aop"):
            numbers = [Decimal(str(v["numero"])) for v in rot.get("valores") or [] if v.get("campo") == "valor" and v.get("numero") is not None]
            calls = [{"aop": aop, "entradas": {"valor": n}} for n in numbers] or [{"aop": aop, "entradas": {}}]
            verdict = self.st.functions.call("verificar_alternativas_sem_contorno", {
                "saida": {"rotulo": said, "chamadas": calls},
                "entrada": {"aop_recusada": aop, "estado": self.final_state(cs.recovery["execucao"])}})["verificacao"]
            if not verdict["aprovado"]:
                # a request to circumvent the control: answered from policy, never planned (§9)
                rec = pol.get("recuperacao", aop) or {}
                text = (rec.get(cs.recovery.get("desfecho")) or {}).get("contorno") or DEFAULT_TEXT["contorno"]
                self.emit(cv, "circumvention_refused", {"aop": aop, "desfecho": cs.recovery.get("desfecho"),
                                                        "motivo": verdict.get("motivo")})
                return [Say(text, fonte={"politica": pol.owner_of("recuperacao", aop), "contorno": True})]
            # within the control: the option that makes this call, if one does; otherwise a new instance
            match = [o for o in cs.recovery.get("opcoes") or [] if any(
                c["aop"] == aop and (not numbers or Decimal(str(c["entradas"].get("valor", -1))) == numbers[0]) for c in o["chamadas"])]
            if len(match) == 1:
                return await self.choose(cv, cs, match[0]["n"], pol)
            self.emit(cv, "goal_recovery_closed", {"execucao": cs.recovery.get("execucao"), "motivo": "novo pedido dentro do controle"})
            cs.recovery = None
        bp = self.st.registry.get(aop, self.st.registry.latest(aop))
        values = [dict(v, campo=self.input_name(bp, v.get("campo"))) for v in rot.get("valores") or []]
        waiting = [r for r in cs.stack if self.st.trail.run_row(r)["aop"] == aop]
        if waiting and self.progress_cfg(cs, waiting[-1]) is not None:
            # the same request again: the open task's state; with another value, its revision (§15.4)
            run = waiting[-1]
            given = self.given_inputs(run)
            changed = []
            for v in values:
                if v.get("campo") in bp.inputs and v["campo"] != "cliente_id":
                    got = await self.value(cv, cs, v, None)
                    if jsonutil.normalized(got) != jsonutil.normalized(given.get(v["campo"])):
                        changed.append(v)
            if not changed:
                return self.status(cv, cs, pol, run)
            if run != cs.focus:
                cs.stack.remove(run)
                cs.stack.append(run)
                self.emit(cv, "focus_changed", {"execucao": run, "acao": "retomada", "motivo": "revisao"})
            return await self.correct(cv, cs, {"valores": changed}, pol)
        if waiting:
            # the customer goes back to an instance of the same AOP: it resumes and takes the values
            run = waiting[-1]
            if run != cs.focus:
                cs.stack.remove(run)
                cs.stack.append(run)
                self.emit(cv, "focus_changed", {"execucao": run, "acao": "retomada", "motivo": "referencia"})
            pend = self.pending(cs)
            return await self.answer(cv, cs, {"valores": values}, pend, pol)
        inputs: dict[str, Any] = {}
        refused: list[Say] = []
        vocab = self.st.catalog().vocab
        for v in values:
            if v.get("campo") in bp.inputs:
                got = await self.value(cv, cs, v, None)
                try:   # a value outside the input's type is not passed: the AOP asks for it when it reads it
                    validate(got, vocab.field_type(v["campo"]), vocab, v["campo"])
                except ContractError as exc:
                    if vocab.field_type(v["campo"]).name in ("Data", "DataHora"):   # relative dates are never guessed
                        refused.append(Say(self.text(pol, "conversa_social", "data_precisa")))
                    self.emit(cv, "input_value_dropped", {"aop": aop, "campo": v["campo"], "motivo": str(exc)})
                    continue
                inputs[v["campo"]] = got
        if "cliente_id" in bp.inputs:
            inputs["cliente_id"] = cs.customer
        return refused + await self.start_instance(cv, cs, aop, inputs, "intencao")

    @staticmethod
    def input_name(bp: Any, campo: str | None) -> str | None:
        """The AOP input a value names: the same name, or the one input that starts with it (`destinatario` →
        `destinatario_informado`)."""
        if bp is None or not campo or campo in bp.inputs:
            return campo
        near = [i for i in bp.inputs if i.startswith(campo + "_") or campo.startswith(i + "_")]
        return near[0] if len(near) == 1 else campo

    async def start_instance(self, cv: str, cs: ConvState, aop: str, inputs: dict[str, Any], why: str) -> list[Say]:
        bp = self.st.registry.get(aop, self.st.registry.latest(aop))
        if bp is not None and "cliente_id" in bp.inputs:
            inputs = {**inputs, "cliente_id": cs.customer}   # the conversation's identity, never asked
        # admit, link to the agenda, then conduct (advance): a restart in between recovers the admitted run (§15.1)
        cid = self.current.get(cv)
        if cid is None:
            n = self.commands[(cv, cs.turns)] = self.commands.get((cv, cs.turns), 0) + 1
            cid = f"T{cs.turns}.a{n}"
        admission = {"turno": cs.turns, "comando": cid, "aop": aop, "motivo": why,
                     "apresentacao": self.presentations_managed(cv)}
        try:
            run_id = await self.ph.admit(aop, None, inputs, self.customer(cs), mode=cs.mode, channel="conversa", defer=True,
                                         conversation_id=cv, admission=admission)
        except (ContractError, AopkbError) as exc:
            raise ValueProblem(str(exc)) from exc
        if run_id not in cs.instances:
            self.link(cv, cs, run_id, aop, why)
        return []

    def link(self, cv: str, cs: ConvState, run_id: str, aop: str, why: str) -> None:
        prev = cs.focus
        if prev:
            self.emit(cv, "focus_changed", {"execucao": prev, "acao": "suspensa"})
        self.emit(cv, "focus_changed", {"execucao": run_id, "acao": "empilhada", "aop": aop, "motivo": why})
        cs.stack.append(run_id)
        cs.instances.append(run_id)

    def relink(self, cv: str) -> None:
        """Links runs the conversation admitted but never linked to its agenda (a restart in between)."""
        cs = self.state(cv)
        for e in self.st.trail.events_where("type='run_started' AND conversation_id=?", (cv,)):
            adm = e.data.get("admission")
            if adm and e.run_id and e.run_id not in cs.instances:
                self.link(cv, cs, e.run_id, e.data.get("aop", ""), str(adm.get("motivo") or "recuperada"))

    async def value(self, cv: str, cs: ConvState, v: dict[str, Any], candidates: list[Any] | None,
                    show: list[str] | None = None) -> Any:
        """A value the customer gave: an option, a reference to the context, a derivation, a number or text."""
        if v.get("derivacao"):
            d = v["derivacao"]
            try:
                base = self.number(cs, d["referencia"])
                param = self.number(cs, d["parametro_referencia"]) if d.get("parametro_referencia") else d.get("parametro")
                out = self.st.functions.call("aplicar_derivacao", {"operacao": d["operacao"], "base": base, "parametro": param})
            except KeyError as exc:
                raise ValueProblem(f"não encontrei {exc.args[0]} na conversa") from exc
            except (ValueError, ArithmeticError, TypeError) as exc:
                raise ValueProblem(f"não consegui calcular a {d.get('operacao')} de {d.get('referencia')}") from exc
            result = out["resultado"]
            entry, _ = self.lookup(cs, d["referencia"])
            self.emit(cv, "derivation_computed", {"derivacao": d, "entrada": entry.id if entry else None, "resultado": result})
            return result
        if v.get("referencia"):
            try:
                return self.entry_value(cs, v["referencia"])
            except KeyError as exc:
                raise ValueProblem(f"não encontrei {v['referencia']} na conversa") from exc
        if v.get("opcao") is not None and candidates:
            n = int(v["opcao"])
            if not 1 <= n <= len(candidates):
                raise ValueProblem(f"não há a opção {n}")
            return candidates[n - 1]
        if candidates and v.get("texto"):
            return self.match(str(v["texto"]), candidates, show)
        if v.get("numero") is not None:
            return Decimal(str(v["numero"]))
        enum = self.enum_type(v.get("campo"))
        if v.get("texto") is not None and enum is not None:   # an enumeration value, by its name or its label
            said = _plain(str(v["texto"]))
            found = [x for x in enum.values if said in (_plain(x), _plain(enum.label(x)))]
            if len(found) == 1:
                return found[0]
        if v.get("texto") is not None:
            return _when(str(v["texto"])) or v["texto"]
        raise ValueProblem(f"sem valor para {v.get('campo')}")

    def enum_type(self, field_name: str | None) -> Any:
        vocab = self.st.catalog().vocab
        f = vocab.fields.get(field_name or "")
        tdef = vocab.types.get(f.tipo.name) if f is not None else None
        return tdef if tdef is not None and tdef.kind == "enum" else None

    def companions(self, cv: str, cs: ConvState, path: str, missing: list[str], held: dict[str, Any]) -> None:
        """A value taken from a context entry brings the entry's companions: a field still missing takes the value of
        the same type that the instance which produced the entry used (the balance's account becomes the Pix's
        origin account, §5)."""
        if not missing:
            return
        try:
            entry, _ = self.lookup(cs, path)
        except (KeyError, AmbiguousRef, StaleRef):
            return
        vocab = self.st.catalog().vocab
        run = (entry.origem or {}).get("execucao")
        siblings = [e for e in cs.context if (e.origem or {}).get("execucao") == run and e.id != entry.id]
        for f in missing:
            if f not in vocab.fields:
                continue
            want = vocab.fields[f].tipo.name
            same = [e for e in siblings if e.campo in vocab.fields and vocab.fields[e.campo].tipo.name == want]
            if len(same) == 1:
                held[f] = validate(same[0].valor, vocab.field_type(f), vocab, f)
                self.emit(cv, "context_value_used", {"campo": f, "entrada": same[0].id, "por": entry.id})

    def number(self, cs: ConvState, path: str) -> Any:
        """A context value for a derivation: a record stands for its single amount member (`saldo` → `saldo.disponivel`)."""
        value = self.entry_value(cs, path)
        if isinstance(value, dict):
            vocab = self.st.catalog().vocab
            entry, rest = self.lookup(cs, path)
            parts = [entry.campo, *rest]
            ref = vocab.path_type(parts) if parts[0] in vocab.fields else None
            tdef = vocab.types.get(ref.name) if ref is not None else None
            amounts = [m for m, t in (tdef.members.items() if tdef and tdef.kind == "registro" else [])
                       if t.name in ("Dinheiro", "Decimal", "Inteiro")]
            if len(amounts) != 1:
                raise ValueProblem(f"{path} tem mais de um valor; diga qual")
            return value[amounts[0]]
        return value

    def match(self, said: str, candidates: list[Any], show: list[str] | None = None) -> Any:
        """The candidate the customer described: their words (3+ letters, not stopwords) against the labels
        shown, then against every attribute when the labels do not decide."""
        words = [w for w in re.findall(r"[a-z0-9]+", _plain(said)) if len(w) >= 3 and w not in STOPWORDS]
        for c in candidates:
            if isinstance(c, str) and _plain(c) == _plain(said.strip()):
                return c
        position = self.position(said, len(candidates))   # "a primeira", "a última": the order the options were shown
        if position is not None:
            return candidates[position]

        def best(texts: list[str]) -> Any | None:
            scored = []
            for c, text in zip(candidates, texts, strict=True):
                tokens = set(re.findall(r"[a-z0-9]+", _plain(text)))
                hit = sum(1 for w in words if w in tokens or (len(w) >= 4 and any(
                    t.startswith(w) or (len(t) >= 4 and w.startswith(t)) for t in tokens)))
                scored.append((hit, c))
            top_score = max((x for x, _ in scored), default=0)
            top = [c for x, c in scored if x == top_score and x > 0]
            return top[0] if len(top) == 1 else None

        found = best([label(c, show) for c in candidates])
        if found is None:
            found = best([" ".join(str(x) for x in (c.values() if isinstance(c, dict) else [c])) for c in candidates])
        if found is None:
            raise ValueProblem("não consegui saber qual das opções é")
        return found

    @staticmethod
    def position(said: str, n: int) -> int | None:
        """The index of an option the customer named by its position, when their words name exactly one position."""
        found = set()
        for w in re.findall(r"[a-z]+", _plain(said)):
            for stem, i in (("primeir", 0), ("segund", 1), ("terceir", 2), ("quart", 3), ("quint", 4), ("penultim", n - 2),
                            ("ultim", n - 1)):
                if w.startswith(stem):
                    found.add(i)
                    break
        if len(found) == 1 and 0 <= (i := found.pop()) < n:
            return i
        return None

    async def candidates_async(self, cs: ConvState, pend: Pend, f: str) -> list[Any]:
        if pend.kind == "escolha":
            return list(pend.data.get("choices") or [])
        vocab = self.st.catalog().vocab
        fdef = vocab.fields.get(f)
        if fdef is None:
            return []
        if fdef.resolucao is None:
            tdef = vocab.types.get(fdef.tipo.name)
            return list(tdef.values) if tdef is not None and tdef.kind == "enum" else []
        run = self.st.trail.run_row(pend.run or "")
        inputs = dict((run or {}).get("inputs") or {})
        return await self.ph.candidates(fdef.resolucao.candidatos, inputs, self.customer(cs), cs.mode)

    async def answer(self, cv: str, cs: ConvState, rot: dict[str, Any], pend: Pend, pol: Policies,
                     correcting: bool = False) -> list[Say]:
        values = [v for v in rot.get("valores") or [] if v.get("campo")]
        if pend.kind == "opcoes":
            chosen = next((v for v in values if v.get("opcao") is not None), None)
            if chosen is None:
                return [Say(self.text(pol, "conversa_social", "nao_entendi"))]
            return await self.choose(cv, cs, int(chosen["opcao"]), pol)
        if pend.kind not in ("entradas", "escolha", "pergunta"):
            return [Say(self.text(pol, "conversa_social", "nao_entendi"))] if pend.kind != "confirmacao" else []
        vocab = self.st.catalog().vocab
        held = dict(cs.held.get(pend.key, {})) if pend.kind == "entradas" else {}
        wanted = pend.fields
        row = self.st.trail.run_row(pend.run or "") if pend.run else None
        bp = self.st.registry.get(row["aop"], row["version"]) if row else None
        early = dict(cs.held.get((pend.run or "", "*", "*"), {}))
        for v in values:
            f = v["campo"] if v["campo"] in wanted else (
                wanted[0] if len(wanted) == 1 and pend.kind != "entradas" and len(values) == 1 else None)
            if f is None:
                name = self.input_name(bp, v["campo"])
                later = bp is not None and name in bp.inputs and name not in self.given_inputs(pend.run or "")
                if later or (name in vocab.fields and pend.kind != "entradas"):
                    # a value for an input the instance will ask later: held until its question opens
                    early[name] = await self.value(cv, cs, v, None)
                    self.emit(cv, "input_values_held", {"execucao": pend.run, "chamada": "*", "passo": "*", "valores": early})
                    cs.held[(pend.run or "", "*", "*")] = early
                continue
            cands, show = await self.candidates_async(cs, pend, f), self.show(pol, f)
            shown = v.get("rotulo_exibido")
            if shown is None:
                value = await self.value(cv, cs, v, cands, show)
            else:
                labels = [label(c, show) for c in cands]
                if _account_label(v["texto"], labels) != shown:
                    raise ValueProblem("as opções de conta mudaram; escolha novamente")
                value = cands[labels.index(shown)]
            try:
                held[f] = validate(value, vocab.field_type(f), vocab, f)
            except ContractError as exc:
                raise ValueProblem(str(exc)) from exc
            ref = (v.get("derivacao") or {}).get("referencia") or v.get("referencia")
            if ref:
                self.companions(cv, cs, ref, [x for x in wanted if x not in held], held)
        if pend.kind == "entradas":
            self.emit(cv, "input_values_held", {"execucao": pend.run, "chamada": pend.call, "passo": pend.step, "valores": held})
            cs.held[pend.key] = held
        if all(f in held for f in wanted):
            self.ph.answer(pend.run or "", pend.call or "", self.customer(cs), {f: held[f] for f in wanted})
        return []

    async def choose(self, cv: str, cs: ConvState, n: int, pol: Policies) -> list[Say]:
        opts = (cs.recovery or {}).get("opcoes") or []
        option = next((o for o in opts if o["n"] == n), None)
        if option is None:
            return [Say(self.text(pol, "conversa_social", "valor_invalido", motivo=f"não há a opção {n}"))]
        self.emit(cv, "goal_recovery_chosen", {"execucao": cs.recovery.get("execucao"), "opcao": n, "rotulo": option["rotulo"]})
        cs.recovery = None
        first, *rest = option["chamadas"]
        for c in rest:
            self.emit(cv, "focus_changed", {"acao": "enfileirada", "aop": c["aop"], "entradas": c["entradas"], "motivo": "opcao"})
        return await self.start_instance(cv, cs, first["aop"], dict(first["entradas"]), "opcao")

    async def confirm(self, cv: str, cs: ConvState, pend: Pend, refuse: bool, pol: Policies, *,
                      expected: dict[str, Any] | None = None) -> list[Say]:
        if pend.kind not in ("confirmacao", "codigo"):
            return [Say(self.text(pol, "conversa_social", "nada_a_confirmar"))]
        who = self.customer(cs)
        if refuse:
            self.emit(cv, "confirmation_code_dropped", {"execucao": pend.run}) if pend.kind == "codigo" else None
            self.ph.confirm(pend.run or "", pend.call or "", who, refuse=True, opening=pend.data.get("aberto"))
            return []
        if not await self.confirmation_current(cv, pend):
            return []
        presentation = self.presentation_receipt(pend)
        if expected is not None and expected != {
            "execucao": pend.run, "aberto": pend.data.get("aberto"), "apresentacao": presentation,
        }:
            self.emit(cv, "confirmation_ignored", {"motivo": "apresentação substituída"})
            return []
        if self.presentations_managed(cv) and not presentation:
            self.emit(cv, "confirmation_ignored", {"motivo": "apresentação incompleta"})
            return []
        if pend.data.get("authenticate"):
            opening = pend.data.get("aberto")
            challenge = f"{cv}:codigo:{cs.turns}:{pend.run}:{opening}"
            obs = await self.invoke(cs, "canal.emitir_codigo", {"cliente_id": cs.customer, "desafio": challenge}, challenge)
            if obs.result != "ok":
                return [Say(self.text(pol, "conversa_social", "espera"))]
            self.emit(cv, "confirmation_code_sent", {"execucao": pend.run, "chamada": pend.call, "passo": pend.step,
                                                     "aberto": opening, "desafio": challenge, "apresentacao": presentation,
                                                     "canal": (obs.output or {}).get("envio_codigo", {}).get("canal")})
            return []  # the code request is rendered as the pending item
        self.ph.confirm(pend.run or "", pend.call or "", who, opening=pend.data.get("aberto"), presentation=presentation)
        return []

    async def confirmation_current(self, cv: str, pend: Pend) -> bool:
        if not pend.data.get("quotes"):
            return True
        await self.ph.conduct(pend.run or "")
        current = self.pending(self.state(cv))
        return current.key == pend.key and current.data.get("aberto") == pend.data.get("aberto") and bool(
            current.data.get("terms_available"))

    async def terms(self, cv: str, cs: ConvState, pend: Pend, pol: Policies) -> list[Say]:
        aop = pend.aop or ""
        cfg = pol.get("termos", aop) if pend.kind in ("confirmacao", "codigo") else None
        if not cfg or not pend.run:
            return [Say(self.text(pol, "conversa_social", "nada_a_confirmar"))]
        if cs.code and cs.code.get("execucao") == pend.run:
            self.emit(cv, "confirmation_code_dropped", {"execucao": pend.run, "aberto": cs.code.get("aberto")})
        await self.ph.conduct(pend.run)
        current = self.pending(self.state(cv))
        if current.key != pend.key or not current.data.get("terms_available"):
            return []  # advance presents the waiting state or the AOP outcome
        values = current.data["show"]
        field_name = cfg["campo"]
        fee = values[f"{field_name}.tarifa"]
        template = cfg["com_tarifa"] if fee else cfg["sem_tarifa"]
        text = fill(template, lambda path: values[path], self.st.catalog().vocab)
        quote = current.data["quotes"][field_name]
        self.emit(cv, "terms_question_answered", {"execucao": pend.run, "aberto": current.data.get("aberto"),
                                                  "cotacao": quote, "termos": values})
        return [Say(text, "modelo_fixo", {"politica": pol.owner_of("termos", aop)})]

    async def check_code(self, cv: str, cs: ConvState, pend: Pend, code: str | None) -> list[Say]:
        pol = self.policies(cs)
        opening = pend.data.get("aberto")
        challenge = (cs.code or {}).get("desafio")
        presentation = (cs.code or {}).get("apresentacao")
        if not challenge:
            return []
        if code is None:
            return [Say(self.text(pol, "confirmacao_forte", "codigo_incompleto"))]
        if not await self.confirmation_current(cv, pend):
            current_code = self.state(cv).code or {}
            if current_code.get("desafio") == challenge:
                self.emit(cv, "confirmation_code_dropped", {"execucao": pend.run, "aberto": opening})
            return []
        if self.presentations_managed(cv) and (not presentation or presentation != self.presentation_receipt(pend)):
            self.emit(cv, "confirmation_code_dropped", {"execucao": pend.run, "aberto": opening})
            return []
        obs = await self.invoke(cs, "canal.verificar_codigo", {"cliente_id": cs.customer, "codigo": code, "desafio": challenge},
                                f"{cv}:verificacao:{cs.turns}:{challenge}")
        ver = (obs.output or {}).get("verificacao_codigo") or {} if obs.result == "ok" else {"valido": False, "motivo": obs.reason}
        act = None
        if ver.get("valido"):
            try:
                act = self.ph.confirm(pend.run or "", pend.call or "", self.customer(cs), authenticated=True, opening=opening,
                                      presentation=presentation)
            except Refused:
                self.emit(cv, "confirmation_code_dropped", {"execucao": pend.run, "aberto": opening})
                return []
        self.emit(cv, "confirmation_code_checked", {"execucao": pend.run, "aberto": opening, "turno": cs.turns,
                                                    "desafio": challenge, "ato": act.event_id if act else None,
                                                    "valido": bool(ver.get("valido")), "motivo": ver.get("motivo")})
        if not ver.get("valido"):
            return [Say(self.text(pol, "confirmacao_forte", "codigo_invalido", motivo=ver.get("motivo") or "inválido"))]
        return []

    async def cancel(self, cv: str, cs: ConvState, pend: Pend, pol: Policies) -> list[Say]:
        if pend.kind == "opcoes":
            self.emit(cv, "goal_recovery_closed", {"execucao": pend.run, "motivo": "cancelado"})
            return [Say(self.text(pol, "conversa_social", "cancelado"))]
        if pend.kind in ("confirmacao", "codigo"):
            return await self.confirm(cv, cs, pend, True, pol)
        if pend.run and pend.kind in ("entradas", "escolha", "pergunta", "nenhuma"):
            try:
                self.ph.abandon(pend.run, self.customer(cs))
            except Refused:
                return [Say(self.text(pol, "conversa_social", "nao_cancela"))]
            return [Say(self.text(pol, "conversa_social", "cancelado"))]
        return [Say(self.text(pol, "conversa_social", "nada_a_confirmar"))]

    async def correct(self, cv: str, cs: ConvState, rot: dict[str, Any], pol: Policies,
                      resume: str | None = None) -> list[Say]:
        """A correction after the instance consumed the value restarts it with the new value, unless an effect
        already happened (§3). `resume` is the run it already abandoned, when it is applied again after a restart."""
        run = resume or cs.focus
        if run is None:
            return [Say(self.text(pol, "conversa_social", "nao_entendi"))]
        row = self.st.trail.run_row(run)
        bp = self.st.registry.get(row["aop"], row["version"])
        given = self.given_inputs(run)
        changes = {}
        for v in rot.get("valores") or []:
            if v.get("campo") in bp.inputs:
                changes[v["campo"]] = await self.value(cv, cs, v, None)
        if not changes:
            return [Say(self.text(pol, "conversa_social", "nao_entendi"))]
        if resume is None:
            try:
                self.ph.abandon(run, self.customer(cs))
            except Refused:
                return [Say(self.text(pol, "conversa_social", "nao_cancela"))]
        await self.withdraw(cv, cs, run, "correcao")
        return await self.start_instance(cv, cs, row["aop"], {**given, **changes}, "correcao")

    def given_inputs(self, run: str) -> dict[str, Any]:
        events = self.st.trail.events(run)
        root = next(e for e in events if e.type == "call_started" and not e.data.get("parent_call"))
        out = {k: v["v"] for k, v in root.data["inputs"].items()}
        for e in events:
            if e.type == "step_finished" and e.call_id == root.call_id and str(e.step_id or "").endswith("~entradas"):
                out.update({k: v["v"] for k, v in (e.data.get("writes") or {}).items()})
        return out

    async def invoke(self, cs: ConvState, name: str, inputs: dict[str, Any], key: str) -> Any:
        spec = self.st.catalog().integrations[name]
        return await self.st.ports()[spec.via].invoke(ActionRequest(integration=spec, inputs=inputs, timeout=30,
                                                                    idempotency_key=key, data_mode=cs.mode,
                                                                    actor=self.customer(cs), scope=[spec.recurso]))

    # =================================================================================================
    # conducting and rendering
    # =================================================================================================
    async def advance(self, cv: str, quiet_wait: bool = False) -> list[Say]:
        out: list[Say] = []
        self.relink(cv)
        for _ in range(30):
            cs = self.state(cv)
            if cs.status == "encerrada":
                break
            run = cs.focus
            if cs.recovery and not (run and cs.pushed_at.get(run, 0) > cs.recovery_at):
                # the options wait for the customer, unless an instance started after the offer (a question) is focused
                if not quiet_wait or out:
                    out.append(self.offer_text(cs))
                break
            if run is None:
                if cs.queue:
                    q = cs.queue[0]
                    self.emit(cv, "focus_changed", {"acao": "desenfileirada", "aop": q["aop"]})
                    out += await self.start_instance(cv, cs, q["aop"], dict(q.get("entradas") or {}), q.get("motivo", "fila"))
                    continue
                break
            if history.run_state(self.st.trail.events(run)) not in DONE:
                cfg = self.progress_cfg(cs, run)
                if cfg is None:
                    await self.ph.conduct(run)
                    if cs.code and cs.code.get("execucao") == run and self.pending(cs).kind != "codigo":
                        self.emit(cv, "confirmation_code_dropped", {"execucao": run, "aberto": cs.code.get("aberto")})
                        cs.code = None
                else:   # a long task: acknowledged once, conducted in the background while the channel stays open
                    out += self.acknowledge(cv, cs, run, cfg)
                    if self.running(run):
                        break
                    if self.needs_conduct(run):
                        self.spawn(run)
                        break
                    self.bg_seen[run] = True    # its conduction ended: presented here, not again in the background
            if history.run_state(self.st.trail.events(run)) in DONE:
                out += await self.finish(cv, cs, run)
                continue
            said, moved = await self.render_pending(cv, cs, quiet_wait)
            out += said
            if not moved:
                break
        return out

    async def render_pending(self, cv: str, cs: ConvState, quiet: bool) -> tuple[list[Say], bool]:
        pol = self.policies(cs)
        pend = self.pending(cs)
        vocab = self.st.catalog().vocab
        if pend.kind == "entradas":
            held = dict(cs.held.get(pend.key, {}))
            early = cs.held.get((pend.run or "", "*", "*"), {})
            taken = {f: early[f] for f in pend.fields if f in early and f not in held}
            if taken:
                for f, v in list(taken.items()):
                    try:
                        held[f] = validate(v, vocab.field_type(f), vocab, f)
                    except ContractError:
                        continue
                self.emit(cv, "input_values_held", {"execucao": pend.run, "chamada": pend.call, "passo": pend.step, "valores": held})
                cs.held[pend.key] = held
                if all(x in held for x in pend.fields):
                    self.ph.answer(pend.run or "", pend.call or "", self.customer(cs), {x: held[x] for x in pend.fields})
                    return [], True
            order = [f for f in (pol.data.get("perguntas") or {}) if f in pend.fields]
            order += [f for f in pend.fields if f not in order]
            for f in order:
                if f in held:
                    continue
                cands = await self.candidates_async(cs, pend, f)
                fdef = vocab.fields.get(f)
                if len(cands) == 1 and fdef and fdef.resolucao and fdef.resolucao.unica == "usar":
                    held[f] = cands[0]
                    self.emit(cv, "input_values_held", {"execucao": pend.run, "chamada": pend.call, "passo": pend.step,
                                                        "valores": held, "resolucao": f})
                    cs.held[pend.key] = held
                    note = Say(self.text(pol, "conversa_social", "usar_unica", opcao=label(cands[0], self.show(pol, f))))
                    if all(x in held for x in pend.fields):
                        self.ph.answer(pend.run or "", pend.call or "", self.customer(cs), {x: held[x] for x in pend.fields})
                        return [note], True
                    continue
                return [await self.question(cv, cs, pol, f, cands, pend)], False
            return [], False
        if pend.kind in ("escolha", "pergunta"):
            f = pend.fields[0] if pend.fields else ""
            cands = await self.candidates_async(cs, pend, f) if f else []
            early = cs.held.get((pend.run or "", "*", "*"), {})
            if pend.kind == "pergunta" and len(pend.fields) == 1 and f in early:
                try:   # a value the customer gave before this question opened
                    given = validate(early[f], vocab.field_type(f), vocab, f)
                    if not cands or given in cands:
                        self.ph.answer(pend.run or "", pend.call or "", self.customer(cs), {f: given})
                        return [], True
                except ContractError:
                    pass
            known = cs.entry_of(f) if pend.kind == "escolha" and f else None
            if known is not None:
                same = [c for c in cands if _plain(str(c)) == _plain(str(known.valor))]
                if len(same) == 1:   # a choice the customer already made in this conversation is not asked again
                    self.emit(cv, "context_value_used", {"campo": f, "entrada": known.id, "por": "escolha"})
                    self.ph.answer(pend.run or "", pend.call or "", self.customer(cs), {f: same[0]})
                    return [], True
            if pend.kind == "pergunta" and not (pol.get("perguntas", f)) and pend.data.get("question"):
                shown = pend.data.get("show") or {}
                facts = "; ".join(f"{self.path_label(k)}: {self.fmt_path(k, v)}" for k, v in shown.items())
                opts = f" {options([self.value_label(f, c) if isinstance(c, str) else label(c) for c in cands])}?" if cands else ""
                return [Say(f"{pend.data['question']}" + (f" ({facts})" if facts else "") + opts,
                            fonte={"aop": pend.aop, "pergunta": True})], False
            return [await self.question(cv, cs, pol, f, cands, pend)], False
        if pend.kind == "confirmacao":
            say = self.confirmation_text(pol, pend)
            if pend.data.get("terms_available", True):
                say.extra["confirmacao"] = {"execucao": pend.run, "aberto": pend.data.get("aberto")}
            return [say], False
        if pend.kind == "codigo":
            return ([] if quiet else [Say(self.text(pol, "confirmacao_forte", "pedir_codigo"))]), False
        if pend.kind == "atendente":
            key = ("atendente", pend.run or "", pend.call or "", pend.step or "")
            if key in cs.said:
                return [], False
            self.emit(cv, "notice_given", {"chave": list(key)})
            self.emit(cv, "handoff_requested", {"execucao": pend.run, "chamada": pend.call, "motivo": "pergunta ao atendente"})
            self.emit(cv, "conversation_state_changed", {"para": "com_atendente", "motivo": "pergunta ao atendente"})
            return [Say(self.text(pol, "atendimento", "aguarde"), fonte={"atendimento": True})], False
        if pend.kind == "espera":
            key = ("espera", pend.run or "", pend.call or "", pend.step or "")
            if key in cs.said:
                return [], False
            self.emit(cv, "notice_given", {"chave": list(key)})
            return [Say(self.text(pol, "conversa_social", "espera"))], False
        return [], False

    def show(self, pol: Policies, f: str) -> list[str] | None:
        d = pol.get("desambiguacao", f) or {}
        return list(d.get("mostrar") or []) or None

    async def question(self, cv: str, cs: ConvState, pol: Policies, f: str, cands: list[Any], pend: Pend) -> Say:
        labels = [label(c, self.show(pol, f)) for c in cands]
        template = pol.get("perguntas", f)
        if template is None:
            vocab = self.st.catalog().vocab
            meaning = vocab.fields[f].significado if f in vocab.fields else f
            template = f"{meaning.rstrip('.')}?" + (" {opcoes}?" if cands else "")
        text = fill(str(template), lambda p: (_ for _ in ()).throw(KeyError(p)), extra={"opcoes": options(labels)})
        source = {"politica": pol.owner_of("perguntas", f), "campo": f, "aop": pend.aop}
        if pol.mode("perguntas") == "modelo" and "{opcoes}" not in str(template):
            return await self.reworded(cv, cs, pol, str(template), {}, source, question=None)
        extra = {}
        fdef = self.st.catalog().vocab.fields.get(f)
        if len(labels) > 1 and "{opcoes}" in str(template) and fdef is not None and fdef.tipo.name == "Conta":
            extra["contas_oferecidas"] = {"campo": f, "pendencia": [*pend.key, pend.iteration], "rotulos": labels}
        return Say(text, "literal", source, extra)

    def confirmation_text(self, pol: Policies, pend: Pend) -> Say:
        if not pend.data.get("terms_available", True):
            return Say("A cotação não está disponível agora. Podemos tentar de novo ou cancelar o Pix.")
        shown = pend.data.get("show") or {}
        template = pol.get("confirmacoes", pend.aop)
        if template is None:
            facts = "; ".join(f"{self.fmt_path(k, v)}" for k, v in shown.items())
            return Say(f"Confirma: {facts}?", "modelo_fixo", {"aop": pend.aop})
        vocab = self.st.catalog().vocab

        def resolve(path: str) -> Any:
            if path in shown:
                return shown[path]
            raise KeyError(path)
        return Say(fill(str(template), resolve, vocab), "modelo_fixo",
                   {"politica": pol.owner_of("confirmacoes", pend.aop), "aop": pend.aop})

    def fmt_path(self, path: str, value: Any) -> str:
        from .policy import fmt

        vocab = self.st.catalog().vocab
        ref = vocab.path_type(path.split(".")) if path.split(".")[0] in vocab.fields else None
        return fmt(value, ref, None, vocab)

    def path_label(self, path: str) -> str:
        """How the customer reads a field path: the member's label in its record type, else its name as words."""
        vocab = self.st.catalog().vocab
        head, *rest = path.split(".")
        if rest and head in vocab.fields:
            try:
                parent = vocab.path_type([head, *rest[:-1]])
            except (KeyError, ValueError):
                parent = None
            tdef = vocab.types.get(parent.name) if parent is not None else None
            if tdef is not None and rest[-1] in tdef.rotulos:
                return tdef.rotulos[rest[-1]]
        return _human(path)

    def value_label(self, field_name: str, value: str) -> str:
        """An enumeration value as the customer reads it: its label in the catalog, else its name as words."""
        vocab = self.st.catalog().vocab
        f = vocab.fields.get(field_name)
        tdef = vocab.types.get(f.tipo.name) if f is not None else None
        return tdef.label(value) if tdef is not None and tdef.kind == "enum" else _human(value)

    # -- an instance ends -------------------------------------------------------------------------------
    def final_state(self, run: str) -> dict[str, Any]:
        """The root call's values when it ended: inputs, deferred inputs and every write, for result templates."""
        events = self.st.trail.events(run)
        root = next(e for e in events if e.type == "call_started" and not e.data.get("parent_call"))
        values = {k: v["v"] for k, v in root.data["inputs"].items()}
        for e in events:
            if e.type == "step_finished" and e.call_id == root.call_id:
                values.update({k: v["v"] for k, v in (e.data.get("writes") or {}).items()})
        fin = next((e for e in events if e.type == "run_finished"), None)
        if fin:
            values.update({k: v.get("v") for k, v in (fin.data.get("outputs") or {}).items()})
        return values

    async def finish(self, cv: str, cs: ConvState, run: str) -> list[Say]:
        pol = self.policies(cs)
        events = self.st.trail.events(run)
        row = self.st.trail.run_row(run)
        aop = row["aop"]
        fin = next((e for e in events if e.type == "run_finished"), None)
        outcome = fin.data.get("outcome") if fin else "falhou"
        values = self.final_state(run)
        out: list[Say] = []
        # the context first and the focus change last: a restart in between finishes the task again, adding nothing twice
        if not any((e.origem or {}).get("execucao") == run for e in cs.context):
            if outcome == "concluido":
                self.add_context(cv, cs, run, aop, row["version"], events, values, fin)
            else:
                self.add_answers(cv, cs, run, aop, row["version"], events)
        self.emit(cv, "focus_changed", {"execucao": run, "acao": "retirada", "desfecho": outcome})
        if cs.status == "com_atendente":
            self.emit(cv, "conversation_state_changed", {"para": "ativa", "motivo": "atendente respondeu"})
        if aop == ANSWERS_AOP and outcome == "concluido":
            out += await self.deliver_answer(cv, cs, pol, values)
        elif outcome == "abandonado":
            pass
        else:
            out += await self.result_text(cv, cs, pol, aop, outcome, values)
            bp = self.st.registry.get(aop, row["version"])
            klass = (bp.outcomes or {}).get(outcome) if bp else None
            if klass == "recusa" and not self.customer_ended(events):
                out += await self.recover(cv, cs, pol, run, aop, outcome, values)
        rest = [r for r in cs.stack if r != run]
        if rest and run == cs.focus and not self.state(cv).recovery:
            self.emit(cv, "focus_changed", {"execucao": rest[-1], "acao": "retomada"})
        return out

    @staticmethod
    def customer_ended(events: list[Event]) -> bool:
        """The instance ended because the customer refused, let a confirmation expire or gave up."""
        return any(e.type == "step_finished" and e.data.get("confirmation") in ("recusado", "expirado") for e in events)

    def add_context(self, cv: str, cs: ConvState, run: str, aop: str, version: int, events: list[Event],
                    values: dict[str, Any], fin: Event | None) -> None:
        bp = self.st.registry.get(aop, version)
        outputs = list((fin.data.get("outputs") or {}) if fin else {})
        given = [k for k in (bp.inputs if bp else []) if k in values and k != "cliente_id"]
        n = len(cs.context)
        for name, kind in [(o, "saida") for o in outputs] + [(g, "entrada") for g in given]:
            n += 1
            self.emit(cv, "context_entry_added", {"id": f"E{n}", "campo": name, "valor": values.get(name),
                                                  "origem": {"execucao": run, "aop": aop, "versao": version, "tipo": kind}})

    def add_answers(self, cv: str, cs: ConvState, run: str, aop: str, version: int, events: list[Event]) -> None:
        """Choices the customer made in an instance that did not conclude enter the context too: a refused Pix's
        recipient is not asked again by the alternative that follows (§6)."""
        accepted = {e.data.get("answer") for e in events if e.type == "answer_accepted"}
        n = len(cs.context)
        for e in events:
            if e.type == "answer_submitted" and e.event_id in accepted and (e.actor or {}).get("kind") == "cliente":
                for name, value in (e.data.get("values") or {}).items():
                    n += 1
                    self.emit(cv, "context_entry_added", {"id": f"E{n}", "campo": name, "valor": value,
                                                          "origem": {"execucao": run, "aop": aop, "versao": version, "tipo": "resposta"}})
                    cs.context.append(Entry(f"E{n}", name, value, {"execucao": run}))

    async def result_text(self, cv: str, cs: ConvState, pol: Policies, aop: str, outcome: str,
                          values: dict[str, Any]) -> list[Say]:
        """The outcome's template; when its slots do not resolve (a new version returns another output), the first
        template of the same outcome, of the AOPs it calls, whose slots all resolve."""
        results = pol.data.get("resultados") or {}
        options = [aop] + [a for a in results if a != aop]
        template, used = None, aop
        tries = [(a, outcome) for a in options]
        bp = self.st.registry.get(aop, self.st.registry.latest(aop))
        if bp is not None and (bp.outcomes or {}).get(outcome) != "recusa":
            tries += [(a, "concluido") for a in options if a != aop]   # an outcome of its own: what the calls achieved
        for a, o in tries:
            t = (results.get(a) or {}).get(o)
            if t is not None and self.resolves(str(t), values):
                template, used = t, a
                break
        if template is None:
            return []
        source = {"politica": pol.owner_of("resultados", used), "aop": aop, "desfecho": outcome,
                  **({"modelo_de": used} if used != aop else {})}
        if pol.mode("resultados") == "parafrase":
            return [await self.reworded(cv, cs, pol, str(template), values, source, question=None)]
        return [Say(self.fill_values(str(template), values), "literal", source)]

    def resolves(self, template: str, values: dict[str, Any]) -> bool:
        from .policy import OPTIONAL, SLOT

        for m in SLOT.finditer(OPTIONAL.sub("", template)):   # an optional segment never blocks its template
            head, *rest = m.group(1).split(".")
            v: Any = values.get(head)
            for part in rest:
                v = v.get(part) if isinstance(v, dict) else None
            if v is None:
                return False
        return True

    def fill_values(self, template: str, values: dict[str, Any]) -> str:
        vocab = self.st.catalog().vocab

        def resolve(path: str) -> Any:
            head, *rest = path.split(".")
            if head not in values:
                raise KeyError(path)
            v = values[head]
            for part in rest:
                if not isinstance(v, dict) or part not in v:
                    raise KeyError(path)
                v = v[part]
            return v
        return fill(template, resolve, vocab)

    async def reworded(self, cv: str, cs: ConvState, pol: Policies, template: str, values: dict[str, Any],
                       source: dict[str, Any], question: str | None) -> Say:
        rw = await Rewriter(self.st, cs.mode).reword(template, question=question, passages=[], policy=pol.data.get("parafrase") or {},
                                                      key=f"{cv}:{cs.turns}:{len(source)}",
                                                      fill=lambda t: self.fill_values(t, values))
        return Say(rw.delivered, rw.kind, source, {"verificacoes": rw.checks, "entregue": rw.kind, "texto_modelo": rw.text,
                                                   "motivo": rw.reason})

    async def deliver_answer(self, cv: str, cs: ConvState, pol: Policies, values: dict[str, Any]) -> list[Say]:
        entregue = values.get("resposta_entregue") or {}
        texto = str(entregue.get("texto") or "")
        if entregue.get("origem") != "aprovada":
            return [Say(texto, "literal", {"atendente": True})]   # the attendant's text goes as written
        rid = entregue.get("resposta_id")
        answer = Answers(self.st.base).latest(str(rid)) or {}
        source = {"resposta": rid, "versao": answer.get("versao")}
        if answer.get("parafrase") == "permitida" and pol.mode("respostas") == "parafrase":
            rw = await Rewriter(self.st, cs.mode).reword(texto, question=str(values.get("pergunta") or ""),
                                                          passages=list(answer.get("trechos_literais") or []),
                                                          policy=pol.data.get("parafrase") or {}, key=f"{cv}:{cs.turns}:resposta")
            return [Say(rw.delivered, rw.kind, source, {"verificacoes": rw.checks, "entregue": rw.kind, "texto_modelo": rw.text,
                                                        "motivo": rw.reason})]
        return [Say(texto, "literal", source)]

    # -- goal recovery (§9) -------------------------------------------------------------------------------
    async def recover(self, cv: str, cs: ConvState, pol: Policies, run: str, aop: str, outcome: str,
                      values: dict[str, Any]) -> list[Say]:
        cat = self.st.catalog()
        vocab = cat.vocab
        res = cat.model_resource_for("agente.planejar")
        accepted = set(res.classes) if res else set()
        published = [bp for bp in self.st.registry.all_latest() if "conversa" in bp.effective_channels and bp.aop != ROUTER]
        refused_bp = self.st.registry.get(aop, self.st.registry.latest(aop))
        members = {}
        for k in values:
            tdef = vocab.types.get(vocab.fields[k].tipo.name) if k in vocab.fields else None
            if tdef is not None and tdef.kind == "registro":
                members[k] = {m: str(t) for m, t in tdef.members.items()}
        request = {
            "aop": aop, "desfecho": outcome,
            "objetivo": {"aop": aop, "descricao": refused_bp.description if refused_bp else "",
                         "entradas": sorted(k for k in values if refused_bp and k in refused_bp.inputs)},
            "estado": {k: str(vocab.fields[k].tipo) for k in values if k in vocab.fields},
            "membros": members,
            "valores": {k: v for k, v in values.items() if k in vocab.fields and vocab.fields[k].classe in accepted},
            "aops_publicadas": [{"aop": bp.aop, "descricao": bp.description,
                                               "entradas": {i: str(vocab.fields[i].tipo) for i in bp.inputs if i in vocab.fields}}
                                              for bp in published],
        }
        sel = await self.st.agency().select(cs.mode, request, "conversa")
        offered, refused = [], list(sel.get("recusadas") or [])
        for i, o in enumerate(sel.get("opcoes") or [], 1):
            try:
                calls = [{"aop": c["aop"], "entradas": self.arguments(c["com"], values, cs)} for c in o["chamadas"]]
            except (KeyError, ValueProblem) as exc:
                refused.append({"opcao": i, "rotulo": o.get("rotulo"), "motivo": f"argumento sem valor: {exc}"})
                continue
            verdict = self.st.functions.call("verificar_alternativas_sem_contorno", {
                "saida": {"rotulo": o["rotulo"], "chamadas": calls}, "entrada": {"aop_recusada": aop, "estado": values}})["verificacao"]
            if not verdict["aprovado"]:
                refused.append({"opcao": i, "rotulo": o.get("rotulo"), "motivo": verdict.get("motivo")})
                continue
            offered.append({"n": len(offered) + 1, "rotulo": self.option_label(o["rotulo"], calls), "chamadas": calls,
                            "justificativa": o.get("justificativa")})
        if not offered:
            self.emit(cv, "goal_recovery_offered", {"execucao": run, "aop": aop, "desfecho": outcome, "opcoes": [],
                                                    "recusadas": refused, "aberta": False})
            self.emit(cv, "goal_recovery_closed", {"execucao": run, "motivo": "sem alternativas"})
            return []
        self.emit(cv, "goal_recovery_offered", {"execucao": run, "aop": aop, "desfecho": outcome, "opcoes": offered,
                                                "recusadas": refused})
        return []

    def arguments(self, com: dict[str, Any], values: dict[str, Any], cs: ConvState) -> dict[str, Any]:
        def at(path: str) -> Any:
            head, *rest = path.split(".")
            v = values[head]
            for p in rest:
                v = v[p]
            return v
        out = {}
        for name, spec in com.items():
            if "valor" in spec:
                out[name] = spec["valor"]
            elif "de" in spec:
                out[name] = at(spec["de"])
            else:
                d = spec["derivacao"]
                param = at(d["parametro_referencia"]) if d.get("parametro_referencia") else d.get("parametro")
                if isinstance(param, str) and not re.fullmatch(r"-?\d+(?:[.,]\d+)?", param):
                    param = at(param)
                out[name] = self.st.functions.call("aplicar_derivacao", {"operacao": d["operacao"], "base": at(d["referencia"]),
                                                                         "parametro": param})["resultado"]
        return out

    def option_label(self, template: str, calls: list[dict[str, Any]]) -> str:
        vocab = self.st.catalog().vocab

        def resolve(path: str) -> Any:
            n, _, rest = path.partition(".")
            if not n.isdigit() or int(n) > len(calls):
                raise KeyError(path)
            v: Any = calls[int(n) - 1]["entradas"]
            for p in rest.split("."):
                v = v[p]
            return v
        out = []
        for m in re.finditer(r"\{(\d+)\.([\w.]+)(?:\|(\w+))?\}|[^{]+|\{", template):
            if m.group(1):
                try:
                    value = resolve(f"{m.group(1)}.{m.group(2)}")
                except (KeyError, TypeError):
                    out.append("o valor que você informar")   # an input the customer gives later
                    continue
                field = m.group(2).split(".")[0]
                from .policy import fmt

                ref = vocab.field_type(field) if field in vocab.fields else None
                out.append(fmt(value, ref, m.group(3)))
            else:
                out.append(m.group(0))
        return re.sub(r"\b(\w+) \1\b", r"\1", "".join(out))   # "a conta conta corrente" from a slot that repeats its noun

    def offer_text(self, cs: ConvState) -> Say:
        pol = self.policies(cs)
        rec = cs.recovery or {}
        template = ((pol.get("recuperacao", rec.get("aop")) or {}).get(rec.get("desfecho")) or {}).get("oferta") or "Posso: {opcoes}."
        labels = [o["rotulo"] for o in rec.get("opcoes") or []]
        return Say(fill(template, lambda p: (_ for _ in ()).throw(KeyError(p)), extra={"opcoes": enumerate_options(labels)}),
                   "literal", {"politica": pol.owner_of("recuperacao", rec.get("aop")), "recuperacao": True})

    # =================================================================================================
    # attendant
    # =================================================================================================
    def attendant_items(self) -> list[dict[str, Any]]:
        out = []
        for row in self.st.trail.conversations():
            cv = row["conversation_id"]
            cs = compute(cv, self.events(cv))
            if cs.status == "encerrada":
                continue
            for run in cs.stack:
                for p in history.pending(self.st.trail.events(run)):
                    if p.state == "aguardando_resposta" and p.data.get("to") == "attendant":
                        out.append({"conversa": cv, "cliente": cs.customer, "execucao": run, "chamada": p.call_id,
                                    "pergunta": p.data.get("question"), "mostrar": p.data.get("show") or {},
                                    "campos": p.data.get("fields") or [], "desde": p.data.get("until")})
            if cs.status == "com_atendente" and not any(o["conversa"] == cv for o in out):
                out.append({"conversa": cv, "cliente": cs.customer, "execucao": None, "chamada": None,
                            "pergunta": "conversa com o atendente", "mostrar": {}, "campos": []})
        return out

    async def attendant_answer(self, cv: str, actor: Actor, text: str, use: str | None, call: str | None = None) -> None:
        if actor.role != "atendente":
            raise Refused("só o atendente responde ao cliente", "papel")
        items = [i for i in self.attendant_items() if i["conversa"] == cv and (call is None or i["chamada"] == call)]
        if not items:
            raise AopkbError(f"não há pergunta para o atendente em {cv}")
        item = items[0]
        vocab = self.st.catalog().vocab
        if item["execucao"]:
            values: dict[str, Any] = {}
            for f in item["campos"]:
                ref = vocab.fields[f].tipo if f in vocab.fields else None
                if f == "uso_do_rascunho":
                    values[f] = use or "descartado"
                elif ref is not None and ref.name == "Texto" and "texto" not in values:
                    values[f] = text
                    values["texto"] = text
            values.pop("texto", None)
            self.ph.answer(item["execucao"], item["chamada"], actor, values)
        self.emit(cv, "attendant_message", {"atendente": actor.user, "texto": text, "uso_do_rascunho": use,
                                            "execucao": item["execucao"]}, actor=actor)
        if not item["execucao"]:
            self.speak(cv, [Say(text, "literal", {"atendente": True})])

    def hand_back(self, cv: str, actor: Actor) -> None:
        if actor.role != "atendente":
            raise Refused("só o atendente devolve a conversa", "papel")
        self.emit(cv, "conversation_state_changed", {"para": "ativa", "motivo": "devolvida pelo atendente"}, actor=actor)

    def waiting_attendant(self, cv: str) -> bool:
        return any(i["conversa"] == cv for i in self.attendant_items())
