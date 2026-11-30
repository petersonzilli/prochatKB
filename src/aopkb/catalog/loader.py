"""Loads, validates and queries the catalogs (spec catalogs.md).

The catalogs live in `base/catalogos/<dominio>/` and `base/catalogos/comum/`.
A name is unique across all folders. Ownership of each file follows its kind.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from aopkb.core.contracts import WRITE_UNCERTAIN, Contracts, FunctionSpec, GuardrailSpec, IntegrationSpec
from aopkb.core.durations import is_duration
from aopkb.core.errors import AopkbError, ContractError
from aopkb.core.types import (
    BASIC,
    CLASSES,
    NORMALIZERS,
    FieldDef,
    Resolution,
    TypeDef,
    TypeRef,
    Vocabulary,
    parse_type,
)
from aopkb.core.types import validate as check_value

VIAS = ("gateway", "navegador", "modelo", "local", "skill", "conhecimento")
EFFECTS = ("none", "api", "browser", "desktop", "file", "model", "retrieve", "interpret", "assess", "plan", "diagnose")
RESOURCE_KINDS = ("sistema", "site", "arquivo", "modelo", "skills", "fonte", "processo")
SOURCE_KINDS = ("documentos", "catalogo", "casos", "respostas", "sql_leitura", "publico_oficial")
OWNER_BY_FILE = {
    "campos": "arquiteto", "fontes": "arquiteto", "funcoes": "arquiteto",
    "integracoes": "engenharia", "recursos": "engenharia", "roteiros": "engenharia",
    "guardrails": "politica", "supervisao": "politica",
}
DOMAIN_FILES = ("campos", "integracoes", "recursos", "guardrails", "funcoes", "fontes", "supervisao")
COMMON_FILES = ("campos", "recursos", "integracoes", "funcoes", "modelos", "dominios", "papeis")


class CatalogError(AopkbError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("Catálogo inconsistente:\n" + "\n".join(f"- {p}" for p in problems))
        self.problems = problems


@dataclass
class ResourceDef:
    name: str
    tipo: str
    descricao: str
    classes: list[str]
    domain: str
    ao_vivo: str | None = None
    controlado: str | None = None
    entrada: dict[str, str] | None = None
    shared: bool = False


AGENTS = ("codex", "devin")  # command-line agents with a known invocation (adapters/agents.py)


@dataclass
class ModelResource:
    """A model resource: the command-line agent that answers, an optional model, and the data classes it may receive."""

    name: str
    agente: str
    classes: list[str]
    modelo: str | None = None


@dataclass
class Catalog:
    contracts: Contracts
    resources: dict[str, ResourceDef] = field(default_factory=dict)
    sources: dict[str, dict[str, Any]] = field(default_factory=dict)
    models: dict[str, ModelResource] = field(default_factory=dict)
    model_by_integration: dict[str, str] = field(default_factory=dict)
    model_controlled: str = "deterministico"
    domains: dict[str, dict[str, Any]] = field(default_factory=dict)
    roles: dict[str, str] = field(default_factory=dict)
    scripts: dict[str, dict[str, Any]] = field(default_factory=dict)
    supervision: dict[str, dict[str, Any]] = field(default_factory=dict)
    owners: dict[str, tuple[str, str]] = field(default_factory=dict)  # "kind:name" -> (domain, file)
    root: Path | None = None

    @property
    def vocab(self) -> Vocabulary:
        return self.contracts.vocab

    @property
    def integrations(self) -> dict[str, IntegrationSpec]:
        return self.contracts.integrations

    def model_resource_for(self, integration: str) -> ModelResource | None:
        name = self.model_by_integration.get(integration, "modelo")
        return self.models.get(name)

    def item_domain(self, kind: str, name: str) -> str | None:
        owner = self.owners.get(f"{kind}:{name}")
        return owner[0] if owner else None

    def is_shared(self, kind: str, name: str) -> bool:
        dom = self.item_domain(kind, name)
        if dom in (None, "comum"):
            return True
        obj: Any = None
        if kind == "tipo":
            obj = self.vocab.types.get(name)
        elif kind == "campo":
            obj = self.vocab.fields.get(name)
        elif kind == "integracao":
            obj = self.integrations.get(name)
        elif kind == "recurso":
            obj = self.resources.get(name)
        elif kind == "funcao":
            obj = self.contracts.functions.get(name)
        elif kind == "guardrail":
            obj = self.contracts.guardrails.get(name)
        elif kind == "fonte":
            return bool(self.sources.get(name, {}).get("compartilhado") in (True, "sim"))
        return bool(getattr(obj, "shared", False))

    def files_owned_by(self, role: str) -> list[str]:
        """Relative paths (under catalogos/) of the files a role owns."""
        out = []
        for path in sorted({v[1] for v in self.owners.values()}):
            rel = Path(path)
            kind = rel.parts[-2] if rel.parts[-2] == "roteiros" else rel.stem
            owner = "engenharia" if rel.parts[0] == "comum" else OWNER_BY_FILE.get(kind, "engenharia")
            if owner == role:
                out.append(path)
        return out


def _yes(v: Any) -> bool:
    return v is True or v == "sim"


def _read_yaml(path: Path, problems: list[str]) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        problems.append(f"{path}: YAML inválido: {exc}")
        return {}


def load(catalog_dir: Path, *, strict: bool = True) -> Catalog:
    """Loads every catalog under `catalog_dir` (the `catalogos/` folder)."""
    problems: list[str] = []
    vocab = Vocabulary()
    contracts = Contracts(vocab)
    cat = Catalog(contracts=contracts, root=catalog_dir.parent)
    if not catalog_dir.is_dir():
        raise CatalogError([f"pasta de catálogos não encontrada: {catalog_dir}"])

    def claim(kind: str, name: str, domain: str, rel: str) -> bool:
        key = f"{kind}:{name}"
        if key in cat.owners:
            problems.append(f"{rel}: {kind} {name!r} já definido em {cat.owners[key][1]}")
            return False
        cat.owners[key] = (domain, rel)
        return True

    domains = sorted(p.name for p in catalog_dir.iterdir() if p.is_dir())
    for domain in domains:
        folder = catalog_dir / domain
        for fname in COMMON_FILES if domain == "comum" else DOMAIN_FILES:
            path = folder / f"{fname}.yaml"
            if not path.exists():
                continue
            rel = f"{domain}/{fname}.yaml"
            data = _read_yaml(path, problems)
            if fname == "campos":
                _load_vocab(data, domain, rel, vocab, claim, problems)
            elif fname == "integracoes":
                for name, d in (data or {}).items():
                    if claim("integracao", name, domain, rel):
                        spec = _integration(name, d or {}, domain, rel, problems)
                        if spec:
                            contracts.integrations[name] = spec
            elif fname == "recursos":
                for name, d in (data or {}).items():
                    if claim("recurso", name, domain, rel):
                        d = d or {}
                        cat.resources[name] = ResourceDef(
                            name=name, tipo=d.get("tipo", ""), descricao=d.get("descricao", ""),
                            classes=list(d.get("classes") or []), domain=domain, ao_vivo=d.get("ao_vivo"),
                            controlado=d.get("controlado"), entrada=d.get("entrada"), shared=_yes(d.get("compartilhado")))
            elif fname == "guardrails":
                for name, d in (data or {}).items():
                    if claim("guardrail", name, domain, rel):
                        d = d or {}
                        contracts.guardrails[name] = GuardrailSpec(
                            name=name, descricao=d.get("descricao", ""), aplica_a=list(d.get("aplica_a") or []),
                            verificador=d.get("verificador"), domain=domain, shared=_yes(d.get("compartilhado")))
            elif fname == "funcoes":
                for name, d in (data or {}).items():
                    if claim("funcao", name, domain, rel):
                        d = d or {}
                        contracts.functions[name] = FunctionSpec(
                            name=name, entradas=_types(d.get("entradas"), rel, name, problems),
                            saidas=_types(d.get("saidas"), rel, name, problems), domain=domain,
                            shared=_yes(d.get("compartilhado")))
            elif fname == "fontes":
                for name, d in (data or {}).items():
                    if claim("fonte", name, domain, rel):
                        cat.sources[name] = dict(d or {}, domain=domain)
            elif fname == "supervisao":
                cat.supervision[domain] = dict(data or {})
                cat.owners[f"supervisao:{domain}"] = (domain, rel)
            elif fname == "modelos":
                for name, d in (data.get("recursos") or {}).items():
                    cat.models[name] = ModelResource(name=name, agente=str(d.get("agente") or ""),
                                                     classes=list(d.get("classes") or []), modelo=d.get("modelo"))
                cat.model_by_integration = dict(data.get("por_integracao") or {})
                cat.model_controlled = data.get("controlado", "deterministico")
                cat.owners["modelos:comum"] = ("comum", rel)
            elif fname == "dominios":
                cat.domains = dict(data.get("dominios") or {})
                cat.owners["dominios:comum"] = ("comum", rel)
            elif fname == "papeis":
                cat.roles = dict(data.get("papeis") or {})
                cat.owners["papeis:comum"] = ("comum", rel)
        scripts_dir = folder / "roteiros"
        if scripts_dir.is_dir():
            for path in sorted(scripts_dir.glob("*.yaml")):
                rel = f"{domain}/roteiros/{path.name}"
                data = _read_yaml(path, problems)
                name = data.get("roteiro") or path.stem
                if claim("roteiro", name, domain, rel):
                    cat.scripts[name] = data
    if strict and problems:
        raise CatalogError(problems)
    return cat


def _types(d: Any, rel: str, owner: str, problems: list[str]) -> dict[str, TypeRef]:
    out: dict[str, TypeRef] = {}
    for k, v in (d or {}).items():
        try:
            out[str(k)] = parse_type(str(v))
        except ValueError as exc:
            problems.append(f"{rel}: {owner}.{k}: {exc}")
    return out


def _load_vocab(data: dict[str, Any], domain: str, rel: str, vocab: Vocabulary,
                claim: Callable[[str, str, str, str], bool], problems: list[str]) -> None:
    for name, d in (data.get("tipos") or {}).items():
        if not claim("tipo", name, domain, rel):
            continue
        d = d or {}
        shared, classe = _yes(d.get("compartilhado")), d.get("classe")
        if "texto" in d:
            t = d["texto"] or {}
            norm = t.get("normalizar") or []
            vocab.types[name] = TypeDef(name, "texto", domain, formato=t.get("formato"),
                                        normalizar=[norm] if isinstance(norm, str) else list(norm), shared=shared,
                                        classe=classe, significado=d.get("significado"), validade=d.get("validade"))
        elif "enum" in d:
            vocab.types[name] = TypeDef(name, "enum", domain, values=[str(v) for v in d["enum"]], shared=shared,
                                        classe=classe, significado=d.get("significado"),
                                        rotulos={str(k): str(v) for k, v in (d.get("rotulos") or {}).items()})
        elif "registro" in d:
            vocab.types[name] = TypeDef(name, "registro", domain, members=_types(d["registro"], rel, name, problems),
                                        shared=shared, classe=classe, significado=d.get("significado"),
                                        validade=d.get("validade"),
                                        rotulos={str(k): str(v) for k, v in (d.get("rotulos") or {}).items()})
        else:
            problems.append(f"{rel}: tipo {name} sem texto, enum ou registro")
    for name, d in (data.get("campos") or {}).items():
        if not claim("campo", name, domain, rel):
            continue
        d = d or {}
        missing = [k for k in ("tipo", "significado", "origem", "classe") if not d.get(k)]
        if missing:
            problems.append(f"{rel}: campo {name} sem {', '.join(missing)}")
            continue
        try:
            tipo = parse_type(str(d["tipo"]))
        except ValueError as exc:
            problems.append(f"{rel}: campo {name}: {exc}")
            continue
        res = d.get("resolucao")
        vocab.fields[name] = FieldDef(
            name=name, tipo=tipo, significado=d["significado"], origem=d["origem"], classe=d["classe"], domain=domain,
            validade=d.get("validade"), shared=_yes(d.get("compartilhado")),
            resolucao=Resolution(res["candidatos"], res.get("unica", "usar")) if res else None, padrao=d.get("padrao"))


def _integration(name: str, d: dict[str, Any], domain: str, rel: str, problems: list[str]) -> IntegrationSpec | None:
    missing = [k for k in ("via", "efeito", "acesso", "recurso") if not d.get(k)]
    if missing:
        problems.append(f"{rel}: integração {name} sem {', '.join(missing)}")
        return None
    return IntegrationSpec(
        name=name, via=d["via"], efeito=d["efeito"], acesso=d["acesso"], recurso=d["recurso"],
        entradas=_types(d.get("entradas"), rel, name, problems), saidas=_types(d.get("saidas"), rel, name, problems),
        tentativas=int(d.get("tentativas", 1)), prazo=str(d.get("prazo", "30s")), concorrencia=int(d.get("concorrencia", 4)),
        resultado_incerto=d.get("resultado_incerto", "repetir"), idempotencia=d.get("idempotencia"),
        irreversivel=_yes(d.get("irreversivel")), escrita_independente=_yes(d.get("escrita_independente")),
        compensacao=d.get("compensacao"), roteiro=d.get("roteiro"), skill=d.get("skill"),
        verificacao=d.get("verificacao"), erros=list(d.get("erros") or []), domain=domain,
        fontes=list(d.get("fontes") or []), finalidade=d.get("finalidade"), modelo_destino=d.get("modelo_destino"),
        shared=_yes(d.get("compartilhado")))


# --- validation ------------------------------------------------------------------------


def validate(cat: Catalog, *, functions_in_code: set[str] | None = None,
             skill_exists: Callable[[str], bool] | None = None) -> list[str]:
    """Checks the catalog's coherence (catalogs §13). Returns problems; empty means valid."""
    p: list[str] = []
    vocab = cat.vocab

    def type_ok(ref: TypeRef, where: str, user_domain: str) -> None:
        if ref.name == "Lista":
            assert ref.arg is not None
            type_ok(ref.arg, where, user_domain)
            return
        if ref.name in BASIC:
            return
        if ref.name not in vocab.types:
            p.append(f"{where}: tipo desconhecido {ref.name}")
            return
        owner = vocab.types[ref.name].domain
        if owner not in ("comum", user_domain) and not vocab.types[ref.name].shared:
            p.append(f"{where}: tipo {ref.name} de {owner} não é compartilhado")

    for name, t in vocab.types.items():
        if t.kind == "registro":
            for m, ref in t.members.items():
                type_ok(ref, f"tipo {name}.{m}", t.domain)
        if t.kind == "texto":
            for n in t.normalizar:
                if n not in NORMALIZERS:
                    p.append(f"tipo {name}: normalização desconhecida {n}")
            if t.formato:
                try:
                    re.compile(t.formato)
                except re.error as exc:
                    p.append(f"tipo {name}: formato inválido: {exc}")
        if t.classe and t.classe not in CLASSES:
            p.append(f"tipo {name}: classe desconhecida {t.classe}")
        unknown = sorted(set(t.rotulos) - set(t.values if t.kind == "enum" else t.members))
        if unknown:
            p.append(f"tipo {name}: rótulos do que o tipo não tem: {', '.join(unknown)}")
    for name, f in vocab.fields.items():
        type_ok(f.tipo, f"campo {name}", f.domain)
        if f.classe not in CLASSES:
            p.append(f"campo {name}: classe desconhecida {f.classe}")
        if f.validade and not is_duration(f.validade):
            p.append(f"campo {name}: validade fora do formato {f.validade}")
        if f.resolucao and f.resolucao.candidatos not in cat.integrations:
            p.append(f"campo {name}: integração de resolução desconhecida {f.resolucao.candidatos}")
        if f.padrao is not None:
            try:
                check_value(f.padrao, f.tipo, vocab, name)
            except ContractError as exc:
                p.append(f"campo {name}: padrão fora do tipo: {exc}")
    for name, i in cat.integrations.items():
        where = f"integração {name}"
        if i.via not in VIAS:
            p.append(f"{where}: via desconhecida {i.via}")
        if i.efeito not in EFFECTS:
            p.append(f"{where}: efeito desconhecido {i.efeito}")
        if i.acesso not in ("leitura", "escrita"):
            p.append(f"{where}: acesso deve ser leitura ou escrita")
        if i.recurso not in cat.resources:
            p.append(f"{where}: recurso desconhecido {i.recurso}")
        elif cat.resources[i.recurso].domain not in ("comum", i.domain) and not cat.resources[i.recurso].shared:
            p.append(f"{where}: recurso {i.recurso} de outro domínio não é compartilhado")
        for k, ref in {**i.entradas, **i.saidas}.items():
            type_ok(ref, f"{where}.{k}", i.domain)
        if not is_duration(i.prazo):
            p.append(f"{where}: prazo fora do formato {i.prazo}")
        if i.resultado_incerto not in WRITE_UNCERTAIN:
            p.append(f"{where}: resultado_incerto desconhecido {i.resultado_incerto}")
        if i.writes and i.idempotencia != "chave":
            p.append(f"{where}: escrita sem idempotencia: chave")
        if i.resultado_incerto == "conferir" and not i.verificacao:
            p.append(f"{where}: resultado_incerto conferir sem integração de verificacao")
        if i.verificacao and i.verificacao not in cat.integrations:
            p.append(f"{where}: integração de verificação desconhecida {i.verificacao}")
        if i.via == "navegador":
            if i.efeito != "browser":
                p.append(f"{where}: via navegador exige efeito browser")
            if not i.roteiro or i.roteiro not in cat.scripts:
                p.append(f"{where}: roteiro desconhecido {i.roteiro}")
        if i.via == "skill":
            if not i.skill or "@" not in i.skill:
                p.append(f"{where}: skill deve fixar a versão (dominio/nome@N)")
            elif skill_exists is not None and not skill_exists(i.skill):
                p.append(f"{where}: versão de skill inexistente {i.skill}")
        if i.via == "modelo" and i.efeito not in ("model", "interpret", "assess", "plan", "diagnose"):
            p.append(f"{where}: via modelo exige efeito de modelo")
        if i.via == "conhecimento" and i.efeito != "retrieve":
            p.append(f"{where}: via conhecimento exige efeito retrieve")
        if i.fontes:
            if i.efeito != "retrieve" or not i.finalidade or not i.modelo_destino:
                p.append(f"{where}: busca de escopo exige finalidade e modelo_destino")
            if i.modelo_destino and i.modelo_destino not in cat.model_by_integration:
                p.append(f"{where}: modelo destinatário não configurado para {i.modelo_destino}")
            for source in i.fontes:
                if source not in cat.sources:
                    p.append(f"{where}: fonte desconhecida {source}")
        if i.efeito == "retrieve" and i.writes:
            p.append(f"{where}: busca não escreve")
    for name, r in cat.resources.items():
        if r.tipo not in RESOURCE_KINDS:
            p.append(f"recurso {name}: tipo desconhecido {r.tipo}")
        for c in r.classes:
            if c not in CLASSES:
                p.append(f"recurso {name}: classe desconhecida {c}")
    for name, g in cat.contracts.guardrails.items():
        for e in g.aplica_a:
            if e not in EFFECTS:
                p.append(f"guardrail {name}: efeito desconhecido {e}")
        if g.verificador and g.verificador not in cat.contracts.functions:
            p.append(f"guardrail {name}: verificador sem contrato em funcoes.yaml: {g.verificador}")
    for name, f in cat.contracts.functions.items():
        for k, ref in {**f.entradas, **f.saidas}.items():
            type_ok(ref, f"função {name}.{k}", f.domain)
        if functions_in_code is not None and name not in functions_in_code:
            p.append(f"função {name}: não existe no código da plataforma")
    for name, s in cat.sources.items():
        if s.get("tipo") not in SOURCE_KINDS:
            p.append(f"fonte {name}: tipo desconhecido {s.get('tipo')}")
        if s.get("classificacao") not in CLASSES:
            p.append(f"fonte {name}: classificação desconhecida {s.get('classificacao')}")
        integ, local = s.get("integracao"), s.get("local")
        if not integ and not local:
            p.append(f"fonte {name}: sem integração e sem retrato local")
        if integ and integ not in cat.integrations:
            p.append(f"fonte {name}: integração desconhecida {integ}")
        if local and cat.root is not None and not (cat.root / local).exists():
            p.append(f"fonte {name}: retrato local não encontrado em {local}")
    for integ, res in cat.model_by_integration.items():
        if res not in cat.models:
            p.append(f"modelos.yaml: recurso de modelo desconhecido {res} para {integ}")
        if integ not in cat.integrations:
            p.append(f"modelos.yaml: integração desconhecida {integ}")
    for name, m in cat.models.items():
        if m.agente not in AGENTS:
            p.append(f"modelo {name}: agente deve ser um de: {', '.join(AGENTS)}")
        for c in m.classes:
            if c not in CLASSES:
                p.append(f"modelo {name}: classe desconhecida {c}")
    for domain, sup in cat.supervision.items():
        if sup.get("padrao") not in ("passo_a_passo", "supervisionado", "excecao", "autonomo"):
            p.append(f"{domain}/supervisao.yaml: padrão desconhecido {sup.get('padrao')}")
    return p
