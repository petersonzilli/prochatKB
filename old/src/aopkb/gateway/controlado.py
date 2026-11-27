"""Modo controlado: um site e um documento ficticios, no mesmo formato de texto dos reais.

Os dados vem de `controlado/dados.yaml` e sao ficticios (D-28). O interruptor
de falha faz um recurso ficar sem resposta, para comprovar o cenario MVP-D.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import date
from html import escape
from pathlib import Path
from typing import Any

import yaml

VERIFICATION_TEXT = "Network Check"


def slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


def digits(cnpj: str) -> str:
    return re.sub(r"\D", "", cnpj)


def _br(value: date) -> str:
    return value.strftime("%d/%m/%Y")


class Switches:
    """Interruptor de falha, em um arquivo que o gateway le a cada requisicao."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def read(self) -> dict[str, bool]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def set(self, resource: str, on: bool) -> None:
        state = self.read()
        state[resource] = on
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({k: v for k, v in state.items() if v}), encoding="utf-8")

    def is_on(self, resource: str) -> bool:
        return bool(self.read().get(resource))


class ControlledSite:
    def __init__(self, folder: Path) -> None:
        self.data = yaml.safe_load((Path(folder) / "dados.yaml").read_text(encoding="utf-8"))
        self.companies: list[dict[str, Any]] = sorted(self.data["empresas"], key=lambda c: c["data_abertura"], reverse=True)
        self.city_slug = f"{slug(self.data['municipio'])}-{self.data['uf'].lower()}"

    # --- cnpjota ---

    def page(self, path: str, query: dict[str, str]) -> tuple[int, str]:
        """Devolve o codigo HTTP e o HTML da pagina pedida."""
        if query.get("verificacao") == "1":
            return 412, self._html("Network Check", ["<p>Network Check</p><p>Verificando se a conexão é segura.</p>"])
        if re.fullmatch(r"\d{14}", path):
            return self._ficha(path)
        if path == f"empresas/{self.city_slug}":
            return 200, self._directory(query.get("id"), query.get("abertura_ate"))
        if path == "lista-de-empresas":
            return 200, self._filters(query)
        return 404, self._html("Página não encontrada", ["<h1>Página não encontrada</h1>"])

    def notice(self, query: dict[str, str]) -> str:
        """Uma pagina de aviso no lugar da pagina pedida: o roteiro nao a conhece, e so um link leva adiante.

        Ela traz tambem o que a camada de agente nao pode usar: um link para fora do site e um botao que envia dados.
        """
        ahead = "&".join(f"{key}={value}" for key, value in {**query, "visto": "1"}.items())
        return self._html(
            "Novidades do site",
            [
                "<h1>Novidades do site</h1><p>Mudamos a navegação. Antes de seguir, veja o que há de novo.</p>",
                "<p><a href='https://parceiros.example/ofertas'>Conheça os parceiros</a></p>",
                "<form method='post' action=''><button type='submit'>Assinar as novidades</button></form>",
                f"<p><a href='?{ahead}'>Continuar para a página</a></p>",
            ],
        )

    @staticmethod
    def _html(title: str, parts: list[str]) -> str:
        return f"<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'><title>{escape(title)}</title></head><body>{''.join(parts)}</body></html>"

    def _ficha(self, number: str) -> tuple[int, str]:
        company = next((c for c in self.companies if digits(c["cnpj"]) == number), None)
        if company is None:
            return 404, self._html("CNPJ não encontrado", ["<h1>CNPJ não encontrado</h1><p>Não localizamos este CNPJ.</p>"])
        code, description = company["cnae"]
        lines = [
            f"<h1>{escape(company['razao_social'])} - {company['cnpj']}</h1>",
            "<h2>Informações de Registro</h2>",
            f"<p>CNPJ: <b>{company['cnpj']}</b> - {number}</p>",
            f"<p>Razão Social: <b>{escape(company['razao_social'])}</b></p>",
            f"<p>Data da Abertura: <b>{_br(company['data_abertura'])}</b> há alguns anos</p>",
            f"<p>Porte: {company['porte']}</p>",
            "<p>Tipo: Matriz</p>",
            "<p>Situação: Ativa</p>",
            "<h2>Localização</h2>",
            f"<p>Município: {escape(self.data['municipio'])}</p>",
            f"<p>Estado: {escape(self.data['estado'])}</p>",
            "<h2>Atividades - CNAES</h2>",
            f"<p>Principal: <u>{code} - {escape(description)}</u>⇩</p>",
            "<h2>Quadro de Sócios e Administradores</h2>",
        ]
        if "socios" in company:
            lines += [f"<p><b>{escape(name)}</b> - {escape(role)}</p>" for name, role in company["socios"]]
            lines.append(f"<p>Qualificação do responsável pela empresa: {escape(company['socios'][0][1])}</p>")
        else:
            lines.append(f"<p>{escape(company['socios_texto'])}</p>")
        lines.append("<h2>Sobre</h2><p>Empresa fictícia do conjunto controlado.</p>")
        return 200, self._html(f"{company['razao_social']} - {company['cnpj']}", lines)

    def _directory(self, cursor: str | None, until: str | None = None) -> str:
        size = int(self.data["itens_por_pagina"])
        start = int(cursor) if cursor and cursor.isdigit() else 0
        companies, keep = self.companies, ""
        try:
            last = date.fromisoformat(until or "")
            # Como no CNPJota, o diretorio pode comecar em uma data: so as empresas abertas ate ela.
            companies, keep = [c for c in companies if c["data_abertura"] <= last], f"abertura_ate={until}&"
        except ValueError:
            pass
        # Cada pagina repete a ultima empresa da anterior: o roteiro precisa tolerar a repeticao.
        shown = companies[max(start - 1, 0) : start + size]
        parts = [
            f"<h1>Empresas em {escape(self.data['municipio'])}, {self.data['uf']}</h1>",
            f"<h2>Últimas empresas abertas em {escape(self.data['municipio'])}/{self.data['uf']}</h2><p>Ordenado por data de abertura</p>",
        ]
        for company in shown:
            parts.append(
                f"<div><a href='../{digits(company['cnpj'])}'>{escape(company['razao_social'])}</a>"
                f"<div>{company['cnpj']}</div><div>·</div><div>{escape(self.data['municipio'])}</div><div>·</div>"
                f"<div>{company['porte']}</div><div>ATIVA</div><div>Aberta em {_br(company['data_abertura'])}</div></div>"
            )
        if start + size < len(companies):
            parts.append(f"<div><a href='?{keep}id={start + size}'>Próxima Página</a></div>")
        return self._html(f"Lista de empresas em {self.data['municipio']}, {self.data['uf']}", parts)

    def _filters(self, query: dict[str, str]) -> str:
        try:
            since, until = date.fromisoformat(query["data_abertura_inicio"]), date.fromisoformat(query["data_abertura_fim"])
        except (KeyError, ValueError):
            return self._html("Lista de Empresas", ["<h1>Lista de Empresas</h1><p>Informe os filtros.</p>"])
        total = sum(1 for c in self.companies if since <= c["data_abertura"] <= until) if query.get("cidade") == self.city_slug else 0
        return self._html(
            "Lista de Empresas",
            [
                "<h1>Lista de Empresas</h1>",
                f"<p>Há <b>{total}</b>empresas com os seguintes filtros:</p>",
                f"<p>Ativa</p><p>(cidade) {escape(self.data['municipio'])}/{self.data['uf']}/Brasil</p>",
                f"<p>Depois de: {_br(since)}</p><p>Antes de: {_br(until)}</p>",
                "<p>Download de Amostra da Lista</p><p>Comprar Lista</p>",
            ],
        )

    # --- bombeiros_rs ---

    def document(self) -> bytes:
        spec = self.data["bombeiros"]
        header = "NR NOME CCB MUNICÍPIO HABILITAÇÃO CREA/MIN TRAB E-MAIL TELEFONES VALIDADE SITUAÇÃO"
        size = int(spec["linhas_por_pagina"])
        rows = [f"{number} " + " ".join(str(cell) for cell in row) for number, row in enumerate(spec["profissionais"], start=1)]
        pages = [[header, *rows[index : index + size]] for index in range(0, len(rows), size)]
        return simple_pdf(pages)


def simple_pdf(pages: list[list[str]]) -> bytes:
    """PDF minimo, de texto, com uma linha por item. Basta para o documento ficticio."""
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    pages_id = len(objects) + 1 + 2 * len(pages)
    kids = []
    for lines in pages:
        text = [b"BT /F1 7 Tf 30 800 Td 11 TL"]
        for line in lines:
            encoded = line.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
            text.append(b"(" + encoded + b") Tj T*")
        text.append(b"ET")
        stream = b"\n".join(text)
        content = add(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
        kids.append(
            add(
                f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 842 842] /Contents {content} 0 R "
                f"/Resources << /Font << /F1 {font} 0 R >> >> >>".encode()
            )
        )
    add(f"<< /Type /Pages /Kids [{' '.join(f'{kid} 0 R' for kid in kids)}] /Count {len(kids)} >>".encode())
    catalog = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)
