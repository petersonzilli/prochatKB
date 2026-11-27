"""Tipos de campo e contratos de integracao. Dados puros, sem entrada e saida.

O modulo `catalog` le os arquivos e monta um `Contracts`. O executor recebe o
`Contracts` pronto e valida entradas, saidas e respostas com ele (INT-28).
Formato dos catalogos: docs/specs/integracoes.md.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .blueprint import Effect
from .durations import Duration, to_seconds

BASIC_TYPES = ("Texto", "Inteiro", "Decimal", "Data", "DataHora", "Duracao", "Logico", "Cnpj", "Uf", "Qualquer")
_CNPJ_RE = re.compile(r"^\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}$")
_UF_RE = re.compile(r"^[A-Z]{2}$")
_LIST_RE = re.compile(r"^Lista\[(?P<item>.+)\]$")


class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class TypeDef(Spec):
    """Tipo composto: enumeracao ou registro."""

    enum: list[str] | None = None
    registro: dict[str, str] | None = None


class FieldDef(Spec):
    tipo: str
    significado: str = ""
    origem: str = ""


class IntegrationSpec(Spec):
    via: Literal["gateway", "cua", "modelo", "local"]
    effect: Effect = Field(alias="efeito")
    access: Literal["leitura", "escrita"] = Field(default="leitura", alias="acesso")
    resource: str | None = Field(default=None, alias="recurso")
    inputs: dict[str, str] = Field(default={}, alias="entradas")
    outputs: dict[str, str] = Field(default={}, alias="saidas")
    attempts: int = Field(default=1, ge=1, alias="tentativas")
    timeout: Duration = Field(default="30s", alias="prazo")
    concurrency: int = Field(default=1, ge=1, alias="concorrencia")
    uncertain_result: Literal["repetir", "conferir", "repetir_com_chave", "pedir_conferencia"] = Field(
        default="repetir", alias="resultado_incerto"
    )
    # Cada chamada grava um registro proprio: pode rodar em iteracoes paralelas (+O).
    independent_writes: bool = Field(default=False, alias="escrita_independente")
    script: str | None = Field(default=None, alias="roteiro")


class GuardrailSpec(Spec):
    description: str = Field(default="", alias="descricao")
    applies_to: Effect = Field(default="model", alias="aplica_a")
    verifier: str | None = Field(default=None, alias="verificador")


class Contracts(Spec):
    types: dict[str, TypeDef] = {}
    fields: dict[str, FieldDef] = {}
    integrations: dict[str, IntegrationSpec] = {}
    guardrails: dict[str, GuardrailSpec] = {}

    # --- consulta ---

    def integration(self, name: str) -> IntegrationSpec:
        try:
            return self.integrations[name]
        except KeyError:
            raise KeyError(f"integracao fora do catalogo: {name}") from None

    def field_type(self, name: str) -> str:
        try:
            return self.fields[name].tipo
        except KeyError:
            raise KeyError(f"campo fora do catalogo: {name}") from None

    # --- validacao ---

    def check(self, value: Any, type_expr: str, where: str = "valor") -> list[str]:
        """Erros de `value` contra o tipo. Lista vazia quando confere."""
        type_expr = type_expr.strip()
        if type_expr.endswith("?"):
            return [] if value is None else self.check(value, type_expr[:-1], where)
        if value is None:
            return [f"{where}: ausente (esperado {type_expr})"]
        match = _LIST_RE.match(type_expr)
        if match:
            if not isinstance(value, list):
                return [f"{where}: esperado {type_expr}"]
            errors: list[str] = []
            for index, item in enumerate(value):
                errors.extend(self.check(item, match["item"], f"{where}[{index}]"))
            return errors
        if type_expr in BASIC_TYPES:
            return [] if _basic_ok(value, type_expr) else [f"{where}: esperado {type_expr}, recebido {value!r}"]
        definition = self.types.get(type_expr)
        if definition is None:
            return [f"{where}: tipo fora do catalogo: {type_expr}"]
        if definition.enum is not None:
            if value in definition.enum:
                return []
            return [f"{where}: esperado um de {', '.join(definition.enum)}; recebido {value!r}"]
        if not isinstance(value, dict):
            return [f"{where}: esperado registro {type_expr}"]
        errors = []
        members = definition.registro or {}
        for key, member_type in members.items():
            errors.extend(self.check(value.get(key), member_type, f"{where}.{key}"))
        errors.extend(f"{where}.{key}: fora do tipo {type_expr}" for key in value if key not in members)
        return errors

    def check_field(self, name: str, value: Any) -> list[str]:
        if name not in self.fields:
            return [f"{name}: campo fora do catalogo"]
        return self.check(value, self.fields[name].tipo, name)

    def check_record(self, values: dict[str, Any], contract: dict[str, str], where: str) -> list[str]:
        """Confere um conjunto de valores contra `nome: tipo`, sem sobras."""
        errors: list[str] = []
        for key, type_expr in contract.items():
            errors.extend(self.check(values.get(key), type_expr, f"{where}.{key}"))
        errors.extend(f"{where}.{key}: fora do contrato" for key in values if key not in contract)
        return errors


def _basic_ok(value: Any, type_expr: str) -> bool:
    if type_expr == "Qualquer":
        return True
    if type_expr == "Logico":
        return isinstance(value, bool)
    if type_expr == "Inteiro":
        return isinstance(value, int) and not isinstance(value, bool)
    if type_expr == "Decimal":
        return isinstance(value, int | float) and not isinstance(value, bool)
    if not isinstance(value, str):
        return False
    try:
        if type_expr == "Data":
            date.fromisoformat(value)
        elif type_expr == "DataHora":
            datetime.fromisoformat(value)
        elif type_expr == "Duracao":
            to_seconds(value)
        elif type_expr == "Cnpj":
            return bool(_CNPJ_RE.match(value))
        elif type_expr == "Uf":
            return bool(_UF_RE.match(value))
    except ValueError:
        return False
    return True
