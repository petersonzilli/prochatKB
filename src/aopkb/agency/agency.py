"""Agency (spec agency.md): Diagnose and Plan, declared or emergent.

Agency proposes and compiles; it never runs, publishes or decides (R15). The
executor calls it through duck-typed methods and owns authorization and the
application of extensions. Every agency call records one batch of events; replay
re-appends the batch instead of calling a model.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from aopkb.compiler.compiler import PlanContext, compile_text
from aopkb.core import history, jsonutil
from aopkb.core.blueprint import revision_id, to_yaml, walk
from aopkb.core.durations import to_seconds
from aopkb.core.events import Actor
from aopkb.core.ports import ActionRequest, Revision

MENU = {"ler_contexto": "A", "ler_artefato": "A", "pesquisar": "B", "ler": "B", "consultar": "C", "testar_em_sandbox": "C",
        "concluir": "-"}
# How each action is written; sent with every investigation request.
MENU_USAGE = {
    "ler_contexto": "Lê o passo que falhou, o erro, as entradas resolvidas e os eventos vizinhos. Sem alvo.",
    "ler_artefato": ("alvo 'tipo:nome', com tipo integracao, skill, tipo, funcao ou guardrail. Exemplos: "
                     "'integracao:cadastros.validar_cnpj', 'skill:cadastros/validar_cnpj@1' (manifesto), "
                     "'skill:cadastros/validar_cnpj@1/validar_cnpj.py' (um arquivo), 'tipo:Cnpj'."),
    "pesquisar": "consulta em texto livre e, opcionalmente, fontes (lista de nomes de fonte). Devolve trechos com id.",
    "ler": "alvo é o id de um trecho devolvido por uma pesquisa anterior.",
    "consultar": "alvo é uma integração de leitura das capacidades; args com as entradas dela; hipotese obrigatória.",
    "testar_em_sandbox": ("codigo Python com uma função executar(**args) que devolve um dicionário; args com as entradas; "
                          "sem rede, arquivos ou processos; hipotese obrigatória."),
    "concluir": "hipoteses (descricao, evidencias com os números das ações, confirmada), lacuna, proximos_passos, conclusivo.",
}
ARTIFACT_KINDS = ("integracao", "skill", "tipo", "funcao", "guardrail")
OBS_CHARS = 3000
GRAMMAR = """Português Estruturado (resumo para planos).

Cabeçalho, nesta ordem, uma chave por linha, sem recuo:
  aop: (o identificador recebido)
  versao: (a revisão recebida)
  nome: texto curto
  descricao: uma frase
  entradas: campos lidos, separados por vírgula, ou nenhuma
  saidas: campos devolvidos em todos os caminhos, ou nenhuma quando todo caminho termina com encerrar como
  saidas_condicionais: campos devolvidos só em alguns caminhos (opcional)
  desfechos: cada desfecho além de concluido com a classe entre parênteses: nome (recusa) ou nome (encaminhado)
  recursos: nomes de RECURSOS (como receita.cnpjota, processo_manual, simbanco.comunicacao), nunca nomes de integrações
  limites: (bloco, itens na linha seguinte com dois espaços)
    tempo_maquina: 3min
    espera_humana: 0s
    chamadas_de_modelo: 0
Depois uma linha em branco e 'passos:'; cada nível de bloco recua dois espaços.

Instruções:
  campo = executar <integração>:
    com: parametro = expressão, parametro = expressão
    tentativas: 2
    prazo: 30s
  campo = calcular <função> com parametro = expressão
  campo = chamar <dominio.subdominio/nome>.v<N> com parametro = expressão, parametro = expressão
    (chama uma AOP publicada; os parâmetros são as entradas dela e o campo recebe a saída; uma AOP não chama a si mesma)
  solicitar a solicitante:
    pergunta: "texto"
    mostrar: campo, campo.membro
    campos: campo_que_o_solicitante_responde
    prazo: 10min
    ao_expirar: encerrar como <desfecho>
  confirmar com solicitante:
    mostrar: campo, campo.membro
    autenticar: sim
    prazo: 5min
    ao_expirar: encerrar como <desfecho>
    ao_recusar: encerrar como <desfecho>
  campo = <expressão>
  se <condição>:  /  senao se <condição>:  /  senao:
  escolher conforme <expressão>: com casos 'quando <valor>:' e um 'outro:' obrigatório no fim
  devolver campo, campo    (termina com concluido; devolve as saidas)
  encerrar como <desfecho> (termina com um desfecho declarado)

Vocabulário (catalogos/<dominio>/campos.yaml): um tipo enumerado é '  Nome:\n    enum: [valor_a, valor_b]' em 'tipos:'; um
campo é '  nome:\n    tipo: Nome\n    significado: ...\n    origem: ...\n    classe: interno' em 'campos:'.

Expressões: campos (cliente, cliente.cnpj), textos entre aspas, números, verdadeiro, falso, valores de enumeração,
==, !=, <, <=, >, >=, 'x em lista', e, ou, nao, vazio(x), tamanho(x). Não há listas literais ([...]), registros
literais ({...}), nulo nem aritmética: um valor composto vem de uma integração ou de uma função (calcular).
Os argumentos de 'com' são as entradas do contrato da integração; os campos escritos são as saídas dele, na ordem.
Não há variáveis locais: todo campo lido ou escrito é um campo do vocabulário ('campos_do_vocabulario', com o tipo
de cada um), e o valor escrito tem o tipo do campo; valores de enumeração se escrevem sem aspas.
Laços: '<lista> = para cada <item> em <lista>, no maximo <N> itens:' com 'coletar <campo>' na última linha dentro
do bloco. Cada iteração só pode escrever campos novos; use a lista coletada para levar o resultado para fora.
O cálculo do limite soma os prazos de todas as tentativas e multiplica o custo do corpo pelo 'no maximo',
mesmo se houver uma saída antecipada. Evite colocar ações demoradas dentro de laços."""

AgencyModel = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass
class Services:
    """What the station gives agency: catalog, blueprint source, knowledge, sandbox, artifacts."""

    catalog: Callable[[], Any]
    source: Any
    published: Callable[[], list[Any]]
    knowledge: Callable[[], Any]
    sandbox_code: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]
    read_artifact: Callable[[str, str], str]
    model: Callable[[str], AgencyModel]  # by data mode


@dataclass
class GapContext:
    run_id: str
    addr: tuple[str, str, str]
    klass: str
    rule: str
    failing: dict[str, Any]
    governing: dict[str, Any]
    splices: list[dict[str, Any]]
    ceiling: list[str]
    level: str
    budget: dict[str, Any]
    guidance: str | None = None
    channel: str = "processo"
    data_mode: str = "controlado"


@dataclass
class Investigation:
    actions: list[dict[str, Any]] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    searched: dict[str, dict[str, Any]] = field(default_factory=dict)
    model_calls: int = 0
    started: float = field(default_factory=time.monotonic)


class Agency:
    def __init__(self, services: Services) -> None:
        self.sv = services

    # ======================================================================================
    # recording
    # ======================================================================================
    def _batch(self, ex: Any, addr: tuple[str, str, str]) -> int:
        evs = [e for e in ex.journal.at(addr) if e.data.get("lote") is not None]
        return 1 + max((int(e.data["lote"]) for e in evs), default=0)

    def _ev(self, ex: Any, addr: tuple[str, str, str], type_: str, lote: int, data: dict[str, Any],
            evidence: list[Any] | None = None) -> Any:
        from aopkb.core.events import Event

        rev = None
        for e in reversed(ex.journal.at(addr)):
            if e.revision_id:
                rev = e.revision_id
                break
        return ex.emit(Event(type_, call_id=addr[0], step_id=addr[1], iteration=addr[2], revision_id=rev,
                             actor={"kind": "agente"}, data={**data, "lote": lote},
                             conversation_id=ex.run.get("conversation_id")), evidence)

    # ======================================================================================
    # emergent
    # ======================================================================================
    async def emergent(self, ex: Any, ctx: GapContext) -> dict[str, Any]:
        lote = self._batch(ex, ctx.addr)
        diag = await self.investigate(ex, ctx, lote)
        return await self.plan(ex, ctx, lote, diag, revision=1, request=None)

    async def revise(self, ex: Any, ctx: GapContext, request: str, previous: dict[str, Any]) -> dict[str, Any]:
        lote = self._batch(ex, ctx.addr)
        diag = previous.get("diagnostico") or {}
        return await self.plan(ex, ctx, lote, diag, revision=self._next_revision(ex, ctx), request=request,
                               previous_text=previous.get("texto"))

    def _next_revision(self, ex: Any, ctx: GapContext) -> int:
        results = history.plan_results(ex.journal.at(ctx.addr, *history.PLAN_RESULTS))
        return 1 + max((int(e.data["revisao"]) for e in results), default=0)

    # -- investigation ----------------------------------------------------------------------
    async def investigate(self, ex: Any, ctx: GapContext, lote: int, objective: str | None = None,
                          sources: list[str] | None = None) -> dict[str, Any]:
        budget = ctx.budget or {}
        max_actions = int(budget.get("actions", 25))
        max_calls = int(budget.get("model_calls", 20))
        max_time = to_seconds(budget.get("machine_time", "10min"))
        model = self.sv.model(ctx.data_mode)
        inv = Investigation()
        self._ev(ex, ctx.addr, "diagnosis_started", lote, {
            "objetivo": objective or f"Explicar o resultado inesperado em {ctx.failing.get('integration')} e propor um caminho.",
            "classe": ctx.klass, "regra": ctx.rule, "orcamento": budget, "orientacao": ctx.guidance})
        conclusion: dict[str, Any] | None = None
        refusal: str | None = None
        while True:
            if len(inv.actions) >= max_actions or inv.model_calls >= max_calls or time.monotonic() - inv.started > max_time:
                break
            inv.model_calls += 1
            proposal = await model("investigar", {
                "objetivo": objective, "lacuna": {"classe": ctx.klass, "regra": ctx.rule, **ctx.failing},
                "orientacao": ctx.guidance,
                "acoes_feitas": [{k: a[k] for k in ("n", "acao", "alvo", "resumo", "observacao") if k in a} for a in inv.actions],
                "recusa_anterior": refusal, "menu": MENU, "como_usar": MENU_USAGE, "capacidades": ctx.ceiling, "fontes": sources,
                "orcamento_restante": {"acoes": max_actions - len(inv.actions), "chamadas_de_modelo": max_calls - inv.model_calls},
                "resultados_de_busca": list(inv.searched), "n": len(inv.actions) + 1})
            act = str(proposal.get("acao", ""))
            n = len(inv.actions) + 1
            if act == "concluir":
                conclusion = proposal
                break
            self._ev(ex, ctx.addr, "investigation_action_proposed", lote, {"n": n, **proposal})
            refusal = self.check(proposal, inv, ctx, sources)
            self._ev(ex, ctx.addr, "investigation_action_checked", lote,
                     {"n": n, "aprovada": refusal is None, "motivo": refusal})
            if refusal:
                inv.actions.append({"n": n, "acao": act, "alvo": proposal.get("alvo"), "resumo": f"recusada: {refusal}",
                                    "camada": MENU.get(act), "recusada": True})
                continue
            try:
                obs, summary = await self.execute(ex, ctx, proposal, inv)
            except Exception as exc:  # an action that cannot run is a failed observation, never a crash
                obs, summary = {"erro": f"{type(exc).__name__}: {exc}"}, f"falhou: {exc}"
            ev = ex.trail.put_evidence(jsonutil.dumps(obs).encode(), kind="investigacao", media_type="application/json",
                                       label=f"{act} {proposal.get('alvo', '')}"[:80])
            self._ev(ex, ctx.addr, "investigation_action_executed", lote,
                     {"n": n, "acao": act, "camada": MENU[act], "resumo": summary, "observacao": obs}, [ev])
            inv.actions.append({"n": n, "acao": act, "alvo": proposal.get("alvo"), "resumo": summary, "camada": MENU[act],
                                "observacao": jsonutil.dumps(obs)[:OBS_CHARS]})
            inv.evidence.append({"n": n, "sha256": ev.sha256, "tipo": act, "fonte": str(proposal.get("alvo", "")),
                                 "trecho": summary[:300]})
        diag = self.diagnosis(conclusion, inv)
        record = "\n".join(f"{a['n']:>2} · {a['camada']} · {a['acao']} {a.get('alvo') or ''} → {a['resumo']}" for a in inv.actions)
        ev = ex.trail.put_evidence(record.encode(), kind="investigacao", media_type="text/plain", label="registro da investigação")
        actions = [{k: v for k, v in a.items() if k != "observacao"} for a in inv.actions]  # observations are evidence
        self._ev(ex, ctx.addr, "diagnosis_finished", lote, {"diagnostico": diag, "acoes": actions,
                                                            "por_camada": _tiers(inv.actions), "chamadas_de_modelo": inv.model_calls,
                                                            "duracao": round(time.monotonic() - inv.started, 1)}, [ev])
        return diag

    def check(self, p: dict[str, Any], inv: Investigation, ctx: GapContext, sources: list[str] | None) -> str | None:
        act = str(p.get("acao", ""))
        if act not in MENU:
            return f"ação fora do menu: {act}"
        tier = MENU[act]
        done = [a for a in inv.actions if not a.get("recusada")]
        if tier == "B" and not any(a["camada"] == "A" for a in done):
            return "uma ação da camada B pede antes uma ação da camada A"
        if tier == "C" and not p.get("hipotese"):
            return "uma ação da camada C precisa nomear a hipótese que testa"
        if act == "consultar":
            spec = self.sv.catalog().integrations.get(str(p.get("alvo")))
            allowed = set(ctx.ceiling) | set(sources or [])
            if spec is None or spec.name not in allowed:
                return f"integração fora da lista da investigação: {p.get('alvo')}"
            if spec.acesso != "leitura":
                return "a investigação só usa integrações de leitura"
        if act == "ler_artefato":
            kind, sep, name = str(p.get("alvo") or "").partition(":")
            if not sep or kind not in ARTIFACT_KINDS or not name:
                return f"alvo de ler_artefato no formato 'tipo:nome', com tipo em {', '.join(ARTIFACT_KINDS)}"
        if act == "ler" and str(p.get("alvo")) not in inv.searched:
            return "só se lê um trecho devolvido por uma pesquisa"
        if act == "testar_em_sandbox":
            code = str(p.get("codigo", ""))
            if re.search(r"\b(socket|urllib|requests|httpx|subprocess|os\.system)\b", code):
                return "o código do teste não usa rede nem processos"
        text = json.dumps(p.get("args") or {}, ensure_ascii=False)
        if re.search(r"[\w.+-]+@(?!banco\.interno)[\w-]+\.[\w.]+", text):
            return "transmissão de dados para fora do banco"
        return None

    async def execute(self, ex: Any, ctx: GapContext, p: dict[str, Any], inv: Investigation) -> tuple[dict[str, Any], str]:
        act, alvo = str(p["acao"]), str(p.get("alvo") or "")
        if act == "ler_contexto":
            neighbors = [{"tipo": e.type, "dados": _short(e.data)} for e in ex.journal.at(ctx.addr)][-8:]
            obs = {"passo": ctx.failing, "eventos": neighbors}
            return obs, f"passo {ctx.failing.get('line')}: {ctx.failing.get('text')} · erro: {ctx.failing.get('reasons')}"
        if act == "ler_artefato":
            kind, _, name = alvo.partition(":")
            content = self.sv.read_artifact(kind, name)
            return {"artefato": alvo, "conteudo": content}, f"{alvo}: {_first_line(content)}"
        if act == "pesquisar":
            res = self.sv.knowledge().search(str(p.get("consulta") or alvo), sources=p.get("fontes"), channel=ctx.channel,
                                             max_class="confidencial")
            for r in res:
                inv.searched[r["id"]] = r
            return {"consulta": p.get("consulta") or alvo, "resultados": res}, \
                f"{len(res)} trecho(s): " + "; ".join(f"{r['fonte']} ({r['autoridade']})" for r in res[:3])
        if act == "ler":
            r = inv.searched[alvo]
            return {"trecho": r}, f"{r['fonte']}: {r['trecho'][:160]}"
        if act == "consultar":
            spec = self.sv.catalog().integrations[alvo]
            req = ActionRequest(integration=spec, inputs=dict(p.get("args") or {}), timeout=float(to_seconds(spec.prazo)),
                                idempotency_key=f"{ctx.run_id}:investigacao:{len(inv.actions) + 1}", data_mode=ctx.data_mode,
                                actor=Actor("agente"), run_id=ctx.run_id, call_id=ctx.addr[0], step_id=ctx.addr[1],
                                scope=[spec.recurso])
            obs = await ex.invoke_port(spec, req)
            return {"integracao": alvo, "resultado": obs.result, "saida": obs.output, "motivo": obs.reason}, \
                f"{alvo}: {obs.result} · {_first_line(json.dumps(obs.output, ensure_ascii=False, default=str))}"
        if act == "testar_em_sandbox":
            out = await self.sv.sandbox_code(str(p.get("codigo", "")), dict(p.get("args") or {}))
            return {"codigo": p.get("codigo"), "resultado": out}, f"sandbox: {_first_line(json.dumps(out, ensure_ascii=False))}"
        return {}, ""

    @staticmethod
    def diagnosis(conclusion: dict[str, Any] | None, inv: Investigation) -> dict[str, Any]:
        by_n = {e["n"]: {k: e[k] for k in ("sha256", "tipo", "fonte", "trecho")} for e in inv.evidence}
        if not conclusion:
            return {"hipoteses": [], "evidencias": list(by_n.values()), "lacuna": "investigação sem conclusão no orçamento",
                    "proximos_passos": ["encaminhar à operação"], "conclusivo": False}
        hyps = []
        for h in conclusion.get("hipoteses") or []:
            refs = [by_n[n] for n in h.get("evidencias", []) if n in by_n]
            hyps.append({"descricao": h.get("descricao", ""), "evidencias": refs,
                         "confirmada": bool(h.get("confirmada")) and bool(refs)})
        conclusive = bool(conclusion.get("conclusivo")) and any(h["confirmada"] for h in hyps)
        return {"hipoteses": hyps, "evidencias": list(by_n.values()), "lacuna": str(conclusion.get("lacuna", "")),
                "proximos_passos": list(conclusion.get("proximos_passos") or []), "conclusivo": conclusive}

    # -- planning ----------------------------------------------------------------------------
    def _examples(self, ctx: GapContext, limit: int = 2) -> list[str]:
        """Canonical texts of published AOPs of the governing domain, shortest first, as examples of the language."""
        from aopkb.language.printer import print_text

        domain = str(ctx.governing.get("domain") or "")
        bps = [bp for bp in self.sv.published() if not domain or bp.ref.split(".", 1)[0] == domain.split(".", 1)[0]]
        texts = sorted((print_text(bp)[0] for bp in bps), key=len)
        return texts[:limit]

    async def plan(self, ex: Any, ctx: GapContext, lote: int, diag: dict[str, Any], *, revision: int, request: str | None,
                   previous_text: str | None = None, kind: str = "ext", declared: dict[str, Any] | None = None) -> dict[str, Any]:
        cat = self.sv.catalog()
        model = self.sv.model(ctx.data_mode)
        n = self._ephemeral_number(ex, ctx, kind)
        aop_id = f"inst/{ctx.run_id}/{kind}-{n}"
        caps = {c: _contract(cat, c) for c in ctx.ceiling}
        request_data = {
            "tipo": "revisao" if request else ("plano" if declared else "extensao"), "aop": aop_id, "revisao": revision,
            "objetivo": (declared or {}).get("objetivo") or f"Dar um caminho para a lacuna em {ctx.failing.get('integration')} "
                                                            f"sem mudar a AOP oficial.",
            "lacuna": {"classe": ctx.klass, **ctx.failing} if not declared else None, "diagnostico": diag,
            "pontos_de_insercao": ctx.splices, "capacidades": caps, "limites": (declared or {}).get("limites"),
            "gramatica": GRAMMAR, "pedido": request, "plano_anterior": previous_text, "governante": ctx.governing,
            "exemplos": self._examples(ctx),
            **_field_types(cat, ctx),
            "valores": _allowed_values(cat, getattr(ctx, "valores", None)),
        }
        self._ev(ex, ctx.addr, "plan_requested", lote, {k: v for k, v in request_data.items() if k not in ("gramatica", "exemplos", "tipos", "campos_do_vocabulario")})
        errors = ""
        text = ""
        for attempt in range(3):
            out = await model("revisar" if request else ("planejar_declarado" if declared else "planejar"),
                              dict(request_data, erros_anteriores=errors or None, tentativa=attempt + 1))
            text = _normalize_header(str(out.get("texto", "")), aop_id, revision)
            splice = out.get("ponto") or (ctx.splices[0]["ponto"] if ctx.splices else None)
            self._ev(ex, ctx.addr, "plan_generated", lote, {"revisao": revision, "tentativa": attempt + 1, "texto": text,
                                                            "ponto": splice})
            sp = next((s for s in ctx.splices if s["ponto"] == splice), ctx.splices[0] if ctx.splices else {})
            plan_ctx = PlanContext(ceiling=sorted({_resource(cat, c) for c in ctx.ceiling if _resource(cat, c)}),
                                   allowed_outcomes=list(sp.get("desfechos", [])), domain=ctx.governing.get("domain", ""),
                                   capabilities=list(ctx.ceiling), invariants=list(ctx.governing.get("invariantes", [])))
            res = compile_text(text, cat, self.sv.source, published=self.sv.published(), plan=plan_ctx)
            problems = res.errors + ([] if res.blueprint is None else self._shape(res.blueprint, sp, declared))
            if res.blueprint is not None and not problems:
                bp = res.blueprint
                bp.instance = {"run": ctx.run_id, "kind": "plan" if declared else "extension",
                               "splice": {"call": sp.get("call"), "step": sp.get("step"), "iteration": sp.get("iteration", "")},
                               "replaces": "step" if sp.get("call") == ctx.addr[0] and sp.get("step") == ctx.addr[1] or declared
                               else "call", "revision": revision}
                y = to_yaml(bp)
                rev = Revision(revision_id(y), bp, res.text or text, origin="extensao" if not declared else "plano")
                ex.trail.put_revision(rev, instance=bp.instance)
                effects = self._effects(bp)
                data = {"ok": True, "revisao": revision, "revision_id": rev.revision_id, "aop": bp.ref, "texto": res.text,
                        "ponto": {"call": sp.get("call"), "step": sp.get("step"), "iteration": sp.get("iteration", ""),
                                  "linha": sp.get("line"), "texto": sp.get("text"), "writes": sp.get("writes", [])},
                        "assinatura": bp.signature, "recursos": bp.resource_names, "teto": ctx.ceiling,
                        "efeitos": effects, "limites": bp.limits_computed, "diagnostico": diag, "nivel": ctx.level,
                        "achados": [p.render() for p in res.findings]}
                self._ev(ex, ctx.addr, "plan_compiled", lote, data)
                return data
            errors = "\n\n".join(p.render() for p in problems)
            self._ev(ex, ctx.addr, "plan_compiled", lote, {"ok": False, "revisao": revision, "tentativa": attempt + 1,
                                                          "erros": errors, "final": attempt == 2})
        data = {"ok": False, "revisao": revision, "erros": errors, "diagnostico": diag, "sem_plano": True}
        self._ev(ex, ctx.addr, "agency_no_plan", lote, data)
        return data

    def _ephemeral_number(self, ex: Any, ctx: GapContext, kind: str) -> int:
        seen = set()
        for e in ex.journal.events:
            if e.type == "plan_compiled" and e.data.get("ok") and str(e.data.get("aop", "")).startswith(f"inst/{ctx.run_id}/{kind}-"):
                if (e.call_id, e.step_id, e.iteration) == ctx.addr:
                    return int(str(e.data["aop"]).split(f"/{kind}-", 1)[1].split(".v", 1)[0])
                seen.add(e.data["aop"].split(".v", 1)[0])
        return len(seen) + 1

    @staticmethod
    def _shape(bp: Any, sp: dict[str, Any], declared: dict[str, Any] | None) -> list[Any]:
        """The plan produces what it replaces, or ends with an allowed outcome."""
        from aopkb.language.errors import Problem

        problems = []
        needed = list((declared or {}).get("devolve") or sp.get("writes") or [])
        if bp.outputs and not set(needed) <= set(bp.outputs) | set(bp.optional_outputs):
            problems.append(Problem("C951", 0, f"o plano devolve {', '.join(bp.outputs)}; o ponto de inserção pede "
                                               f"{', '.join(needed)}"))
        if not bp.outputs and declared:
            problems.append(Problem("C951", 0, f"o plano precisa devolver {', '.join(needed)}"))
        for name in bp.inputs:
            if name not in sp.get("campos", []) and name != "diagnostico":
                problems.append(Problem("C951", 0, f"o plano lê {name}, que não existe no ponto de inserção"))
        return problems

    def _effects(self, bp: Any) -> dict[str, Any]:
        cat = self.sv.catalog()
        writes, irreversible = [], []
        for s in walk(bp.body):
            if s.kind == "action" and s.op == "invoke":
                spec = cat.integrations[s.integration or ""]
                if spec.writes:
                    writes.append({"integracao": spec.name, "idempotente": spec.idempotencia == "chave", "linha": s.line})
                if spec.irreversivel:
                    irreversible.append(spec.name)
        return {"escritas": writes, "irreversiveis": irreversible}

    # ======================================================================================
    # declared nodes
    # ======================================================================================
    async def plan_node(self, ex: Any, ctx: GapContext, step: Any, request: str | None = None,
                        previous: dict[str, Any] | None = None) -> dict[str, Any]:
        lote = self._batch(ex, ctx.addr)
        declared = {"objetivo": step.objective, "devolve": step.returns, "limites": step.plan_limits}
        rev = self._next_revision(ex, ctx)
        return await self.plan(ex, ctx, lote, {}, revision=rev, request=request, previous_text=(previous or {}).get("texto"),
                               kind="plano", declared=declared)

    # -- selection mode (§6.5) ------------------------------------------------------------------------
    async def select(self, mode: str, request: dict[str, Any], channel: str) -> dict[str, Any]:
        """Options for a refused goal: each a list of calls to AOPs published for the channel, with arguments
        taken from the refused instance's state, literals or derivations. Agency checks the shape (published
        AOP, declared inputs, argument forms); the harness resolves the values and runs nao_contornar_controle.
        Agency never executes a selection."""
        out = await self.sv.model(mode)("selecionar", request)
        published = {bp.aop: bp for bp in self.sv.published() if channel in bp.effective_channels}
        options, refused = [], []
        for i, o in enumerate(out.get("opcoes") or [], 1):
            problem = None
            calls = o.get("chamadas") or []
            if not calls:
                problem = "sem chamadas"
            for c in calls:
                bp = published.get(str(c.get("aop")))
                if bp is None:
                    problem = f"{c.get('aop')} não é publicada para o canal {channel}"
                    break
                unknown = [k for k in (c.get("com") or {}) if k not in bp.inputs]
                if unknown:
                    problem = f"{bp.ref} não tem as entradas {', '.join(unknown)}"
                    break
                bad = [k for k, v in (c.get("com") or {}).items() if not isinstance(v, dict) or not ({"de", "valor", "derivacao"} & set(v))]
                if bad:
                    problem = f"argumentos fora da forma em {bp.ref}: {', '.join(bad)}"
                    break
            if problem:
                refused.append({"opcao": i, "rotulo": o.get("rotulo"), "motivo": problem})
            else:
                options.append({"rotulo": str(o.get("rotulo") or ""), "justificativa": o.get("justificativa"),
                                "chamadas": [{"aop": c["aop"], "com": dict(c.get("com") or {})} for c in calls]})
        return {"opcoes": options, "recusadas": refused, "erro": out.get("erro")}

    async def diagnose_node(self, ex: Any, ctx: GapContext, step: Any) -> dict[str, Any]:
        lote = self._batch(ex, ctx.addr)
        return await self.investigate(ex, ctx, lote, objective=step.objective, sources=step.sources)


def _resource(cat: Any, capability: str) -> str | None:
    spec = cat.integrations.get(capability)
    return spec.recurso if spec else None


def _allowed_values(cat: Any, values: dict[str, dict[str, Any]] | None) -> dict[str, Any] | None:
    """The instance's input values whose data class the planning model resource may receive."""
    res = cat.model_resource_for("agente.planejar")
    accepted = set(res.classes) if res else set()
    out = {k: x["v"] for k, x in (values or {}).items() if x.get("classe") in accepted}
    return out or None


def _type_defs(vocab: Any, names: set[str]) -> dict[str, Any]:
    """Definitions of vocabulary types and of the types their members use."""
    from aopkb.core.types import parse_type

    out: dict[str, Any] = {}
    todo = list(names)
    while todo:
        name = todo.pop()
        tdef = vocab.types.get(name)
        if name in out or tdef is None:
            continue
        if tdef.kind == "enum":
            out[name] = {"enumeracao": list(tdef.values)}
        elif tdef.kind == "texto":
            out[name] = {"texto": tdef.formato or "", "significado": tdef.significado or ""}
        else:
            out[name] = {"registro": {m: str(r) for m, r in tdef.members.items()}}
            for r in tdef.members.values():
                todo += _names(parse_type(str(r)))
    return out


def _names(ref: Any) -> list[str]:
    return [ref.name] + (_names(ref.arg) if ref.arg is not None else [])


def _field_types(cat: Any, ctx: GapContext) -> dict[str, Any]:
    """Types of the fields at the splice points and of the capabilities' contracts, for the model."""
    from aopkb.core.types import parse_type

    fields: set[str] = set()
    for sp in ctx.splices:
        fields |= set(sp.get("writes") or []) | {c if isinstance(c, str) else str(c) for c in (sp.get("campos") or [])}
    typed = {f: str(cat.vocab.fields[f].tipo) for f in sorted(fields) if f in cat.vocab.fields}
    names: set[str] = set()
    for ref in typed.values():
        names |= set(_names(parse_type(ref)))
    for c in ctx.ceiling:
        spec = cat.integrations.get(c)
        if spec is not None:
            for r in [*spec.entradas.values(), *spec.saidas.values()]:
                names |= set(_names(parse_type(str(r))))
    domain = str(ctx.governing.get("domain") or "").split(".", 1)[0]
    vocabulary = {n: str(f.tipo) for n, f in sorted(cat.vocab.fields.items())
                  if not domain or f.domain.split(".", 1)[0] in (domain, "comum") or f.shared}
    for ref in vocabulary.values():
        names |= set(_names(parse_type(ref)))
    return {"tipos_dos_campos": typed, "campos_do_vocabulario": vocabulary, "tipos": _type_defs(cat.vocab, names)}


def _contract(cat: Any, capability: str) -> dict[str, Any]:
    spec = cat.integrations.get(capability)
    if spec is None:
        return {"aop": capability}
    return {"recurso": spec.recurso, "efeito": spec.efeito, "acesso": spec.acesso, "entradas": {k: str(v) for k, v in spec.entradas.items()},
            "saidas": {k: str(v) for k, v in spec.saidas.items()}, "tentativas": spec.tentativas, "prazo": spec.prazo}


HEADER_KEYS = ("aop", "versao", "nome", "descricao", "compartilhada", "canais", "entradas", "saidas", "saidas_condicionais",
               "desfechos", "recursos", "guardrails", "invariantes", "alcadas", "agencia", "limites")


def _normalize_header(text: str, aop_id: str, revision: int) -> str:
    """Fixes identifier and version, and dedents top-level header keys a model indented by mistake."""
    head, sep, body = text.strip().partition("\npassos:")
    head = re.sub(rf"^[ \t]+(({'|'.join(HEADER_KEYS)}):)", r"\1", head, flags=re.M)
    text = head + sep + body
    text = re.sub(r"^aop: .*$", f"aop: {aop_id}", text.strip() + "\n", count=1, flags=re.M)
    return re.sub(r"^versao: .*$", f"versao: {revision}", text, count=1, flags=re.M)


def _tiers(actions: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for a in actions:
        if not a.get("recusada"):
            out[a["camada"]] = out.get(a["camada"], 0) + 1
    return out


def _first_line(text: str) -> str:
    line = (text or "").strip().split("\n", 1)[0]
    return line if len(line) < 200 else line[:197] + "..."


def _short(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if k not in ("observation", "state", "writes", "inputs")}
