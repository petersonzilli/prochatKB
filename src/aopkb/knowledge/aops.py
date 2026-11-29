"""Retrieval of the AOPs most likely for a customer message (conversational harness §3.1).

A SQLite FTS5 index over each AOP's name, description and field names, ranked by BM25. Words are folded
(accents and case) and matched by prefix, so inflections meet ("mande" finds "mandar"). Deterministic: the
same catalog and message give the same candidates, and the router run records them as its inputs."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from .index import _fold

_STOP_WORDS = """
para pelo pela pelos pelas com sem que uma uns umas por dos das nos nas num numa ele ela eles elas voce voces meu minha
meus minhas seu sua seus suas esse essa isso este esta isto aquele aquela tem ter estou esta sao ser foi vai vou pode
mais menos muito pouco tudo nada quero queria gostaria favor obrigado obrigada oi ola bom boa dia tarde
pra pro pras pros ate sim nao aqui ali entao tambem ainda qual quais como onde
"""
STOP = frozenset(_STOP_WORDS.split())


@dataclass(frozen=True)
class AopDoc:
    aop: str
    nome: str
    descricao: str
    campos: tuple[str, ...] = ()


def terms(text: str) -> list[str]:
    """Folded words of three letters or more, without stop words, cut to a prefix: four letters for a word of up to
    five, five for a longer one ("mande" and "mandar" meet; "quanto" does not meet "quando")."""
    words = re.findall(r"[a-z0-9]{3,}", _fold(text).replace("_", " "))
    return [w[:4] if len(w) <= 5 else w[:5] for w in words if w not in STOP]


class AopIndex:
    def __init__(self, docs: list[AopDoc]) -> None:
        self.db = sqlite3.connect(":memory:")
        self.db.execute("CREATE VIRTUAL TABLE a USING fts5(aop UNINDEXED, texto)")
        for d in docs:
            text = " ".join([d.nome, d.descricao, d.aop.rsplit("/", 1)[-1], *d.campos])
            self.db.execute("INSERT INTO a VALUES (?, ?)", (d.aop, _fold(text).replace("_", " ")))

    def rank(self, message: str, limit: int) -> list[str]:
        """At most `limit` AOPs: those that share a word with the message, best first, then the others in name
        order, so a message in words no description uses still reaches a small catalog."""
        if limit <= 0:
            return []
        words = sorted(set(terms(message)))
        found: list[str] = []
        if words:
            expr = " OR ".join(f'"{w}"*' for w in words)
            rows = self.db.execute("SELECT aop FROM a WHERE texto MATCH ? ORDER BY bm25(a), aop LIMIT ?", (expr, limit))
            found = [r[0] for r in rows.fetchall()]
        rest = [r[0] for r in self.db.execute("SELECT aop FROM a ORDER BY aop") if r[0] not in found]
        return (found + rest)[:limit]
