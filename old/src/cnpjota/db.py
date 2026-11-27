"""Consultas ao banco do CNPJota. So leitura: o servico nunca altera os dados ingeridos."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

ESTADOS = {
    "AC": "Acre", "AL": "Alagoas", "AP": "Amapá", "AM": "Amazonas", "BA": "Bahia", "CE": "Ceará",
    "DF": "Distrito Federal", "ES": "Espírito Santo", "GO": "Goiás", "MA": "Maranhão", "MT": "Mato Grosso",
    "MS": "Mato Grosso do Sul", "MG": "Minas Gerais", "PA": "Pará", "PB": "Paraíba", "PR": "Paraná",
    "PE": "Pernambuco", "PI": "Piauí", "RJ": "Rio de Janeiro", "RN": "Rio Grande do Norte",
    "RS": "Rio Grande do Sul", "RO": "Rondônia", "RR": "Roraima", "SC": "Santa Catarina", "SP": "São Paulo",
    "SE": "Sergipe", "TO": "Tocantins",
}  # fmt: skip
SITUACOES = {1: "Nula", 2: "Ativa", 3: "Suspensa", 4: "Inapta", 8: "Baixada"}
PORTES = {0: "Não informado", 1: "Micro Empresa", 3: "Empresa de Pequeno Porte", 5: "Demais"}
ATIVA = 2


def fmt_cnpj(number: str) -> str:
    return f"{number[:2]}.{number[2:5]}.{number[5:8]}/{number[8:12]}-{number[12:]}"


def fmt_cnae(code: str) -> str:
    return f"{code[:2]}.{code[2:4]}-{code[4]}-{code[5:]}" if len(code) == 7 else code


def fmt_date(value: int) -> str:
    """De 20240703 para 03/07/2024."""
    text = f"{value:08d}"
    return f"{text[6:]}/{text[4:6]}/{text[:4]}" if value else ""


def fmt_money(value: str) -> str:
    whole, _, cents = (value or "0").partition(",")
    groups = f"{int(whole or 0):,}".replace(",", ".")
    return f"R$ {groups},{(cents + '00')[:2]}"


@dataclass(frozen=True)
class Locality:
    slug: str
    uf: str
    code: int
    name: str


@dataclass(frozen=True)
class Listed:
    cnpj: str
    name: str
    opened: int
    status: int


@dataclass
class Ficha:
    cnpj: str
    razao_social: str
    nome_fantasia: str
    abertura: int
    porte: str
    natureza: str
    capital: str
    tipo: str
    situacao: str
    data_situacao: int
    endereco: str
    bairro: str
    cep: str
    municipio: str
    uf: str
    cnae: tuple[str, str]
    secundarios: list[tuple[str, str]] = field(default_factory=list)
    socios: list[tuple[str, str]] = field(default_factory=list)
    qualificacao_responsavel: str = ""


class Database:
    def __init__(self, path: Path) -> None:
        if not Path(path).exists():
            raise FileNotFoundError(f"banco do CNPJota ausente: {path}. Rode `cnpjota ingerir`.")
        self._db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)

    def close(self) -> None:
        self._db.close()

    def meta(self) -> dict[str, str]:
        return dict(self._db.execute("SELECT chave, valor FROM meta"))

    def _lookup(self, table: str, code: object) -> str:
        row = self._db.execute(f"SELECT * FROM {table} WHERE codigo=?", (code,)).fetchone()  # noqa: S608
        return row[1] if row else ""

    def locality(self, name: str) -> Locality | None:
        """A localidade de um endereco como `marau-rs`."""
        city, _, uf = name.rpartition("-")
        row = self._db.execute("SELECT slug, uf, codigo, nome FROM localidades WHERE slug=? AND uf=?", (city, uf.upper())).fetchone()
        return Locality(*row) if row else None

    def ficha(self, number: str) -> Ficha | None:
        row = self._db.execute(
            "SELECT cnpj, matriz, nome_fantasia, situacao, data_situacao, abertura, cnae, cnaes_secundarios, tipo_logradouro,"
            " logradouro, numero, complemento, bairro, cep, uf, municipio FROM estabelecimentos WHERE cnpj=?", (number,),
        ).fetchone()  # fmt: skip
        if row is None:
            return None
        (cnpj, matriz, fantasia, situacao, data_situacao, abertura, cnae, outros, tipo, logradouro, numero, complemento,
         bairro, cep, uf, municipio) = row  # fmt: skip
        company = self._db.execute(
            "SELECT razao_social, natureza, qualificacao_responsavel, capital, porte FROM empresas WHERE basico=?", (cnpj[:8],)
        ).fetchone() or ("", 0, 0, "", 0)
        partners = self._db.execute("SELECT nome, qualificacao FROM socios WHERE basico=? ORDER BY rowid", (cnpj[:8],)).fetchall()
        address = " ".join(part for part in (tipo, logradouro) if part)
        address = ", ".join(part for part in (address, numero, complemento) if part)
        return Ficha(
            cnpj=cnpj, razao_social=company[0], nome_fantasia=fantasia, abertura=abertura,
            porte=PORTES.get(company[4], "Não informado"), natureza=self._lookup("naturezas", company[1]),
            capital=fmt_money(company[3]), tipo="Matriz" if matriz == 1 else "Filial",
            situacao=SITUACOES.get(situacao, "Não informada"), data_situacao=data_situacao, endereco=address,
            bairro=bairro, cep=cep, municipio=self._lookup("municipios", municipio), uf=uf,
            cnae=(fmt_cnae(cnae), self._lookup("cnaes", cnae)),
            secundarios=[(fmt_cnae(code), self._lookup("cnaes", code)) for code in (outros or "").split(",") if code],
            socios=[(name, self._lookup("qualificacoes", code)) for name, code in partners],
            qualificacao_responsavel=self._lookup("qualificacoes", company[2]),
        )  # fmt: skip

    def directory(self, code: int, *, until: int, after: tuple[int, str] | None, size: int) -> tuple[list[Listed], bool]:
        """Os estabelecimentos ativos do municipio, do mais recente para o mais antigo. Devolve tambem se ha mais."""
        cursor = after or (until, "~")  # "~" vem depois de qualquer CNPJ
        rows = self._db.execute(
            "SELECT e.cnpj, coalesce((SELECT razao_social FROM empresas WHERE basico=substr(e.cnpj, 1, 8)), ''), e.abertura, e.situacao"
            " FROM estabelecimentos e WHERE e.municipio=? AND (e.abertura, e.cnpj) < (?, ?) AND e.situacao=?"
            " ORDER BY e.abertura DESC, e.cnpj DESC LIMIT ?", (code, cursor[0], cursor[1], ATIVA, size + 1),
        ).fetchall()  # fmt: skip
        return [Listed(*row) for row in rows[:size]], len(rows) > size

    def count(self, code: int, since: int, until: int) -> int:
        return self._db.execute(
            "SELECT count(*) FROM estabelecimentos WHERE municipio=? AND abertura BETWEEN ? AND ? AND situacao=?",
            (code, since, until, ATIVA),
        ).fetchone()[0]
