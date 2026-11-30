"""Pure contracts given to the executor and the compiler: vocabulary, integrations,
functions and guardrails. Serializable, so a run can record a snapshot."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .types import FieldDef, Resolution, TypeDef, TypeRef, Vocabulary, parse_type

WRITE_UNCERTAIN = ("repetir", "repetir_com_chave", "conferir", "pedir_conferencia")


@dataclass
class IntegrationSpec:
    name: str
    via: str
    efeito: str
    acesso: str
    recurso: str
    entradas: dict[str, TypeRef] = field(default_factory=dict)
    saidas: dict[str, TypeRef] = field(default_factory=dict)
    tentativas: int = 1
    prazo: str = "30s"
    concorrencia: int = 4
    resultado_incerto: str = "repetir"
    idempotencia: str | None = None
    irreversivel: bool = False
    escrita_independente: bool = False
    compensacao: str | None = None
    roteiro: str | None = None
    skill: str | None = None
    verificacao: str | None = None
    erros: list[str] = field(default_factory=list)
    fontes: list[str] = field(default_factory=list)
    finalidade: str | None = None
    modelo_destino: str | None = None
    domain: str = "comum"
    shared: bool = False

    @property
    def writes(self) -> bool:
        return self.acesso == "escrita"


@dataclass
class FunctionSpec:
    name: str
    entradas: dict[str, TypeRef] = field(default_factory=dict)
    saidas: dict[str, TypeRef] = field(default_factory=dict)
    domain: str = "comum"
    shared: bool = False


@dataclass
class GuardrailSpec:
    name: str
    descricao: str
    aplica_a: list[str] = field(default_factory=list)
    verificador: str | None = None
    domain: str = "comum"
    shared: bool = False


@dataclass
class Contracts:
    vocab: Vocabulary
    integrations: dict[str, IntegrationSpec] = field(default_factory=dict)
    functions: dict[str, FunctionSpec] = field(default_factory=dict)
    guardrails: dict[str, GuardrailSpec] = field(default_factory=dict)

    # -- serialization (snapshot recorded at run start) ------------------------
    def to_obj(self) -> dict[str, Any]:
        def tmap(d: dict[str, TypeRef]) -> dict[str, str]:
            return {k: str(v) for k, v in d.items()}

        types = {}
        for name, t in self.vocab.types.items():
            types[name] = {
                "kind": t.kind, "domain": t.domain, "formato": t.formato, "normalizar": t.normalizar,
                "values": t.values, "members": tmap(t.members), "shared": t.shared, "classe": t.classe,
                "validade": t.validade,
            }
        fields = {}
        for name, f in self.vocab.fields.items():
            fields[name] = {
                "tipo": str(f.tipo), "significado": f.significado, "origem": f.origem, "classe": f.classe,
                "domain": f.domain, "validade": f.validade, "shared": f.shared,
                "resolucao": {"candidatos": f.resolucao.candidatos, "unica": f.resolucao.unica} if f.resolucao else None,
            }
        integrations = {}
        for name, i in self.integrations.items():
            d = dict(i.__dict__)
            d["entradas"], d["saidas"] = tmap(i.entradas), tmap(i.saidas)
            integrations[name] = d
        functions = {n: {"entradas": tmap(f.entradas), "saidas": tmap(f.saidas), "domain": f.domain, "shared": f.shared}
                     for n, f in self.functions.items()}
        guardrails = {n: dict(g.__dict__) for n, g in self.guardrails.items()}
        return {"types": types, "fields": fields, "integrations": integrations, "functions": functions,
                "guardrails": guardrails}

    @staticmethod
    def from_obj(obj: dict[str, Any]) -> Contracts:
        def tmap(d: dict[str, str]) -> dict[str, TypeRef]:
            return {k: parse_type(v) for k, v in d.items()}

        vocab = Vocabulary()
        for name, t in obj["types"].items():
            vocab.types[name] = TypeDef(name=name, kind=t["kind"], domain=t["domain"], formato=t["formato"],
                                        normalizar=list(t["normalizar"]), values=list(t["values"]),
                                        members=tmap(t["members"]), shared=t["shared"], classe=t["classe"],
                                        validade=t.get("validade"))
        for name, f in obj["fields"].items():
            res = f.get("resolucao")
            vocab.fields[name] = FieldDef(name=name, tipo=parse_type(f["tipo"]), significado=f["significado"],
                                          origem=f["origem"], classe=f["classe"], domain=f["domain"],
                                          validade=f["validade"], shared=f["shared"],
                                          resolucao=Resolution(res["candidatos"], res["unica"]) if res else None)
        integrations = {}
        for name, d in obj["integrations"].items():
            d = dict(d)
            d["entradas"], d["saidas"] = tmap(d["entradas"]), tmap(d["saidas"])
            integrations[name] = IntegrationSpec(**d)
        functions = {n: FunctionSpec(name=n, entradas=tmap(f["entradas"]), saidas=tmap(f["saidas"]),
                                     domain=f["domain"], shared=f["shared"]) for n, f in obj["functions"].items()}
        guardrails = {n: GuardrailSpec(**g) for n, g in obj["guardrails"].items()}
        return Contracts(vocab, integrations, functions, guardrails)
