"""The trail: append-only record of executions, revisions, evidence, proposals,
registry index and custody (spec trail.md). SQLite in WAL mode; an in-memory
database with the same schema serves tests and replay."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import os
import sqlite3
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aopkb.core import jsonutil
from aopkb.core.blueprint import from_yaml, to_yaml
from aopkb.core.errors import AopkbError
from aopkb.core.events import Event
from aopkb.core.ports import Evidence, Revision

SCHEMA_VERSION = 2   # 2: phase 1d conversation records (command sequences, admissions, exact acts)

_TABLES = {
    "runs": """run_id TEXT PRIMARY KEY, seq INTEGER, aop TEXT, version INTEGER, inputs TEXT, actor TEXT,
               channel TEXT, data_mode TEXT, supervision TEXT, conversation_id TEXT, test INTEGER, domain TEXT,
               at TEXT""",
    "calls": """run_id TEXT, call_id TEXT, seq INTEGER, parent_call TEXT, aop TEXT, version INTEGER,
                revision_id TEXT, step_id TEXT, iteration TEXT, item INTEGER, at TEXT,
                PRIMARY KEY (run_id, call_id)""",
    "events": """event_id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, call_id TEXT, conversation_id TEXT,
                 step_id TEXT, iteration TEXT, line INTEGER, revision_id TEXT, type TEXT, at TEXT, actor TEXT,
                 data TEXT, evidence TEXT""",
    "revisions": """revision_id TEXT PRIMARY KEY, aop TEXT, version INTEGER, origin TEXT, base TEXT, commit_ref TEXT,
                    text TEXT, blueprint TEXT, instance TEXT, at TEXT""",
    "evidence": """sha256 TEXT PRIMARY KEY, kind TEXT, media_type TEXT, size INTEGER, label TEXT, classe TEXT,
                   at TEXT""",
    "conversations": """conversation_id TEXT PRIMARY KEY, seq INTEGER UNIQUE, customer TEXT, channel TEXT, at TEXT""",
    "custody": """seq INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT, at TEXT, data TEXT""",
    "propostas": """proposta_id TEXT PRIMARY KEY, seq INTEGER UNIQUE, at TEXT, data TEXT""",
    "proposta_eventos": """id INTEGER PRIMARY KEY AUTOINCREMENT, proposta_id TEXT, at TEXT, type TEXT, actor TEXT,
                           data TEXT""",
    "registro_versoes": """aop TEXT, version INTEGER, domain TEXT, path TEXT, commit_ref TEXT, blueprint_sha TEXT,
                           text TEXT, blueprint TEXT, signature TEXT, calls TEXT, shared INTEGER, channels TEXT,
                           at TEXT, publisher TEXT, role TEXT, proposals TEXT, PRIMARY KEY (aop, version)""",
    "registro_homologacoes": """id INTEGER PRIMARY KEY AUTOINCREMENT, caller TEXT, caller_version INTEGER,
                                callee TEXT, resolved INTEGER, ok INTEGER, cases TEXT, commit_ref TEXT, at TEXT,
                                detail TEXT""",
    "registro_distintos": """code TEXT PRIMARY KEY, justification TEXT, user TEXT, role TEXT, at TEXT""",
    "registro_publicacoes": """id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, ref TEXT, commit_ref TEXT,
                               user TEXT, role TEXT, proposals TEXT, message TEXT, at TEXT""",
    "mudancas": """mudanca_id TEXT PRIMARY KEY, seq INTEGER, at TEXT, data TEXT""",
    "mudanca_eventos": """id INTEGER PRIMARY KEY AUTOINCREMENT, mudanca_id TEXT, at TEXT, type TEXT, actor TEXT,
                          data TEXT""",
    "meta": """key TEXT PRIMARY KEY, value TEXT""",
}


def utcnow() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class TrailError(AopkbError):
    pass


class Trail:
    """TrailPort over SQLite. `path=None` uses an in-memory database and evidence."""

    def __init__(self, path: Path | None = None, evidence_dir: Path | None = None, lock_dir: Path | None = None,
                 *, readonly: bool = False) -> None:
        self.path = path
        self.evidence_dir = evidence_dir
        self.lock_dir = lock_dir
        self._mem_evidence: dict[str, bytes] = {}
        self._locks: dict[str, Any] = {}
        self._mutex = threading.RLock()
        if path is None:
            self.db = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            uri = f"file:{path}?mode=ro" if readonly else str(path)
            self.db = sqlite3.connect(uri, uri=readonly, check_same_thread=False, isolation_level=None, timeout=30)
            if not readonly:
                self.db.execute("PRAGMA journal_mode=WAL")
        self.db.row_factory = sqlite3.Row
        if not readonly:
            self._schema()

    def close(self) -> None:
        for fh in list(self._locks.values()):
            with contextlib.suppress(Exception):
                fh.close()
        self._locks.clear()
        self.db.close()

    # -- schema -----------------------------------------------------------------------
    def _schema(self) -> None:
        cur = self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        existing = {r[0] for r in cur.fetchall()}
        for name, cols in _TABLES.items():
            if name not in existing:
                self.db.execute(f"CREATE TABLE {name} ({cols})")
                if name != "meta":
                    for op in ("UPDATE", "DELETE"):
                        self.db.execute(
                            f"CREATE TRIGGER {name}_no_{op.lower()} BEFORE {op} ON {name} "
                            f"BEGIN SELECT RAISE(ABORT, 'a trilha é só de acréscimo: {name}'); END")
        self.db.execute("CREATE INDEX IF NOT EXISTS events_run ON events(run_id, event_id)")
        self.db.execute("CREATE INDEX IF NOT EXISTS events_conv ON events(conversation_id, event_id)")
        self.db.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
        found = self.schema_version()
        if found != SCHEMA_VERSION:   # one format per artifact: an earlier trail is never read (station §5)
            self.db.close()
            raise TrailError(f"a trilha está no formato {found}; este código lê só o formato {SCHEMA_VERSION}. "
                             "Crie uma estação nova: aopkb estacao nova <pasta> ou aopkb estacao demo <pasta>.")

    def schema_version(self) -> int:
        row = self.db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        return int(row[0]) if row else 0

    @contextlib.contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._mutex:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield self.db
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise

    # -- runs and calls -------------------------------------------------------------------
    def new_run(self, data: dict[str, Any]) -> str:
        prefix = "T" if data.get("test") else "E"  # test runs never take the numbers of real executions
        with self.tx() as db:
            seq = (db.execute("SELECT COALESCE(MAX(seq), 0) FROM runs WHERE run_id LIKE ?", (f"{prefix}-%",)).fetchone()[0]
                   or 0) + 1
            run_id = f"{prefix}-{seq:04d}"
            db.execute(
                "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, seq, data["aop"], data["version"], jsonutil.dumps(data.get("inputs", {})),
                 jsonutil.dumps(data.get("actor")), data.get("channel", "processo"), data.get("data_mode", "controlado"),
                 data.get("supervision", "excecao"), data.get("conversation_id"), 1 if data.get("test") else 0,
                 data.get("domain"), utcnow()))
        return run_id

    def new_call(self, run_id: str, data: dict[str, Any]) -> str:
        with self.tx() as db:
            seq = (db.execute("SELECT COALESCE(MAX(seq), 0) FROM calls WHERE run_id=?", (run_id,)).fetchone()[0] or 0) + 1
            call_id = f"C-{seq:02d}"
            db.execute("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (run_id, call_id, seq, data.get("parent_call"), data["aop"], data["version"],
                        data.get("revision_id"), data.get("step_id"), data.get("iteration", ""), data.get("item"),
                        utcnow()))
        return call_id

    def run_row(self, run_id: str) -> dict[str, Any] | None:
        row = self.db.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["inputs"] = jsonutil.loads(d["inputs"])
        d["actor"] = jsonutil.loads(d["actor"]) if d["actor"] else None
        d["test"] = bool(d["test"])
        return d

    def runs(self) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT run_id FROM runs ORDER BY at, run_id").fetchall()
        return [r for r in (self.run_row(x[0]) for x in rows) if r]

    def call_rows(self, run_id: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.execute("SELECT * FROM calls WHERE run_id=? ORDER BY seq", (run_id,))]

    # -- events -------------------------------------------------------------------------------
    def append(self, event: Event, evidence: list[Evidence] | None = None) -> Event:
        event.at = event.at or utcnow()
        with self.tx() as db:
            cur = db.execute(
                "INSERT INTO events(run_id, call_id, conversation_id, step_id, iteration, line, revision_id, type, at,"
                " actor, data, evidence) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (event.run_id, event.call_id, event.conversation_id, event.step_id, event.iteration, event.line,
                 event.revision_id, event.type, event.at, jsonutil.dumps(event.actor) if event.actor else None,
                 jsonutil.dumps(event.data), jsonutil.dumps(event.evidence)))
            event.event_id = cur.lastrowid
        return event

    def _event(self, r: sqlite3.Row) -> Event:
        return Event(type=r["type"], run_id=r["run_id"], call_id=r["call_id"], step_id=r["step_id"],
                     iteration=r["iteration"] or "", line=r["line"], revision_id=r["revision_id"],
                     actor=jsonutil.loads(r["actor"]) if r["actor"] else None, data=jsonutil.loads(r["data"] or "{}"),
                     evidence=jsonutil.loads(r["evidence"] or "[]"), conversation_id=r["conversation_id"],
                     event_id=r["event_id"], at=r["at"])

    def events(self, run_id: str, after: int = 0) -> list[Event]:
        cur = self.db.execute("SELECT * FROM events WHERE run_id=? AND event_id>? ORDER BY event_id", (run_id, after))
        return [self._event(r) for r in cur]

    def events_where(self, sql: str, params: tuple[Any, ...] = ()) -> list[Event]:
        return [self._event(r) for r in self.db.execute(f"SELECT * FROM events WHERE {sql} ORDER BY event_id", params)]

    def last_event_id(self, run_id: str | None = None) -> int:
        if run_id:
            row = self.db.execute("SELECT MAX(event_id) FROM events WHERE run_id=?", (run_id,)).fetchone()
        else:
            row = self.db.execute("SELECT MAX(event_id) FROM events").fetchone()
        return int(row[0] or 0)

    # -- evidence ---------------------------------------------------------------------------------
    def put_evidence(self, content: bytes, *, kind: str, media_type: str, label: str | None = None,
                     classe: str = "interno") -> Evidence:
        sha = hashlib.sha256(content).hexdigest()
        if self.evidence_dir is None:
            self._mem_evidence[sha] = content
        else:
            path = self.evidence_dir / sha[:2] / sha
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")
                tmp.write_bytes(content)
                os.replace(tmp, path)
        with self.tx() as db:
            db.execute("INSERT OR IGNORE INTO evidence VALUES (?,?,?,?,?,?,?)",
                       (sha, kind, media_type, len(content), label, classe, utcnow()))
        return Evidence(sha256=sha, kind=kind, media_type=media_type, size=len(content), label=label, classe=classe)

    def read_evidence(self, sha256: str) -> bytes:
        if self.evidence_dir is None:
            if sha256 in self._mem_evidence:
                return self._mem_evidence[sha256]
            raise TrailError(f"evidência não encontrada: {sha256}")
        path = self.evidence_dir / sha256[:2] / sha256
        if not path.exists():
            raise TrailError(f"evidência não encontrada: {sha256}")
        return path.read_bytes()

    def evidence_row(self, sha256: str) -> dict[str, Any] | None:
        row = self.db.execute("SELECT * FROM evidence WHERE sha256=?", (sha256,)).fetchone()
        return dict(row) if row else None

    def evidence_path(self, sha256: str) -> Path | None:
        return self.evidence_dir / sha256[:2] / sha256 if self.evidence_dir else None

    # -- revisions -----------------------------------------------------------------------------------
    def put_revision(self, rev: Revision, instance: dict[str, Any] | None = None) -> str:
        with self.tx() as db:
            db.execute("INSERT OR IGNORE INTO revisions VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (rev.revision_id, rev.blueprint.aop, rev.blueprint.version, rev.origin, rev.base, rev.commit,
                        rev.text, to_yaml(rev.blueprint), jsonutil.dumps(instance) if instance else None, utcnow()))
        return rev.revision_id

    def get_revision(self, revision_id: str) -> Revision | None:
        row = self.db.execute("SELECT * FROM revisions WHERE revision_id=?", (revision_id,)).fetchone()
        if row is None:
            return None
        return Revision(revision_id=row["revision_id"], blueprint=from_yaml(row["blueprint"]), text=row["text"],
                        origin=row["origin"], base=row["base"], commit=row["commit_ref"])

    def revisions(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.execute("SELECT revision_id, aop, version, origin, base, commit_ref, at FROM revisions")]

    # -- conversations and custody ------------------------------------------------------------------
    def new_conversation(self, customer: str, channel: str) -> str:
        with self.tx() as db:
            seq = (db.execute("SELECT COALESCE(MAX(seq), 0) FROM conversations").fetchone()[0] or 0) + 1
            cid = f"CV-{seq:04d}"
            db.execute("INSERT INTO conversations VALUES (?,?,?,?,?)", (cid, seq, customer, channel, utcnow()))
        return cid

    def conversations(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.execute("SELECT * FROM conversations ORDER BY seq")]

    def conversation_row(self, conversation_id: str) -> dict[str, Any] | None:
        r = self.db.execute("SELECT * FROM conversations WHERE conversation_id=?", (conversation_id,)).fetchone()
        return dict(r) if r else None

    def conversation_events(self, conversation_id: str, after: int = 0) -> list[Event]:
        """The conversation's own events (turns, routing, focus, context, renderings), not its instances'."""
        return self.events_where("conversation_id=? AND run_id IS NULL AND event_id>?", (conversation_id, after))

    def conversation_runs(self, conversation_id: str) -> list[dict[str, Any]]:
        return [r for r in self.runs() if r.get("conversation_id") == conversation_id]

    def custody(self) -> list[dict[str, Any]]:
        out = []
        for r in self.db.execute("SELECT * FROM custody ORDER BY seq"):
            d = dict(r)
            d["data"] = jsonutil.loads(d["data"])
            out.append(d)
        return out

    def add_custody(self, kind: str, data: dict[str, Any]) -> None:
        with self.tx() as db:
            db.execute("INSERT INTO custody(type, at, data) VALUES (?,?,?)", (kind, utcnow(), jsonutil.dumps(data)))

    # -- generic rows for proposals and registry ---------------------------------------------------
    def insert(self, table: str, row: dict[str, Any]) -> int:
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        vals = [jsonutil.dumps(v) if isinstance(v, dict | list) else v for v in row.values()]
        with self.tx() as db:
            cur = db.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", vals)
            return int(cur.lastrowid or 0)

    def select(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.execute(sql, params)]

    def next_seq(self, table: str) -> int:
        return int(self.db.execute(f"SELECT COALESCE(MAX(seq), 0) FROM {table}").fetchone()[0] or 0) + 1

    # -- conduction --------------------------------------------------------------------------------
    def take_conduction(self, run_id: str) -> bool:
        """One command conducts a run at a time: a file lock the OS releases if the process dies."""
        if run_id in self._locks:
            return True
        if self.lock_dir is None:
            self._locks[run_id] = _MemLock()
            return True
        self.lock_dir.mkdir(parents=True, exist_ok=True)
        fh = open(self.lock_dir / f"{run_id}.lock", "a+")  # noqa: SIM115
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        fh.seek(0)
        fh.truncate()
        fh.write(str(os.getpid()))
        fh.flush()
        self._locks[run_id] = fh
        return True

    def release_conduction(self, run_id: str) -> None:
        fh = self._locks.pop(run_id, None)
        if fh is not None:
            with contextlib.suppress(Exception):
                if not isinstance(fh, _MemLock):
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                fh.close()

    def is_conducted(self, run_id: str) -> bool:
        if run_id in self._locks or self.lock_dir is None:
            return False
        path = self.lock_dir / f"{run_id}.lock"
        if not path.exists():
            return False
        with open(path, "a+") as fh:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                return False
            except OSError:
                return True


class _MemLock:
    def close(self) -> None:
        pass


def memory_trail() -> Trail:
    return Trail(None)
