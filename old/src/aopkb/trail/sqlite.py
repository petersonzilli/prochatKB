"""Trilha em SQLite, so de acrescimo. Implementa `TrailPort` (docs/specs/trilha.md).

Atende INT-57: gatilhos do banco recusam UPDATE e DELETE em toda tabela da
trilha, e esta classe nao oferece metodo de alteracao.
"""

from __future__ import annotations

import fcntl
import json
import os
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from aopkb.core.errors import AppendOnlyError, NotFoundError, TrailError
from aopkb.core.records import (
    Actor,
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

from .evidence import EvidenceStore

SCHEMA_VERSION = 2
APPEND_ONLY_TABLES = ("runs", "calls", "events", "revisions", "evidence", "custody")
_APPEND_ONLY_MESSAGE = "trilha so de acrescimo"

_SCHEMA = """
CREATE TABLE runs (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      TEXT NOT NULL UNIQUE,
    aop         TEXT NOT NULL,
    version     INTEGER NOT NULL,
    inputs      TEXT NOT NULL,
    usuario     TEXT NOT NULL,
    papel       TEXT NOT NULL,
    data_mode   TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    test        INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE calls (
    run_id          TEXT NOT NULL REFERENCES runs(run_id),
    call_id         TEXT NOT NULL,
    parent_call_id  TEXT,
    aop             TEXT NOT NULL,
    version         INTEGER NOT NULL,
    step_id         TEXT,
    iteration       TEXT NOT NULL DEFAULT '',
    item_index      INTEGER,
    created_at      TEXT NOT NULL,
    PRIMARY KEY (run_id, call_id)
);
CREATE TABLE events (
    event_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       TEXT NOT NULL REFERENCES runs(run_id),
    call_id      TEXT,
    step_id      TEXT,
    iteration    TEXT NOT NULL DEFAULT '',
    line         INTEGER,
    revision_id  TEXT,
    type         TEXT NOT NULL,
    at           TEXT NOT NULL,
    usuario      TEXT NOT NULL,
    papel        TEXT NOT NULL,
    data         TEXT NOT NULL,
    evidence     TEXT NOT NULL
);
CREATE INDEX events_by_run ON events (run_id, event_id);
CREATE INDEX events_by_step ON events (run_id, call_id, step_id, iteration);
CREATE TABLE revisions (
    revision_id         TEXT PRIMARY KEY,
    aop                 TEXT NOT NULL,
    version             INTEGER NOT NULL,
    origin              TEXT NOT NULL,
    aop_text            TEXT NOT NULL,
    blueprint_yaml      TEXT NOT NULL,
    commit_id           TEXT,
    parent_revision_id  TEXT,
    created_at          TEXT NOT NULL
);
CREATE TABLE evidence (
    sha256      TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    media_type  TEXT NOT NULL,
    size        INTEGER NOT NULL,
    label       TEXT,
    event_id    INTEGER NOT NULL REFERENCES events(event_id)
);
CREATE TABLE custody (
    seq      INTEGER PRIMARY KEY AUTOINCREMENT,
    kind     TEXT NOT NULL,
    at       TEXT NOT NULL,
    usuario  TEXT NOT NULL,
    papel    TEXT NOT NULL,
    data     TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Custody:
    """Um ato da cadeia de custodia da estacao: um backup gerado ou uma restauracao (D-79)."""

    seq: int
    kind: str  # backup ou restore
    at: datetime
    actor: Actor
    data: dict[str, Any]


def _triggers() -> str:
    parts = []
    for table in APPEND_ONLY_TABLES:
        for action in ("UPDATE", "DELETE"):
            parts.append(
                f"CREATE TRIGGER {table}_no_{action.lower()} BEFORE {action} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{_APPEND_ONLY_MESSAGE}'); END;"
            )
    return "\n".join(parts)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class SqliteTrail:
    def __init__(self, db_path: Path, evidence_dir: Path) -> None:
        self.db_path = Path(db_path)
        self._evidence = EvidenceStore(evidence_dir)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.db_path, isolation_level=None, timeout=30)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode = WAL")  # um processo grava, outros leem
        self._db.execute("PRAGMA foreign_keys = ON")
        self._migrate()
        self._held: dict[str, int] = {}

    def close(self) -> None:
        for run_id in list(self._held):
            self.release_run(run_id)
        self._db.close()

    # --- conducao: uma execucao e conduzida por um comando de cada vez ---

    def hold_run(self, run_id: str) -> bool:
        """Trava de arquivo: o sistema a solta sozinho se o processo cair."""
        if run_id in self._held:
            return False
        folder = self.db_path.parent / "conducao"
        folder.mkdir(exist_ok=True)
        descriptor = os.open(folder / f"{run_id}.lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(descriptor)
            return False
        self._held[run_id] = descriptor
        return True

    def release_run(self, run_id: str) -> None:
        descriptor = self._held.pop(run_id, None)
        if descriptor is not None:
            os.close(descriptor)  # fechar solta a trava

    def _migrate(self) -> None:
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            return
        if version != 0:
            raise TrailError(f"versao de esquema desconhecida: {version}")
        self._db.executescript(f"BEGIN IMMEDIATE;\n{_SCHEMA}\n{_triggers()}\nPRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")

    def _write(self, statements: list[tuple[str, tuple[Any, ...]]]) -> int:
        """Executa em uma transacao e devolve o ultimo id inserido."""
        try:
            self._db.execute("BEGIN IMMEDIATE")
            last = 0
            for sql, params in statements:
                last = self._db.execute(sql, params).lastrowid or last
            self._db.execute("COMMIT")
            return last
        except sqlite3.Error as error:
            if self._db.in_transaction:
                self._db.execute("ROLLBACK")
            if _APPEND_ONLY_MESSAGE in str(error):
                raise AppendOnlyError(str(error)) from error
            raise TrailError(str(error)) from error

    # --- gravacao ---

    def put_run(self, run: NewRun) -> RunRecord:
        try:
            self._db.execute("BEGIN IMMEDIATE")
            number = self._db.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM runs").fetchone()[0]
            run_id = f"E-{number:04d}"
            self._db.execute(
                "INSERT INTO runs (run_id, aop, version, inputs, usuario, papel, data_mode, started_at, test) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    run.aop,
                    run.version,
                    _json(run.inputs),
                    run.actor.usuario,
                    run.actor.papel,
                    run.data_mode,
                    run.started_at.isoformat(),
                    int(run.test),
                ),
            )
            self._db.execute("COMMIT")
        except sqlite3.Error as error:
            if self._db.in_transaction:
                self._db.execute("ROLLBACK")
            raise TrailError(str(error)) from error
        return RunRecord(run_id=run_id, **run.model_dump())

    def put_call(self, call: NewCall) -> CallRecord:
        try:
            self._db.execute("BEGIN IMMEDIATE")
            number = self._db.execute("SELECT COUNT(*) + 1 FROM calls WHERE run_id = ?", (call.run_id,)).fetchone()[0]
            call_id = f"C-{number:02d}"
            self._db.execute(
                "INSERT INTO calls (run_id, call_id, parent_call_id, aop, version, step_id, iteration, item_index, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    call.run_id,
                    call_id,
                    call.parent_call_id,
                    call.aop,
                    call.version,
                    call.step_id,
                    call.iteration,
                    call.item_index,
                    call.created_at.isoformat(),
                ),
            )
            self._db.execute("COMMIT")
        except sqlite3.Error as error:
            if self._db.in_transaction:
                self._db.execute("ROLLBACK")
            raise TrailError(str(error)) from error
        return CallRecord(call_id=call_id, **call.model_dump())

    def put_revision(self, revision: Revision) -> None:
        self._write(
            [
                (
                    "INSERT OR IGNORE INTO revisions (revision_id, aop, version, origin, aop_text, blueprint_yaml, "
                    "commit_id, parent_revision_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        revision.revision_id,
                        revision.aop,
                        revision.version,
                        revision.origin,
                        revision.aop_text,
                        revision.blueprint_yaml,
                        revision.commit,
                        revision.parent_revision_id,
                        revision.created_at.isoformat(),
                    ),
                )
            ]
        )

    def put_evidence(self, content: bytes, *, kind: str, media_type: str, label: str | None = None) -> Evidencia:
        return self._evidence.put(content, kind=kind, media_type=media_type, label=label)

    def append(self, event: NewEvent) -> Event:
        try:
            data = _json(event.data)
        except (TypeError, ValueError) as error:
            raise TrailError(f"dados do evento fora de JSON: {error}") from error
        try:
            self._db.execute("BEGIN IMMEDIATE")
            event_id = self._db.execute(
                "INSERT INTO events (run_id, call_id, step_id, iteration, line, revision_id, type, at, usuario, papel, data, evidence) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event.run_id,
                    event.call_id,
                    event.step_id,
                    event.iteration,
                    event.line,
                    event.revision_id,
                    event.type.value,
                    event.at.isoformat(),
                    event.actor.usuario,
                    event.actor.papel,
                    data,
                    _json([item.model_dump() for item in event.evidence]),
                ),
            ).lastrowid
            for item in event.evidence:
                self._db.execute(
                    "INSERT OR IGNORE INTO evidence (sha256, kind, media_type, size, label, event_id) VALUES (?, ?, ?, ?, ?, ?)",
                    (item.sha256, item.kind, item.media_type, item.size, item.label, event_id),
                )
            self._db.execute("COMMIT")
        except sqlite3.Error as error:
            if self._db.in_transaction:
                self._db.execute("ROLLBACK")
            raise TrailError(str(error)) from error
        assert event_id is not None  # um INSERT sempre devolve a linha nova
        return Event(event_id=event_id, **event.model_dump())

    def put_custody(self, kind: str, *, at: datetime, actor: Actor, data: dict[str, Any]) -> Custody:
        """Grava um ato da cadeia de custodia. Fica fora das execucoes: vale para a estacao inteira."""
        seq = self._write(
            [
                (
                    "INSERT INTO custody (kind, at, usuario, papel, data) VALUES (?, ?, ?, ?, ?)",
                    (kind, at.isoformat(), actor.usuario, actor.papel, _json(data)),
                )
            ]
        )
        return Custody(seq=seq, kind=kind, at=at, actor=actor, data=data)

    # --- leitura ---

    def custody(self) -> list[Custody]:
        return [
            Custody(
                seq=row["seq"],
                kind=row["kind"],
                at=datetime.fromisoformat(row["at"]),
                actor=Actor(usuario=row["usuario"], papel=row["papel"]),
                data=json.loads(row["data"]),
            )
            for row in self._db.execute("SELECT * FROM custody ORDER BY seq")
        ]

    def evidence_hashes(self) -> list[str]:
        """O hash de cada evidencia registrada. Para conferir os arquivos."""
        return [row[0] for row in self._db.execute("SELECT sha256 FROM evidence ORDER BY sha256")]

    @staticmethod
    def _run(row: sqlite3.Row) -> RunRecord:
        return RunRecord(
            run_id=row["run_id"],
            aop=row["aop"],
            version=row["version"],
            inputs=json.loads(row["inputs"]),
            actor=Actor(usuario=row["usuario"], papel=row["papel"]),
            data_mode=row["data_mode"],
            started_at=datetime.fromisoformat(row["started_at"]),
            test=bool(row["test"]),
        )

    @staticmethod
    def _call(row: sqlite3.Row) -> CallRecord:
        return CallRecord(
            run_id=row["run_id"],
            call_id=row["call_id"],
            parent_call_id=row["parent_call_id"],
            aop=row["aop"],
            version=row["version"],
            step_id=row["step_id"],
            iteration=row["iteration"],
            item_index=row["item_index"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def get_run(self, run_id: str) -> RunRecord:
        row = self._db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"execucao nao encontrada: {run_id}")
        return self._run(row)

    def list_runs(self) -> list[RunRecord]:
        return [self._run(row) for row in self._db.execute("SELECT * FROM runs ORDER BY seq")]

    def get_call(self, run_id: str, call_id: str) -> CallRecord:
        row = self._db.execute("SELECT * FROM calls WHERE run_id = ? AND call_id = ?", (run_id, call_id)).fetchone()
        if row is None:
            raise NotFoundError(f"chamada nao encontrada: {run_id} {call_id}")
        return self._call(row)

    def calls(self, run_id: str) -> list[CallRecord]:
        rows = self._db.execute("SELECT * FROM calls WHERE run_id = ? ORDER BY rowid", (run_id,))
        return [self._call(row) for row in rows]

    def get_revision(self, revision_id: str) -> Revision:
        row = self._db.execute("SELECT * FROM revisions WHERE revision_id = ?", (revision_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"revisao nao encontrada: {revision_id}")
        return Revision(
            revision_id=row["revision_id"],
            aop=row["aop"],
            version=row["version"],
            origin=row["origin"],
            aop_text=row["aop_text"],
            blueprint_yaml=row["blueprint_yaml"],
            commit=row["commit_id"],
            parent_revision_id=row["parent_revision_id"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def events(
        self,
        run_id: str,
        *,
        call_id: str | None = None,
        types: Iterable[EventType] | None = None,
        after_event_id: int = 0,
    ) -> list[Event]:
        sql = "SELECT * FROM events WHERE run_id = ? AND event_id > ?"
        params: list[Any] = [run_id, after_event_id]
        if call_id is not None:
            sql += " AND call_id = ?"
            params.append(call_id)
        if types is not None:
            names = [EventType(item).value for item in types]
            sql += f" AND type IN ({', '.join('?' for _ in names)})"
            params.extend(names)
        rows = self._db.execute(sql + " ORDER BY event_id", params)
        return [
            Event(
                event_id=row["event_id"],
                run_id=row["run_id"],
                call_id=row["call_id"],
                step_id=row["step_id"],
                iteration=row["iteration"],
                line=row["line"],
                revision_id=row["revision_id"],
                type=EventType(row["type"]),
                at=datetime.fromisoformat(row["at"]),
                actor=Actor(usuario=row["usuario"], papel=row["papel"]),
                data=json.loads(row["data"]),
                evidence=[Evidencia(**item) for item in json.loads(row["evidence"])],
            )
            for row in rows
        ]

    def read_evidence(self, sha256: str) -> bytes:
        return self._evidence.read(sha256)
