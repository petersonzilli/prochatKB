"""Modelos do blueprint. Formato: docs/specs/blueprint.md.

Atende INT-07 a INT-12, INT-26 e INT-62 (cada passo guarda a linha do
portugues estruturado canonico que o originou).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .durations import Duration
from .ids import AOP_NAME_RE, STEP_ID_RE, AopRef

FORMAT_VERSION = 2

Effect = Literal["none", "api", "browser", "model", "file"]
Op = Literal["invoke", "compute", "assign"]
OUTCOME_CONCLUIDO = "concluido"
OTHERWISE = "otherwise"


class Model(BaseModel):
    """Base: imutavel e sem chaves desconhecidas."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


# --- Cabecalho ---------------------------------------------------------------


class Contract(Model):
    inputs: list[str] = []
    outputs: list[str] = []
    optional_outputs: list[str] = []
    outcomes: list[str] = [OUTCOME_CONCLUIDO]


class ScopeEntry(Model):
    """Um recurso ou guardrail, com a AOP que o exige (FNF-4, INT-23)."""

    name: str
    origin: str = Field(alias="from")

    @field_validator("origin")
    @classmethod
    def _origin_is_ref(cls, value: str) -> str:
        AopRef.parse(value)
        return value


class Scope(Model):
    resources: list[ScopeEntry] = []
    guardrails: list[ScopeEntry] = []

    def resource_names(self) -> frozenset[str]:
        return frozenset(entry.name for entry in self.resources)


class LimitSet(Model):
    machine_time: Duration | None = None
    human_wait: Duration | None = None
    model_calls: int | None = Field(default=None, ge=0)


class Limits(Model):
    declared: LimitSet = LimitSet()
    computed: LimitSet = LimitSet()


class Signature(Model):
    fnf: int = Field(ge=0, le=4)
    fnf3_search: Literal["exact_only"] = "exact_only"
    extensions: list[Literal["B", "O"]] = []
    ai_level: int = Field(ge=0, le=3)


class Source(Model):
    text_sha256: str
    compiler: str


# --- Tratamentos de esgotamento ----------------------------------------------


class EndWith(Model):
    end: str


class ContinueWith(Model):
    continue_with: dict[str, Any]


Treatment = Literal["pause"] | EndWith | ContinueWith


# --- Passos ------------------------------------------------------------------


class StepBase(Model):
    id: str
    line: int = Field(ge=1)
    comment: str | None = None
    reads: list[str] = []
    writes: list[str] = []

    @field_validator("id")
    @classmethod
    def _id_is_positional(cls, value: str) -> str:
        if not STEP_ID_RE.match(value):
            raise ValueError(f"id de passo invalido: {value!r} (exemplos: p1, p2.1.1)")
        return value


class ActionStep(StepBase):
    kind: Literal["action"] = "action"
    effect: Effect
    op: Op
    integration: str | None = None
    function: str | None = None
    args: dict[str, Any] = {}
    instruction: str | None = None
    postcondition: str | None = None
    adjustable_by: str | None = None
    attempts: int | None = Field(default=None, ge=1)
    timeout: Duration | None = None
    on_exhausted: Treatment | None = None

    @model_validator(mode="after")
    def _target_matches_op(self) -> ActionStep:
        expected = {"invoke": "integration", "compute": "function", "assign": None}[self.op]
        for key in ("integration", "function"):
            present = getattr(self, key) is not None
            if present != (key == expected):
                raise ValueError(
                    f"passo {self.id}: `op: {self.op}` exige " + (f"`{expected}` e nenhum outro alvo" if expected else "nenhum alvo")
                )
        if self.op != "invoke" and self.effect != "none":
            raise ValueError(f"passo {self.id}: so `op: invoke` tem efeito externo")
        return self


class Branch(Model):
    when: str
    reads: list[str] = []
    body: list[Step]


class IfStep(StepBase):
    kind: Literal["if"] = "if"
    branches: list[Branch] = Field(min_length=1)

    @model_validator(mode="after")
    def _otherwise_is_last(self) -> IfStep:
        for branch in self.branches[:-1]:
            if branch.when == OTHERWISE:
                raise ValueError(f"passo {self.id}: `otherwise` so pode ser o ultimo ramo")
        return self


class Case(Model):
    """Um caso de uma escolha: os valores que levam a ele, ou `otherwise` para o que nenhum caso cobre."""

    when: list[str] | Literal["otherwise"]
    comment: str | None = None
    body: list[Step]


class SwitchStep(StepBase):
    """Escolha por valor (`escolher conforme`). O caso `outro` e obrigatorio e e o ultimo (INT-12)."""

    kind: Literal["switch"] = "switch"
    by: str  # a expressao cujo valor escolhe o caso
    branches: list[Case] = Field(min_length=1)

    @model_validator(mode="after")
    def _cases(self) -> SwitchStep:
        values = [value for case in self.branches[:-1] for value in (case.when if case.when != OTHERWISE else [OTHERWISE])]
        if self.branches[-1].when != OTHERWISE or OTHERWISE in values:
            raise ValueError(f"passo {self.id}: o caso `otherwise` e obrigatorio e e o ultimo")
        if len(values) != len(set(values)):
            raise ValueError(f"passo {self.id}: valor repetido entre os casos")
        return self

    @staticmethod
    def result_of(case: Case) -> str | None:
        """O valor que um caso atribui logo de inicio, como `rota = perfil_basico`. E o que o aprendizado compara com a decisao de um caso."""
        first = case.body[0] if case.body else None
        return str(first.args["value"]) if isinstance(first, ActionStep) and first.op == "assign" else None

    def case_of(self, key: str) -> tuple[int | None, Case]:
        """O caso de um valor e a posicao dele, a partir de 1. `None` quando o valor cai em `otherwise`."""
        for position, case in enumerate(self.branches[:-1], start=1):
            if key in case.when:
                return position, case
        return None, self.branches[-1]


class LoopStep(StepBase):
    kind: Literal["loop"] = "loop"
    until: str
    max_iterations: int = Field(ge=1)
    on_exhausted: Treatment
    body: list[Step]


class ForeachStep(StepBase):
    kind: Literal["foreach"] = "foreach"
    item: str
    source: str
    max_items: int = Field(ge=1)
    parallel: int | None = Field(default=None, ge=1)
    collect: str
    body: list[Step]


class InterruptStep(StepBase):
    kind: Literal["interrupt"] = "interrupt"
    role: str
    question: str
    show: list[str] = []
    fields: list[str] = Field(min_length=1)
    alcada: str
    timeout: Duration
    on_timeout: Treatment


class CheckpointStep(StepBase):
    kind: Literal["checkpoint"] = "checkpoint"
    name: str


class CallStep(StepBase):
    kind: Literal["call"] = "call"
    aop: str
    version: int = Field(ge=1)
    args: dict[str, Any] = {}

    @property
    def ref(self) -> AopRef:
        return AopRef(self.aop, self.version)


class ReturnStep(StepBase):
    kind: Literal["return"] = "return"
    fields: list[str] = []


class EndStep(StepBase):
    kind: Literal["end"] = "end"
    outcome: str


Step = Annotated[
    ActionStep | IfStep | SwitchStep | LoopStep | ForeachStep | InterruptStep | CheckpointStep | CallStep | ReturnStep | EndStep,
    Field(discriminator="kind"),
]

for _model in (Branch, IfStep, Case, SwitchStep, LoopStep, ForeachStep):
    _model.model_rebuild()


def children(step: StepBase) -> list[list[Any]]:
    """Os blocos de um passo composto, em ordem."""
    if isinstance(step, IfStep | SwitchStep):
        return [branch.body for branch in step.branches]
    if isinstance(step, LoopStep | ForeachStep):
        return [step.body]
    return []


_EFFECT_KIND = {"api": "api", "browser": "navegador", "model": "modelo", "file": "arquivo"}
# Os tipos de passo que quem acompanha ou audita escolhe ver em detalhe ou de passagem (D-78).
STEP_KINDS = ("api", "navegador", "modelo", "arquivo", "calculo", "pergunta", "chamada", "decisao", "laco", "controle")


def step_kind(step: StepBase) -> str:
    """O tipo de um passo, em uma palavra: o efeito de uma acao, ou o que o passo faz."""
    if isinstance(step, ActionStep):
        return _EFFECT_KIND.get(step.effect, "calculo") if step.op == "invoke" else "calculo"
    if isinstance(step, InterruptStep):
        return "pergunta"
    if isinstance(step, CallStep):
        return "chamada"
    if isinstance(step, IfStep | SwitchStep):
        return "decisao"
    if isinstance(step, LoopStep | ForeachStep):
        return "laco"
    return "controle"


def walk(body: list[Any]) -> Iterator[Any]:
    """Todos os passos de um corpo, em ordem de texto."""
    for step in body:
        yield step
        for block in children(step):
            yield from walk(block)


# --- Blueprint ---------------------------------------------------------------


class Blueprint(Model):
    blueprint: int = FORMAT_VERSION
    aop: str
    version: int = Field(ge=1)
    name: str
    description: str = ""
    comments: dict[str, str] = {}
    contract: Contract
    scope: Scope = Scope()
    alcadas: dict[str, list[str]] = {}
    limits: Limits = Limits()
    calls: list[str] = []
    signature: Signature
    source: Source
    body: list[Step]

    @field_validator("blueprint")
    @classmethod
    def _known_format(cls, value: int) -> int:
        if value != FORMAT_VERSION:
            raise ValueError(f"versao de formato desconhecida: {value} (conhecida: {FORMAT_VERSION})")
        return value

    @field_validator("aop")
    @classmethod
    def _aop_name(cls, value: str) -> str:
        if not AOP_NAME_RE.match(value):
            raise ValueError(f"identificador de AOP invalido: {value!r}")
        return value

    @field_validator("calls")
    @classmethod
    def _calls_are_refs(cls, value: list[str]) -> list[str]:
        for item in value:
            AopRef.parse(item)
        return value

    @model_validator(mode="after")
    def _internal_references(self) -> Blueprint:
        """Coerencia interna do arquivo. As formas normais sao do compilador."""
        seen: set[str] = set()
        for step in self.steps():
            if step.id in seen:
                raise ValueError(f"id de passo repetido: {step.id}")
            seen.add(step.id)
            if isinstance(step, ActionStep):
                if step.adjustable_by is not None and step.adjustable_by not in self.alcadas:
                    raise ValueError(f"passo {step.id}: alcada desconhecida `{step.adjustable_by}`")
            elif isinstance(step, InterruptStep):
                if step.alcada not in self.alcadas:
                    raise ValueError(f"passo {step.id}: alcada desconhecida `{step.alcada}`")
            elif isinstance(step, CallStep) and str(step.ref) not in self.calls:
                raise ValueError(f"passo {step.id}: chamada a `{step.ref}` fora de `calls`")
            elif isinstance(step, EndStep) and step.outcome not in self.contract.outcomes:
                raise ValueError(f"passo {step.id}: desfecho nao declarado `{step.outcome}`")
        return self

    @property
    def ref(self) -> AopRef:
        return AopRef(self.aop, self.version)

    def steps(self) -> Iterator[Any]:
        return walk(self.body)

    def step(self, step_id: str) -> Any:
        for step in self.steps():
            if step.id == step_id:
                return step
        raise KeyError(step_id)
