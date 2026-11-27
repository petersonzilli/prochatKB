"""Gateway client adapter: ActionRequest -> gateway HTTP request -> Observation."""

from __future__ import annotations

import base64
import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx

from aopkb.core import jsonutil
from aopkb.core.ports import ActionRequest, Observation


class GatewayClient:
    def __init__(self, base_url: Callable[[], str], scope_of: Callable[[ActionRequest], list[str]],
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base_url = base_url
        self.scope_of = scope_of
        self.transport = transport

    async def invoke(self, request: ActionRequest) -> Observation:
        url = f"{self.base_url()}/v1/integracoes/{request.integration.name}"
        headers = {"X-Aopkb-Execucao": request.run_id, "X-Aopkb-Chamada": request.call_id,
                   "X-Aopkb-Usuario": request.actor.user or request.actor.customer or "",
                   "X-Aopkb-Papel": request.actor.role or "", "X-Aopkb-Recursos": ",".join(self.scope_of(request)),
                   "Content-Type": "application/json"}
        body = jsonutil.dumps({"entradas": request.inputs, "modo": request.data_mode, "chave": request.idempotency_key,
                               "prazo": request.timeout})
        t0 = time.monotonic()
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=request.timeout + 5) as client:
                r = await client.post(url, content=body.encode(), headers=headers)
        except httpx.TimeoutException:
            return Observation("prazo", reason="o gateway não respondeu no prazo", error_kind="prazo")
        except httpx.HTTPError as exc:
            return Observation("falha", reason=f"gateway indisponível: {exc}", error_kind="indisponivel")
        data: dict[str, Any] = r.json() if r.content else {}
        measures = {"duration": round(time.monotonic() - t0, 3), "chars_in": len(body), "chars_out": len(r.content)}
        evidence = []
        if request.recorder is not None:
            evidence.append(request.recorder.evidence(
                jsonutil.dumps({"requisicao": {"integracao": request.integration.name, "entradas": request.inputs},
                                "resposta": data, "status": r.status_code}).encode(),
                kind="gateway", media_type="application/json", label=f"{request.integration.name} ({r.status_code})"))
        kind = data.get("kind")
        if r.status_code == 504:
            return Observation("prazo", reason=data.get("reason"), error_kind="prazo", measures=measures, evidence=evidence)
        if r.status_code in (503, 404) or kind == "indisponivel":
            return Observation("falha", reason=data.get("reason"), error_kind="indisponivel", measures=measures,
                               evidence=evidence)
        if r.status_code == 403:
            return Observation("falha", reason=data.get("reason"), error_kind=data.get("error_kind", "escopo"),
                               measures=measures, evidence=evidence)
        if r.status_code == 422:
            return Observation("falha", reason=data.get("reason"), error_kind="contrato_entrada", measures=measures,
                               evidence=evidence)
        if kind == "assistencia" or r.status_code == 428:
            return Observation("assistencia", reason=data.get("reason"), resume_point=data.get("resume_point"),
                               measures=measures, evidence=evidence)
        if kind == "falha":
            return Observation("falha", reason=data.get("reason"), error_kind=data.get("error_kind"), measures=measures,
                               evidence=evidence)
        outputs = _decimals(data.get("outputs") or {})
        return Observation("ok", output=outputs, evidence=evidence, partial=bool(data.get("partial")),
                           observed_at=data.get("observed_at"), measures=measures,
                           meta={"origem": data.get("origin")})


def _decimals(v: Any) -> Any:
    if isinstance(v, float):
        return Decimal(str(v))
    if isinstance(v, dict):
        return {k: _decimals(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_decimals(x) for x in v]
    return v


def b64(content: bytes) -> str:
    return base64.b64encode(content).decode()
