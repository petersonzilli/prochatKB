"""Indicadores do piloto, calculados da trilha (docs/specs/aprendizado.md, "Indicadores do piloto")."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import Any

from aopkb.core import history
from aopkb.core.blueprint import Blueprint, SwitchStep
from aopkb.core.ports import TrailPort
from aopkb.core.records import EventType

from .drafting import chosen_value, decision_before
from .proposals import ProposalStore

T = EventType


def indicators(
    trail: TrailPort, proposals: ProposalStore, *, aop: str | None = None, latest: Callable[[str], Blueprint | None] = lambda _aop: None
) -> dict[str, Any]:
    """Os quatro indicadores. Execucoes de teste ficam de fora. `latest` entrega a versao publicada mais recente de uma AOP."""
    where: Counter[tuple[str, int, str | None, int | None]] = Counter()
    manual: dict[str, float] = {}
    answered: dict[tuple[str, str, str], str] = {}  # (aop, expressao da escolha, valor) -> primeira execucao que respondeu
    repeated: list[dict[str, Any]] = []
    contradictions: list[dict[str, Any]] = []
    runs = 0
    for run in trail.list_runs():
        if run.test:
            continue
        events = trail.events(run.run_id)
        calls = {call.call_id: call for call in trail.calls(run.run_id)}
        if aop and not any(call.aop == aop for call in calls.values()):
            continue
        runs += 1
        for event in history.interventions(events):
            call = calls.get(event.call_id or "")
            if call and aop in (None, call.aop):
                where[(call.aop, call.version, event.step_id, event.line)] += 1
        opened: dict[tuple[str | None, str | None, str], Any] = {}
        seconds = 0.0
        new_answers: dict[tuple[str, str, str], str] = {}
        for event in events:
            call = calls.get(event.call_id or "")
            if call is None or aop not in (None, call.aop):
                continue
            key = (event.call_id, event.step_id, event.iteration)
            if event.type is T.INTERRUPT_OPENED:
                opened[key] = event
                decision = decision_before(events, event)
                if decision is not None:
                    value = (call.aop, decision.data["by"], str(decision.data["key"]))
                    if value in answered:
                        repeated.append(
                            {
                                "execucao": run.run_id,
                                "chamada": event.call_id,
                                "aop": call.aop,
                                "escolha": value[1],
                                "valor": value[2],
                                "respondida_em": answered[value],
                            }
                        )
            elif event.type is T.ANSWER_ACCEPTED and key in opened:
                seconds += (event.at - opened[key].at).total_seconds()
                decision = decision_before(events, event)
                chosen = chosen_value(trail, event)
                if decision is not None and chosen is not None:
                    on, answer_key = decision.data["by"], str(decision.data["key"])
                    new_answers.setdefault((call.aop, on, answer_key), run.run_id)
                    published = latest(call.aop)
                    # A regra publicada: o caso que a versao mais recente tem para o valor, e o que ele atribui de inicio.
                    switch = next(
                        (step for step in (published.steps() if published else []) if isinstance(step, SwitchStep) and step.by == on), None
                    )
                    position, case = switch.case_of(answer_key) if switch else (None, None)
                    rule = switch.result_of(case) if switch and case is not None and position is not None else None
                    if rule is not None and rule != chosen:
                        contradictions.append(
                            {
                                "execucao": run.run_id,
                                "chamada": event.call_id,
                                "aop": call.aop,
                                "escolha": on,
                                "valor": value,
                                "escolhido": chosen,
                                "regra_publicada": rule,
                            }
                        )
        manual[run.run_id] = seconds
        for value, first in new_answers.items():
            answered.setdefault(value, first)
    rejected = [p.proposta_id for p in proposals.list("rejeitada") if aop in (None, p.aop)]
    return {
        "execucoes": runs,
        "intervencoes": [
            {"aop": a, "versao": v, "passo": s, "linha": line, "quantidade": count}
            for (a, v, s, line), count in sorted(where.items(), key=lambda item: (-item[1], str(item[0])))
        ],
        "trabalho_manual_por_execucao_segundos": manual,
        "perguntas_repetidas": repeated,
        "correcoes_de_encaminhamento": {"propostas_rejeitadas": rejected, "decisoes_contra_regra_publicada": contradictions},
    }
