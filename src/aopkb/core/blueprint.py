"""The blueprint: the compiled plan the executor follows (spec blueprint.md).

The same models carry a parsed draft (computed keys empty) and a compiled
blueprint. YAML is written with keys in a fixed order, one per line.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import yaml

from .durations import is_duration
from .errors import ContractError

FORMAT = 1
KINDS = (
    "action", "interpret", "assess", "plan", "diagnose", "if", "switch", "loop", "foreach",
    "interrupt", "confirm", "checkpoint", "call", "return", "end",
)
CONTROL_KINDS = ("return", "end", "checkpoint")
OUTCOME_CLASSES = ("sucesso", "recusa", "encaminhado")
EXTERNAL_EFFECTS = ("api", "browser", "desktop", "file", "model", "retrieve", "interpret", "assess", "plan", "diagnose")


@dataclass
class Handling:
    """`pause`, `end: <outcome>` or `continue_with: {field: literal}`."""

    kind: str  # pause | end | continue_with
    outcome: str | None = None
    values: dict[str, str] = field(default_factory=dict)

    def to_obj(self) -> Any:
        if self.kind == "pause":
            return "pause"
        if self.kind == "end":
            return _Flow({"end": self.outcome})
        return _Flow({"continue_with": _Flow(dict(self.values))})

    @staticmethod
    def from_obj(obj: Any) -> Handling:
        if obj == "pause":
            return Handling("pause")
        if isinstance(obj, dict) and "end" in obj:
            return Handling("end", outcome=str(obj["end"]))
        if isinstance(obj, dict) and "continue_with" in obj:
            return Handling("continue_with", values={k: _lit_text(v) for k, v in obj["continue_with"].items()})
        raise ContractError(f"tratamento inválido: {obj!r}")


def _lit_text(v: Any) -> str:
    if isinstance(v, bool):
        return "verdadeiro" if v else "falso"
    return str(v)


@dataclass
class Branch:
    when: Any  # if: expression text or "otherwise"; switch: list of value texts or "otherwise"
    body: list[Step] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)
    comment: str | None = None


@dataclass
class Step:
    id: str = ""
    line: int = 0
    kind: str = ""
    comment: str | None = None
    # actions
    effect: str | None = None
    op: str | None = None
    integration: str | None = None
    function: str | None = None
    expr: str | None = None
    subject: str | None = None
    args: dict[str, str] = field(default_factory=dict)
    instruction: str | None = None
    precondition: str | None = None
    postcondition: str | None = None
    adjustable_by: str | None = None
    attempts: int | None = None
    timeout: str | None = None
    on_exhausted: Handling | None = None
    # agentic nodes
    objective: str | None = None
    output_type: str | None = None
    criteria: str | None = None
    decisions: list[str] = field(default_factory=list)
    returns: list[str] = field(default_factory=list)
    capabilities: list[str] = field(default_factory=list)
    authorization: str | None = None
    plan_limits: dict[str, Any] = field(default_factory=dict)
    on_rejected: Handling | None = None
    on_timeout: Handling | None = None
    sources: list[str] = field(default_factory=list)
    budget: dict[str, Any] = field(default_factory=dict)
    # control
    by: str | None = None
    branches: list[Branch] = field(default_factory=list)
    until: str | None = None
    max_iterations: int | None = None
    item: str | None = None
    source: str | None = None
    max_items: int | None = None
    parallel: int | None = None
    collect: str | None = None
    body: list[Step] = field(default_factory=list)
    # people
    to: str | None = None
    question: str | None = None
    show: list[str] = field(default_factory=list)
    fields: list[str] = field(default_factory=list)
    choose_from: str | None = None
    alcada: str | None = None
    authenticate: bool = False
    name: str | None = None
    # calls and ends
    aop: str | None = None
    version: int | None = None
    compatible: bool = False
    outcome: str | None = None
    # computed
    reads: list[str] = field(default_factory=list)
    writes: list[str] = field(default_factory=list)
    requested_parallel: int | None = None  # what the text asked; `parallel` only when proven


@dataclass
class Blueprint:
    aop: str
    version: int
    name: str
    description: str
    shared: bool = False
    channels: list[str] = field(default_factory=list)  # as written; none means processo
    inputs: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    optional_outputs: list[str] = field(default_factory=list)
    outcomes: dict[str, str] = field(default_factory=lambda: {"concluido": "sucesso"})
    resources: list[dict[str, str]] = field(default_factory=list)
    guardrails: list[dict[str, str]] = field(default_factory=list)
    alcadas: dict[str, dict[str, Any]] = field(default_factory=dict)
    invariants: list[dict[str, Any]] = field(default_factory=list)
    agency: dict[str, Any] = field(default_factory=lambda: {"emergent": False})
    limits_declared: dict[str, Any] = field(default_factory=dict)
    limits_computed: dict[str, Any] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)
    signature: dict[str, Any] = field(default_factory=dict)
    source: dict[str, Any] = field(default_factory=dict)
    instance: dict[str, Any] | None = None
    comments: dict[str, str] = field(default_factory=dict)
    body: list[Step] = field(default_factory=list)
    # set by the parser only: declared resource and guardrail names, in written order
    declared_resources: list[str] = field(default_factory=list)
    declared_guardrails: list[str] = field(default_factory=list)

    @property
    def ref(self) -> str:
        return f"{self.aop}.v{self.version}"

    @property
    def domain(self) -> str:
        return self.aop.split(".", 1)[0]

    def callable_from(self, domain: str) -> bool:
        return domain == self.domain or self.shared

    @property
    def effective_channels(self) -> list[str]:
        return self.channels or ["processo"]

    @property
    def resource_names(self) -> list[str]:
        return [r["name"] for r in self.resources]

    def step(self, step_id: str) -> Step:
        for s in walk(self.body):
            if s.id == step_id:
                return s
        raise KeyError(step_id)

    def find_line(self, line: int) -> Step | None:
        for s in walk(self.body):
            if s.line == line:
                return s
        return None


def walk(steps: list[Step]) -> Iterator[Step]:
    for s in steps:
        yield s
        for b in s.branches:
            yield from walk(b.body)
        yield from walk(s.body)


# --- YAML -------------------------------------------------------------------------


class _Flow(dict):  # type: ignore[type-arg]
    pass


class _FlowList(list):  # type: ignore[type-arg]
    pass


class _Dumper(yaml.SafeDumper):
    pass


def _repr_flow_dict(dumper: yaml.SafeDumper, data: dict[str, Any]) -> yaml.Node:
    return dumper.represent_mapping("tag:yaml.org,2002:map", data.items(), flow_style=True)


def _repr_flow_list(dumper: yaml.SafeDumper, data: list[Any]) -> yaml.Node:
    return dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=True)


def _repr_dict(dumper: yaml.SafeDumper, data: dict[str, Any]) -> yaml.Node:
    return dumper.represent_mapping("tag:yaml.org,2002:map", data.items(), flow_style=False)


def _repr_str(dumper: yaml.SafeDumper, data: str) -> yaml.Node:
    return dumper.represent_scalar("tag:yaml.org,2002:str", data)


_Dumper.add_representer(_Flow, _repr_flow_dict)
_Dumper.add_representer(_FlowList, _repr_flow_list)
_Dumper.add_representer(dict, _repr_dict)
_Dumper.add_representer(str, _repr_str)


def dump(data: Any) -> str:
    return yaml.dump(data, Dumper=_Dumper, allow_unicode=True, sort_keys=False, width=100000, default_flow_style=False)


_STEP_KEYS = {
    "action": ["effect", "op", "integration", "function", "expr", "args", "instruction", "precondition",
               "postcondition", "adjustable_by", "attempts", "timeout", "on_exhausted"],
    "interpret": ["effect", "integration", "subject", "objective", "output_type", "args", "postcondition",
                  "adjustable_by", "attempts", "timeout", "on_exhausted"],
    "assess": ["effect", "integration", "subject", "objective", "criteria", "decisions", "args", "adjustable_by",
               "attempts", "timeout", "on_exhausted"],
    "plan": ["effect", "integration", "objective", "args", "returns", "capabilities", "authorization",
             "plan_limits", "timeout", "on_rejected", "on_timeout"],
    "diagnose": ["effect", "integration", "subject", "objective", "args", "sources", "budget"],
    "if": ["branches"],
    "switch": ["by", "branches"],
    "loop": ["until", "max_iterations", "on_exhausted", "body"],
    "foreach": ["item", "source", "max_items", "requested_parallel", "parallel", "collect", "body"],
    "interrupt": ["to", "question", "show", "fields", "choose_from", "alcada", "timeout", "on_timeout"],
    "confirm": ["show", "authenticate", "timeout", "on_timeout", "on_rejected"],
    "checkpoint": ["name"],
    "call": ["aop", "version", "compatible", "args"],
    "return": ["fields"],
    "end": ["outcome"],
}


def _step_obj(s: Step) -> dict[str, Any]:
    out: dict[str, Any] = {"id": s.id, "line": s.line, "kind": s.kind}
    if s.comment:
        out["comment"] = s.comment
    for key in _STEP_KEYS[s.kind]:
        v = getattr(s, key)
        if v is None or v == [] or v == {} or (v is False and key not in ("compatible",)):
            if not (key == "compatible" and s.kind == "call"):
                continue
        if key == "requested_parallel" and v == s.parallel:
            continue
        if isinstance(v, Handling):
            out[key] = v.to_obj()
        elif key == "branches":
            out[key] = [_branch_obj(b, s.kind) for b in v]
        elif key == "body":
            out[key] = [_step_obj(x) for x in v]
        elif isinstance(v, dict):
            out[key] = _Flow(v)
        elif isinstance(v, list):
            out[key] = _FlowList(v)
        else:
            out[key] = v
    if s.reads and s.kind not in ("if",):
        out["reads"] = _FlowList(s.reads)
    if s.writes:
        out["writes"] = _FlowList(s.writes)
    return out


def _branch_obj(b: Branch, kind: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    out["when"] = _FlowList(b.when) if isinstance(b.when, list) else b.when
    if b.comment:
        out["comment"] = b.comment
    if b.reads:
        out["reads"] = _FlowList(b.reads)
    out["body"] = [_step_obj(x) for x in b.body]
    return out


def to_obj(bp: Blueprint) -> dict[str, Any]:
    out: dict[str, Any] = {
        "blueprint": FORMAT,
        "aop": bp.aop,
        "version": bp.version,
        "name": bp.name,
        "description": bp.description,
        "shared": bp.shared,
        "channels": _FlowList(bp.channels),
        "contract": {
            "inputs": _FlowList(bp.inputs),
            "outputs": _FlowList(bp.outputs),
            "optional_outputs": _FlowList(bp.optional_outputs),
            "outcomes": _Flow(bp.outcomes),
        },
        "scope": {
            "resources": [_Flow(r) for r in bp.resources],
            "guardrails": [_Flow(g) for g in bp.guardrails],
        },
        "alcadas": {k: _Flow({"roles": _FlowList(v["roles"]), "mode": v["mode"]}) for k, v in bp.alcadas.items()}
        or _Flow({}),
        "invariants": [_Flow({"name": i["name"], "expr": i["expr"], "reads": _FlowList(i.get("reads", []))})
                       for i in bp.invariants],
        "agency": _agency_obj(bp.agency),
        "limits": {"declared": _Flow(bp.limits_declared), "computed": _Flow(bp.limits_computed)},
        "calls": [_Flow(c) for c in bp.calls],
        "signature": _signature_obj(bp.signature),
        "source": dict(bp.source),
    }
    if bp.instance:
        out["instance"] = _Flow(bp.instance) if all(not isinstance(v, dict) for v in bp.instance.values()) else bp.instance
    if bp.comments:
        out["comments"] = dict(bp.comments)
    out["body"] = [_step_obj(s) for s in bp.body]
    return out


def _agency_obj(a: dict[str, Any]) -> Any:
    if not a.get("emergent"):
        return _Flow({"emergent": False})
    return {
        "emergent": True,
        "capabilities": _FlowList(a.get("capabilities", [])),
        "authorization": a.get("authorization"),
        "investigation": _Flow(a.get("investigation", {})),
    }


def _signature_obj(sig: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in ("fnf", "fnf3_search", "extensions", "ai_level", "emergent_ai_level", "proven_conditions"):
        if key in sig:
            v = sig[key]
            out[key] = _FlowList(v) if isinstance(v, list) else v
    return out


def to_yaml(bp: Blueprint) -> str:
    return dump(to_obj(bp))


def revision_id(yaml_text: str) -> str:
    return hashlib.sha256(yaml_text.encode("utf-8")).hexdigest()


# --- reading -------------------------------------------------------------------------

_TOP = ("blueprint", "aop", "version", "name", "description", "shared", "channels", "contract", "scope", "alcadas",
        "invariants", "agency", "limits", "calls", "signature", "source", "instance", "comments", "body")


def from_yaml(text: str) -> Blueprint:
    data = yaml.safe_load(text)
    return from_obj(data)


def from_obj(data: dict[str, Any]) -> Blueprint:
    if not isinstance(data, dict):
        raise ContractError("blueprint inválido: não é um mapa")
    if data.get("blueprint") != FORMAT:
        raise ContractError(f"formato de blueprint desconhecido: {data.get('blueprint')!r}")
    unknown = set(data) - set(_TOP)
    if unknown:
        raise ContractError(f"chaves desconhecidas no blueprint: {sorted(unknown)}")
    c = data.get("contract") or {}
    sc = data.get("scope") or {}
    lim = data.get("limits") or {}
    bp = Blueprint(
        aop=data["aop"],
        version=int(data["version"]),
        name=data["name"],
        description=data["description"],
        shared=bool(data.get("shared", False)),
        channels=list(data.get("channels") or []),
        inputs=list(c.get("inputs") or []),
        outputs=list(c.get("outputs") or []),
        optional_outputs=list(c.get("optional_outputs") or []),
        outcomes=dict(c.get("outcomes") or {"concluido": "sucesso"}),
        resources=[dict(r) for r in sc.get("resources") or []],
        guardrails=[dict(g) for g in sc.get("guardrails") or []],
        alcadas={k: {"roles": list(v["roles"]), "mode": v["mode"]} for k, v in (data.get("alcadas") or {}).items()},
        invariants=[{"name": i["name"], "expr": i["expr"], "reads": list(i.get("reads") or [])}
                    for i in data.get("invariants") or []],
        agency=dict(data.get("agency") or {"emergent": False}),
        limits_declared=dict(lim.get("declared") or {}),
        limits_computed=dict(lim.get("computed") or {}),
        calls=[dict(x) for x in data.get("calls") or []],
        signature=dict(data.get("signature") or {}),
        source=dict(data.get("source") or {}),
        instance=data.get("instance"),
        comments=dict(data.get("comments") or {}),
        body=[_step_from(s) for s in data.get("body") or []],
    )
    validate_read(bp)
    return bp


def _step_from(d: dict[str, Any]) -> Step:
    kind = d.get("kind")
    if kind not in KINDS:
        raise ContractError(f"tipo de passo desconhecido: {kind!r}")
    allowed = {"id", "line", "kind", "comment", "reads", "writes", *_STEP_KEYS[kind]}
    unknown = set(d) - allowed
    if unknown:
        raise ContractError(f"passo {d.get('id')}: chaves desconhecidas {sorted(unknown)}")
    s = Step(id=str(d["id"]), line=int(d.get("line", 0)), kind=kind, comment=d.get("comment"))
    for key in _STEP_KEYS[kind]:
        if key not in d:
            continue
        v = d[key]
        if key in ("on_exhausted", "on_rejected", "on_timeout"):
            setattr(s, key, Handling.from_obj(v))
        elif key == "branches":
            s.branches = [Branch(when=b["when"], body=[_step_from(x) for x in b.get("body") or []],
                                 reads=list(b.get("reads") or []), comment=b.get("comment")) for b in v]
        elif key == "body":
            s.body = [_step_from(x) for x in v]
        elif key == "args":
            s.args = {str(k): _lit_text(x) for k, x in (v or {}).items()}
        else:
            setattr(s, key, v)
    if kind == "foreach" and s.requested_parallel is None:
        s.requested_parallel = s.parallel
    s.reads = list(d.get("reads") or [])
    s.writes = list(d.get("writes") or [])
    return s


def validate_read(bp: Blueprint) -> None:
    """Internal coherence only (blueprint §6)."""
    seen: set[str] = set()
    declared_outcomes = set(bp.outcomes)
    for s in walk(bp.body):
        if not s.id or s.id in seen:
            raise ContractError(f"{bp.ref}: id de passo repetido ou vazio: {s.id!r}")
        seen.add(s.id)
        if s.kind == "action":
            if s.op not in ("invoke", "retrieve", "compute", "assign"):
                raise ContractError(f"{bp.ref} {s.id}: op inválida {s.op!r}")
            if s.op in ("invoke", "retrieve") and not s.integration:
                raise ContractError(f"{bp.ref} {s.id}: ação externa sem integração")
            if s.op == "compute" and not s.function:
                raise ContractError(f"{bp.ref} {s.id}: cálculo sem função")
            if s.effect in EXTERNAL_EFFECTS and s.op not in ("invoke", "retrieve"):
                raise ContractError(f"{bp.ref} {s.id}: efeito externo fora de invoke/retrieve")
        if s.kind == "switch":
            if not s.branches or s.branches[-1].when != "otherwise":
                raise ContractError(f"{bp.ref} {s.id}: escolha sem 'otherwise' final")
            values: list[str] = []
            for b in s.branches[:-1]:
                for v in b.when:
                    if v in values:
                        raise ContractError(f"{bp.ref} {s.id}: valor {v} em dois casos")
                    values.append(v)
        if s.kind == "end" and s.outcome not in declared_outcomes and s.outcome != "substituido":
            raise ContractError(f"{bp.ref} {s.id}: desfecho não declarado {s.outcome!r}")
        for lvl in (s.alcada, s.adjustable_by, s.authorization):
            if lvl and lvl not in bp.alcadas:
                raise ContractError(f"{bp.ref} {s.id}: alçada não declarada {lvl!r}")
        if s.kind == "call":
            if not any(c["aop"] == s.aop and c["version"] == s.version for c in bp.calls):
                raise ContractError(f"{bp.ref} {s.id}: chamada não declarada em calls")
        for key in ("timeout",):
            v = getattr(s, key)
            if v and not is_duration(str(v)):
                raise ContractError(f"{bp.ref} {s.id}: duração fora do formato {v!r}")
    for key in ("machine_time", "human_wait"):
        v = bp.limits_declared.get(key)
        if v is not None and not is_duration(str(v)):
            raise ContractError(f"{bp.ref}: limite {key} fora do formato {v!r}")
