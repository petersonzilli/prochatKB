"""The compiler: Structured Portuguese to a verified blueprint (spec compiler.md).

It checks what was declared and stops when something does not hold. The only
transformation it performs alone is marking a loop parallel when parallelism was
requested and independence is proven.

Name resolution, FNF-1 to FNF-4 and data classes are blocking: without them no
blueprint is emitted. Extension checks (+B, +O, +C, +T) are findings: a finding
denies that extension in the signature; the governance policy decides whether the
signature may be published.
"""

from __future__ import annotations

import copy
import difflib
import hashlib
import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from aopkb.catalog.loader import Catalog
from aopkb.core import expressions as ex
from aopkb.core.blueprint import Blueprint, Step, walk
from aopkb.core.durations import fmt, to_seconds
from aopkb.core.ids import domain_of
from aopkb.core.types import (
    CLASS_RANK,
    TypeDef,
    TypeRef,
    Vocabulary,
    compatible,
    literal_fits,
    most_restrictive,
    parse_type,
)
from aopkb.language import parser
from aopkb.language.errors import AopSyntaxError, Problem
from aopkb.language.printer import print_text

COMPILER_VERSION = "1.0.0"
AGENTIC = {"interpret": "agente.interpretar", "assess": "agente.avaliar", "plan": "agente.planejar",
           "diagnose": "agente.diagnosticar"}
MODEL_EFFECTS = ("model", "interpret", "assess", "plan", "diagnose")
NUMERIC = ("Inteiro", "Decimal", "Dinheiro")
CallKey = tuple[str, int, bool]
Callees = Mapping[CallKey, Blueprint]


class BlueprintSource(Protocol):
    def get(self, aop: str, version: int) -> Blueprint | None: ...

    def resolve_compatible(self, caller: str, callee: str, min_version: int) -> int | None: ...


@dataclass
class PlanContext:
    """Compilation of a plan generated at run time (compiler §3.13)."""

    ceiling: list[str]  # resources the plan may use
    allowed_outcomes: list[str]
    invariants: list[dict[str, Any]] = field(default_factory=list)
    limits: dict[str, Any] = field(default_factory=dict)
    domain: str = ""  # the domain of the AOP the plan serves
    capabilities: list[str] = field(default_factory=list)  # integrations, functions and AOPs the plan may use


@dataclass
class CompileResult:
    blueprint: Blueprint | None
    text: str | None
    errors: list[Problem] = field(default_factory=list)
    findings: list[Problem] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.blueprint is not None and not self.errors

    def render(self) -> str:
        parts = [p.render() for p in self.errors]
        parts += [p.render() for p in self.findings]
        return "\n\n".join(parts)


class _Stop(Exception):
    pass


@dataclass
class _Avail:
    """Fields available and resolved at a point of the body, with their types."""

    fields: dict[str, TypeRef]
    terminated: bool = False

    def copy(self) -> _Avail:
        return _Avail(dict(self.fields), self.terminated)


def compile_text(text: str, catalog: Catalog, source: BlueprintSource, *, published: list[Blueprint] | None = None,
                 distinct: set[str] | None = None, plan: PlanContext | None = None,
                 near_threshold: float = 0.85) -> CompileResult:
    try:
        draft = parser.read(text)
    except AopSyntaxError as exc:
        return CompileResult(None, None, errors=exc.problems)
    return Compiler(catalog, source, published or [], distinct or set(), plan, near_threshold).compile(draft)


def compile_blueprint(bp: Blueprint, catalog: Catalog, source: BlueprintSource, **kw: Any) -> CompileResult:
    """Recompiles a blueprint (round trip and homologation)."""
    text, _ = print_text(bp)
    return compile_text(text, catalog, source, **kw)


class Compiler:
    def __init__(self, catalog: Catalog, source: BlueprintSource, published: list[Blueprint], distinct: set[str],
                 plan: PlanContext | None, near_threshold: float = 0.85) -> None:
        self.near_threshold = near_threshold
        self.cat = catalog
        self.src = source
        self.published = published
        self.distinct = distinct
        self.plan = plan
        self.errors: list[Problem] = []
        self.findings: list[Problem] = []
        self.lines: list[str] = []
        # local view of the vocabulary: synthetic types for assessments
        self.vocab = Vocabulary(types=dict(catalog.vocab.types), fields=dict(catalog.vocab.fields))
        self.local_types: dict[str, TypeRef] = {}

    # -- problems ----------------------------------------------------------------
    def err(self, code: str, line: int, message: str, token: str = "", hints: list[str] | None = None,
            finding: bool = False) -> None:
        excerpt = self.lines[line - 1].strip() if 0 < line <= len(self.lines) else ""
        col, width = (excerpt.find(token), len(token)) if token and token in excerpt else (0, 0)
        p = Problem(code, line, message, excerpt, col, width, hints or [])
        (self.findings if finding else self.errors).append(p)

    # -- entry -------------------------------------------------------------------------
    def compile(self, draft: Blueprint) -> CompileResult:
        bp = copy.deepcopy(draft)
        text, step_lines = print_text(bp)
        self.lines = text.split("\n")
        for s in walk(bp.body):
            s.line = step_lines.get(s.id, s.line)
        self.header_lines = {k: i + 1 for i, line in enumerate(self.lines) for k in [line.split(":", 1)[0]]
                             if line and not line.startswith((" ", "#")) and ":" in line}
        try:
            callees = self.names(bp)
            if self.errors:
                raise _Stop
            self.fnf1(bp)
            self.fnf2(bp, callees)
            if self.errors:
                raise _Stop
            self.fnf3(bp, callees)
            self.near_copies(bp)
            self.fnf4(bp, callees)
            self.data_classes(bp, callees)
            if self.errors:
                raise _Stop
            ext = []
            within_limits, bp.limits_computed = self.bounded(bp, callees)
            if within_limits:
                ext.append("B")
            if self.optimized(bp, callees):
                ext.append("O")
            if self.contracted(bp):
                ext.append("C")
            if self.transactional(bp, callees):
                ext.append("T")
            if self.reachable(bp):
                ext.append("R")
            order = ["O", "B", "C", "T", "R"]
            bp.signature = {
                "fnf": 4,
                "fnf3_search": "exact_and_near",
                "extensions": [e for e in order if e in ext],
                "ai_level": self.ai_level(bp, callees),
                "emergent_ai_level": self.emergent_ai_level(bp),
                "proven_conditions": [],
            }
        except _Stop:
            return CompileResult(None, text, self.errors, self.findings)
        bp.source = {"text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "compiler": COMPILER_VERSION}
        bp.declared_resources = []
        bp.declared_guardrails = []
        return CompileResult(bp, text, [], self.findings)

    def hline(self, key: str) -> int:
        return self.header_lines.get(key, 0)

    # =====================================================================================
    # 3.1 Names
    # =====================================================================================
    def names(self, bp: Blueprint) -> Callees:
        cat, dom = self.cat, bp.domain
        if bp.aop.startswith("inst/") and self.plan is not None:
            dom = self.plan.domain or dom
        for key, items in (("entradas", bp.inputs), ("saidas", bp.outputs), ("saidas_condicionais", bp.optional_outputs)):
            for f in items:
                if f not in self.vocab.fields:
                    self.field_unknown(f, self.hline(key))
                else:
                    self.shared_check("campo", f, dom, self.hline(key))
        for name in bp.declared_resources:
            if name not in cat.resources:
                close = difflib.get_close_matches(name, list(cat.resources), n=1)
                self.err("C102", self.hline("recursos"), f"recurso não está no catálogo: \"{name}\"", name,
                         [f"Você quis dizer \"{close[0]}\"?"] if close else [])
            else:
                self.shared_check("recurso", name, dom, self.hline("recursos"))
        for name in bp.declared_guardrails:
            if name not in cat.contracts.guardrails:
                self.err("C102", self.hline("guardrails"), f"guardrail não está no catálogo: \"{name}\"", name)
            else:
                self.shared_check("guardrail", name, dom, self.hline("guardrails"))
        for lvl, d in bp.alcadas.items():
            for role in d["roles"]:
                if cat.roles and role not in cat.roles:
                    self.err("C102", self.hline("alcadas"), f"papel desconhecido na alçada {lvl}: \"{role}\"", role,
                             ["Papéis: " + ", ".join(cat.roles) + "."])
        for cap in bp.agency.get("capabilities", []):
            self.capability_exists(cap, self.hline("agencia"), dom, bp)
        callees: dict[CallKey, Blueprint] = {}
        for s in walk(bp.body):
            self.names_step(s, bp, dom, callees)
        return callees

    def field_unknown(self, name: str, line: int) -> None:
        close = difflib.get_close_matches(name, list(self.vocab.fields), n=1)
        self.err("C101", line, f"campo não está no vocabulário: \"{name}\"", name,
                 [f"Você quis dizer \"{close[0]}\"?" if close else "Peça ao arquiteto do domínio para incluí-lo no vocabulário."])

    def shared_check(self, kind: str, name: str, dom: str, line: int) -> None:
        owner = self.cat.item_domain(kind, name)
        if owner not in (None, "comum", dom) and not self.cat.is_shared(kind, name):
            self.err("C106", line, f"{kind} \"{name}\" pertence a {owner} e não está compartilhado", name,
                     [f"Peça a {owner} para marcar o item como compartilhado, ou use um item do seu domínio."])

    def capability_exists(self, cap: str, line: int, dom: str, bp: Blueprint) -> None:
        if cap in self.cat.integrations:
            self.shared_check("integracao", cap, dom, line)
            return
        if cap in self.cat.contracts.functions:
            return
        try:
            from aopkb.core.ids import parse_ref
            ref = parse_ref(cap)
            if self.src.get(ref.aop, ref.version) is None:
                self.err("C103", line, f"AOP da capacidade não existe: \"{cap}\"", cap)
            return
        except ValueError:
            pass
        self.err("C102", line, f"capacidade não está no catálogo: \"{cap}\"", cap,
                 ["Capacidades são integrações, funções ou AOPs publicadas (dominio.subdominio/nome.vN)."])

    def names_step(self, s: Step, bp: Blueprint, dom: str, callees: dict[CallKey, Blueprint]) -> None:
        cat = self.cat
        for t in s.writes:
            if t not in self.vocab.fields:
                self.field_unknown(t, s.line)
            else:
                self.shared_check("campo", t, dom, s.line)
        if s.kind == "action" and s.op in ("invoke", "retrieve"):
            spec = cat.integrations.get(s.integration or "")
            if spec is None:
                close = difflib.get_close_matches(s.integration or "", list(cat.integrations), n=1)
                self.err("C102", s.line, f"integração não está no catálogo: \"{s.integration}\"", s.integration or "",
                         [f"Você quis dizer \"{close[0]}\"?"] if close else [])
                return
            self.shared_check("integracao", spec.name, dom, s.line)
            if spec.efeito in ("interpret", "assess", "plan", "diagnose"):
                verb = {"interpret": "interpretar", "assess": "avaliar", "plan": "planejar", "diagnose": "diagnosticar"}
                self.err("C105", s.line, f"{spec.name} tem efeito {spec.efeito}: use {verb[spec.efeito]}", s.integration or "")
                return
            if (s.op == "retrieve") != (spec.efeito == "retrieve"):
                right = "buscar" if spec.efeito == "retrieve" else "executar"
                self.err("C105", s.line, f"o verbo não combina com o efeito {spec.efeito} de {spec.name}: use {right}",
                         "buscar" if s.op == "retrieve" else "executar")
            self.check_args(s, spec.entradas, f"integração {spec.name}")
            self.check_targets(s, list(spec.saidas), f"integração {spec.name}")
        elif s.kind == "action" and s.op == "compute":
            fn = cat.contracts.functions.get(s.function or "")
            if fn is None:
                close = difflib.get_close_matches(s.function or "", list(cat.contracts.functions), n=1)
                self.err("C102", s.line, f"função não está no catálogo: \"{s.function}\"", s.function or "",
                         [f"Você quis dizer \"{close[0]}\"?"] if close else [])
                return
            self.shared_check("funcao", fn.name, dom, s.line)
            self.check_args(s, fn.entradas, f"função {fn.name}")
            self.check_targets(s, list(fn.saidas), f"função {fn.name}")
        elif s.kind in AGENTIC:
            s.integration = AGENTIC[s.kind]
            s.effect = s.kind
            if s.kind == "interpret" and s.output_type and not self.vocab_type_exists(s.output_type):
                self.err("C208", s.line, f"tipo de saída desconhecido: \"{s.output_type}\"", s.output_type)
            if s.kind == "assess" and s.criteria:
                src = cat.sources.get(s.criteria)
                if src is None:
                    self.err("C102", s.line, f"fonte de critérios não está no catálogo: \"{s.criteria}\"", s.criteria)
                elif src.get("uso") != "criterios":
                    self.err("C102", s.line, f"a fonte \"{s.criteria}\" não está marcada para uso como critérios", s.criteria)
            if s.kind == "diagnose":
                for src_name in s.sources:
                    if src_name not in cat.sources and src_name not in cat.integrations:
                        self.err("C102", s.line, f"fonte não está no catálogo: \"{src_name}\"", src_name)
                    elif src_name in cat.integrations and cat.integrations[src_name].acesso != "leitura":
                        self.err("C102", s.line, f"diagnosticar só usa integrações de leitura: \"{src_name}\"", src_name)
            if s.kind == "plan":
                for cap in s.capabilities:
                    self.capability_exists(cap, s.line, dom, bp)
                if s.writes and s.returns and s.writes != s.returns:
                    self.err("C104", s.line, "os campos gravados por planejar devem ser os de devolve, na mesma ordem")
            if s.kind in ("interpret", "assess", "diagnose") and len(s.writes) != 1:
                self.err("C104", s.line, f"{s.kind} grava um único campo")
            for name in s.args:
                if name not in self.vocab.fields:
                    self.field_unknown(name, s.line)
        elif s.kind == "interrupt":
            if s.to and s.to.startswith("role:") and cat.roles and s.to[5:] not in cat.roles:
                self.err("C102", s.line, f"papel desconhecido: \"{s.to[5:]}\"", s.to[5:], ["Papéis: " + ", ".join(cat.roles) + "."])
        elif s.kind == "call":
            assert s.aop and s.version
            version = s.version
            if s.compatible:
                resolved = self.src.resolve_compatible(bp.aop, s.aop, s.version)
                version = resolved or s.version
            callee = self.src.get(s.aop, version)
            if callee is None:
                self.err("C103", s.line, f"AOP chamada não existe: {s.aop}.v{s.version}", s.aop,
                         ["Publique a AOP chamada antes, ou confira o identificador e a versão."])
                return
            callees[(s.aop, s.version, s.compatible)] = callee
            if callee.domain != dom and not callee.shared:
                self.err("C106", s.line, f"{callee.ref} pertence a {callee.domain} e não está compartilhada", s.aop)
            params = {f: self.vocab.fields[f].tipo for f in callee.inputs if f in self.vocab.fields}
            self.check_args(s, params, f"AOP {callee.ref}", all_required=True)
            outs = callee.outputs + callee.optional_outputs
            if len(s.writes) < len(callee.outputs) or len(s.writes) > len(outs):
                self.err("C104", s.line, f"{callee.ref} devolve {', '.join(outs) or 'nada'}; a chamada grava {len(s.writes)} campo(s)",
                         hints=["Os campos à esquerda recebem as saídas da AOP chamada, na ordem do contrato."])
            if not any(c["aop"] == s.aop and c["version"] == s.version and c["compatible"] == s.compatible for c in bp.calls):
                bp.calls.append({"aop": s.aop, "version": s.version, "compatible": s.compatible})
        for name in [x for x in (s.alcada, s.adjustable_by, s.authorization) if x]:
            if name not in bp.alcadas:
                self.err("C403", s.line, f"alçada usada e não declarada: \"{name}\"", name,
                         ["Declare a alçada no cabeçalho, em alcadas, com os papéis que a detêm."])

    def vocab_type_exists(self, name: str) -> bool:
        try:
            return self.vocab.exists(parse_type(name))
        except ValueError:
            return False

    def check_args(self, s: Step, params: dict[str, TypeRef], what: str, all_required: bool = False) -> None:
        for name in s.args:
            if name not in params:
                close = difflib.get_close_matches(name, list(params), n=1)
                self.err("C104", s.line, f"{what} não tem o parâmetro \"{name}\"", name,
                         [f"Parâmetros: {', '.join(params) or 'nenhum'}."] + ([f"Você quis dizer \"{close[0]}\"?"] if close else []))
        for name, ref in params.items():
            if name not in s.args and (all_required or not ref.optional):
                self.err("C104", s.line, f"falta o argumento \"{name}\" de {what}", hints=[f"Parâmetros: {', '.join(params)}."])

    def check_targets(self, s: Step, outputs: list[str], what: str) -> None:
        if len(s.writes) != len(outputs):
            self.err("C104", s.line, f"{what} devolve {len(outputs)} valor(es) ({', '.join(outputs)}); o passo grava {len(s.writes)}",
                     hints=["Os campos à esquerda recebem as saídas, na ordem do contrato."])

    # =====================================================================================
    # 3.2 FNF-1
    # =====================================================================================
    def fnf1(self, bp: Blueprint) -> None:
        for s in walk(bp.body):
            if s.kind == "action":
                if s.op in ("invoke", "retrieve"):
                    spec = self.cat.integrations[s.integration or ""]
                    s.effect = spec.efeito
                    if spec.efeito == "model" and not s.instruction:
                        self.err("C151", s.line, f"ação de modelo sem instrucao: {spec.name}", s.integration or "",
                                 ["Escreva em instrucao o que o modelo deve produzir."])
                    if spec.efeito != "model" and s.instruction:
                        self.err("C151", s.line, "instrucao só vale em ações de modelo", "instrucao")
                    if s.adjustable_by and spec.efeito != "model":
                        self.err("C151", s.line, "ajustavel só vale em ações de modelo e nós agênticos", "ajustavel")
                    if spec.efeito == "browser" and not s.postcondition:
                        self.err("C152", s.line, f"ação de navegador sem pos_condicao: {spec.name}", s.integration or "",
                                 ["Declare em pos_condicao o que precisa valer depois da navegação."])
                else:
                    s.effect = "none"
            elif s.kind == "plan" and (not s.objective or not s.capabilities or not s.authorization):
                self.err("C153", s.line, "planejar sem objetivo, capacidades ou autorizacao")

    # =====================================================================================
    # 3.3 FNF-2 · typing
    # =====================================================================================
    def path_type(self, parts: tuple[str, ...] | list[str]) -> TypeRef | None:
        root = parts[0]
        if root in self.local_types:
            t: TypeRef | None = self.local_types[root]
            for m in parts[1:]:
                if t is None:
                    return None
                sub = self.vocab.member_type(t.required, m)
                t = TypeRef(sub.name, sub.arg, sub.optional or t.optional) if sub else None
            return t
        return self.vocab.path_type(list(parts))

    def expr_type(self, text: str, avail: _Avail, line: int) -> tuple[Any, list[str]]:
        """Returns (type-or-literal-kind, field roots read). Literal kinds are tuples ('lit', kind, value)."""
        try:
            node = ex.parse(text)
        except ex.ExpressionError as exc:
            self.err("C202", line, f"expressão inválida: {exc}", text)
            return None, []
        reads: list[str] = []
        t = self.node_type(node, avail, line, reads)
        return t, reads

    def node_type(self, node: ex.Node, avail: _Avail, line: int, reads: list[str]) -> Any:
        if isinstance(node, ex.Lit):
            return ("lit", node.kind, node.value)
        if isinstance(node, ex.Path):
            root = node.root
            known = root in self.vocab.fields or root in self.local_types
            if not known:
                if len(node.parts) == 1:
                    return ("lit", "enum", root)
                self.field_unknown(root, line)
                return None
            if root not in avail.fields:
                self.read_before(root, avail, line)
                return None
            if root not in reads:
                reads.append(root)
            t = self.path_type(node.parts)
            if t is None:
                self.err("C101", line, f"membro desconhecido: \"{node.text}\"", node.text,
                         [f"Membros de {self.path_type(node.parts[:1])}: {', '.join(self.members_of(node.parts[0]))}."])
            return t
        if isinstance(node, ex.Func):
            self.node_type(node.arg, avail, line, reads)
            return TypeRef("Logico") if node.name == "vazio" else TypeRef("Inteiro")
        if isinstance(node, ex.Not):
            self.require_bool(self.node_type(node.arg, avail, line, reads), line, ex.to_text(node.arg))
            return TypeRef("Logico")
        if isinstance(node, ex.BoolOp):
            for a in node.args:
                self.require_bool(self.node_type(a, avail, line, reads), line, ex.to_text(a))
            return TypeRef("Logico")
        if isinstance(node, ex.Cmp):
            lt = self.node_type(node.left, avail, line, reads)
            rt = self.node_type(node.right, avail, line, reads)
            if lt is not None and rt is not None and not self.comparable(node.op, lt, rt):
                self.err("C202", line, f"comparação entre tipos que não combinam: {ex.to_text(node)}", ex.to_text(node),
                         [f"À esquerda: {self.type_text(lt)}; à direita: {self.type_text(rt)}."])
            return TypeRef("Logico")
        return None

    def members_of(self, root: str) -> list[str]:
        t = self.path_type([root])
        tdef = self.vocab.types.get(t.name) if t else None
        return list(tdef.members) if tdef and tdef.kind == "registro" else []

    def read_before(self, root: str, avail: _Avail, line: int) -> None:
        later = [s for s in getattr(self, "_all_steps", []) if root in s.writes and s.line > line]
        hints = [f"Campos disponíveis neste ponto: {', '.join(sorted(avail.fields)) or 'nenhum'}."]
        if later:
            hints.append(f"\"{root}\" é gravado na linha {later[0].line}, que vem depois. Mova este passo para depois dela.")
        self.err("C203", line, f"campo lido antes de existir: \"{root}\"", root, hints)

    @staticmethod
    def type_text(t: Any) -> str:
        if isinstance(t, tuple):
            return f"literal {t[1]} {t[2]!r}"
        return str(t)

    def require_bool(self, t: Any, line: int, text: str) -> None:
        if t is None:
            return
        if isinstance(t, tuple) or t.required.name not in ("Logico", "Qualquer"):
            self.err("C202", line, f"condição não é lógica: {text}", text, ["Uma condição precisa ser verdadeira ou falsa."])

    def comparable(self, op: str, lt: Any, rt: Any) -> bool:
        if op == "em":
            if isinstance(rt, tuple):
                return False
            if rt.name == "Qualquer":
                return True
            if not rt.is_list:
                return False
            assert rt.arg is not None
            return self.fits(lt, rt.arg) or (not isinstance(lt, tuple) and self.fits(rt.arg, lt))
        if isinstance(lt, tuple) and isinstance(rt, tuple):
            return lt[1] == rt[1] or {lt[1], rt[1]} <= {"texto", "enum"}
        if isinstance(lt, tuple):
            lt, rt = rt, lt
        if isinstance(rt, tuple):
            return self.literal_ok(rt, lt)
        a, b = lt.required, rt.required
        if a.name == "Qualquer" or b.name == "Qualquer":
            return True
        if a.name in NUMERIC and b.name in NUMERIC:
            return True
        if op in ("<", "<=", ">", ">=") and a.name in ("Data", "DataHora") and b.name in ("Data", "DataHora"):
            return True
        return compatible(a, b, self.vocab) or compatible(b, a, self.vocab)

    def literal_ok(self, lit: tuple[str, str, Any], t: TypeRef) -> bool:
        _, kind, value = lit
        return literal_fits(kind, value, t.required, self.vocab)

    def fits(self, src: Any, dst: TypeRef) -> bool:
        if src is None:
            return True
        if isinstance(src, tuple):
            return self.literal_ok(src, dst)
        return compatible(src.required, dst.required, self.vocab)

    def fnf2(self, bp: Blueprint, callees: Callees) -> None:
        avail = _Avail({f: self.vocab.fields[f].tipo for f in bp.inputs})
        if self.plan and bp.instance:
            pass
        end = self.block(bp.body, avail, bp, callees, in_foreach=False)
        if not end.terminated:
            last = bp.body[-1].line if bp.body else 0
            self.err("C205", last, "caminho que não termina em devolver ou encerrar",
                     hints=["Todo caminho termina em devolver <saídas> ou encerrar como <desfecho>."])
        for inv in bp.invariants:
            t, reads = self.expr_type(inv["expr"], _Avail({f: self.vocab.fields[f].tipo for f in self.vocab.fields}),
                                      self.hline("invariantes"))
            self.require_bool(t, self.hline("invariantes"), inv["expr"])
            inv["reads"] = reads

    def block(self, steps: list[Step], avail: _Avail, bp: Blueprint, callees: Callees, in_foreach: bool) -> _Avail:
        cur = avail.copy()
        for s in steps:
            if cur.terminated:
                break
            cur = self.step(s, cur, bp, callees, in_foreach)
        return cur

    def add_reads(self, s: Step, roots: list[str]) -> None:
        for r in roots:
            if r not in s.reads:
                s.reads.append(r)

    def expr_reads(self, s: Step, text: str | None, avail: _Avail) -> Any:
        if not text:
            return None
        t, reads = self.expr_type(text, avail, s.line)
        self.add_reads(s, reads)
        return t

    def cond(self, s: Step, text: str | None, avail: _Avail) -> None:
        if text:
            self.require_bool(self.expr_reads(s, text, avail), s.line, text)

    def post_cond(self, s: Step, post: _Avail, before: _Avail) -> None:
        """A postcondition reads the step's own output; only fields available before count as reads."""
        if not s.postcondition:
            return
        t, reads = self.expr_type(s.postcondition, post, s.line)
        self.require_bool(t, s.line, s.postcondition)
        self.add_reads(s, [r for r in reads if r in before.fields and r not in s.writes])

    def write_types(self, s: Step, outputs: list[TypeRef], avail: _Avail) -> None:
        for target, out in zip(s.writes, outputs, strict=False):
            ftype = self.vocab.fields[target].tipo if target in self.vocab.fields else None
            if ftype is not None and not compatible(out.required, ftype.required, self.vocab):
                self.err("C201", s.line, f"o campo \"{target}\" é {ftype} e recebe {out}", target)
            avail.fields[target] = ftype or out

    def step(self, s: Step, avail: _Avail, bp: Blueprint, callees: Callees, in_foreach: bool) -> _Avail:
        s.reads = []
        cur = avail.copy()
        k = s.kind
        if k == "action":
            if s.op == "assign":
                t = self.expr_reads(s, s.expr, cur)
                target = s.writes[0]
                ftype = self.vocab.fields[target].tipo
                if t is not None and not self.fits(t, ftype):
                    self.err("C201", s.line, f"o campo \"{target}\" é {ftype} e recebe {self.type_text(t)}", target)
                cur.fields[target] = ftype
                return cur
            if s.op == "compute":
                fn = self.cat.contracts.functions[s.function or ""]
                self.typed_args(s, fn.entradas, cur)
                self.write_types(s, list(fn.saidas.values()), cur)
                return cur
            spec = self.cat.integrations[s.integration or ""]
            self.typed_args(s, spec.entradas, cur)
            self.cond(s, s.precondition, cur)
            post = cur.copy()
            self.write_types(s, list(spec.saidas.values()), post)
            self.post_cond(s, post, cur)
            return self.after_handling(s.on_exhausted, post, bp, s, in_foreach)
        if k in ("interpret", "assess", "diagnose"):
            self.expr_reads(s, s.subject, cur)
            for name, expr in s.args.items():
                self.expr_reads(s, expr, cur)
            target = s.writes[0] if s.writes else None
            if target and target in self.vocab.fields:
                ftype = self.vocab.fields[target].tipo
                expected = {"interpret": s.output_type, "assess": "Avaliacao", "diagnose": "Diagnostico"}[k] or ""
                if expected and self.vocab_type_exists(expected) and not compatible(parse_type(expected), ftype.required, self.vocab):
                    self.err("C208", s.line, f"o campo \"{target}\" é {ftype}, e {k} produz {expected}", target)
                if k == "assess":
                    self.assessment_type(target, s)
                cur.fields[target] = self.local_types.get(target, ftype)
            post = cur.copy()
            self.post_cond(s, post, avail)
            return self.after_handling(s.on_exhausted, post, bp, s, in_foreach)
        if k == "plan":
            for name, expr in s.args.items():
                self.expr_reads(s, expr, cur)
            after = cur.copy()
            for f in s.returns:
                if f in self.vocab.fields:
                    after.fields[f] = self.vocab.fields[f].tipo
            outs = [after]
            for h in (s.on_rejected, s.on_timeout):
                outs.append(self.handling_path(h, cur, bp, s, in_foreach, s.returns))
            return self.merge(outs)
        if k == "if":
            outs = []
            has_else = False
            for b in s.branches:
                if b.when == "otherwise":
                    has_else = True
                else:
                    t, reads = self.expr_type(b.when, cur, s.line)
                    self.require_bool(t, s.line, b.when)
                    b.reads = reads
                    self.add_reads(s, reads)
                outs.append(self.block(b.body, cur, bp, callees, in_foreach))
            if not has_else:
                outs.append(cur.copy())
            return self.merge(outs)
        if k == "switch":
            t = self.expr_reads(s, s.by, cur)
            outs = []
            for b in s.branches:
                if b.when != "otherwise" and t is not None:
                    for v in b.when:
                        node = ex.parse(v)
                        lit = ("lit", node.kind, node.value) if isinstance(node, ex.Lit) else ("lit", "enum", v)
                        if not isinstance(t, tuple) and not self.literal_ok(lit, t):
                            self.err("C201", s.line, f"o valor {v} do caso não combina com {t}", v)
                outs.append(self.block(b.body, cur, bp, callees, in_foreach))
            return self.merge(outs)
        if k == "loop":
            inner = self.block(s.body, cur, bp, callees, in_foreach)
            self.cond(s, s.until, inner)
            return self.after_handling(s.on_exhausted, inner, bp, s, in_foreach)
        if k == "foreach":
            st = self.expr_reads(s, s.source, cur)
            inner = cur.copy()
            item_t: TypeRef = TypeRef("Qualquer")
            if st is not None and not isinstance(st, tuple):
                if not st.required.is_list and st.name != "Qualquer":
                    self.err("C201", s.line, f"para cada percorre uma lista; {s.source} é {st}", s.source or "")
                elif st.arg:
                    item_t = st.arg
            if s.item not in self.vocab.fields:
                self.field_unknown(s.item or "", s.line)
                return cur
            if not compatible(item_t.required, self.vocab.fields[s.item or ""].tipo.required, self.vocab):
                self.err("C201", s.line, f"o item \"{s.item}\" é {self.vocab.fields[s.item or ''].tipo} e a lista tem {item_t}", s.item or "")
            inner.fields[s.item or ""] = self.vocab.fields[s.item or ""].tipo
            for w in walk(s.body):
                for target in w.writes:
                    if target in cur.fields or target in s.writes:
                        self.err("C206", w.line, f"o bloco de para cada grava um campo de fora: \"{target}\"", target,
                                 ["Cada iteração tem seu estado: grave campos novos e colete o resultado."])
            end = self.block(s.body, inner, bp, callees, in_foreach=True)
            if s.collect and not end.terminated and s.collect not in end.fields:
                self.err("C203", s.line, f"coletar lê um campo que não existe no fim do bloco: \"{s.collect}\"", s.collect)
            if s.collect and s.collect in self.vocab.fields:
                target = s.writes[0]
                ttype = self.vocab.fields[target].tipo
                ctype = self.vocab.fields[s.collect].tipo
                if not (ttype.required.is_list and ttype.arg and compatible(ctype.required, ttype.arg.required, self.vocab)):
                    self.err("C201", s.line, f"\"{target}\" é {ttype} e coleta {ctype}", target)
                cur.fields[target] = ttype
            return cur
        if k == "interrupt":
            for f in s.show:
                self.expr_reads(s, f, cur)
            if s.choose_from:
                ct = self.expr_reads(s, s.choose_from, cur)
                if s.fields and ct is not None and not isinstance(ct, tuple):
                    ftype = self.vocab.fields.get(s.fields[0])
                    if not ct.required.is_list or (ftype and ct.arg and not compatible(ct.arg.required, ftype.tipo.required, self.vocab)):
                        self.err("C201", s.line, f"escolher_de: o campo \"{s.fields[0]}\" deve ter o tipo dos itens de {s.choose_from}",
                                 s.choose_from)
            after = cur.copy()
            for f in s.fields:
                if f in self.vocab.fields:
                    after.fields[f] = self.vocab.fields[f].tipo
            outs = [after, self.handling_path(s.on_timeout, cur, bp, s, in_foreach, s.fields)]
            return self.merge(outs)
        if k == "confirm":
            for f in s.show:
                self.expr_reads(s, f, cur)
            outs = [cur.copy(), self.handling_path(s.on_timeout, cur, bp, s, in_foreach, []),
                    self.handling_path(s.on_rejected, cur, bp, s, in_foreach, [])]
            return self.merge(outs)
        if k == "checkpoint":
            return cur
        if k == "call":
            callee = callees.get((s.aop or "", s.version or 0, s.compatible))
            if callee is None:
                return cur
            params = {f: self.vocab.fields[f].tipo for f in callee.inputs if f in self.vocab.fields}
            self.typed_args(s, params, cur)
            outs = callee.outputs + callee.optional_outputs
            self.write_types(s, [self.vocab.fields[o].tipo for o in outs[: len(s.writes)] if o in self.vocab.fields], cur)
            if not in_foreach:
                for outcome in callee.outcomes:
                    if outcome != "concluido" and outcome not in bp.outcomes:
                        self.err("C207", s.line, f"desfecho de {callee.ref} não declarado: \"{outcome}\"", s.aop or "",
                                 ["Declare em desfechos os desfechos que sobem das AOPs chamadas."])
            return cur
        if k == "return":
            for f in s.fields:
                if f not in bp.outputs and f not in bp.optional_outputs:
                    self.err("C204", s.line, f"devolver cita um campo que não é saída: \"{f}\"", f)
                elif f not in cur.fields:
                    self.read_before(f, cur, s.line)
                elif f not in s.reads:
                    s.reads.append(f)
            for f in bp.outputs:
                if f not in s.fields:
                    self.err("C204", s.line, f"saída obrigatória ausente neste caminho: \"{f}\"", hints=[f"Saídas: {', '.join(bp.outputs)}."])
            if self.plan is None and not bp.outputs and not s.fields and not bp.optional_outputs:
                pass
            return _Avail(cur.fields, terminated=True)
        if k == "end":
            self.outcome_declared(s.outcome or "", bp, s.line)
            return _Avail(cur.fields, terminated=True)
        return cur

    def assessment_type(self, target: str, s: Step) -> None:
        name = f"Decisao__{s.id.replace('.', '_')}"
        self.vocab.types[name] = TypeDef(name, "enum", "comum", values=list(s.decisions))
        base = self.vocab.types.get("Avaliacao")
        if base:
            rec = TypeDef(f"Avaliacao__{s.id.replace('.', '_')}", "registro", "comum",
                          members={**base.members, "decisao": TypeRef(name)})
            self.vocab.types[rec.name] = rec
            self.local_types[target] = TypeRef(rec.name)

    def outcome_declared(self, outcome: str, bp: Blueprint, line: int) -> None:
        if self.plan is not None and bp.aop.startswith("inst/"):
            if outcome not in self.plan.allowed_outcomes and outcome not in bp.outcomes:
                self.err("C951", line, f"o plano termina com um desfecho que a chamada não declara: \"{outcome}\"", outcome)
            return
        if outcome not in bp.outcomes:
            self.err("C207", line, f"desfecho não declarado: \"{outcome}\"", outcome,
                     [f"Desfechos declarados: {', '.join(k for k in bp.outcomes if k != 'concluido') or 'nenhum'}.",
                      "Declare-o em desfechos, com a classe: nome (recusa) ou nome (encaminhado)."])

    def handling_path(self, h: Any, avail: _Avail, bp: Blueprint, s: Step, in_foreach: bool, written: list[str]) -> _Avail:
        if h is None or h.kind == "pause":
            out = avail.copy()
            for f in written:
                if f in self.vocab.fields:
                    out.fields[f] = self.vocab.fields[f].tipo
            return out
        if h.kind == "end":
            self.outcome_declared(h.outcome, bp, s.line)
            return _Avail(avail.fields, terminated=True)
        out = avail.copy()
        for f, lit in h.values.items():
            if f not in self.vocab.fields:
                self.field_unknown(f, s.line)
                continue
            node = ex.parse(lit)
            litv = ("lit", node.kind, node.value) if isinstance(node, ex.Lit) else ("lit", "enum", lit)
            if not self.literal_ok(litv, self.vocab.fields[f].tipo):
                self.err("C201", s.line, f"em seguir com, {lit} não combina com o campo \"{f}\" ({self.vocab.fields[f].tipo})", lit)
            out.fields[f] = self.vocab.fields[f].tipo
        return out

    def after_handling(self, h: Any, avail: _Avail, bp: Blueprint, s: Step, in_foreach: bool) -> _Avail:
        if h is not None and h.kind == "end":
            self.outcome_declared(h.outcome, bp, s.line)
        if h is not None and h.kind == "continue_with":
            return self.merge([avail, self.handling_path(h, avail, bp, s, in_foreach, [])])
        return avail

    @staticmethod
    def merge(outs: list[_Avail]) -> _Avail:
        live = [o for o in outs if not o.terminated]
        if not live:
            return _Avail(outs[0].fields if outs else {}, terminated=True)
        keys = set(live[0].fields)
        for o in live[1:]:
            keys &= set(o.fields)
        return _Avail({k: live[0].fields[k] for k in live[0].fields if k in keys})

    def typed_args(self, s: Step, params: dict[str, TypeRef], avail: _Avail) -> None:
        for name, expr in s.args.items():
            t = self.expr_reads(s, expr, avail)
            p = params.get(name)
            if p is not None and t is not None and not self.fits(t, p):
                self.err("C201", s.line, f"o argumento \"{name}\" espera {p} e recebe {self.type_text(t)}", expr)

    # =====================================================================================
    # 3.4 FNF-3
    # =====================================================================================
    def fnf3(self, bp: Blueprint, callees: Callees) -> None:
        # cycles
        def reach(b: Blueprint, seen: set[str]) -> bool:
            for c in b.calls:
                if c["aop"] == bp.aop:
                    return True
                key = f"{c['aop']}.v{c['version']}"
                if key in seen:
                    continue
                seen.add(key)
                callee = self.src.get(c["aop"], c["version"])
                if callee is not None and reach(callee, seen):
                    return True
            return False

        for c in bp.calls:
            callee = callees.get((c["aop"], c["version"], c["compatible"]))
            if c["aop"] == bp.aop or (callee is not None and reach(callee, set())):
                line = next((s.line for s in walk(bp.body) if s.kind == "call" and s.aop == c["aop"]), 0)
                self.err("C301", line, f"ciclo de chamadas: {bp.aop} chega a si mesma por {c['aop']}", c["aop"])
        # exact copies
        mine = self.fragments(bp)
        seen: dict[str, Step] = {}
        for code, s in mine:
            if code in seen and code not in self.distinct:
                self.err("C302", s.line, f"cópia exata do trecho da linha {seen[code].line} (fragmento {code})",
                         hints=["Fatore o trecho numa AOP própria e chame-a, ou declare o par distinto:",
                                f"  aopkb aop distinto {code} --justificativa \"...\""])
            seen.setdefault(code, s)
        for other in self.published:
            if other.aop == bp.aop:
                continue
            theirs = {code for code, _ in self.fragments(other)}
            for code, s in mine:
                if code in theirs and code not in self.distinct:
                    self.err("C302", s.line, f"cópia exata de um trecho de {other.ref} (fragmento {code})",
                             hints=["Fatore o trecho numa AOP compartilhada e chame-a, ou declare o par distinto:",
                                    f"  aopkb aop distinto {code} --justificativa \"...\""])

    def near_copies(self, bp: Blueprint) -> None:
        """FNF-3 near copies: TF-IDF cosine over the full definition (compiler §3.4)."""
        if bp.aop.startswith("inst/"):
            return
        others = [b for b in self.published if b.aop != bp.aop]
        if not others:
            return
        docs = [_definition(bp)] + [_definition(b) for b in others]
        vecs = _tfidf(docs)
        for other, vec in zip(others, vecs[1:], strict=True):
            sim = _cosine(vecs[0], vec)
            if sim >= self.near_threshold:
                code = "quase-" + hashlib.sha256("|".join(sorted([bp.aop, other.aop])).encode()).hexdigest()[:8]
                if code in self.distinct:
                    continue
                self.err("C303", self.hline("aop"), f"quase cópia de {other.ref} (similaridade {sim:.2f}; código {code})",
                         bp.aop, ["Fatore o que é comum numa AOP compartilhada, ou declare o par distinto:",
                                  f"  aopkb aop distinto {code} --justificativa \"...\""])

    @staticmethod
    def fingerprint(s: Step) -> Any:
        d = {k: v for k, v in s.__dict__.items() if k not in ("id", "line", "comment", "branches", "body", "reads")}
        d["on_exhausted"] = d["on_exhausted"].__dict__ if d.get("on_exhausted") else None
        d["on_rejected"] = d["on_rejected"].__dict__ if d.get("on_rejected") else None
        d["on_timeout"] = d["on_timeout"].__dict__ if d.get("on_timeout") else None
        d["branches"] = [{"when": b.when, "body": [Compiler.fingerprint(x) for x in b.body]} for b in s.branches]
        d["body"] = [Compiler.fingerprint(x) for x in s.body]
        return d

    def fragments(self, bp: Blueprint) -> list[tuple[str, Step]]:
        out: list[tuple[str, Step]] = []

        def blocks(steps: list[Step]) -> None:
            fps = [json.dumps(self.fingerprint(s), sort_keys=True, default=str) for s in steps]
            for i in range(len(steps) - 1):
                if steps[i].kind in ("return", "end", "checkpoint") and steps[i + 1].kind in ("return", "end", "checkpoint"):
                    continue
                code = hashlib.sha256((fps[i] + fps[i + 1]).encode()).hexdigest()[:10]
                out.append((code, steps[i]))
            for s in steps:
                for b in s.branches:
                    blocks(b.body)
                if s.body:
                    blocks(s.body)

        blocks(bp.body)
        return out

    # =====================================================================================
    # 3.5 FNF-4
    # =====================================================================================
    def resources_used(self, bp: Blueprint, callees: Callees) -> dict[str, str]:
        """resource -> origin AOP ref."""
        used: dict[str, str] = {}
        me = bp.ref

        def add(name: str, origin: str) -> None:
            used.setdefault(name, origin)

        for s in walk(bp.body):
            if s.kind == "action" and s.op in ("invoke", "retrieve"):
                add(self.cat.integrations[s.integration or ""].recurso, me)
            elif s.kind in AGENTIC:
                add(self.cat.integrations[AGENTIC[s.kind]].recurso, me)
                if s.kind == "plan":
                    for cap in s.capabilities:
                        for r in self.capability_resources(cap):
                            add(r, me)
                if s.kind == "diagnose":
                    for src in s.sources:
                        integ = src if src in self.cat.integrations else self.cat.sources.get(src, {}).get("integracao")
                        if integ and integ in self.cat.integrations:
                            add(self.cat.integrations[integ].recurso, me)
            elif s.kind == "call":
                callee = callees.get((s.aop or "", s.version or 0, s.compatible))
                if callee:
                    for r in callee.resources:
                        add(r["name"], callee.ref)
        for cap in bp.agency.get("capabilities", []):
            for r in self.capability_resources(cap):
                add(r, me)
        return used

    def capability_resources(self, cap: str) -> list[str]:
        if cap in self.cat.integrations:
            return [self.cat.integrations[cap].recurso]
        if cap in self.cat.contracts.functions:
            return []
        try:
            from aopkb.core.ids import parse_ref
            ref = parse_ref(cap)
            b = self.src.get(ref.aop, ref.version)
            return b.resource_names if b else []
        except ValueError:
            return []

    def fnf4(self, bp: Blueprint, callees: Callees) -> None:
        used = self.resources_used(bp, callees)
        declared = list(bp.declared_resources)
        line = self.hline("recursos")
        for name, origin in used.items():
            if name not in declared:
                self.err("C401", line, f"recurso usado e não declarado: \"{name}\" (usado por {origin})",
                         hints=[f"Acrescente {name} em recursos."])
        for name in declared:
            if name not in used:
                self.err("C402", line, f"recurso declarado e não usado: \"{name}\"", name,
                         [f"Retire {name} de recursos, ou use-o num passo."])
        if self.plan is not None:
            for name in used:
                if name not in self.plan.ceiling:
                    self.err("C404", line, f"o plano usa um recurso fora do teto de escopo: \"{name}\"", name)
            allowed = set(self.plan.capabilities)
            for s in walk(bp.body):
                used_cap = s.integration if s.kind == "action" and s.op in ("invoke", "retrieve") else (
                    f"{s.aop}.v{s.version}" if s.kind == "call" else None)
                if used_cap and allowed and used_cap not in allowed and not (
                        s.kind == "call" and any(c.startswith(f"{s.aop}.v") for c in allowed)):
                    self.err("C404", s.line, f"o plano usa uma capacidade fora do teto: \"{used_cap}\"", used_cap or "",
                             [f"Capacidades permitidas: {', '.join(sorted(allowed))}."])
        bp.resources = [{"name": n, "from": used.get(n, bp.ref)} for n in declared]
        bp.guardrails = [{"name": g, "from": bp.ref} for g in bp.declared_guardrails]
        for lvl in [bp.agency.get("authorization")] if bp.agency.get("emergent") else []:
            if lvl and lvl not in bp.alcadas:
                self.err("C403", self.hline("agencia"), f"alçada usada e não declarada: \"{lvl}\"", lvl)

    # =====================================================================================
    # 3.6 Data classes
    # =====================================================================================
    def expr_class(self, text: str) -> str:
        node = ex.parse(text)
        classes = []
        for p in ex.paths(node):
            if p.root in self.vocab.fields:
                classes.append(self.vocab.path_class(list(p.parts)))
        return most_restrictive(classes) if classes else "publico"

    def data_classes(self, bp: Blueprint, callees: Callees) -> None:
        for s in walk(bp.body):
            sent: list[tuple[str, str]] = []  # (what, expr)
            accepted: list[str] | None = None
            receiver = ""
            if s.kind == "action" and s.op in ("invoke", "retrieve"):
                spec = self.cat.integrations[s.integration or ""]
                sent = list(s.args.items())
                if spec.efeito == "model":
                    mres = self.cat.model_resource_for(spec.name)
                    accepted, receiver = (mres.classes, f"recurso de modelo {mres.name}") if mres else ([], "modelo")
                else:
                    res = self.cat.resources.get(spec.recurso)
                    accepted, receiver = (res.classes if res else []), f"recurso {spec.recurso}"
            elif s.kind in AGENTIC:
                sent = list(s.args.items()) + ([("assunto", s.subject)] if s.subject else [])
                mres = self.cat.model_resource_for(AGENTIC[s.kind])
                accepted, receiver = (mres.classes if mres else []), f"recurso de modelo {mres.name if mres else 'modelo'}"
            elif s.kind == "call":
                callee = callees.get((s.aop or "", s.version or 0, s.compatible))
                for name, expr in s.args.items():
                    cls = self.expr_class(expr)
                    fdef = self.vocab.fields.get(name)
                    if fdef and CLASS_RANK.get(cls, 0) > CLASS_RANK.get(fdef.classe, 0):
                        self.err("C451", s.line,
                                 f"{expr} é {cls} e entraria em {callee.ref if callee else s.aop} como {fdef.classe}", expr,
                                 [f"A entrada {name} da AOP chamada é declarada {fdef.classe}; um valor nunca perde a classe."])
                continue
            if accepted is None:
                continue
            for what, expr in sent:
                cls = self.expr_class(expr)
                if cls not in accepted:
                    self.err("C451", s.line, f"{expr} é {cls} e o {receiver} não aceita essa classe", expr,
                             [f"Classes aceitas por {receiver}: {', '.join(accepted) or 'nenhuma'}.",
                              "Envie um campo de classe aceita (por exemplo, um resumo sem dados pessoais)."])

    # =====================================================================================
    # 3.7 +B
    # =====================================================================================
    def bounded(self, bp: Blueprint, callees: Callees) -> tuple[bool, dict[str, Any]]:
        ok = True

        def fail(code: str, line: int, msg: str, hints: list[str] | None = None) -> None:
            nonlocal ok
            ok = False
            self.err(code, line, msg, hints=hints, finding=True)

        def cost(steps: list[Step]) -> tuple[float, float, int]:
            total = [0.0, 0.0, 0]
            for s in steps:
                m, h, c = step_cost(s)
                total[0] += m
                total[1] += h
                total[2] += c
            return total[0], total[1], int(total[2])

        def step_cost(s: Step) -> tuple[float, float, int]:
            k = s.kind
            if k == "action" and s.op in ("invoke", "retrieve") or k in ("interpret", "assess"):
                spec = self.cat.integrations[s.integration or ""]
                attempts = s.attempts or spec.tentativas
                timeout = to_seconds(s.timeout or spec.prazo)
                calls = attempts if (spec.efeito in MODEL_EFFECTS) else 0
                return attempts * timeout, 0.0, calls
            if k == "plan":
                spec = self.cat.integrations["agente.planejar"]
                gen_t = spec.tentativas * to_seconds(spec.prazo)
                lim = s.plan_limits or {}
                if not s.timeout or s.on_timeout is None:
                    fail("C501", s.line, "planejar sem prazo de autorização ou sem ao_expirar")
                mt = to_seconds(lim["machine_time"]) if "machine_time" in lim else 0
                if "machine_time" not in lim:
                    fail("C501", s.line, "planejar sem limite de tempo de máquina", ["Declare limites: tempo_maquina <duração>, chamadas_de_modelo <N>."])
                return gen_t + mt, to_seconds(s.timeout) if s.timeout else 0, spec.tentativas + int(lim.get("model_calls", 0))
            if k == "diagnose":
                b = s.budget or {}
                return to_seconds(b.get("machine_time", "0s")), 0.0, int(b.get("model_calls", 0))
            if k in ("interrupt", "confirm"):
                if not s.timeout or s.on_timeout is None:
                    fail("C501", s.line, "pergunta ou confirmação sem prazo ou sem ao_expirar",
                         ["Declare prazo e ao_expirar: toda espera tem limite."])
                    return 0.0, 0.0, 0
                return 0.0, float(to_seconds(s.timeout)), 0
            if k == "if" or k == "switch":
                parts = [cost(b.body) for b in s.branches]
                return max(p[0] for p in parts), max(p[1] for p in parts), max(p[2] for p in parts)
            if k == "loop":
                m, h, c = cost(s.body)
                n = s.max_iterations or 0
                return m * n, h * n, c * n
            if k == "foreach":
                m, h, c = cost(s.body)
                n = s.max_items or 0
                k_par = s.requested_parallel or 0
                if k_par:
                    return math.ceil(n / k_par) * m, h, c * n
                return n * m, h, c * n
            if k == "call":
                callee = callees.get((s.aop or "", s.version or 0, s.compatible))
                if callee is None:
                    return 0.0, 0.0, 0
                lc = callee.limits_computed
                return (to_seconds(lc.get("machine_time", "0s")), to_seconds(lc.get("human_wait", "0s")),
                        int(lc.get("model_calls", 0)))
            return 0.0, 0.0, 0

        m, h, c = cost(bp.body)
        limits = {"machine_time": fmt(m), "human_wait": fmt(h), "model_calls": c}
        d = bp.limits_declared
        line = self.hline("limites")
        for key, value, pt in (("machine_time", m, "tempo_maquina"), ("human_wait", h, "espera_humana")):
            if key in d and value > to_seconds(d[key]):
                fail("C502", line, f"pior caso de {pt} ({fmt(value)}) acima do teto declarado ({d[key]})",
                     ["Reduza tentativas ou prazos, ou revise o teto com a política do domínio."])
        if "model_calls" in d and c > int(d["model_calls"]):
            fail("C502", line, f"pior caso de chamadas_de_modelo ({c}) acima do teto declarado ({d['model_calls']})")
        if bp.agency.get("emergent") and not bp.agency.get("investigation"):
            fail("C503", self.hline("agencia"), "agência emergente permitida sem orçamento de investigação",
                 ["Declare investigacao: tempo_maquina <duração>, chamadas_de_modelo <N>, acoes <N>."])
        return ok, limits

    # =====================================================================================
    # 3.8 +O
    # =====================================================================================
    def integrations_in(self, steps: list[Step], callees: Callees, seen: set[str] | None = None) -> list[tuple[str, int]]:
        """(integration, line) used by steps and by the AOPs they call, transitively."""
        seen = seen or set()
        out: list[tuple[str, int]] = []
        for s in walk(steps):
            if s.kind == "action" and s.op in ("invoke", "retrieve"):
                out.append((s.integration or "", s.line))
            elif s.kind in AGENTIC:
                out.append((AGENTIC[s.kind], s.line))
                if s.kind == "plan":
                    out.extend((cap, s.line) for cap in s.capabilities if cap in self.cat.integrations)
            elif s.kind == "call":
                callee = callees.get((s.aop or "", s.version or 0, s.compatible)) or self.src.get(s.aop or "", s.version or 0)
                if callee and callee.ref not in seen:
                    seen.add(callee.ref)
                    for name, _ in self.integrations_in(callee.body, callees, seen):
                        out.append((name, s.line))
        return out

    def optimized(self, bp: Blueprint, callees: Callees) -> bool:
        loops = [s for s in walk(bp.body) if s.kind == "foreach" and s.requested_parallel]
        ok = bool(loops)
        for s in loops:
            good = True
            for name, line in self.integrations_in(s.body, callees):
                spec = self.cat.integrations.get(name)
                if spec is None:
                    continue
                if spec.writes and not spec.escrita_independente:
                    good = False
                    self.err("C601", s.line, f"laço paralelo com escrita dependente: {name}", hints=[
                        "Uma escrita em paralelo precisa ser declarada escrita_independente no catálogo; "
                        "sem isso o laço roda em sequência."], finding=True)
                if spec.concorrencia < (s.requested_parallel or 0):
                    good = False
                    self.err("C602", s.line, f"paralelo ate {s.requested_parallel} acima da concorrência de {name} ({spec.concorrencia})",
                             hints=[f"Use em paralelo ate {spec.concorrencia} ou menos."], finding=True)
            s.parallel = s.requested_parallel if good else None
            ok = ok and good
        return ok

    # =====================================================================================
    # 3.9 +C
    # =====================================================================================
    def contracted(self, bp: Blueprint) -> bool:
        ok = True
        for s in walk(bp.body):
            if s.kind == "action" and s.op == "invoke":
                spec = self.cat.integrations[s.integration or ""]
                if spec.irreversivel and not s.precondition:
                    ok = False
                    self.err("C702", s.line, f"ação irreversível sem pre_condicao: {spec.name}",
                             hints=["Declare em pre_condicao o que precisa valer, com valores atuais, imediatamente antes da ação."],
                             finding=True)
                if spec.writes and not s.postcondition and not spec.saidas:
                    ok = False
                    self.err("C702", s.line, f"escrita sem pos_condicao nem saída tipada: {spec.name}", finding=True)
        return ok

    # =====================================================================================
    # 3.10 +T
    # =====================================================================================
    def writes_of(self, s: Step, callees: Callees) -> bool:
        if s.kind == "action" and s.op == "invoke":
            return self.cat.integrations[s.integration or ""].writes
        if s.kind == "call":
            callee = callees.get((s.aop or "", s.version or 0, s.compatible))
            return bool(callee and any(self.cat.integrations.get(n) and self.cat.integrations[n].writes
                                       for n, _ in self.integrations_in(callee.body, callees)))
        return False

    def transactional(self, bp: Blueprint, callees: Callees) -> bool:
        has_write = any(self.writes_of(s, callees) for s in walk(bp.body)) or any(
            s.kind == "plan" and any(self.cat.integrations.get(c) and self.cat.integrations[c].writes for c in s.capabilities)
            for s in walk(bp.body))
        if not has_write:
            return False
        ok = True
        for name, line in self.integrations_in(bp.body, callees):
            spec = self.cat.integrations.get(name)
            if spec and spec.writes and spec.idempotencia != "chave":
                ok = False
                self.err("C801", line, f"escrita sem idempotência: {name}", finding=True)

        def run(steps: list[Step], state: tuple[bool, bool]) -> tuple[bool, bool, bool]:
            confirmed, done = state
            for s in steps:
                if s.kind == "confirm" or (s.kind == "interrupt" and s.alcada):
                    confirmed = True
                    continue
                if s.kind in ("if", "switch"):
                    outs = [run(b.body, (confirmed, done)) for b in s.branches]
                    if s.kind == "if" and not any(b.when == "otherwise" for b in s.branches):
                        outs.append((confirmed, done, False))
                    live = [o for o in outs if not o[2]]
                    if not live:
                        return confirmed, done, True
                    confirmed = all(o[0] for o in live)
                    done = any(o[1] for o in live)
                    continue
                if s.kind in ("loop", "foreach"):
                    c1, d1, _ = run(s.body, (confirmed, done))
                    c2, d2, _ = run(s.body, (c1, d1))
                    confirmed, done = confirmed and c2, done or d2
                    continue
                if s.kind in ("return", "end"):
                    return confirmed, done, True
                if self.writes_of(s, callees):
                    spec = self.cat.integrations.get(s.integration or "") if s.kind == "action" else None
                    if done:
                        nonlocal_fail("C803", s.line, "escrita depois de uma ação irreversível no mesmo caminho")
                    if spec is not None and spec.irreversivel:
                        if not confirmed:
                            nonlocal_fail("C802", s.line, f"ação irreversível sem confirmação antes, em algum caminho: {spec.name}")
                        done = True
                    confirmed = False
            return confirmed, done, False

        failures: list[tuple[str, int, str]] = []

        def nonlocal_fail(code: str, line: int, msg: str) -> None:
            failures.append((code, line, msg))

        run(bp.body, (False, False))
        seen = set()
        for code, line, msg in failures:
            if (code, line) in seen:
                continue
            seen.add((code, line))
            ok = False
            self.err(code, line, msg, hints=[
                "Uma ação irreversível vem depois de confirmar com solicitante (ou de uma alçada), sem outra escrita no meio,"
                " e é a última escrita do caminho."], finding=True)
        return ok

    # =====================================================================================
    # 3.11 +R
    # =====================================================================================
    def reachable(self, bp: Blueprint) -> bool:
        ok = True
        # liveness: every value written by a pure step is read later, returned or collected
        read: set[str] = set(bp.outputs) | set(bp.optional_outputs)
        for inv in bp.invariants:
            read |= set(inv.get("reads", []))
        for s in walk(bp.body):
            read |= set(s.reads)
            for b in s.branches:
                read |= set(b.reads)
            if s.kind == "return":
                read |= set(s.fields)
            if s.kind == "foreach" and s.collect:
                read.add(s.collect)
            for h in (s.on_exhausted, s.on_timeout, s.on_rejected):
                if h is not None and h.kind == "continue_with":
                    pass
        for s in walk(bp.body):
            if s.kind == "action" and s.op in ("compute", "assign"):
                unused = [w for w in s.writes if w not in read]
                for w in unused:
                    ok = False
                    self.err("C901", s.line, f"valor calculado e nunca usado: \"{w}\"", w,
                             ["Retire o passo, ou use o valor numa condição, num passo seguinte ou nas saídas."], finding=True)
        # reachability: constant facts along each path decide some conditions
        def walk_block(steps: list[Step], facts: dict[str, Any]) -> None:
            nonlocal ok
            facts = dict(facts)
            for s in steps:
                if s.kind == "if":
                    decided_true = False
                    neg: list[dict[str, Any]] = []
                    for b in s.branches:
                        if decided_true:
                            ok = False
                            self.err("C902", s.line, "braço inalcançável: um braço anterior sempre vale", "",
                                     ["Retire o braço, ou revise as condições anteriores."], finding=True)
                            continue
                        local = dict(facts)
                        for n in neg:
                            local.update(n)
                        if b.when == "otherwise":
                            walk_block(b.body, local)
                            continue
                        verdict = _decide(b.when, local)
                        if verdict is False:
                            ok = False
                            self.err("C902", s.line, f"braço inalcançável: \"{b.when}\" nunca vale neste caminho", b.when,
                                     ["Revise a condição com o que já se sabe neste ponto."], finding=True)
                            continue
                        if verdict is True:
                            decided_true = True
                        walk_block(b.body, {**local, **_facts_of(b.when, True)})
                        neg.append(_facts_of(b.when, False))
                    for w in _writes_deep(s):
                        facts.pop(w, None)
                elif s.kind == "switch":
                    known = facts.get(s.by or "")
                    for b in s.branches:
                        if b.when == "otherwise":
                            if known is not None and known[0] == "eq" and any(
                                    _lit(v) == known[1] for bb in s.branches if bb.when != "otherwise" for v in bb.when):
                                ok = False
                                self.err("C902", s.line, f"o caso outro é inalcançável: {s.by} vale {known[1]!r}", "",
                                         finding=True)
                            else:
                                walk_block(b.body, facts)
                            continue
                        if known is not None and known[0] == "eq" and all(_lit(v) != known[1] for v in b.when):
                            ok = False
                            self.err("C902", s.line, f"caso inalcançável: {', '.join(b.when)} (o valor é {known[1]!r})",
                                     b.when[0], ["Retire o caso, ou revise de onde vem o valor."], finding=True)
                            continue
                        walk_block(b.body, {**facts, s.by or "": ("eq", _lit(b.when[0]))} if len(b.when) == 1 else facts)
                    for w in _writes_deep(s):
                        facts.pop(w, None)
                elif s.kind in ("loop", "foreach"):
                    walk_block(s.body, facts)
                    for w in _writes_deep(s):
                        facts.pop(w, None)
                else:
                    for w in s.writes:
                        facts.pop(w, None)
                        for k in [k for k in facts if k.startswith(w + ".")]:
                            facts.pop(k, None)
                    if s.kind == "action" and s.op == "assign" and s.expr is not None:
                        try:
                            node = ex.parse(s.expr)
                        except ex.ExpressionError:
                            node = None
                        if isinstance(node, ex.Lit):
                            facts[s.writes[0]] = ("eq", node.value)
                        elif isinstance(node, ex.Path) and len(node.parts) == 1 and node.root not in self.vocab.fields:
                            facts[s.writes[0]] = ("eq", node.root)

        walk_block(bp.body, {})
        return ok

    # =====================================================================================
    # 3.14 Signature
    # =====================================================================================
    def ai_level(self, bp: Blueprint, callees: Callees) -> Any:
        order = [0, 1, 2, "3L", "3E"]
        level = 0
        for s in walk(bp.body):
            lv: Any = 0
            if s.kind == "action" and s.effect == "model" or s.kind in ("interpret", "assess"):
                lv = 1
            elif s.kind == "plan":
                if all(self.is_aop_ref(c) for c in s.capabilities):
                    lv = 2
                elif any(self.cat.integrations.get(c) and self.cat.integrations[c].writes for c in s.capabilities):
                    lv = "3E"
                else:
                    lv = "3L"
            elif s.kind == "diagnose":
                lv = "3L"
            elif s.kind == "call":
                callee = callees.get((s.aop or "", s.version or 0, s.compatible))
                if callee:
                    lv = callee.signature.get("ai_level", 0)
            if order.index(lv) > order.index(level):
                level = lv
        return level

    @staticmethod
    def is_aop_ref(text: str) -> bool:
        from aopkb.core.ids import REF_RE
        return bool(REF_RE.match(text))

    def emergent_ai_level(self, bp: Blueprint) -> Any:
        if not bp.agency.get("emergent"):
            return None
        caps = bp.agency.get("capabilities", [])
        if caps and all(self.is_aop_ref(c) for c in caps):
            return 2
        if any(self.cat.integrations.get(c) and self.cat.integrations[c].writes for c in caps):
            return "3E"
        return "3L"


# =====================================================================================
# 3.12 Compatibility
# =====================================================================================


def compatibility(new: Blueprint, old: Blueprint, vocab: Vocabulary) -> tuple[bool, list[str]]:
    """Whether `new` may replace `old` for compatible callers, and why not."""
    why: list[str] = []
    if not set(new.inputs) <= set(old.inputs):
        why.append(f"entradas novas: {', '.join(sorted(set(new.inputs) - set(old.inputs)))}")
    if not set(old.outputs) <= set(new.outputs):
        why.append(f"saídas obrigatórias que deixaram de existir: {', '.join(sorted(set(old.outputs) - set(new.outputs)))}")
    if not set(old.optional_outputs) <= set(new.optional_outputs) | set(new.outputs):
        why.append("saídas condicionais removidas")
    extra_outcomes = set(new.outcomes) - set(old.outcomes)
    if extra_outcomes:
        why.append(f"desfechos novos: {', '.join(sorted(extra_outcomes))}")
    if set(new.resource_names) != set(old.resource_names):
        why.append("recursos diferentes")

    def secs(b: Blueprint, k: str) -> float:
        v = b.limits_computed.get(k, "0s")
        return to_seconds(v) if isinstance(v, str) else float(v)

    for k in ("machine_time", "human_wait"):
        if secs(new, k) > secs(old, k):
            why.append(f"limite calculado maior: {k}")
    if int(new.limits_computed.get("model_calls", 0)) > int(old.limits_computed.get("model_calls", 0)):
        why.append("mais chamadas de modelo no pior caso")
    return (not why), why


def walk_calls(bp: Blueprint, get: Callable[[str, int], Blueprint | None]) -> list[Blueprint]:
    out, seen = [], set()

    def go(b: Blueprint) -> None:
        for c in b.calls:
            key = (c["aop"], c["version"])
            if key in seen:
                continue
            seen.add(key)
            callee = get(c["aop"], c["version"])
            if callee is not None:
                out.append(callee)
                go(callee)

    go(bp)
    return out


__all__ = ["BlueprintSource", "CompileResult", "Compiler", "PlanContext", "compatibility", "compile_blueprint",
           "compile_text", "domain_of"]


# =====================================================================================
# +R and near-copy helpers
# =====================================================================================


def _definition(bp: Blueprint) -> str:
    body = print_text(bp)[0].split("passos:", 1)[-1]
    return " ".join([bp.name, bp.description, " ".join(bp.inputs), " ".join(bp.outputs), body])


def _tokens(text: str) -> list[str]:
    import re
    return re.findall(r"[a-záéíóúâêôãõç_0-9]+", text.lower())


def _tfidf(docs: list[str]) -> list[dict[str, float]]:
    toks = [_tokens(d) for d in docs]
    df: dict[str, int] = {}
    for t in toks:
        for w in set(t):
            df[w] = df.get(w, 0) + 1
    n = len(docs)
    out = []
    for t in toks:
        tf: dict[str, int] = {}
        for w in t:
            tf[w] = tf.get(w, 0) + 1
        out.append({w: c * (math.log((1 + n) / (1 + df[w])) + 1) for w, c in tf.items()})
    return out


def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
    num = sum(v * b.get(k, 0.0) for k, v in a.items())
    den = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return num / den if den else 0.0


def _lit(text: str) -> Any:
    try:
        return ex.literal_value(text)
    except ex.ExpressionError:
        return text


def _writes_deep(s: Step) -> set[str]:
    out = set(s.writes)
    for x in walk(s.body):
        out |= set(x.writes)
    for b in s.branches:
        for x in walk(b.body):
            out |= set(x.writes)
    return out


def _facts_of(text: str, truth: bool) -> dict[str, Any]:
    """Facts that hold when a condition is true (or false), for simple conditions."""
    try:
        node = ex.parse(text)
    except ex.ExpressionError:
        return {}
    if isinstance(node, ex.Not):
        return _facts_of(ex.to_text(node.arg), not truth)
    if isinstance(node, ex.Path):
        return {node.text: ("eq", truth)}
    if isinstance(node, ex.Cmp) and node.op in ("==", "!=") and isinstance(node.left, ex.Path):
        value = node.right.value if isinstance(node.right, ex.Lit) else (
            node.right.root if isinstance(node.right, ex.Path) and len(node.right.parts) == 1 else None)
        if value is None:
            return {}
        positive = (node.op == "==") == truth
        return {node.left.text: ("eq", value)} if positive else {node.left.text: ("ne", value)}
    if isinstance(node, ex.BoolOp) and node.op == "e" and truth:
        out: dict[str, Any] = {}
        for a in node.args:
            out.update(_facts_of(ex.to_text(a), True))
        return out
    return {}


def _decide(text: str, facts: dict[str, Any]) -> bool | None:
    """True or False when the facts decide the condition; None when unknown."""
    try:
        node = ex.parse(text)
    except ex.ExpressionError:
        return None

    def d(n: ex.Node) -> bool | None:
        if isinstance(n, ex.Not):
            v = d(n.arg)
            return None if v is None else not v
        if isinstance(n, ex.Lit) and isinstance(n.value, bool):
            return n.value
        if isinstance(n, ex.Path):
            f = facts.get(n.text)
            return f[1] if f and f[0] == "eq" and isinstance(f[1], bool) else None
        if isinstance(n, ex.BoolOp):
            vals = [d(a) for a in n.args]
            if n.op == "e":
                return False if False in vals else (True if all(v is True for v in vals) else None)
            return True if True in vals else (False if all(v is False for v in vals) else None)
        if isinstance(n, ex.Cmp) and n.op in ("==", "!=") and isinstance(n.left, ex.Path):
            f = facts.get(n.left.text)
            value = n.right.value if isinstance(n.right, ex.Lit) else (
                n.right.root if isinstance(n.right, ex.Path) and len(n.right.parts) == 1 else None)
            if f is None or value is None:
                return None
            if f[0] == "eq":
                same = f[1] == value
            elif f[1] == value:
                same = False
            else:
                return None
            return same if n.op == "==" else not same
        return None

    return d(node)
