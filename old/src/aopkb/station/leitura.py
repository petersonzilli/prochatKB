"""O que a auditoria le da trilha: o resumo, os eventos, as revisoes efetivas e as evidencias (INT-58, INT-59, D-79, D-82).

A linha de comando (`auditar`) e o painel leem daqui, para mostrar o mesmo (D-87). Tudo so le.
"""

from __future__ import annotations

import difflib
import json
from typing import Any

from aopkb.core import history
from aopkb.core.errors import BlueprintFormatError, NotFoundError
from aopkb.core.records import Event, Evidencia, Revision
from aopkb.trail import SqliteTrail

from .horario import local_iso
from .station import unreadable


def short(value: Any, limit: int = 160) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def cua_action(data: dict[str, Any]) -> str:
    """Uma acao de navegador em uma linha: camada, acao, alvo e o que a camada de agente decidiu (INT-41)."""
    text = f"navegador · camada {data.get('layer')} · {data.get('action')}" + (
        f" · {short(data['target'], 80)}" if data.get("target") else ""
    )
    if "aprovada" in data:
        text += " · aprovada" if data["aprovada"] else f" · recusada: {data.get('recusa')}"
    if data.get("roteiro_superado"):
        text += f" · roteiro superado na etapa {data['roteiro_superado'].get('etapa')}"
    return text + f" · {data['url']}" if data.get("url") else text


def revision_label(revision: Revision) -> str:
    commit = f" · commit {revision.commit[:10]}" if revision.commit else ""
    return f"{revision.aop}.v{revision.version} · {revision.origin} · revisao {revision.revision_id[:12]}{commit}"


def _attempt_key(event: Event) -> tuple[Any, ...]:
    return event.call_id, event.step_id, event.iteration, event.data.get("attempt")


def _chars(done: list[Event], model_attempts: set[tuple[Any, ...]], model: bool) -> dict[str, int]:
    """Caracteres enviados e recebidos nas tentativas de modelo, ou nas das outras integracoes."""
    chosen = [e for e in done if (_attempt_key(e) in model_attempts) is model]
    return {
        "enviados": sum(e.data.get("chars_sent") or 0 for e in chosen),
        "recebidos": sum(e.data.get("chars_received") or 0 for e in chosen),
    }


class Reader:
    """A leitura de uma execucao, com as revisoes guardadas para nao ler duas vezes."""

    def __init__(self, trail: SqliteTrail, run_id: str) -> None:
        self.trail, self.run_id = trail, run_id
        self.run = trail.get_run(run_id)  # NotFoundError: execucao desconhecida
        self.events, self.calls = trail.events(run_id), trail.calls(run_id)
        self.cache: dict[str, Revision] = {}

    def revision(self, revision_id: str) -> Revision:
        return self.cache.setdefault(revision_id, self.trail.get_revision(revision_id))

    def line_of(self, revision_id: str | None, line: int | None) -> str:
        """`linha N · texto`, da revisao efetiva do evento (INT-62)."""
        if not revision_id or not line:
            return ""
        try:
            return f"linha {line} · {self.revision(revision_id).line_text(line).strip()}"
        except (NotFoundError, IndexError):
            return f"linha {line}"

    def event_rows(self, call_id: str | None = None, kind: str | None = None) -> list[dict[str, Any]]:
        """Os eventos em ordem, com a linha da AOP, quem agiu e, numa acao de navegador, o resumo dela."""
        rows = []
        for event in self.events:
            if (call_id and event.call_id != call_id) or (kind and event.type.value != kind):
                continue
            rows.append(
                {
                    "event": event,
                    "linha": self.line_of(event.revision_id, event.line),
                    "quem": None if event.actor.papel == "executor" else f"{event.actor.usuario} ({event.actor.papel})",
                    "navegador": cua_action(event.data) if event.type is history.EventType.CUA_ACTION else None,
                }
            )
        return rows

    def revisions(self) -> list[dict[str, Any]]:
        """As revisoes efetivas, os passos de cada uma e, num ajuste local, o autor, a alcada e a diferenca (INT-59, MVP-F5)."""
        data = []
        for revision_id, steps in history.revisions_used(self.events).items():
            revision = self.revision(revision_id)
            entry: dict[str, Any] = {
                "revisao": revision_id,
                "aop": revision.aop,
                "versao": revision.version,
                "origem": revision.origin,
                "commit": revision.commit,
                "revisao_anterior": revision.parent_revision_id,
                "rotulo": revision_label(revision),
                "passos": [{"chamada": e.call_id, "passo": e.step_id, "iteracao": e.iteration, "linha": e.line} for e in steps],
            }
            adjusted = next(
                (e for e in self.events if e.type is history.EventType.LOCAL_ADJUSTMENT and e.data.get("new_revision") == revision_id), None
            )
            if adjusted:
                entry["ajuste"] = {
                    "usuario": adjusted.actor.usuario,
                    "papel": adjusted.actor.papel,
                    "alcada": adjusted.data.get("alcada"),
                    "justificativa": adjusted.data.get("justificativa"),
                    "chamada": adjusted.call_id,
                    "a_partir_do_passo": adjusted.data.get("from_step"),
                    "em": local_iso(adjusted.at),
                }
                parent = self.trail.get_revision(revision.parent_revision_id or "")
                entry["diferenca"] = [
                    line.rstrip("\n")
                    for line in difflib.unified_diff(
                        parent.aop_text.splitlines(),
                        revision.aop_text.splitlines(),
                        "revisao anterior",
                        "revisao ajustada",
                        lineterm="",
                        n=1,
                    )
                ]
            data.append(entry)
        return data

    def summary(self) -> dict[str, Any]:
        """O resumo: versoes, codigo, revisoes, intervencoes, limites, consumo e custodia. Horarios no fuso local (INT-63)."""
        run, events, calls = self.run, self.events, self.calls
        used = history.revisions_used(events)
        finished = next((e.data for e in events if e.type is history.EventType.RUN_FINISHED), {})
        attempts = [e for e in events if e.type is history.EventType.ATTEMPT_STARTED]
        done = [e for e in events if e.type is history.EventType.ATTEMPT_FINISHED]
        model_attempts = {_attempt_key(e) for e in attempts if e.data.get("effect") == "model"}
        root = next((e for e in events if e.type is history.EventType.CALL_STARTED and e.revision_id), None)
        started = next((e for e in events if e.type is history.EventType.RUN_STARTED), None)
        unreadable_format = None
        try:
            limits = self.revision(root.revision_id or "").blueprint().limits.declared.model_dump() if root else {}
        except BlueprintFormatError as error:  # gravada num formato anterior: nao le, aponta o codigo (D-82)
            limits, unreadable_format = {}, unreadable(self.trail, run.run_id, error)
        return {
            "execucao": run.run_id,
            "aop": run.aop,
            "versao": run.version,
            "estado": history.run_status(events, calls),
            "desfecho": finished.get("outcome"),
            "modo": run.data_mode,
            "teste": run.test,
            "iniciada_por": run.actor.model_dump(),
            "iniciada_em": local_iso(run.started_at),
            "chamadas": len(calls),
            "codigo": (started.data.get("code") if started else None) or None,
            "formato_ilegivel": unreadable_format,
            "revisoes": [
                {
                    "revisao": rid,
                    "aop": (rev := self.revision(rid)).aop,
                    "versao": rev.version,
                    "origem": rev.origin,
                    "commit": rev.commit,
                    "passos": len(steps),
                    "rotulo": revision_label(rev),
                }
                for rid, steps in used.items()
            ],
            "intervencoes": [
                {
                    "tipo": e.type.value,
                    "chamada": e.call_id,
                    "passo": e.step_id,
                    "linha": e.line,
                    "usuario": e.actor.usuario,
                    "papel": e.actor.papel,
                    "em": local_iso(e.at),
                }
                for e in history.interventions(events)
            ],
            "limites": limits,
            "consumo": {
                "tentativas": len(attempts),
                "chamadas_de_modelo": sum(1 for e in attempts if e.data.get("effect") == "model"),
                "tempo_de_maquina_ms": sum(e.data.get("duration_ms") or 0 for e in done),
                # O custo do modelo separado do que vem dos sites: uma pagina inteira conta como recebida (PL-04).
                "modelo": _chars(done, model_attempts, True),
                "outras_integracoes": _chars(done, model_attempts, False),
            },
            # Cadeia de custodia: as restauracoes por que a execucao passou desde que foi gravada (D-79).
            "custodia": [
                {"restaurada_em": local_iso(item.at), "por": item.actor.model_dump(), **item.data}
                for item in self.trail.custody()
                if item.kind == "restore" and item.at > run.started_at
            ],
        }

    def evidence(self) -> list[tuple[Evidencia, Event]]:
        """Cada evidencia da execucao uma vez, com o primeiro evento que a cita."""
        found: dict[str, tuple[Evidencia, Event]] = {}
        for event in self.events:
            for item in event.evidence:
                found.setdefault(item.sha256, (item, event))
        return list(found.values())

    def find_evidence(self, prefix: str) -> list[tuple[Evidencia, Event]]:
        return [pair for pair in self.evidence() if pair[0].sha256.startswith(prefix)]
