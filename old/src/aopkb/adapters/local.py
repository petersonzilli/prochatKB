"""Calculos locais: funcoes Python puras, acionadas pela porta de integracao.

Uma funcao local nao le relogio, rede, arquivo nem valores aleatorios
(docs/specs/integracoes.md). Por isso a retomada e o replay podem refaze-la.
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from aopkb.core.records import ActionRequest, Observation

LocalFunction = Callable[..., dict[str, Any]]


class LocalFunctions:
    """Registro de funcoes locais. Implementa `IntegrationPort` para cada nome registrado."""

    def __init__(self) -> None:
        self._functions: dict[str, tuple[LocalFunction, str]] = {}

    def register(self, name: str, *, version: str = "1") -> Callable[[LocalFunction], LocalFunction]:
        def decorator(function: LocalFunction) -> LocalFunction:
            if name in self._functions:
                raise ValueError(f"funcao local repetida: {name}")
            self._functions[name] = (function, version)
            return function

        return decorator

    def __contains__(self, name: object) -> bool:
        return name in self._functions

    def names(self) -> list[str]:
        return sorted(self._functions)

    def version(self, name: str) -> str:
        return self._functions[name][1]

    async def invoke(self, request: ActionRequest) -> Observation:
        function, version = self._functions[request.integration]
        return Observation(result="ok", output=function(**request.inputs), meta={"version": version})


_PERSONAL_DATA = {
    "e-mail": re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    "telefone": re.compile(r"(?<!\d)(?:\(?\d{2}\)?[\s-]?)?9?\d{4}[\s-]?\d{4}(?!\d)"),
    "CPF": re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)"),
}


def _texts(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _texts(item)]
    if isinstance(value, list):
        return [text for item in value for text in _texts(item)]
    return []


# Campos que trazem o nome de uma pessoa nos dados do dominio (campos.yaml).
_PERSON_KEYS = {"nome", "nome_administrador", "nome_consultado"}
# A razao social de um microempreendedor individual e o numero-base do CNPJ seguido do nome do titular.
_MEI_NAME = re.compile(r"^\s*\d{2}\.?\d{3}\.?\d{3}\s+(.+)$")
_PARTICLES = {"de", "da", "do", "das", "dos", "e"}


def _plain(text: str) -> str:
    """Sem acentos, sem caixa e so com letras, para comparar nomes."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    letters = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^a-z]+", " ", letters).split())


def _person_names(value: Any, key: str = "") -> set[str]:
    """Os nomes de pessoas nos dados enviados ao modelo: socios, administradores, nomes consultados e titulares de MEI."""
    if isinstance(value, dict):
        return {name for k, item in value.items() for name in _person_names(item, k)}
    if isinstance(value, list):
        return {name for item in value for name in _person_names(item, key)}
    if not isinstance(value, str) or not value.strip():
        return set()
    if key in _PERSON_KEYS:
        return {value}
    if key == "razao_social" and (mei := _MEI_NAME.match(value)):
        return {mei.group(1)}
    return set()


def _mentions(text: str, name: str) -> bool:
    """O texto cita o nome inteiro, ou dois nomes seguidos dele, ou o primeiro e o ultimo juntos."""
    words = [word for word in _plain(name).split() if word not in _PARTICLES and len(word) > 1]
    if len(words) < 2:  # um nome so e comum demais para recusar uma saida
        return False
    pieces = {" ".join(words), f"{words[0]} {words[-1]}", *(f"{a} {b}" for a, b in itertools.pairwise(words))}
    padded = f" {_plain(text)} "
    return any(f" {piece} " in padded for piece in pieces)


def sem_dados_pessoais(saida: Any, entrada: Any = None) -> dict[str, Any]:
    """Verificador do guardrail `sem_dados_pessoais_no_resumo`: procura padroes de e-mail, telefone e CPF
    na saida do modelo, e os nomes de pessoas que vieram nos dados enviados a ele (PL-02, INT-23)."""
    texts = _texts(saida)
    found = sorted({name for text in texts for name, pattern in _PERSONAL_DATA.items() if pattern.search(text)})
    if any(_mentions(text, name) for name in _person_names(entrada) for text in texts):
        found.append("o nome de uma pessoa dos dados recebidos")  # o motivo nao repete o nome
    return {"aprovado": not found, "motivo": f"a saida traz {', '.join(found)}" if found else None}


# --- Calculos do MVP (docs/specs/integracoes.md, "Calculos locais") -----------------


def _br(iso: str | None) -> str:
    return date.fromisoformat(iso).strftime("%d/%m/%Y") if iso else "data nao informada"


def periodo_de_abertura(data: str, dias: int) -> dict[str, Any]:
    """O periodo que comeca na data e dura `dias` dias, com as duas datas-limite incluidas (MVP-B1)."""
    if dias < 1:
        raise ValueError("o periodo tem ao menos 1 dia")
    day = date.fromisoformat(data)
    return {"periodo": {"inicio": day.isoformat(), "fim": (day + timedelta(days=dias - 1)).isoformat()}}


def deduplicar_empresas(empresas: list[dict[str, Any]], cnpj_referencia: str) -> dict[str, Any]:
    """Remove duplicatas pelo CNPJ completo e exclui a empresa de referencia (MVP-B2)."""
    seen = {cnpj_referencia}
    kept = []
    for empresa in empresas:
        if empresa["cnpj"] not in seen:
            seen.add(empresa["cnpj"])
            kept.append(empresa)
    return {"empresas": kept}


def montar_recorte(
    ficha: dict[str, Any],
    periodo: dict[str, Any],
    paginas_consultadas: int,
    coleta: dict[str, Any],
    empresas: list[dict[str, Any]],
    total_informado: int | None = None,
) -> dict[str, Any]:
    return {
        "recorte": {
            "cnpj_referencia": ficha["cnpj"],
            "razao_social_referencia": ficha["razao_social"],
            "municipio": ficha["municipio"],
            "uf": ficha["uf"],
            "abertura_de": periodo["inicio"],
            "abertura_ate": periodo["fim"],
            "paginas_consultadas": paginas_consultadas,
            "total_informado": total_informado,
            "total_coletado": len(empresas),
            "coleta": coleta,
        }
    }


def socios_administradores(ficha: dict[str, Any]) -> dict[str, Any]:
    """Usa os campos estruturados do quadro societario quando existem."""
    quadro = ficha.get("quadro_societario") or []
    admins = [socio for socio in quadro if "administrador" in socio["qualificacao"].lower()]
    return {
        "administradores": admins,
        "nome_administrador": admins[0]["nome"] if len(admins) == 1 else None,
        "precisa_extrair": not quadro and bool(ficha.get("quadro_societario_texto")),
    }


def administradores_da_extracao(extracao: dict[str, Any]) -> dict[str, Any]:
    nome = (extracao.get("nome") or "").strip()
    if not nome:
        return {"administradores": [], "nome_administrador": None}
    socio = {"nome": nome, "qualificacao": extracao.get("funcao") or "nao informada"}
    return {"administradores": [socio], "nome_administrador": nome}


def resultado_bombeiros(
    administradores: list[dict[str, Any]],
    nome_administrador: str | None = None,
    correspondencias: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Registra a Situacao, a pagina e a linha. O campo Validade fica fora da decisao."""
    base: dict[str, Any] = {
        "tipo": "bombeiros",
        "situacao": None,
        "nome_consultado": nome_administrador,
        "pagina": None,
        "linha": None,
        "conferencia": False,
    }
    if not administradores:
        base.update(texto="Nenhum socio-administrador identificado no quadro societario. Exige conferencia.", conferencia=True)
    elif len(administradores) > 1 or nome_administrador is None:
        base.update(texto=f"{len(administradores)} socios-administradores no quadro societario. Exige conferencia.", conferencia=True)
    elif not correspondencias:
        base.update(texto=f"{nome_administrador} nao consta no documento dos Bombeiros do RS.")
    elif len(correspondencias) > 1:
        linhas = ", ".join(f"pagina {c['pagina']}, linha {c['linha']}" for c in correspondencias)
        base.update(
            texto=f"{len(correspondencias)} linhas compativeis com {nome_administrador} ({linhas}). Exige conferencia.", conferencia=True
        )
    else:
        found = correspondencias[0]
        base.update(
            texto=f"{nome_administrador} consta no documento dos Bombeiros do RS com a situacao {found['situacao']} "
            f"(pagina {found['pagina']}, linha {found['linha']}).",
            situacao=found["situacao"],
            pagina=found["pagina"],
            linha=found["linha"],
        )
    return {"resultado": base}


def perfil_da_empresa(empresa: dict[str, Any], ficha: dict[str, Any]) -> dict[str, Any]:
    """Perfil basico, so com os dados ja coletados."""
    atividade = " - ".join(part for part in (ficha.get("cnae_principal"), ficha.get("cnae_descricao")) if part)
    texto = (
        f"{empresa['razao_social']}: {ficha.get('tipo') or 'tipo nao informado'}, situacao "
        f"{ficha.get('situacao') or 'nao informada'}, aberta em {_br(ficha.get('data_abertura') or empresa.get('data_abertura'))}, "
        f"atividade principal {atividade or 'nao informada'}."
    )
    return {
        "resultado": {
            "tipo": "perfil_basico",
            "texto": texto,
            "situacao": None,
            "nome_consultado": None,
            "pagina": None,
            "linha": None,
            "conferencia": False,
        }
    }


def resultado_registro_profissional(conselho: str, administradores: list[dict[str, Any]], precisa_extrair: bool = False) -> dict[str, Any]:
    """Rota `registro_profissional`: indica o conselho e conta os socios-administradores.

    Nao ha fonte de consulta ao conselho, entao o resultado sempre exige conferencia. Nao leva nomes.
    """
    if precisa_extrair:
        quadro = "O quadro societario esta em texto livre, sem socio-administrador identificado."
    elif not administradores:
        quadro = "Nenhum socio-administrador identificado no quadro societario."
    elif len(administradores) == 1:
        quadro = "1 socio-administrador no quadro societario."
    else:
        quadro = f"{len(administradores)} socios-administradores no quadro societario."
    texto = f"Atividade sujeita a registro no {conselho}. {quadro} Exige conferencia do registro."
    return {
        "resultado": {
            "tipo": "registro_profissional",
            "texto": texto,
            "situacao": None,
            "nome_consultado": None,
            "pagina": None,
            "linha": None,
            "conferencia": True,
        }
    }


def montar_analise(
    empresa: dict[str, Any], ficha: dict[str, Any], rota: str, resultado: dict[str, Any], apresentacao: str
) -> dict[str, Any]:
    return {
        "analise": {
            "cnpj": empresa["cnpj"],
            "razao_social": empresa["razao_social"],
            "data_abertura": ficha.get("data_abertura") or empresa.get("data_abertura"),
            "cnae_principal": ficha.get("cnae_principal"),
            "cnae_descricao": ficha.get("cnae_descricao"),
            "rota": rota,
            "resultado": resultado,
            "apresentacao": apresentacao,
        }
    }


def consolidar(recorte: dict[str, Any], empresas: list[dict[str, Any]], analises: list[dict[str, Any]]) -> dict[str, Any]:
    """Totais e lista final, na ordem da lista preparada (MVP-C4), com as pendencias de leitura."""
    itens: list[dict[str, Any]] = []
    por_rota: dict[str, int] = {}
    outros: dict[str, int] = {}
    pendencias: list[str] = []
    for empresa, analise in zip(empresas, analises, strict=True):
        item = {"razao_social": empresa["razao_social"], "cnpj": empresa["cnpj"], "data_abertura": empresa.get("data_abertura")}
        if set(analise) == {"desfecho"}:
            outros[analise["desfecho"]] = outros.get(analise["desfecho"], 0) + 1
            item.update(cnae_principal=None, rota=None, resultado=analise["desfecho"].replace("_", " "))
        else:
            por_rota[analise["rota"]] = por_rota.get(analise["rota"], 0) + 1
            item.update(
                data_abertura=analise.get("data_abertura") or item["data_abertura"],
                cnae_principal=analise.get("cnae_principal"),
                rota=analise["rota"],
                resultado=analise["resultado"]["texto"],
                apresentacao=analise.get("apresentacao"),
            )
            if analise["resultado"].get("conferencia"):
                pendencias.append(f"{empresa['razao_social']}: o resultado exige conferencia.")
        itens.append(item)
    coleta = recorte["coleta"]
    if coleta["parcial"]:
        pendencias.insert(
            0, f"Coleta parcial: {coleta.get('motivo') or 'motivo nao informado'}. Ponto de retomada: {coleta.get('ponto_de_retomada')}."
        )
    informado = recorte.get("total_informado")
    if informado is not None and informado != recorte["total_coletado"] + 1 and informado != recorte["total_coletado"]:
        pendencias.append(
            f"A fonte informa {informado} empresas no recorte e a coleta reuniu {recorte['total_coletado']}, "
            "sem contar a empresa de referencia."
        )
    totais = {"empresas": len(itens), "por_rota": dict(sorted(por_rota.items())), "outros_desfechos": dict(sorted(outros.items()))}
    return {
        "consolidado": {"recorte": recorte, "totais": totais, "itens": itens, "pendencias": pendencias, "parcial": bool(coleta["parcial"])}
    }


# A versao de cada funcao fica no codigo que a implementa, e a trilha grava a que rodou (D-98).
# Suba a versao quando mudar o que a funcao calcula: o replay aponta o passo como de outra versao.
VERSIONS = {"consolidar": "2"}


def builtin() -> LocalFunctions:
    """As funcoes locais cadastradas no catalogo do MVP."""
    functions = LocalFunctions()
    functions.register("local.sem_dados_pessoais")(sem_dados_pessoais)
    for function in (
        periodo_de_abertura,
        deduplicar_empresas,
        montar_recorte,
        socios_administradores,
        administradores_da_extracao,
        resultado_bombeiros,
        perfil_da_empresa,
        resultado_registro_profissional,
        montar_analise,
        consolidar,
    ):
        functions.register(function.__name__, version=VERSIONS.get(function.__name__, "1"))(function)
    return functions
