"""Nos de LLM (docs/specs/integracoes.md, "Modelo de linguagem").

Um agente de linha de comando e acionado como funcao: instrucao e dados entram, um JSON sai (V-02).
Qual agente responde e escolha da estacao, no catalogo (D-70).
So os dados do contrato sao enviados, nunca o estado da chamada (INT-42). No
modo controlado, um modelo deterministico responde no lugar, sem rede.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

from aopkb.catalog.loader import AgentsSpec
from aopkb.core.contracts import Contracts
from aopkb.core.records import ActionRequest, Evidencia, Observation

from . import agents


def build_prompt(request: ActionRequest, contracts: Contracts) -> str:
    spec = contracts.integration(request.integration)
    lines = [
        "Voce e um no de um procedimento automatizado. Responda so com um objeto JSON, sem texto antes ou depois.",
        "",
        "## Instrucao",
        request.instruction or "Produza a saida a partir dos dados.",
        "",
        "## Dados (use so estes dados)",
        json.dumps(request.inputs, ensure_ascii=False, indent=2),
        "",
        "## Formato da saida",
        "Um objeto JSON com exatamente estas chaves e tipos:",
        json.dumps(_shape(spec.outputs, contracts), ensure_ascii=False, indent=2),
    ]
    if request.guardrails:
        lines += ["", "## Restricoes"]
        lines += [f"- {contracts.guardrails[g.name].description if g.name in contracts.guardrails else g.name}" for g in request.guardrails]
    return "\n".join(lines) + "\n"


def _shape(contract: dict[str, str], contracts: Contracts) -> dict[str, Any]:
    def describe(type_expr: str) -> Any:
        name = type_expr.removesuffix("?")
        definition = contracts.types.get(name)
        if definition and definition.registro:
            return {key: describe(value) for key, value in definition.registro.items()}
        if definition and definition.enum:
            return " | ".join(definition.enum)
        return type_expr + (" (pode ser null)" if type_expr.endswith("?") else "")

    return {key: describe(value) for key, value in contract.items()}


def parse_json(text: str) -> dict[str, Any] | None:
    """O objeto JSON da resposta, mesmo cercado por marcas de bloco de codigo."""
    candidates = [text.strip()]
    candidates += re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if "{" in text and "}" in text:
        candidates.append(text[text.index("{") : text.rindex("}") + 1])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _evidence(request: ActionRequest, prompt: str, raw: str) -> list[Evidencia]:
    if request.recorder is None:
        return []
    return [
        request.recorder.put_evidence(prompt.encode("utf-8"), kind="instrucao_e_dados", media_type="text/plain", label=request.integration),
        request.recorder.put_evidence(raw.encode("utf-8"), kind="saida_de_modelo", media_type="text/plain", label=request.integration),
    ]


def _observe(request: ActionRequest, prompt: str, raw: str, model: str, agent: str | None = None) -> Observation:
    output = parse_json(raw)
    # A trilha guarda qual agente e qual modelo responderam: a AOP nao diz, e a estacao pode trocar (D-70).
    common: dict[str, Any] = {
        "evidence": _evidence(request, prompt, raw),
        "chars_sent": len(prompt),
        "chars_received": len(raw),
        "meta": {**({"agente": agent} if agent else {}), "modelo": model},
    }
    if output is None:
        return Observation(result="falha", reason="a saida do modelo nao e um objeto JSON", **common)
    return Observation(result="ok", output=output, **common)


class AgentLlm:
    """Um no de modelo atendido por um agente de linha de comando (`adapters.agents`)."""

    def __init__(self, contracts: Contracts, agent: str, *, model: str | None = None, command: str | None = None) -> None:
        self._contracts = contracts
        self.agent = agent
        self._model = model
        self._command = command

    async def invoke(self, request: ActionRequest) -> Observation:
        prompt = build_prompt(request, self._contracts)
        reply = await agents.ask(self.agent, prompt, model=self._model, command=self._command)
        if reply.text is None:
            return Observation(
                result="falha",
                reason=reply.reason,
                evidence=_evidence(request, prompt, reply.raw) if reply.raw else [],
                chars_sent=len(prompt),
                meta={"agente": self.agent},
            )
        return _observe(request, prompt, reply.text, self._model or "padrao", self.agent)


class ControlledLlm:
    """Modelo deterministico do modo controlado: mesma entrada, mesma saida, sem rede."""

    def __init__(self, contracts: Contracts) -> None:
        self._contracts = contracts

    async def invoke(self, request: ActionRequest) -> Observation:
        prompt = build_prompt(request, self._contracts)
        responder = getattr(self, "_" + request.integration.replace(".", "_"), None)
        if responder is None:
            return Observation(result="falha", reason=f"o modelo controlado nao conhece `{request.integration}`")
        raw = json.dumps(responder(request.inputs, request.instruction or ""), ensure_ascii=False)
        return _observe(request, prompt, raw, "controlado")

    @staticmethod
    def _llm_extrair_socio(inputs: dict[str, Any], _instruction: str) -> dict[str, Any]:
        text = inputs["texto"]
        name = re.search(r"s[óo]ci[oa](?:-administrador[a]?)?\s+((?:[A-ZÀ-Ý][\wÀ-ÿ]+)(?:\s+(?:d[aeo]s?\s+)?[A-ZÀ-Ý][\wÀ-ÿ]+){1,4})", text)
        if not name:
            return {"extracao": {"nome": None, "funcao": None, "trecho": None}}
        sentence = next((part.strip() for part in re.split(r"(?<=\.)\s+", text) if name[1] in part), text)
        return {"extracao": {"nome": name[1], "funcao": "Sócio-Administrador", "trecho": sentence}}

    @staticmethod
    def _llm_redigir_resultado(inputs: dict[str, Any], instruction: str) -> dict[str, Any]:
        text = inputs["resultado"]["texto"]
        if inputs["resultado"].get("nome_consultado"):  # como um modelo que segue o guardrail: sem o nome da pessoa (PL-02)
            text = text.replace(inputs["resultado"]["nome_consultado"], "O sócio-administrador")
        if "uma frase" in instruction.lower():
            text = re.split(r"(?<=\.)\s+", text)[0]
        return {"apresentacao": f"{inputs['empresa']['razao_social']} (rota {inputs['rota'].replace('_', ' ')}): {text}"}

    @staticmethod
    def _llm_resumir(inputs: dict[str, Any], _instruction: str) -> dict[str, Any]:
        data = inputs["consolidado"]
        cut, totals = data["recorte"], data["totais"]
        routes = (
            ", ".join(f"{count} por {name.replace('_', ' ')}" for name, count in totals["por_rota"].items()) or "nenhuma analise concluida"
        )
        others = "".join(f" {count} com desfecho {name.replace('_', ' ')}." for name, count in totals["outros_desfechos"].items())
        text = (
            f"Recorte: empresas abertas em {cut['municipio']}/{cut['uf']} de {cut['abertura_de']} a {cut['abertura_ate']}, "
            f"a partir de {cut['razao_social_referencia']}. Foram analisadas {totals['empresas']} empresas: {routes}.{others}"
        )
        if data["parcial"]:
            text += " A coleta foi parcial."
        if data["pendencias"]:
            text += " Pendencias: " + " ".join(data["pendencias"])
        return {"resumo": text}

    @staticmethod
    def _llm_rascunhar_aop(inputs: dict[str, Any], _instruction: str) -> dict[str, Any]:
        """Assistente de autoria do modo controlado: pergunta o que falta e escreve um rascunho simples de consulta."""
        said = (inputs["instrucoes"] + " " + " ".join(item["resposta"] for item in inputs["respostas"])).lower()
        if not re.search(r"falh|esgot|sem resposta|pausar|encerr", said):
            return {
                "rascunho": None,
                "perguntas": ["O que fazer quando a consulta de CNPJ esgotar as tentativas: pausar ou seguir de outro modo?"],
            }
        description = re.split(r"(?<=[.!?])\s+|\n", inputs["instrucoes"].strip())[0].rstrip(".")
        title = inputs["aop"].split("/")[1].replace("_", " ").capitalize()
        # Na rodada de correcao, o compilador apontou copia exata de um trecho publicado: o rascunho passa a chamar a AOP.
        domain = inputs["aop"].split("/")[0]
        copied = any("copia exata" in error for error in inputs["erros_de_compilacao"])
        step = (
            f"chamar {domain}/perfil_basico.v1 com empresa = empresa, ficha = ficha"
            if copied
            else "calcular perfil_da_empresa com empresa = empresa, ficha = ficha"
        )
        text = "\n".join(
            [
                f"aop: {inputs['aop']}",
                "versao: 1",
                f"nome: {title}",
                f"descricao: {description}.",
                "entradas: empresa",
                "saidas: resultado",
                "recursos: cnpjota",
                "limites:",
                "  tempo_maquina: 5min",
                "  espera_humana: 0s",
                "  chamadas_de_modelo: 0",
                "",
                "passos:",
                "  ficha = executar cadastro.consultar_cnpj:",
                "    com: cnpj = empresa.cnpj",
                "    tentativas: 3",
                "    prazo: 45s",
                "    ao_esgotar: pausar",
                "",
                f"  resultado = {step}",
                "  devolver resultado",
                "",
            ]
        )
        return {"rascunho": text, "perguntas": []}

    @staticmethod
    def _llm_proxima_acao_navegador(inputs: dict[str, Any], _instruction: str) -> dict[str, Any]:
        """Segue o primeiro link que diz levar adiante e que ainda nao foi tentado. Sem ele, desiste."""
        tried = {item.get("alvo") for item in inputs["acoes_anteriores"]}
        for element in inputs["elementos"]:
            name = element["nome"]
            if name not in tried and name.casefold().startswith(("continuar", "prosseguir", "fechar", "seguir")):
                return {"acao": "clicar", "elemento": element["n"], "endereco": None, "motivo": f"O elemento `{name}` leva adiante."}
        return {"acao": "desistir", "elemento": None, "endereco": None, "motivo": "Nenhum elemento da pagina leva ao objetivo."}


class Llm:
    """Escolhe quem responde: o modelo controlado, ou o agente que o catalogo da estacao indica para a integracao.

    `AOPKB_LLM=agente` usa o agente mesmo no modo controlado, e `AOPKB_LLM=controlado` nunca o usa.
    `AOPKB_AGENTE=<nome>` troca o agente de todas as integracoes, para um teste.
    """

    def __init__(self, contracts: Contracts, choice: AgentsSpec | None = None, *, force: str | None = None) -> None:
        self._contracts = contracts
        self._choice = choice or AgentsSpec()
        self._controlled = ControlledLlm(contracts)
        self._force = force or os.environ.get("AOPKB_LLM")
        self._agents: dict[str, AgentLlm] = {}

    def agent(self, integration: str) -> AgentLlm:
        name = os.environ.get("AOPKB_AGENTE") or self._choice.agent_for(integration)
        if name not in self._agents:
            self._agents[name] = AgentLlm(self._contracts, name, model=self._choice.modelos.get(name))
        return self._agents[name]

    async def invoke(self, request: ActionRequest) -> Observation:
        real = self._force == "agente" or (self._force != "controlado" and request.data_mode == "ao_vivo")
        return await (self.agent(request.integration) if real else self._controlled).invoke(request)
