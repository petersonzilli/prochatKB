"""Trilha em memoria, para testes. Mesmo contrato da trilha em SQLite."""

from __future__ import annotations

import json
from collections.abc import Iterable

from aopkb.core.errors import NotFoundError, TrailError
from aopkb.core.ids import sha256_hex
from aopkb.core.records import (
    CallRecord,
    Event,
    EventType,
    Evidencia,
    NewCall,
    NewEvent,
    NewRun,
    Revision,
    RunRecord,
)


class MemoryTrail:
    def __init__(self) -> None:
        self._runs: dict[str, RunRecord] = {}
        self._calls: dict[tuple[str, str], CallRecord] = {}
        self._events: list[Event] = []
        self._revisions: dict[str, Revision] = {}
        self._evidence: dict[str, bytes] = {}
        self._held: set[str] = set()

    def put_run(self, run: NewRun) -> RunRecord:
        record = RunRecord(run_id=f"E-{len(self._runs) + 1:04d}", **run.model_dump())
        self._runs[record.run_id] = record
        return record

    def put_call(self, call: NewCall) -> CallRecord:
        if call.run_id not in self._runs:
            raise TrailError(f"execucao nao encontrada: {call.run_id}")
        number = sum(1 for run_id, _ in self._calls if run_id == call.run_id) + 1
        record = CallRecord(call_id=f"C-{number:02d}", **call.model_dump())
        self._calls[(record.run_id, record.call_id)] = record
        return record

    def put_revision(self, revision: Revision) -> None:
        self._revisions.setdefault(revision.revision_id, revision)

    def put_evidence(self, content: bytes, *, kind: str, media_type: str, label: str | None = None) -> Evidencia:
        digest = sha256_hex(content)
        self._evidence.setdefault(digest, bytes(content))
        return Evidencia(sha256=digest, kind=kind, media_type=media_type, size=len(content), label=label)

    def append(self, event: NewEvent) -> Event:
        if event.run_id not in self._runs:
            raise TrailError(f"execucao nao encontrada: {event.run_id}")
        try:
            # Mesmo limite da trilha em SQLite: os dados precisam caber em JSON.
            data = json.loads(json.dumps(event.data, ensure_ascii=False, sort_keys=True))
        except (TypeError, ValueError) as error:
            raise TrailError(str(error)) from error
        record = Event(event_id=len(self._events) + 1, **{**event.model_dump(), "data": data})
        self._events.append(record)
        return record

    def get_run(self, run_id: str) -> RunRecord:
        try:
            return self._runs[run_id]
        except KeyError:
            raise NotFoundError(f"execucao nao encontrada: {run_id}") from None

    def list_runs(self) -> list[RunRecord]:
        return list(self._runs.values())

    def get_call(self, run_id: str, call_id: str) -> CallRecord:
        try:
            return self._calls[(run_id, call_id)]
        except KeyError:
            raise NotFoundError(f"chamada nao encontrada: {run_id} {call_id}") from None

    def calls(self, run_id: str) -> list[CallRecord]:
        return [call for (owner, _), call in self._calls.items() if owner == run_id]

    def get_revision(self, revision_id: str) -> Revision:
        try:
            return self._revisions[revision_id]
        except KeyError:
            raise NotFoundError(f"revisao nao encontrada: {revision_id}") from None

    def events(
        self,
        run_id: str,
        *,
        call_id: str | None = None,
        types: Iterable[EventType] | None = None,
        after_event_id: int = 0,
    ) -> list[Event]:
        wanted = None if types is None else {EventType(item) for item in types}
        return [
            event
            for event in self._events
            if event.run_id == run_id
            and event.event_id > after_event_id
            and (call_id is None or event.call_id == call_id)
            and (wanted is None or event.type in wanted)
        ]

    def read_evidence(self, sha256: str) -> bytes:
        try:
            return self._evidence[sha256]
        except KeyError:
            raise NotFoundError(f"evidencia nao encontrada: {sha256}") from None

    def hold_run(self, run_id: str) -> bool:
        if run_id in self._held:
            return False
        self._held.add(run_id)
        return True

    def release_run(self, run_id: str) -> None:
        self._held.discard(run_id)
