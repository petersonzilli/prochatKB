"""Models that drive agency: the scripted one of controlled mode and the live one (a command-line agent)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

from aopkb.core.contracts import IntegrationSpec
from aopkb.core.events import Actor
from aopkb.core.jsonschema import nullable, schema_object
from aopkb.core.ports import ActionRequest


def _fill(value: Any, env: dict[str, Any]) -> Any:
    if isinstance(value, str):
        return re.sub(r"\{(\w+)\}", lambda m: str(env.get(m.group(1), m.group(0))), value)
    if isinstance(value, list):
        return [_fill(v, env) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, env) for k, v in value.items()}
    return value


class ScriptedAgencyModel:
    """Controlled mode: scenario scripts in controlado/agencia.yaml drive investigations and plans."""

    def __init__(self, path: Path) -> None:
        self.data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}

    @staticmethod
    def _match(when: dict[str, Any], req: dict[str, Any]) -> bool:
        lacuna = req.get("lacuna") or {}
        for k, v in (when or {}).items():
            if k == "integracao" and lacuna.get("integration") != v:
                return False
            if k == "objetivo" and req.get("objetivo") != v:
                return False
            if k == "pedido_contem" and v.lower() not in str(req.get("pedido") or "").lower():
                return False
        return True

    def env(self, req: dict[str, Any]) -> dict[str, Any]:
        lacuna = req.get("lacuna") or {}
        env: dict[str, Any] = {"run": str(req.get("aop", "")).split("/")[1] if req.get("aop") else ""}
        for k, v in (lacuna.get("inputs") or {}).items():
            env[k] = v
        return env

    async def __call__(self, kind: str, req: dict[str, Any]) -> dict[str, Any]:
        if kind == "selecionar":
            for script in self.data.get("selecoes", []):
                when = script.get("quando") or {}
                if all(req.get(k) == v for k, v in when.items()):
                    return {"opcoes": [dict(o) for o in script.get("opcoes", [])]}
            return {"opcoes": []}
        if kind == "investigar":
            for script in self.data.get("investigacoes", []):
                if self._match(script.get("quando"), req):
                    env = self.env(req)
                    if req.get("resultados_de_busca"):
                        env["primeiro_resultado"] = req["resultados_de_busca"][0]
                    acts = script.get("acoes", [])
                    n = int(req.get("n", 1))
                    if n <= len(acts):
                        return _fill(dict(acts[n - 1]), env)
                    return {"acao": "concluir", **_fill(script.get("conclusao", {}), env)}
            return {"acao": "concluir", "hipoteses": [], "lacuna": "sem roteiro de investigação", "conclusivo": False}
        for script in self.data.get("planos", []):
            if not self._match(script.get("quando"), req):
                continue
            revisions = script.get("revisoes", [])
            chosen = None
            if kind == "revisar":
                chosen = next((r for r in revisions if r.get("quando_pedido") and r["quando_pedido"].lower() in
                               str(req.get("pedido") or "").lower()), None) or (revisions[-1] if revisions else None)
            else:
                chosen = revisions[0] if revisions else None
            if chosen is None:
                break
            return {"texto": _fill(chosen["texto"], {"run": str(req.get("aop", "")).split("/")[1]}), "ponto": chosen.get("ponto")}
        return {"texto": "", "ponto": None}


_S = {"type": "string"}
_SN = nullable(_S)
_MENU = ["ler_contexto", "ler_artefato", "pesquisar", "ler", "consultar", "testar_em_sandbox", "concluir"]

INVESTIGATION_SCHEMA = schema_object({
    "acao": {"type": "string", "enum": _MENU},
    "alvo": _SN, "consulta": _SN, "fontes": nullable({"type": "array", "items": _S}),
    "args": nullable({"type": "array", "items": schema_object({"nome": _S, "valor": _S})}),
    "hipotese": _SN, "codigo": _SN,
    "hipoteses": nullable({"type": "array", "items": schema_object({
        "descricao": _S, "evidencias": {"type": "array", "items": {"type": "integer"}}, "confirmada": {"type": "boolean"}})}),
    "lacuna": _SN, "proximos_passos": nullable({"type": "array", "items": _S}), "conclusivo": nullable({"type": "boolean"}),
})
PLAN_SCHEMA = schema_object({"texto": _S, "ponto": _SN})
CANDIDATE_SCHEMA = schema_object({
    "ocorrido": _S, "solucao": _S, "aplicabilidade": _S, "riscos": _S,
    "mudancas": {"type": "array", "items": schema_object({
        "artefato": _S, "tipo": {"type": "string", "enum": ["skill", "vocabulario", "integracao", "teste", "aop", "resposta",
                                                         "politica_conversa"]},
        "dono": _SN, "justificativa": _S, "arquivo": _SN,
        "arquivos": nullable({"type": "array", "items": schema_object({"caminho": _S, "conteudo": _S})}),
        "substituir": nullable({"type": "array", "items": schema_object({"de": _S, "para": _S})})})},
})

INSTRUCTIONS = {
    "investigar": (
        "Proponha UMA ação do menu para investigar a lacuna, ou conclua com acao 'concluir'. Respeite as camadas: "
        "uma ação da camada A antes de qualquer B; uma ação da camada C nomeia em 'hipotese' a hipótese que testa. "
        "Em 'args' vão os argumentos de 'consultar' ou as entradas de 'testar_em_sandbox', como pares nome e valor. "
        "Investigue as duas pontas: por que o passo falhou e se o dado do caso é legítimo (por exemplo, se um identificador "
        "é válido pela regra oficial e existe na fonte). Confirme cada hipótese com evidência de uma fonte (camada B) ou de "
        "um teste ou consulta (camada C) antes de concluir; leia o resultado de cada ação em 'acoes_feitas'. "
        "Ao concluir, cite em cada hipótese os números das ações executadas que a sustentam."),
    "planejar": (
        "Escreva o plano como uma AOP efêmera em Português Estruturado, usando só as capacidades dadas, no mesmo formato "
        "dos exemplos publicados (cabeçalho completo, 'passos:' com recuo de dois espaços). Numa extensão, diga em 'ponto' "
        "o ponto de inserção (C-xx:pN) entre os candidatos recebidos e produza o que ele pede (escritas ou desfechos); "
        "num plano declarado, 'ponto' vem null. Havendo 'erros_anteriores', corrija exatamente esses erros. Numa revisão, "
        "parta do 'plano_anterior' e atenda ao 'pedido'."),
    "candidato": (
        "A partir da extensão autorizada (com diagnóstico e artefatos), da recuperação de objetivo de uma conversa (a AOP "
        "recusada, as alternativas oferecidas e a escolhida: a próxima versão da AOP, em vez de terminar no desfecho de "
        "recusa, implementa nos próprios passos o caminho permitido, com uma pergunta ao solicitante (solicitar a "
        "solicitante, com um campo novo de enumeração no vocabulário) e chamadas às AOPs publicadas; uma AOP não chama a si "
        "mesma, então um caminho escolhido que pediria isso vira o caminho mais próximo que cabe, como fazer tudo quando o controle "
        "permitir, e o limite vai em 'riscos'; uma política de conversa não implementa caminhos. Use os contratos das "
        "AOPs em 'aops_alternativas'. Calcule os limites da nova versão incluindo prazos e tentativas das chamadas e as "
        "esperas do solicitante. Se C502 calcular mais que o teto declarado, altere a linha correspondente em 'limites' "
        "para cobrir o valor calculado, sem reduzir tentativas ou esperas do caminho vigente) ou da "
        "resposta de um atendente (uma resposta aprovada no 'formato' das existentes, com o texto do atendente, as fontes do "
        "rascunho, 'parafrase: permitida' com os trechos que ficam palavra por palavra. Use 'dominio' do atendimento para o dono "
        "<dominio>/politica, o ID <dominio>.<id> e o arquivo respostas/<dominio>/<id>.v1.yaml), redija uma proposta de mudança permanente: o que "
        "ocorreu, a solução, a aplicabilidade, os riscos e uma mudança por artefato. Tipos: 'skill' traz em 'arquivos' "
        "todos os arquivos da nova versão (manifesto, código e testes); 'vocabulario' e 'integracao' trazem 'arquivo' "
        "(caminho do catálogo) e 'substituir' com trechos exatos do texto atual; 'teste' traz 'arquivos' com os casos; "
        "'aop' traz 'substituir' com trechos exatos do texto publicado (a versão sobe sozinha). Donos: engenharia para "
        "skill e integração; arquiteto para vocabulário, teste e AOP; política para resposta; canal para política de "
        "conversa ('resposta' e 'politica_conversa' trazem em 'arquivos' o arquivo novo). 'artefato' se escreve 'tipo:nome': "
        "'skill:cadastros/validar_cnpj', 'vocabulario:Cnpj', 'integracao:cadastros.validar_cnpj', "
        "'teste:cadastros.comum/validar_cliente_pj', 'aop:cadastros.comum/validar_cliente_pj'. 'arquivo' é um caminho "
        "de catálogo de 'textos' (catalogos/...). Casos de teste novos vão em arquivos novos na pasta de casos da AOP "
        "(testes/<dominio>/<subdominio>/<aop>/<caso>.yaml, no formato dos casos de 'textos'); os casos existentes ficam "
        "como estão, para a regressão continuar cobrindo o que já funcionava. Os arquivos de uma skill são relativos a ela "
        "(skill.yaml, o código e os testes); o skill.yaml da nova versão segue o da versão atual em 'artefatos.skill' "
        "(mesmas chaves, versao + 1, mesmo contrato, entrada modulo:funcao, testes listados). Os trechos de 'substituir.de' são copiados de 'textos', caractere por caractere. "
        "Numa AOP, mude só o necessário e use só construções da 'gramatica'; o texto resultante precisa compilar e manter "
        "as garantias da versão publicada. Havendo 'erros_anteriores', corrija exatamente esses erros a partir da 'proposta_anterior'."),
}
SELECTION_SCHEMA = schema_object({"opcoes": {"type": "array", "items": schema_object({
    "rotulo": _S, "justificativa": _S,
    "chamadas": {"type": "array", "items": schema_object({
        "aop": _S,
        "argumentos": {"type": "array", "items": schema_object({
            "nome": _S, "de": _SN, "valor": _SN,
            "operacao": nullable({"type": "string", "enum": ["fracao", "percentual", "soma", "diferenca", "igual"]}),
            "referencia": _SN, "parametro": _SN, "parametro_referencia": _SN})}})}})}})
INSTRUCTIONS["selecionar"] = (
    "A AOP recusou o pedido do cliente ('objetivo'). Proponha alternativas que cumprem esse pedido de outra forma que o "
    "controle permite. Quando o controle permite uma parte agora, a primeira alternativa faz essa parte agora e deixa o "
    "resto para quando ele permitir (o resto é uma derivação 'diferenca' com 'referencia' valor e 'parametro_referencia' o "
    "que o controle permite agora, como limite.disponivel_agora); depois, fazer tudo quando o controle permitir, e pedir a "
    "mudança do controle pelo processo previsto. Não ofereça consultas, "
    "dúvidas nem a operação recusada com o mesmo valor. Use só AOPs de 'aops_publicadas'; cada alternativa é uma "
    "lista de chamadas. Cada argumento de uma chamada é uma entrada da AOP e vem de um caminho do 'estado' ('de'), de um "
    "valor literal ('valor') ou de uma derivação ('operacao' sobre 'referencia' com 'parametro' ou 'parametro_referencia'); "
    "os caminhos usam os campos de 'estado' e seus 'membros' (como limite.disponivel_agora); quando o estado já tem a "
    "escolha que o cliente fez a partir de uma entrada (destinatario, escolhido a partir de destinatario_informado), passe o "
    "valor escolhido (destinatario.nome_exibicao), para não perguntar de novo; "
    "entradas que o cliente ainda vai informar ficam de fora. O 'rotulo' descreve a alternativa para o cliente com lacunas "
    "{n.entrada} (a entrada da chamada n, como {1.valor} ou {2.quando|hora}), nunca com valores escritos, e sem lacunas "
    "de entradas que ficam de fora. Nenhuma "
    "alternativa divide, repete, adia ou disfarça a operação recusada para escapar do controle.")
SCHEMAS = {"investigar": INVESTIGATION_SCHEMA, "planejar": PLAN_SCHEMA, "candidato": CANDIDATE_SCHEMA,
           "selecionar": SELECTION_SCHEMA}
TIMEOUTS = {"investigar": 180.0, "planejar": 300.0, "candidato": 600.0, "selecionar": 180.0}


def _no_nulls(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _no_nulls(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_no_nulls(v) for v in obj]
    return obj


def _from_agent(kind: str, out: dict[str, Any]) -> dict[str, Any]:
    """The strict answer back in the shape agency reads (the same as the scripted model's)."""
    out = _no_nulls(out)
    if kind == "investigar" and isinstance(out.get("args"), list):
        out["args"] = {a["nome"]: {"true": True, "false": False}.get(a["valor"], a["valor"]) for a in out["args"]}
    if kind == "selecionar":
        for o in out.get("opcoes") or []:
            for c in o.get("chamadas") or []:
                com = {}
                for a in c.pop("argumentos", None) or []:
                    if a.get("operacao"):
                        com[a["nome"]] = {"derivacao": {k: a[k] for k in ("operacao", "referencia", "parametro",
                                                                          "parametro_referencia") if a.get(k) is not None}}
                    elif a.get("de"):
                        com[a["nome"]] = {"de": a["de"]}
                    elif a.get("valor") is not None:
                        com[a["nome"]] = {"valor": a["valor"]}
                c["com"] = com
    if kind == "candidato":
        for m in out.get("mudancas") or []:
            if isinstance(m.get("arquivos"), list):
                m["arquivos"] = {f["caminho"]: f["conteudo"] for f in m["arquivos"]}
    return out


class LiveAgencyModel:
    """Live mode: one request per turn to the agent of the agentic integrations' resource."""

    def __init__(self, model_port: Any, catalog: Any) -> None:
        self.port = model_port
        self.catalog = catalog

    async def __call__(self, kind: str, req: dict[str, Any]) -> dict[str, Any]:
        integration = "agente.diagnosticar" if kind == "investigar" else "agente.planejar"
        base = "planejar" if kind in ("revisar", "planejar_declarado") else kind
        spec: IntegrationSpec = self.catalog.integrations[integration]
        request = ActionRequest(integration=spec, inputs=req, timeout=TIMEOUTS[base], idempotency_key=f"agencia:{kind}",
                                data_mode="ao_vivo", actor=Actor("agente"), instruction=INSTRUCTIONS[base],
                                json_schema=SCHEMAS[base])
        obs = await self.port.invoke(request)
        if obs.result != "ok" or not isinstance(obs.output, dict):
            if base == "investigar":
                return {"acao": "concluir", "hipoteses": [], "lacuna": f"agente indisponível: {obs.reason}", "conclusivo": False}
            if base == "selecionar":
                return {"opcoes": [], "erro": obs.reason}
            return {"texto": "", "ponto": None} if base == "planejar" else {"mudancas": [], "erro": obs.reason}
        return _from_agent(base, dict(obs.output))


def describe(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
