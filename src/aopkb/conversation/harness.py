"""Conversational harness (spec conversational-harness.md): the same published AOPs in a dialogue.

Each customer turn is recorded, routed by the router AOP, acted on (answer, new intent, correction,
cancellation, confirmation, information, small talk) and rendered under the channel's policies. Instances
run through the process harness with deferred inputs; the conversation keeps its own events: turns,
routing, focus, context entries, derivations, goal recovery, handoff and renderings."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from aopkb.core import history
from aopkb.core.errors import AopkbError, ContractError, Refused
from aopkb.core.events import Actor, Event
from aopkb.core.ports import ActionRequest
from aopkb.core.types import validate
from aopkb.harness.process import Harness

from .policy import Answers, Policies, enumerate_options, fill, label, options
from .rewording import Rewriter
from .state import ConvState, Entry, compute

ROUTER = "atendimento.roteamento/rotear"
ANSWERS_AOP = "atendimento.duvidas/responder_duvida"
CODE = re.compile(r"^\s*(\d{6})\s*$")
HARNESS = Actor("executor", name="conversa")
DONE = ("concluida", "abandonada", "falhou")
STOPWORDS = {"com", "que", "para", "por", "uma", "uns", "das", "dos", "the", "esse", "essa", "este", "esta", "pra", "pro",
             "mais", "menos", "meu", "minha", "sim", "nao"}
DEFAULT_TEXT = {
    "nao_entendi": "Não entendi. Pode dizer de outro jeito?", "nada_a_confirmar": "Não há nada para confirmar agora.",
    "aguarde": "Vou confirmar essa informação com um especialista, um instante.",
    "pedir_codigo": "Para confirmar, digite o código que enviei para o app do banco.",
    "codigo_invalido": "Esse código não confere ({motivo}). Digite o código que está no app.",
    "cancelado": "Tudo bem, deixei de lado.", "nao_cancela": "Não dá para cancelar agora: a operação já começou.",
    "usar_unica": "Vou usar a {opcao}.", "espera": "Um instante: essa operação precisa de uma pessoa da equipe.",
    "valor_invalido": "Não consegui usar esse valor: {motivo}.", "contorno": "Não consigo fazer isso: o controle vale para o período.",
}


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")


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


class Conversations:
    def __init__(self, station: Any, poll_interval: float = 0.5) -> None:
        self.st = station
        self.ph = Harness(station, poll_interval=poll_interval)
        self.poll = poll_interval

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
    async def turn(self, cv: str, text: str) -> list[str]:
        cs = self.state(cv)
        if cs.status == "encerrada":
            raise Refused(f"{cv} está encerrada", "estado")
        who = self.customer(cs)
        ev = self.st.trail.put_evidence(text.encode(), kind="turno", media_type="text/plain", label=f"{cv} turno {cs.turns + 1}")
        self.emit(cv, "turn_received", {"turno": cs.turns + 1, "classe": "pessoal"}, actor=who, evidence=[ev.sha256])
        pol = self.policies(cs)
        out: list[Say] = []
        pend = self.pending(cs)
        m = CODE.match(text)
        if pend.kind == "codigo" and m:
            out += await self.check_code(cv, cs, pend, m.group(1))
        else:
            rot = await self.route(cv, cs, text, pend)
            if rot is None:
                out.append(Say(self.text(pol, "conversa_social", "nao_entendi")))
            else:
                if rot.get("social") and rot.get("ato") != "social":
                    out.append(Say(self.text(pol, "conversa_social", rot["social"]), fonte={"social": rot["social"]}))
                out += await self.act(cv, cs, rot, pend, text)
        out += await self.advance(cv)
        return self.speak(cv, out)

    async def pump(self, cv: str) -> list[str]:
        """Picks up acts recorded elsewhere (an attendant's answer) and renders what changed."""
        return self.speak(cv, await self.advance(cv, quiet_wait=True))

    def speak(self, cv: str, out: list[Say]) -> list[str]:
        texts = []
        for s in out:
            if not s.texto:
                continue
            text = _sentences(s.texto)
            self.emit(cv, "turn_rendered", {"texto": text, "modo": s.modo, "fonte": s.fonte, **s.extra})
            texts.append(text)
        return texts

    # =================================================================================================
    # what the conversation waits for
    # =================================================================================================
    def pending(self, cs: ConvState) -> Pend:
        run = cs.focus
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
            if cs.code and cs.code.get("execucao") == run and cs.code.get("chamada") == p.call_id:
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
        """What the router may know of the pending item: its shape, never the values or the options' labels."""
        vocab = self.st.catalog().vocab
        typ = {f: str(vocab.fields[f].tipo) for f in pend.fields if f in vocab.fields}
        if pend.kind == "entradas":
            held = cs.held.get(pend.key, {})
            return {"tipo": "entradas", "aop": pend.aop, "campos": typ, "faltam": [f for f in pend.fields if f not in held]}
        if pend.kind == "escolha":
            return {"tipo": "escolha", "aop": pend.aop, "campo": pend.fields[0] if pend.fields else None,
                    "opcoes": len(pend.data.get("choices") or [])}
        if pend.kind == "pergunta":
            enums = {f: list(vocab.types[r.name].values) for f in pend.fields if f in vocab.fields
                     and (r := vocab.fields[f].tipo).name in vocab.types and vocab.types[r.name].kind == "enum"}
            return {"tipo": "pergunta", "aop": pend.aop, "campos": typ, "pergunta": pend.data.get("question"),
                    **({"valores_possiveis": enums} if enums else {})}
        if pend.kind in ("confirmacao", "codigo"):
            return {"tipo": pend.kind, "aop": pend.aop}
        if pend.kind == "opcoes":
            return {"tipo": "opcoes", "aop": pend.aop, "opcoes": [
                f"{o['n']}: " + " e ".join(c["aop"].rsplit("/", 1)[1] for c in o["chamadas"]) for o in pend.data.get("opcoes", [])]}
        return {"tipo": pend.kind}

    # =================================================================================================
    # routing
    # =================================================================================================
    def eligible(self) -> list[str]:
        return sorted(bp.aop for bp in self.st.registry.all_latest()
                      if "conversa" in bp.effective_channels and bp.aop != ROUTER)

    def inputs_of(self, aop: str) -> dict[str, str]:
        vocab = self.st.catalog().vocab
        bp = self.st.registry.get(aop, self.st.registry.latest(aop))
        return {i: str(vocab.fields[i].tipo) for i in (bp.inputs if bp else []) if i in vocab.fields and i != "cliente_id"}

    async def route(self, cv: str, cs: ConvState, text: str, pend: Pend) -> dict[str, Any] | None:
        vocab = self.st.catalog().vocab
        latest: dict[str, Any] = {}
        for e in cs.context:
            ref = vocab.fields[e.campo].tipo if e.campo in vocab.fields else None
            tdef = vocab.types.get(ref.name) if ref is not None else None
            latest[e.campo] = {"entrada": e.campo, "tipo": str(ref) if ref else "?", "origem": (e.origem or {}).get("aop"),
                               **({"membros": {m: str(t) for m, t in tdef.members.items()}} if tdef and tdef.kind == "registro" else {})}
        eligible = self.eligible()
        inputs = {"mensagem": text, "pendencia": self.router_view(cs, pend), "aops_elegiveis": eligible,
                  "entradas_elegiveis": {a: self.inputs_of(a) for a in eligible}, "contexto_resumo": list(latest.values())}
        try:
            rep = await self.ph.start(ROUTER, None, inputs, self.customer(cs), mode=cs.mode, channel="conversa",
                                      conversation_id=cv, platform=True)
        except AopkbError as exc:
            self.emit(cv, "dialogue_routed", {"execucao": None, "erro": str(exc)})
            return None
        rot = (rep.outputs.get("roteamento") or {}).get("v") if rep.state == "concluida" else None
        self.emit(cv, "dialogue_routed", {"execucao": rep.run_id, "pendencia": inputs["pendencia"], **(rot or {"erro": rep.state})})
        return rot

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
        try:
            if ato == "social":
                key = rot.get("social") or "nao_entendi"
                return [Say(self.text(pol, "conversa_social", key), fonte={"social": key})]
            if ato == "nova_intencao":
                return await self.new_intent(cv, cs, rot, pol, text)
            if ato in ("resposta_pendente", "correcao"):
                if ato == "correcao" and pend.kind not in ("entradas", "pergunta", "escolha"):
                    return await self.correct(cv, cs, rot, pol)
                return await self.answer(cv, cs, rot, pend, pol, correcting=ato == "correcao")
            if ato in ("confirmacao", "recusa"):
                return await self.confirm(cv, cs, pend, ato == "recusa", pol)
            if ato == "informacao":
                return await self.start_instance(cv, cs, ANSWERS_AOP, {"pergunta": text}, "informacao")
            if ato == "cancelamento":
                return await self.cancel(cv, cs, pend, pol)
        except ValueProblem as exc:
            return [Say(self.text(pol, "conversa_social", "valor_invalido", motivo=str(exc)))]
        return [Say(self.text(pol, "conversa_social", "nao_entendi"))]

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
        for v in values:
            if v.get("campo") in bp.inputs:
                inputs[v["campo"]] = await self.value(cv, cs, v, None)
        if "cliente_id" in bp.inputs:
            inputs["cliente_id"] = cs.customer
        return await self.start_instance(cv, cs, aop, inputs, "intencao")

    @staticmethod
    def input_name(bp: Any, campo: str | None) -> str | None:
        """The AOP input a value names: the same name, or the one input that starts with it (`destinatario` →
        `destinatario_informado`)."""
        if bp is None or not campo or campo in bp.inputs:
            return campo
        near = [i for i in bp.inputs if i.startswith(campo + "_") or campo.startswith(i + "_")]
        return near[0] if len(near) == 1 else campo

    async def start_instance(self, cv: str, cs: ConvState, aop: str, inputs: dict[str, Any], why: str) -> list[Say]:
        prev = cs.focus
        bp = self.st.registry.get(aop, self.st.registry.latest(aop))
        if bp is not None and "cliente_id" in bp.inputs and "cliente_id" not in inputs:
            inputs = {**inputs, "cliente_id": cs.customer}   # the conversation's identity, never asked
        try:
            rep = await self.ph.start(aop, None, inputs, self.customer(cs), mode=cs.mode, channel="conversa", defer=True,
                                      conversation_id=cv)
        except (ContractError, AopkbError) as exc:
            raise ValueProblem(str(exc)) from exc
        if prev:
            self.emit(cv, "focus_changed", {"execucao": prev, "acao": "suspensa"})
        self.emit(cv, "focus_changed", {"execucao": rep.run_id, "acao": "empilhada", "aop": aop, "motivo": why})
        cs.stack.append(rep.run_id)
        return []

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
            entry = cs.entry_of(d["referencia"])
            self.emit(cv, "derivation_computed", {"derivacao": d, "entrada": entry.id if entry else None, "resultado": result})
            return result
        if v.get("referencia"):
            try:
                return cs.entry(v["referencia"])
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
        if v.get("texto") is not None:
            return _when(str(v["texto"])) or v["texto"]
        raise ValueProblem(f"sem valor para {v.get('campo')}")

    def companions(self, cv: str, cs: ConvState, path: str, missing: list[str], held: dict[str, Any]) -> None:
        """A value taken from a context entry brings the entry's companions: a field still missing takes the value of
        the same type that the instance which produced the entry used (the balance's account becomes the Pix's
        origin account, §5)."""
        entry = cs.entry_of(path)
        if entry is None or not missing:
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
        value = cs.entry(path)
        if isinstance(value, dict):
            vocab = self.st.catalog().vocab
            entry = cs.entry_of(path)
            ref = vocab.path_type(path.split(".")) if entry and path.split(".")[0] in vocab.fields else None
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
            value = await self.value(cv, cs, v, await self.candidates_async(cs, pend, f), self.show(pol, f))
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

    async def confirm(self, cv: str, cs: ConvState, pend: Pend, refuse: bool, pol: Policies) -> list[Say]:
        if pend.kind not in ("confirmacao", "codigo"):
            return [Say(self.text(pol, "conversa_social", "nada_a_confirmar"))]
        who = self.customer(cs)
        if refuse:
            self.emit(cv, "confirmation_code_dropped", {"execucao": pend.run}) if pend.kind == "codigo" else None
            self.ph.confirm(pend.run or "", pend.call or "", who, refuse=True)
            return []
        if pend.data.get("authenticate"):
            obs = await self.invoke(cs, "canal.emitir_codigo", {"cliente_id": cs.customer}, f"{cv}:codigo:{cs.turns}")
            if obs.result != "ok":
                return [Say(self.text(pol, "conversa_social", "espera"))]
            self.emit(cv, "confirmation_code_sent", {"execucao": pend.run, "chamada": pend.call, "passo": pend.step,
                                                     "canal": (obs.output or {}).get("envio_codigo", {}).get("canal")})
            cs.code = {"execucao": pend.run, "chamada": pend.call, "passo": pend.step}
            return []  # the code request is rendered as the pending item
        self.ph.confirm(pend.run or "", pend.call or "", who)
        return []

    async def check_code(self, cv: str, cs: ConvState, pend: Pend, code: str) -> list[Say]:
        pol = self.policies(cs)
        obs = await self.invoke(cs, "canal.verificar_codigo", {"cliente_id": cs.customer, "codigo": code},
                                f"{cv}:verificacao:{cs.turns}")
        ver = (obs.output or {}).get("verificacao_codigo") or {} if obs.result == "ok" else {"valido": False, "motivo": obs.reason}
        self.emit(cv, "confirmation_code_checked", {"execucao": pend.run, "valido": bool(ver.get("valido")),
                                                    "motivo": ver.get("motivo")})
        if not ver.get("valido"):
            return [Say(self.text(pol, "confirmacao_forte", "codigo_invalido", motivo=ver.get("motivo") or "inválido"))]
        cs.code = None
        self.ph.confirm(pend.run or "", pend.call or "", self.customer(cs), authenticated=True)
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

    async def correct(self, cv: str, cs: ConvState, rot: dict[str, Any], pol: Policies) -> list[Say]:
        """A correction after the instance consumed the value restarts it with the new value, unless an effect
        already happened (§3)."""
        run = cs.focus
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
        try:
            self.ph.abandon(run, self.customer(cs))
        except Refused:
            return [Say(self.text(pol, "conversa_social", "nao_cancela"))]
        await self.ph.conduct(run)
        self.emit(cv, "focus_changed", {"execucao": run, "acao": "retirada", "motivo": "correcao"})
        cs.stack.remove(run)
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
                await self.ph.conduct(run)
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
                facts = "; ".join(f"{_human(k)}: {self.fmt_path(k, v)}" for k, v in shown.items())
                opts = f" {options([_human(str(c)) if isinstance(c, str) else label(c) for c in cands])}?" if cands else ""
                return [Say(f"{pend.data['question']}" + (f" ({facts})" if facts else "") + opts,
                            fonte={"aop": pend.aop, "pergunta": True})], False
            return [await self.question(cv, cs, pol, f, cands, pend)], False
        if pend.kind == "confirmacao":
            return [self.confirmation_text(pol, pend)], False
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
        return Say(text, "literal", source)

    def confirmation_text(self, pol: Policies, pend: Pend) -> Say:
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
        return fmt(value, ref, None)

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
        self.emit(cv, "focus_changed", {"execucao": run, "acao": "retirada", "desfecho": outcome})
        if cs.status == "com_atendente":
            self.emit(cv, "conversation_state_changed", {"para": "ativa", "motivo": "atendente respondeu"})
        if outcome == "concluido":
            self.add_context(cv, cs, run, aop, row["version"], events, values, fin)
        else:
            self.add_answers(cv, cs, run, aop, row["version"], events)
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
        if rest and not self.state(cv).recovery:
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
        from .policy import SLOT

        for m in SLOT.finditer(template):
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
