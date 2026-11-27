"""Ajuste local: validacao e registro (docs/specs/aprendizado.md, INT-48 e INT-49).

O `studio` valida e grava a revisao e o evento na trilha. O executor so aplica.
Nada aqui publica: o registro nao muda, e o ajuste vale para uma chamada.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import yaml

from aopkb.catalog.loader import Catalog
from aopkb.compiler import compile_doc
from aopkb.core import blueprint_yaml, history
from aopkb.core.blueprint import ActionStep, walk
from aopkb.core.errors import AopkbError
from aopkb.core.ports import BlueprintSource, TrailPort
from aopkb.core.records import Actor, Event, EventType, NewEvent, Revision
from aopkb.language import parse, text_of


class AdjustmentRefused(AopkbError):
    """O ajuste local nao passou na validacao. Nada foi gravado."""


def _find(node: Any, step_id: str) -> dict[str, Any] | None:
    if isinstance(node, dict):
        if node.get("id") == step_id:
            return node
        node = list(node.values())
    if isinstance(node, list):
        for item in node:
            found = _find(item, step_id)
            if found is not None:
                return found
    return None


def _comparable(text: str, step_id: str) -> dict[str, Any]:
    """O blueprint sem a origem do texto e sem a chave que o ajuste pode mudar."""
    data = yaml.safe_load(text)
    data.pop("source", None)
    (_find(data.get("body"), step_id) or {}).pop("instruction", None)
    return data


def effective_revision(trail: TrailPort, events: list[Event], call_id: str) -> Revision | None:
    """A revisao em vigor na chamada: a do ultimo ajuste, ou a do inicio da chamada."""
    of_call = [event for event in events if event.call_id == call_id]
    adjusted = [event for event in of_call if event.type is EventType.LOCAL_ADJUSTMENT]
    if adjusted:
        return trail.get_revision(adjusted[-1].data["new_revision"])
    started = [event for event in of_call if event.type is EventType.CALL_STARTED and event.revision_id]
    return trail.get_revision(started[0].revision_id or "") if started else None


def adjust(
    trail: TrailPort,
    catalog: Catalog,
    source: BlueprintSource,
    published: list[Any],
    distinct: Any,
    *,
    run_id: str,
    call_id: str,
    line: int,
    instruction: str,
    justificativa: str,
    actor: Actor,
    now: datetime,
) -> Event:
    """Valida e registra um ajuste local na instrucao de um passo pendente. Devolve o evento gravado."""
    events, calls = trail.events(run_id), trail.calls(run_id)
    trail.get_call(run_id, call_id)  # NotFoundError: chamada desconhecida
    if history.run_status(events, calls) in ("concluida", "falhou") or history.call_status(events, call_id) == "concluida":
        raise AdjustmentRefused(f"a chamada {call_id} ja terminou: nao ha passo pendente para ajustar")
    current = effective_revision(trail, events, call_id)
    if current is None:
        raise AdjustmentRefused(f"a chamada {call_id} ainda nao comecou")
    blueprint = current.blueprint()
    step = next((item for item in walk(blueprint.body) if item.line == line), None)
    if step is None:
        raise AdjustmentRefused(f"nenhum passo comeca na linha {line} de {blueprint.ref}")
    if not isinstance(step, ActionStep) or step.adjustable_by is None or step.instruction is None:
        raise AdjustmentRefused(f"o passo da linha {line} nao e ajustavel: so um passo com `ajustavel` e `instrucao` aceita ajuste local")
    allowed = blueprint.alcadas.get(step.adjustable_by, [])
    if actor.papel not in allowed:
        raise AdjustmentRefused(f"o papel `{actor.papel}` nao tem a alcada `{step.adjustable_by}` (papeis: {', '.join(allowed)})")
    justificativa, instruction = justificativa.strip(), instruction.strip()
    if not justificativa:
        raise AdjustmentRefused("o ajuste local exige justificativa")
    if not instruction or "\n" in instruction:
        raise AdjustmentRefused("a instrucao precisa ser um texto de uma linha")
    if instruction == step.instruction:
        raise AdjustmentRefused("a instrucao informada e igual a atual: nada a ajustar")
    if any(event.call_id == call_id and event.step_id == step.id and event.type is EventType.STEP_STARTED for event in events):
        raise AdjustmentRefused(f"o passo da linha {line} ja comecou nesta chamada: so um passo pendente aceita ajuste")

    # A mudanca passa pelo mesmo caminho de uma versao: texto, compilacao e blueprint.
    data = yaml.safe_load(current.blueprint_yaml)
    target = _find(data.get("body"), step.id)
    assert target is not None
    target["instruction"] = instruction
    text = text_of(blueprint_yaml.loads(yaml.safe_dump(data, allow_unicode=True, sort_keys=False)))
    try:
        compiled = compile_doc(parse(text), catalog, source, published=published, distinct=distinct)
    except AopkbError as error:
        raise AdjustmentRefused(f"a revisao ajustada nao compila: {error}") from error
    compiled_yaml = blueprint_yaml.dumps(compiled)
    if _comparable(compiled_yaml, step.id) != _comparable(current.blueprint_yaml, step.id):
        raise AdjustmentRefused("a revisao ajustada difere da anterior fora da instrucao do passo: ajuste recusado")

    revision = Revision.build(
        blueprint_yaml=compiled_yaml,
        aop_text=text,
        origin="ajuste_local",
        created_at=now,
        commit=current.commit,
        parent_revision_id=current.revision_id,
    )
    trail.put_revision(revision)
    return trail.append(
        NewEvent(
            run_id=run_id,
            type=EventType.LOCAL_ADJUSTMENT,
            at=now,
            actor=actor,
            call_id=call_id,
            step_id=step.id,
            line=line,
            revision_id=revision.revision_id,
            data={
                "previous_revision": current.revision_id,
                "new_revision": revision.revision_id,
                "from_step": step.id,
                "alcada": step.adjustable_by,
                "justificativa": justificativa,
                "instruction_before": step.instruction,
                "instruction_after": instruction,
            },
        )
    )
