"""Models that drive agency: the scripted one of controlled mode and the provider one."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

from aopkb.core.contracts import IntegrationSpec
from aopkb.core.events import Actor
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


class ProviderAgencyModel:
    """Live mode: the model resource of the agentic integrations, one JSON request per turn."""

    def __init__(self, model_port: Any, catalog: Any) -> None:
        self.port = model_port
        self.catalog = catalog

    async def __call__(self, kind: str, req: dict[str, Any]) -> dict[str, Any]:
        integration = "agente.diagnosticar" if kind == "investigar" else "agente.planejar"
        spec: IntegrationSpec = self.catalog.integrations[integration]
        if kind == "investigar":
            instruction = ("Proponha UMA ação do menu para investigar a lacuna, ou conclua. Responda em JSON: "
                           '{"acao": ..., "alvo": ..., "consulta": ..., "args": {...}, "hipotese": ..., "codigo": ...} '
                           'ou {"acao": "concluir", "hipoteses": [{"descricao", "evidencias": [n], "confirmada"}], '
                           '"lacuna", "proximos_passos", "conclusivo"}. Respeite as camadas: A antes de B; C nomeia a hipótese.')
            schema = {"acao": "Texto"}
        else:
            instruction = ("Escreva o plano como uma AOP efêmera em Português Estruturado, usando só as capacidades dadas, "
                           "e diga o ponto de inserção. Responda em JSON: {\"texto\": \"...\", \"ponto\": \"C-xx:pN\"}.")
            schema = {"texto": "Texto", "ponto": "Texto"}
        request = ActionRequest(integration=spec, inputs=req, timeout=180, idempotency_key=f"agencia:{kind}",
                                data_mode="ao_vivo", actor=Actor("agente"), instruction=instruction, output_schema=schema)
        obs = await self.port.invoke(request)
        if obs.result != "ok" or not isinstance(obs.output, dict):
            return {"acao": "concluir", "hipoteses": [], "lacuna": f"modelo indisponível: {obs.reason}", "conclusivo": False} \
                if kind == "investigar" else {"texto": "", "ponto": None}
        return dict(obs.output)


def describe(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
