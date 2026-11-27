"""Cliente HTTP do gateway. Traduz `ActionRequest` em requisicao e a resposta em `Observation`."""

from __future__ import annotations

import base64
import json
from typing import Any, Literal

import httpx

from aopkb.core.records import ActionRequest, Evidencia, Observation

# O que o gateway devolve e lido so nestes tres resultados; o resto conta como falha.
_RESULTS: dict[str, Literal["ok", "falha", "assistencia"]] = {"ok": "ok", "falha": "falha", "assistencia": "assistencia"}


class GatewayClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    async def invoke(self, request: ActionRequest) -> Observation:
        headers = {
            "x-aopkb-execucao": request.run_id,
            "x-aopkb-chamada": request.call_id,
            "x-aopkb-usuario": request.actor.usuario,
            "x-aopkb-papel": request.actor.papel,
            "x-aopkb-recursos": ",".join(sorted(request.resources_in_scope)),
            "x-aopkb-modo": request.data_mode,
            "x-aopkb-prazo": str(request.timeout_seconds),
            "x-aopkb-chave": request.idempotency_key,
        }
        url = f"{self.base_url}/v1/integracoes/{request.integration}"
        payload = {"entradas": request.inputs}
        sent = json.dumps(payload, ensure_ascii=False)
        try:
            async with httpx.AsyncClient(timeout=request.timeout_seconds + 5) as client:
                response = await client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException:
            return Observation(result="prazo", reason="o gateway nao respondeu no prazo", chars_sent=len(sent))
        except httpx.HTTPError as error:
            return Observation(result="falha", reason=f"gateway fora do ar: {error!r}", chars_sent=len(sent))
        try:
            body: dict[str, Any] = response.json()
        except ValueError:
            body = {"resultado": "falha", "motivo": f"resposta invalida do gateway ({response.status_code})"}
        evidence: list[Evidencia] = []
        files = body.pop("evidencias", None) or []
        if request.recorder is not None:
            # Requisicao e resposta do gateway, e depois o que a integracao preservou.
            exchange = {"requisicao": {"endereco": url, **payload}, "status": response.status_code, "resposta": body}
            evidence.append(
                request.recorder.put_evidence(
                    json.dumps(exchange, ensure_ascii=False, sort_keys=True).encode("utf-8"),
                    kind="requisicao_e_resposta",
                    media_type="application/json",
                    label=request.integration,
                )
            )
            for item in files:
                evidence.append(
                    request.recorder.put_evidence(
                        base64.b64decode(item["conteudo_base64"]),
                        kind=item["tipo"],
                        media_type=item["media_type"],
                        label=item.get("rotulo"),
                    )
                )
        meta = {"origem": body.get("origem"), "consultado_em": body.get("consultado_em"), "status": response.status_code}
        if response.status_code == 504:
            return Observation(result="prazo", reason=body.get("motivo"), evidence=evidence, meta=meta, chars_sent=len(sent))
        result = body.get("resultado", "falha") if response.status_code == 200 else "falha"
        return Observation(
            result=_RESULTS.get(result, "falha"),
            output=body.get("saida") or {},
            reason=body.get("motivo"),
            evidence=evidence,
            meta={**meta, "url": body.get("origem")},
            chars_sent=len(sent),
            chars_received=len(response.text),
        )
