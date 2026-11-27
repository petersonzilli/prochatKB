"""SQLite FTS5 index over knowledge passages (agency §9.2).

Results carry source, passage, date, version and authority. Trust is weighed by
authority and verifiability, never by a model score."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from aopkb.core.types import CLASS_RANK

AUTHORITY = {"oficial": 3, "corporativa": 2, "operacional": 1}


@dataclass
class Passage:
    id: str
    fonte: str
    texto: str
    titulo: str = ""
    tipo: str = "documentos"
    camada: str = "B"
    autoridade: str = "corporativa"
    classificacao: str = "interno"
    canais: list[str] = field(default_factory=lambda: ["processo", "conversa"])
    data: str | None = None
    versao: str | None = None
    origem: str | None = None


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()


class Index:
    def __init__(self) -> None:
        self.db = sqlite3.connect(":memory:")
        self.db.execute("CREATE VIRTUAL TABLE p USING fts5(pid UNINDEXED, fonte UNINDEXED, titulo, texto, dobrado)")
        self.items: dict[str, Passage] = {}

    def add(self, p: Passage) -> None:
        if p.id in self.items:
            return
        self.items[p.id] = p
        self.db.execute("INSERT INTO p VALUES (?,?,?,?,?)", (p.id, p.fonte, p.titulo, p.texto, _fold(p.titulo + " " + p.texto)))

    def search(self, query: str, *, sources: list[str] | None = None, channel: str | None = None,
               max_class: str | None = None, limit: int = 5) -> list[dict[str, Any]]:
        words = [w for w in re.findall(r"[a-z0-9]{3,}", _fold(query))]
        if not words:
            return []
        expr = " OR ".join(f'"{w}"' for w in words)
        rows = self.db.execute("SELECT pid, bm25(p) FROM p WHERE dobrado MATCH ? ORDER BY bm25(p) LIMIT 200", (expr,)).fetchall()
        out = []
        for pid, score in rows:
            p = self.items[pid]
            if sources is not None and p.fonte not in sources:
                continue
            if channel and p.canais and channel not in p.canais:
                continue
            if max_class and CLASS_RANK.get(p.classificacao, 0) > CLASS_RANK.get(max_class, 0):
                continue
            hits = sum(1 for w in set(words) if w in _fold(p.titulo + " " + p.texto))
            out.append({"id": p.id, "fonte": p.fonte, "titulo": p.titulo, "trecho": p.texto[:800], "autoridade": p.autoridade,
                        "camada": p.camada, "data": p.data, "versao": p.versao, "origem": p.origem,
                        "classificacao": p.classificacao, "cobertura": round(hits / len(set(words)), 3),
                        "relevancia": round(-float(score), 3)})
        out.sort(key=lambda r: (-r["cobertura"], -AUTHORITY.get(r["autoridade"], 0), -r["relevancia"]))
        return out[:limit]

    def read(self, pid: str) -> Passage | None:
        return self.items.get(pid)
