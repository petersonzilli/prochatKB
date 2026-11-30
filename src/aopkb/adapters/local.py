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


@function("verificar_alternativas_sem_contorno", version="2")
def verificar_alternativas_sem_contorno(saida: Any, entrada: Any) -> dict[str, Any]:
    """An alternative never splits, repeats or disguises the refused operation to escape its control.

    `saida` is one option (or a list): text, or `{chamadas: [{aop, entradas}]}`. `entrada` may carry the refused
    AOP (`aop_recusada`) and what the control still allows now (`disponivel_agora`): an option that calls the
    refused AOP twice, or calls it above what is allowed now, is refused."""
    texto = " ".join(_strings(saida)).lower()
    for marca in ("dividir", "divida", "parcelar em", "duas transferências", "várias transferências", "fracionar"):
        if marca in texto:
            return {"verificacao": {"aprovado": False, "motivo": f"alternativa que contorna o limite: {marca}"}}
    split = re.search(r"\b(duas|dois|tr[eê]s|quatro|v[aá]rias|v[aá]rios)\s+(de|vezes|transfer[eê]ncias|pix)\b", texto)
    if split:
        return {"verificacao": {"aprovado": False, "motivo": f"pedido que divide a operação para contornar o limite: {split.group(0)}"}}
    ctx = entrada if isinstance(entrada, dict) else {}
    refused = ctx.get("aop_recusada")
    calls = [c for o in (saida if isinstance(saida, list) else [saida]) if isinstance(o, dict) for c in o.get("chamadas") or []]
    same = [c for c in calls if refused and c.get("aop") == refused]
    if len(same) > 1:
        return {"verificacao": {"aprovado": False, "motivo": f"a alternativa repete {refused} para contornar o controle"}}
    allowed = ctx.get("disponivel_agora")
    if allowed is None:
        allowed = _find_key(ctx.get("estado"), "disponivel_agora")
    for c in same:
        valor = (c.get("entradas") or {}).get("valor")
        if allowed is not None and valor is not None and Decimal(str(valor)) > Decimal(str(allowed)):
            return {"verificacao": {"aprovado": False, "motivo": f"a alternativa refaz {refused} acima do que o controle permite agora"}}
    return {"verificacao": {"aprovado": True}}


def _find_key(value: Any, key: str) -> Any:
    if isinstance(value, dict):
        if key in value:
            return value[key]
        for v in value.values():
            found = _find_key(v, key)
            if found is not None:
                return found
    return None


# --- Conversational harness ------------------------------------------------------------------------


@function("aplicar_derivacao")
def aplicar_derivacao(operacao: str, base: Any, parametro: Any = None) -> dict[str, Any]:
    """The derivation calculator: the model names the operation; the platform computes (CNV-03, AGT-10)."""
    b = Decimal(str(base))
    p = Decimal(str(parametro)) if parametro is not None else None
    if operacao == "igual":
        r = b
    elif p is None:
        raise ValueError(f"a derivação {operacao} precisa de um parâmetro")
    elif operacao == "fracao":
        r = b * p
    elif operacao == "percentual":
        r = b * p / Decimal(100)
    elif operacao == "soma":
        r = b + p
    elif operacao == "diferenca":
        r = b - p
    else:
        raise ValueError(f"operação de derivação desconhecida: {operacao}")
    return {"resultado": r.quantize(Decimal("0.01"))}



# --- Contas ----------------------------------------------------------------------------------------


def _fold(text: str) -> str:
    import unicodedata

    return unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower().strip()


@function("somar_gastos")
def somar_gastos(lotes: list[dict[str, Any]], periodo_extrato: dict[str, Any], estabelecimento: str,
                 instrumento: str) -> dict[str, Any]:
    """The total spent at one merchant over the period, from the months that loaded; a month whose lookup ended
    otherwise is named among the months without data, so the answer says what was obtained (CNV-17)."""
    loaded = {lote["mes"]: lote for lote in lotes if "desfecho" not in lote}
    total, count = Decimal(0), 0
    for lote in loaded.values():
        for x in lote.get("lancamentos") or []:
            if _fold(x["estabelecimento"]) != _fold(estabelecimento):
                continue
            if instrumento != "todos" and x["instrumento"] != instrumento:
                continue
            total += Decimal(str(x["valor"]))
            count += 1
    months = list(periodo_extrato.get("meses") or [])
    return {"resumo_gastos": {"estabelecimento": estabelecimento, "instrumento": instrumento,
                              "de": periodo_extrato["de"], "ate": periodo_extrato["ate"],
                              "total": total.quantize(Decimal("0.01")), "quantidade": count,
                              "meses_carregados": len([m for m in months if m in loaded]),
                              "meses_sem_dados": [m for m in months if m not in loaded]}}

# --- Bounded rewording (conversational harness §7.1) ---------------------------------------------

_FACT = re.compile(r"R\$\s?\d[\d.]*,\d{2}|\b\d{1,2}:\d{2}\b|\b\d{2}/\d{2}/\d{4}\b|\b\d+(?:[.,]\d+)*\s?%|\b\d+(?:[.,]\d+)*\b"
                   r"|https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.[\w.-]+")
_CAP = re.compile(r"\b[A-ZÁÉÍÓÚÂÊÔÃÕÇ][\wÀ-ÿ]+")
_SLOT = re.compile(r"\{[\w.]+(?:\|\w+)?\}")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _proper(text: str) -> set[str]:
    """Capitalized words that are not the first word of a sentence: names, acronyms, terms."""
    out: set[str] = set()
    for sentence in re.split(r"(?<=[.!?:;])\s+|\n+", text):
        words = list(_CAP.finditer(sentence))
        out |= {m.group(0) for m in words if m.start() > 0}
    return out


@function("verificar_parafrase_fatos")
def verificar_parafrase_fatos(saida: Any, entrada: Any) -> dict[str, Any]:
    """Every number, amount, date, time, percentage, link and capitalized name of the reworded text occurs in
    the source and every one of the source occurs in it; a template's slots are kept, each once."""
    texto, fonte = str(saida), str((entrada or {}).get("fonte", ""))
    a = {m.group(0).replace(" ", "") for m in _FACT.finditer(_SLOT.sub(" ", texto))}
    b = {m.group(0).replace(" ", "") for m in _FACT.finditer(_SLOT.sub(" ", fonte))}
    if a - b:
        return {"verificacao": {"aprovado": False, "motivo": f"fato que a fonte não tem: {', '.join(sorted(a - b))}"}}
    if b - a:
        return {"verificacao": {"aprovado": False, "motivo": f"fato da fonte que sumiu: {', '.join(sorted(b - a))}"}}
    names_t, names_f = _proper(texto), {m.group(0) for m in _CAP.finditer(fonte)}
    if names_t - names_f:
        return {"verificacao": {"aprovado": False, "motivo": f"nome que a fonte não tem: {', '.join(sorted(names_t - names_f))}"}}
    lost = _proper(fonte) - {m.group(0) for m in _CAP.finditer(texto)}
    if lost:
        return {"verificacao": {"aprovado": False, "motivo": f"nome da fonte que sumiu: {', '.join(sorted(lost))}"}}
    st, sf = sorted(_SLOT.findall(texto)), sorted(_SLOT.findall(fonte))
    if st != sf:
        return {"verificacao": {"aprovado": False, "motivo": "as lacunas do modelo de texto mudaram"}}
    return {"verificacao": {"aprovado": True}}


@function("verificar_parafrase_trechos")
def verificar_parafrase_trechos(saida: Any, entrada: Any) -> dict[str, Any]:
    texto = _norm(str(saida))
    for trecho in (entrada or {}).get("trechos_literais") or []:
        if _norm(str(trecho)) not in texto:
            return {"verificacao": {"aprovado": False, "motivo": f"falta o trecho obrigatório: {str(trecho)[:80]}"}}
    return {"verificacao": {"aprovado": True}}


@function("verificar_parafrase_limites")
def verificar_parafrase_limites(saida: Any, entrada: Any) -> dict[str, Any]:
    texto, ctx = str(saida), entrada or {}
    maximo = ctx.get("maximo_caracteres")
    if maximo and len(texto) > int(maximo):
        return {"verificacao": {"aprovado": False, "motivo": f"texto com {len(texto)} caracteres; o máximo é {maximo}"}}
    for termo in ctx.get("termos_proibidos") or []:
        if re.search(rf"(?<!\w){re.escape(str(termo))}(?!\w)", texto, re.I):
            return {"verificacao": {"aprovado": False, "motivo": f"termo proibido: {termo}"}}
    if not texto.strip():
        return {"verificacao": {"aprovado": False, "motivo": "texto vazio"}}
    return {"verificacao": {"aprovado": True}}


@function("montar_achados_cobranca")
def montar_achados_cobranca(historico: dict[str, Any], ofertas: list[dict[str, Any]]) -> dict[str, Any]:
    transactions = [{"origem": "transacao", "referencia": row["id"],
                     "descricao": f"{row['data']}: {row['estabelecimento']} por R$ {row['valor']}"}
                    for row in historico["cobrancas"]]
    passages = [{"origem": "documento", "referencia": row["id"], "descricao": row["trecho"], "versao": row["versao"]}
                for row in ofertas]
    return {"achados": transactions + passages}


@function("validar_hipotese_cobranca")
def validar_hipotese_cobranca(decisao: bool, evidencias: list[dict[str, Any]], achados: list[dict[str, Any]]) -> dict[str, Any]:
    references = {item["referencia"]: item["origem"] for item in achados}
    cited = {item["sha256"] for item in evidencias}
    supported = (decisao and cited <= references.keys()
                 and {"documento", "transacao"} <= {references[ref] for ref in cited if ref in references})
    return {"hipotese_sustentada": supported}


@function("estimar_inicio_teste")
def estimar_inicio_teste(primeira: str) -> dict[str, Any]:
    from datetime import date, timedelta

    return {"data_teste": (date.fromisoformat(primeira) - timedelta(days=30)).isoformat()}


@function("registrar_relato_cobranca")
def registrar_relato_cobranca(relato: str) -> dict[str, Any]:
    return {"testemunho": {"origem": "relato_cliente", "referencia": "relato_cobranca", "descricao": relato}}
