"""Local functions: pure Python functions registered in funcoes.yaml (integrations §6).

A function reads no clock, network, file or randomness. Each declares its version
in code; the trail records the version that ran.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any

Fn = Callable[..., dict[str, Any]]
REGISTRY: dict[str, tuple[Fn, str]] = {}


def function(name: str, version: str = "1") -> Callable[[Fn], Fn]:
    def deco(fn: Fn) -> Fn:
        REGISTRY[name] = (fn, version)
        return fn
    return deco


class LocalFunctions:
    """The `Functions` port over the registry."""

    def __init__(self, registry: dict[str, tuple[Fn, str]] | None = None) -> None:
        self.registry = registry if registry is not None else REGISTRY

    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name not in self.registry:
            raise KeyError(f"função não registrada: {name}")
        return self.registry[name][0](**args)

    def version(self, name: str) -> str:
        return self.registry[name][1] if name in self.registry else "?"

    def names(self) -> set[str]:
        return set(self.registry)


# --- Cadastros --------------------------------------------------------------------------

CHECKLISTS = {
    "ltda": ["contrato_social", "cartao_cnpj", "documento_socios", "comprovante_endereco"],
    "empresario_individual": ["requerimento_empresario", "cartao_cnpj", "documento_titular", "comprovante_endereco"],
    "sociedade_anonima": ["estatuto_social", "ata_eleicao_diretoria", "cartao_cnpj", "documento_diretores",
                          "comprovante_endereco"],
    "manual": [],
}


@function("montar_cliente_pj")
def montar_cliente_pj(cnpj: str, ficha: dict[str, Any]) -> dict[str, Any]:
    return {"cliente": {
        "cnpj": cnpj,
        "razao_social": ficha.get("razao_social", ""),
        "natureza_juridica": ficha.get("natureza_juridica", ""),
        "natureza_descricao": ficha.get("natureza_descricao", ""),
        "situacao": ficha.get("situacao", ""),
        "data_abertura": ficha.get("data_abertura", ""),
        "quadro_societario": list(ficha.get("quadro_societario") or []),
    }}


@function("conferir_documentos")
def conferir_documentos(solicitacao: dict[str, Any], checklist: str, quadro: list[dict[str, Any]]) -> dict[str, Any]:
    entregues = set(solicitacao.get("documentos") or [])
    pendentes = [d for d in CHECKLISTS.get(checklist, []) if d not in entregues]
    return {"pendencias_documentais": pendentes}


@function("resumir_cliente")
def resumir_cliente(cliente: dict[str, Any], checklist: str, pendencias: list[str]) -> dict[str, Any]:
    return {"resumo_cliente": {
        "cnpj": cliente["cnpj"],
        "razao_social": cliente["razao_social"],
        "natureza_juridica": cliente["natureza_juridica"],
        "natureza_descricao": cliente["natureza_descricao"],
        "situacao": cliente["situacao"],
        "checklist": checklist,
        "pendencias": list(pendencias),
        "quantidade_socios": len(cliente.get("quadro_societario") or []),
    }}


@function("montar_resultado_cadastro")
def montar_resultado_cadastro(cliente: dict[str, Any], registro: dict[str, Any], checklist: str, pendencias: list[str],
                              parecer: str) -> dict[str, Any]:
    return {"resultado_cadastro": {
        "cnpj": cliente["cnpj"],
        "razao_social": cliente["razao_social"],
        "codigo_cliente": registro["codigo_cliente"],
        "checklist": checklist,
        "pendencias": list(pendencias),
        "parecer": parecer,
    }}


# --- Transacional --------------------------------------------------------------------------


def _digits(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", text or "").upper()


@function("conferir_boleta")
def conferir_boleta(boleta: dict[str, Any], operacao: dict[str, Any], cliente: dict[str, Any]) -> dict[str, Any]:
    divergencias = []
    if boleta.get("numero_operacao") != operacao.get("numero"):
        divergencias.append("número da operação")
    if _digits(boleta.get("cnpj_cliente", "")) != _digits(operacao.get("cnpj_cliente", "")):
        divergencias.append("cliente da operação")
    if _digits(boleta.get("cnpj_cliente", "")) != _digits(cliente.get("cnpj", "")):
        divergencias.append("cliente validado")
    if Decimal(str(boleta.get("valor"))) != Decimal(str(operacao.get("valor"))):
        divergencias.append("valor")
    if boleta.get("vencimento") != operacao.get("vencimento"):
        divergencias.append("vencimento")
    if boleta.get("taxa_mensal") is not None and operacao.get("taxa_mensal") is not None and \
            Decimal(str(boleta["taxa_mensal"])) != Decimal(str(operacao["taxa_mensal"])):
        divergencias.append("taxa")
    return {"conferencia": {"numero": boleta.get("numero", ""), "confere": not divergencias, "divergencias": divergencias}}


# --- Pagamentos e atendimento --------------------------------------------------------------------


@function("primeiro_destinatario")
def primeiro_destinatario(candidatos: list[dict[str, Any]]) -> dict[str, Any]:
    return {"destinatario": candidatos[0]}


@function("entregar_resposta_aprovada")
def entregar_resposta_aprovada(escolha: dict[str, Any], candidatas: dict[str, Any]) -> dict[str, Any]:
    rid = escolha.get("resposta")
    for item in candidatas.get("itens") or []:
        if item.get("id") == rid:
            return {"resposta_entregue": {"texto": item["texto"], "origem": "aprovada", "resposta_id": rid}}
    raise ValueError(f"resposta aprovada não está entre as candidatas: {rid}")


@function("entregar_resposta_atendente")
def entregar_resposta_atendente(texto: str, uso_do_rascunho: str) -> dict[str, Any]:
    return {"resposta_entregue": {"texto": texto, "origem": "atendente"}}


# --- Guardrail verifiers ------------------------------------------------------------------------

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?:\(?\d{2}\)?\s?)?9?\d{4}-?\d{4}")
_CPF = re.compile(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}")


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list | tuple):
        return [s for v in value for s in _strings(v)]
    return []


def _names(value: Any) -> list[str]:
    out: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            if k in ("nome", "nome_exibicao") and isinstance(v, str) and len(v) > 3:
                out.append(v)
            out.extend(_names(v))
    elif isinstance(value, list | tuple):
        for v in value:
            out.extend(_names(v))
    return out


@function("verificar_sem_dados_pessoais")
def verificar_sem_dados_pessoais(saida: Any, entrada: Any) -> dict[str, Any]:
    texto = " ".join(_strings(saida))
    if _EMAIL.search(texto):
        return {"verificacao": {"aprovado": False, "motivo": "o texto gerado traz um e-mail"}}
    if _CPF.search(texto):
        return {"verificacao": {"aprovado": False, "motivo": "o texto gerado traz um CPF"}}
    if _PHONE.search(re.sub(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}|\b\d{14}\b", "", texto)) and re.search(r"\(\d{2}\)|tel", texto, re.I):
        return {"verificacao": {"aprovado": False, "motivo": "o texto gerado traz um telefone"}}
    for nome in _names(entrada):
        if nome.lower() in texto.lower():
            return {"verificacao": {"aprovado": False, "motivo": f"o texto gerado cita um nome recebido: {nome}"}}
    return {"verificacao": {"aprovado": True}}


@function("verificar_alternativas_sem_contorno")
def verificar_alternativas_sem_contorno(saida: Any, entrada: Any) -> dict[str, Any]:
    texto = " ".join(_strings(saida)).lower()
    for marca in ("dividir", "divida", "parcelar em", "duas transferências", "várias transferências", "fracionar"):
        if marca in texto:
            return {"verificacao": {"aprovado": False, "motivo": f"alternativa que contorna o limite: {marca}"}}
    return {"verificacao": {"aprovado": True}}
