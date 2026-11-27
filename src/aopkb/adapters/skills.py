"""The `skill` adapter: runs the pinned skill version in the sandbox."""

from __future__ import annotations

from aopkb.core.ports import ActionRequest, Observation
from aopkb.skills.sandbox import Sandbox


class SkillPort:
    def __init__(self, sandbox: Sandbox) -> None:
        self.sandbox = sandbox

    async def invoke(self, request: ActionRequest) -> Observation:
        ref = request.integration.skill or ""
        res = await self.sandbox.run(ref, request.inputs, timeout=request.timeout)
        evidence = []
        if request.recorder is not None:
            import json
            evidence.append(request.recorder.evidence(json.dumps(
                {"skill": ref, "entradas": request.inputs, "ok": res.ok, "saidas": res.outputs, "erro": res.error,
                 "log": res.log}, ensure_ascii=False, default=str).encode(), kind="skill", media_type="application/json",
                label=f"sandbox {ref}"))
        if res.timed_out:
            return Observation("prazo", reason=res.error, error_kind="prazo", evidence=evidence, meta={"skill": ref})
        if not res.ok:
            return Observation("falha", reason=res.error, error_kind=res.error_kind or "nao_declarado", evidence=evidence,
                               meta={"skill": ref})
        return Observation("ok", output=res.outputs, evidence=evidence, meta={"skill": ref})
