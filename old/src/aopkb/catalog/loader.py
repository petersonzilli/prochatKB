"""Leitura e conferencia dos catalogos em YAML (docs/specs/integracoes.md, "Catalogos").

Atende INT-01 a INT-06: campos com tipo, significado e origem; integracoes com
contrato, efeito e recurso; guardrails nomeados; roteiros de navegacao.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aopkb.core.contracts import BASIC_TYPES, Contracts
from aopkb.core.errors import AopkbError, NotFoundError
from aopkb.core.records import DataMode


class CatalogError(AopkbError):
    """Catalogo ausente, fora do formato ou inconsistente."""


class _Spec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EntrySpec(_Spec):
    """Como entrar em um site que exige conta: o segredo da estacao e os rotulos da pagina de entrada (D-55)."""

    segredo: str
    pagina: str
    usuario: str
    senha: str
    enviar: str


class ResourceSpec(_Spec):
    descricao: str = ""
    ao_vivo: str | None = None
    controlado: str | None = None
    entrada: EntrySpec | None = None


class AgentLimits(_Spec):
    """Teto da camada de agente em um roteiro. `max_acoes: 0` desliga a camada."""

    max_acoes: int = Field(default=5, ge=0, le=20)
    prazo: str = "2min"


class ScriptSpec(_Spec):
    """Roteiro de navegacao: como executar uma acao de negocio em um site (INT-38)."""

    roteiro: str
    recurso: str
    dominios_permitidos: list[str] = Field(min_length=1)
    entradas: dict[str, str] = {}
    saidas: dict[str, str] = {}
    etapas: list[dict[str, Any]] = Field(min_length=1)
    objetivo: str = ""
    agente: AgentLimits = AgentLimits()


KNOWN_AGENTS = ("devin", "claude", "codex", "pi")


class AgentsSpec(_Spec):
    """Qual agente de linha de comando atende os nos de modelo da estacao (D-70)."""

    padrao: str = "devin"
    por_integracao: dict[str, str] = {}
    modelos: dict[str, str] = {}

    def agent_for(self, integration: str) -> str:
        return self.por_integracao.get(integration, self.padrao)


class Catalog(_Spec):
    contracts: Contracts
    resources: dict[str, ResourceSpec] = {}
    scripts: dict[str, ScriptSpec] = {}
    domains: dict[str, Any] = {}
    agents: AgentsSpec = AgentsSpec()

    def script(self, name: str) -> ScriptSpec:
        try:
            return self.scripts[name]
        except KeyError:
            raise NotFoundError(f"roteiro fora do catalogo: {name}") from None

    def entry(self, resource: str) -> dict[str, str] | None:
        """A forma de entrar no site do recurso, se ele exigir conta."""
        spec = self.resources.get(resource)
        return spec.entrada.model_dump() if spec and spec.entrada else None

    def base_url(self, resource: str, mode: DataMode, controlled_url: str | None = None) -> str:
        """O endereco do recurso no modo de dados. So o endereco muda entre os modos."""
        spec = self.resources.get(resource)
        address = getattr(spec, mode, None) if spec else None
        if not address:
            raise CatalogError(f"o recurso `{resource}` nao tem endereco no modo `{mode}`")
        if "{controlado}" in address:
            if not controlled_url:
                raise CatalogError(f"o recurso `{resource}` precisa do endereco do modo controlado")
            address = address.replace("{controlado}", controlled_url.rstrip("/"))
        return address


def _read(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as error:
        raise CatalogError(f"{path}: YAML invalido: {error}") from error
    if not isinstance(data, dict):
        raise CatalogError(f"{path}: esperado um mapa")
    return data


def _details(error: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(p) for p in item['loc'])}: {item['msg']}" for item in error.errors())


def load_catalog(folder: Path) -> Catalog:
    """Le a pasta de catalogos. Nao confere a consistencia: use `problems`."""
    folder = Path(folder)
    campos = _read(folder / "campos.yaml")
    unknown = set(campos) - {"tipos", "campos"}
    if unknown:
        raise CatalogError(f"{folder / 'campos.yaml'}: chaves desconhecidas: {', '.join(sorted(unknown))}")
    scripts: dict[str, Any] = {}
    for path in sorted((folder / "roteiros").glob("*.yaml")):
        data = _read(path)
        name = data.get("roteiro")
        if name != path.stem:
            raise CatalogError(f"{path}: o arquivo declara o roteiro `{name}`")
        scripts[path.stem] = data
    try:
        return Catalog.model_validate(
            {
                "contracts": {
                    "types": campos.get("tipos") or {},
                    "fields": campos.get("campos") or {},
                    "integrations": _read(folder / "integracoes.yaml"),
                    "guardrails": _read(folder / "guardrails.yaml"),
                },
                "resources": _read(folder / "recursos.yaml"),
                "agents": _read(folder / "agentes.yaml"),
                "scripts": scripts,
                "domains": _read(folder / "dominios.yaml"),
            }
        )
    except ValidationError as error:
        raise CatalogError(f"{folder}: {_details(error)}") from error


_LIST_RE = re.compile(r"^Lista\[(.+)\]$")


def _type_problems(type_expr: str, types: dict[str, Any], where: str) -> list[str]:
    name = type_expr.strip().removesuffix("?")
    match = _LIST_RE.match(name)
    if match:
        return _type_problems(match[1], types, where)
    if name in BASIC_TYPES or name in types:
        return []
    return [f"{where}: tipo desconhecido `{type_expr}`"]


def problems(catalog: Catalog) -> list[str]:
    """Inconsistencias entre os catalogos. Lista vazia quando tudo confere."""
    contracts = catalog.contracts
    types = contracts.types
    found: list[str] = []
    for name, definition in types.items():
        if (definition.enum is None) == (definition.registro is None):
            found.append(f"tipo {name}: declare `enum` ou `registro`, e so um deles")
        for member, type_expr in (definition.registro or {}).items():
            found += _type_problems(type_expr, types, f"tipo {name}.{member}")
    for name, field in contracts.fields.items():
        found += _type_problems(field.tipo, types, f"campo {name}")
        if not field.significado or not field.origem:
            found.append(f"campo {name}: faltam `significado` ou `origem` (INT-02)")
    agents = catalog.agents
    for agent in {agents.padrao, *agents.por_integracao.values(), *agents.modelos}:
        if agent not in KNOWN_AGENTS:
            found.append(f"agentes: agente desconhecido `{agent}` (conhecidos: {', '.join(KNOWN_AGENTS)})")
    if "pi" in {agents.padrao, *agents.por_integracao.values()} and "pi" not in agents.modelos:
        found.append("agentes: o agente `pi` precisa de um modelo em `modelos`, no formato provedor/modelo")
    for name in agents.por_integracao:
        if name not in contracts.integrations or contracts.integrations[name].via != "modelo":
            found.append(f"agentes: `{name}` nao e uma integracao de modelo")
    for name, spec in contracts.integrations.items():
        for side, contract in (("entradas", spec.inputs), ("saidas", spec.outputs)):
            for key, type_expr in contract.items():
                found += _type_problems(type_expr, types, f"integracao {name}.{side}.{key}")
        if spec.via == "local":
            if spec.effect != "none" or spec.resource:
                found.append(f"integracao {name}: calculo local nao tem efeito nem recurso")
            continue
        if spec.effect == "none":
            found.append(f"integracao {name}: so `via: local` pode ter `efeito: none`")
        if not spec.resource:
            found.append(f"integracao {name}: falta o `recurso`")
        elif spec.resource not in catalog.resources:
            found.append(f"integracao {name}: recurso desconhecido `{spec.resource}`")
        if spec.via == "cua":
            if not spec.script:
                found.append(f"integracao {name}: `via: cua` exige `roteiro`")
            elif spec.script not in catalog.scripts:
                found.append(f"integracao {name}: roteiro desconhecido `{spec.script}`")
            else:
                script = catalog.scripts[spec.script]
                if script.recurso != spec.resource:
                    found.append(f"integracao {name}: o roteiro usa o recurso `{script.recurso}`")
                if script.entradas != spec.inputs or script.saidas != spec.outputs:
                    found.append(f"integracao {name}: o contrato difere do roteiro `{spec.script}`")
        elif spec.script:
            found.append(f"integracao {name}: so `via: cua` tem `roteiro`")
    for name, guardrail in contracts.guardrails.items():
        if guardrail.verifier:
            verifier = contracts.integrations.get(guardrail.verifier)
            if verifier is None or verifier.via != "local":
                found.append(f"guardrail {name}: verificador desconhecido `{guardrail.verifier}`")
    return found


def validate(catalog: Catalog) -> Catalog:
    found = problems(catalog)
    if found:
        raise CatalogError("catalogos inconsistentes:\n- " + "\n- ".join(found))
    return catalog
