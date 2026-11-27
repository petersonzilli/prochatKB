"""Ingestao: dos arquivos da Receita Federal para um banco SQLite (docs/specs/cnpjota.md).

Le os zips de um retrato mensal, na codificacao e no leiaute publicados pela
Receita, e grava so as colunas que as paginas mostram. E-mail e telefone nao
sao gravados. Os indices sao criados no fim, depois de todas as linhas.
"""

from __future__ import annotations

import csv
import io
import re
import sqlite3
import time
import unicodedata
import zipfile
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS estabelecimentos (
    cnpj TEXT, matriz INTEGER, nome_fantasia TEXT, situacao INTEGER, data_situacao INTEGER, motivo INTEGER,
    abertura INTEGER, cnae TEXT, cnaes_secundarios TEXT, tipo_logradouro TEXT, logradouro TEXT, numero TEXT,
    complemento TEXT, bairro TEXT, cep TEXT, uf TEXT, municipio INTEGER);
CREATE TABLE IF NOT EXISTS empresas (
    basico TEXT, razao_social TEXT, natureza INTEGER, qualificacao_responsavel INTEGER, capital TEXT, porte INTEGER);
CREATE TABLE IF NOT EXISTS socios (basico TEXT, tipo INTEGER, nome TEXT, qualificacao INTEGER, entrada INTEGER);
CREATE TABLE IF NOT EXISTS cnaes (codigo TEXT PRIMARY KEY, descricao TEXT);
CREATE TABLE IF NOT EXISTS municipios (codigo INTEGER PRIMARY KEY, nome TEXT);
CREATE TABLE IF NOT EXISTS naturezas (codigo INTEGER PRIMARY KEY, descricao TEXT);
CREATE TABLE IF NOT EXISTS qualificacoes (codigo INTEGER PRIMARY KEY, descricao TEXT);
CREATE TABLE IF NOT EXISTS motivos (codigo INTEGER PRIMARY KEY, descricao TEXT);
CREATE TABLE IF NOT EXISTS localidades (slug TEXT, uf TEXT, codigo INTEGER, nome TEXT, PRIMARY KEY (slug, uf));
CREATE TABLE IF NOT EXISTS ingestao (arquivo TEXT PRIMARY KEY, tabela TEXT, primeira_linha INTEGER, linhas INTEGER, concluido INTEGER);
CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT);
"""

INDEXES = """
CREATE UNIQUE INDEX IF NOT EXISTS estabelecimentos_cnpj ON estabelecimentos (cnpj);
CREATE INDEX IF NOT EXISTS estabelecimentos_municipio ON estabelecimentos (municipio, abertura, cnpj);
CREATE INDEX IF NOT EXISTS empresas_basico ON empresas (basico);
CREATE INDEX IF NOT EXISTS socios_basico ON socios (basico);
"""


def slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


def _int(value: str) -> int:
    return int(value) if value else 0


def _estabelecimento(r: list[str]) -> tuple[Any, ...]:
    return (r[0] + r[1] + r[2], _int(r[3]), r[4], _int(r[5]), _int(r[6]), _int(r[7]), _int(r[10]), r[11], r[12],
            r[13], r[14], r[15], r[16], r[17], r[18], r[19], _int(r[20]))  # fmt: skip


def _empresa(r: list[str]) -> tuple[Any, ...]:
    return (r[0], r[1], _int(r[2]), _int(r[3]), r[4], _int(r[5]))


def _socio(r: list[str]) -> tuple[Any, ...]:
    return (r[0], _int(r[1]), r[2], _int(r[4]), _int(r[5]))


def _lookup_int(r: list[str]) -> tuple[Any, ...]:
    return (_int(r[0]), r[1])


def _lookup_text(r: list[str]) -> tuple[Any, ...]:
    return (r[0], r[1])


# prefixo do arquivo -> tabela, numero de colunas gravadas, conversor da linha
FILES: dict[str, tuple[str, int, Callable[[list[str]], tuple[Any, ...]]]] = {
    "Cnaes": ("cnaes", 2, _lookup_text),
    "Municipios": ("municipios", 2, _lookup_int),
    "Naturezas": ("naturezas", 2, _lookup_int),
    "Qualificacoes": ("qualificacoes", 2, _lookup_int),
    "Motivos": ("motivos", 2, _lookup_int),
    "Estabelecimentos": ("estabelecimentos", 17, _estabelecimento),
    "Empresas": ("empresas", 6, _empresa),
    "Socios": ("socios", 5, _socio),
}
BIG = ("estabelecimentos", "empresas", "socios")
_UF_COLUMN = 19  # coluna da UF no arquivo de estabelecimentos


def rows_of(path: Path) -> Iterator[list[str]]:
    """As linhas do arquivo de dentro do zip: `;` como separador, aspas e Latin-1."""
    with zipfile.ZipFile(path) as archive:
        for member in archive.namelist():
            with archive.open(member) as raw:
                yield from csv.reader(io.TextIOWrapper(raw, encoding="latin-1", newline=""), delimiter=";", quotechar='"')


def _batches(rows: Iterable[tuple[Any, ...]], size: int = 50_000) -> Iterator[list[tuple[Any, ...]]]:
    batch: list[tuple[Any, ...]] = []
    for row in rows:
        batch.append(row)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


class Ingestion:
    """Grava em `<destino>.parcial` e so troca o nome quando tudo terminou. Uma nova chamada continua de onde parou."""

    def __init__(self, source: Path, target: Path, *, ufs: Iterable[str] = (), log: Callable[[str], None] = print) -> None:
        self.source, self.target = Path(source), Path(target)
        self.partial = self.target.with_name(self.target.name + ".parcial")
        self.ufs = frozenset(uf.upper() for uf in ufs)
        self.log = log
        self.skipped = 0

    def run(self) -> dict[str, int]:
        if not any(self.source.glob("Estabelecimentos*.zip")):
            raise FileNotFoundError(f"nenhum arquivo `Estabelecimentos*.zip` em {self.source}")
        self.target.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.partial)
        try:
            db.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=OFF; PRAGMA cache_size=-400000;" + SCHEMA)
            filtro = ",".join(sorted(self.ufs))
            previous = db.execute("SELECT valor FROM meta WHERE chave='ufs'").fetchone()
            if previous is not None and previous[0] != filtro:
                raise ValueError(f"a ingestao parcial em {self.partial} usa outro recorte de UF ({previous[0] or 'Brasil'}); apague-a para recomecar")
            db.execute("INSERT OR REPLACE INTO meta VALUES ('ufs', ?)", (filtro,))
            db.execute("INSERT OR REPLACE INTO meta VALUES ('retrato', ?)", (self.source.name,))
            db.commit()
            for prefix, (table, _, _) in FILES.items():
                for path in sorted(self.source.glob(f"{prefix}*.zip")):
                    self._file(db, path, prefix, self._basicos(db) if self.ufs and table in ("empresas", "socios") else None)
            self.log("criando os indices")
            db.executescript(INDEXES)
            self._localities(db)
            db.execute("INSERT OR REPLACE INTO meta VALUES ('concluida_em', ?)", (time.strftime("%Y-%m-%dT%H:%M:%S"),))
            db.commit()
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            totals = {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in BIG}  # noqa: S608
        finally:
            db.close()
        self.partial.replace(self.target)
        for suffix in ("-wal", "-shm"):
            Path(str(self.partial) + suffix).unlink(missing_ok=True)
        return totals | {"linhas_ignoradas": self.skipped}

    _cached_basicos: frozenset[str] | None = None

    def _basicos(self, db: sqlite3.Connection) -> frozenset[str]:
        """Com recorte de UF, so entram as empresas e os socios dos estabelecimentos gravados."""
        if self._cached_basicos is None:
            self._cached_basicos = frozenset(row[0] for row in db.execute("SELECT DISTINCT substr(cnpj, 1, 8) FROM estabelecimentos"))
        return self._cached_basicos

    def _file(self, db: sqlite3.Connection, path: Path, prefix: str, basicos: frozenset[str] | None) -> None:
        table, width, convert = FILES[prefix]
        state = db.execute("SELECT primeira_linha, concluido FROM ingestao WHERE arquivo=?", (path.name,)).fetchone()
        if state and state[1]:
            return
        if state:  # arquivo interrompido: tira as linhas ja gravadas dele e recomeca
            db.execute(f"DELETE FROM {table} WHERE rowid >= ?", (state[0],))  # noqa: S608
        first = db.execute(f"SELECT coalesce(max(rowid), 0) + 1 FROM {table}").fetchone()[0]  # noqa: S608
        db.execute("INSERT OR REPLACE INTO ingestao VALUES (?, ?, ?, 0, 0)", (path.name, table, first))
        db.commit()
        started = time.monotonic()

        def converted() -> Iterator[tuple[Any, ...]]:
            for row in rows_of(path):
                try:
                    if table == "estabelecimentos" and self.ufs and row[_UF_COLUMN] not in self.ufs:
                        continue
                    if basicos is not None and row[0] not in basicos:
                        continue
                    yield convert(row)
                except (IndexError, ValueError):
                    self.skipped += 1  # linha fora do leiaute

        verb = "INSERT OR REPLACE" if table not in BIG else "INSERT"
        statement = f"{verb} INTO {table} VALUES ({', '.join('?' * width)})"  # noqa: S608
        count = 0
        for batch in _batches(converted()):
            db.executemany(statement, batch)
            count += len(batch)
            db.commit()
        db.execute("UPDATE ingestao SET linhas=?, concluido=1 WHERE arquivo=?", (count, path.name))
        db.commit()
        self.log(f"{path.name}: {count} linhas em {time.monotonic() - started:.0f}s")

    @staticmethod
    def _localities(db: sqlite3.Connection) -> None:
        """Cada municipio com a sua UF e o nome usado no endereco das paginas."""
        db.execute("DELETE FROM localidades")
        for code, name in db.execute("SELECT codigo, nome FROM municipios").fetchall():
            found = db.execute("SELECT uf FROM estabelecimentos WHERE municipio=? LIMIT 1", (code,)).fetchone()
            if found:
                db.execute("INSERT OR REPLACE INTO localidades VALUES (?, ?, ?, ?)", (slug(name), found[0], code, name))
