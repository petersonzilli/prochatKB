"""As integracoes de API do MVP, por tras do gateway (docs/specs/integracoes.md)."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from aopkb.browser import ChromeProcess, Secrets, is_access_check, sign_in

UFS = {
    "acre": "AC",
    "alagoas": "AL",
    "amapa": "AP",
    "amazonas": "AM",
    "bahia": "BA",
    "ceara": "CE",
    "distrito federal": "DF",
    "espirito santo": "ES",
    "goias": "GO",
    "maranhao": "MA",
    "mato grosso": "MT",
    "mato grosso do sul": "MS",
    "minas gerais": "MG",
    "para": "PA",
    "paraiba": "PB",
    "parana": "PR",
    "pernambuco": "PE",
    "piaui": "PI",
    "rio de janeiro": "RJ",
    "rio grande do norte": "RN",
    "rio grande do sul": "RS",
    "rondonia": "RO",
    "roraima": "RR",
    "santa catarina": "SC",
    "sao paulo": "SP",
    "sergipe": "SE",
    "tocantins": "TO",
}
_CNPJ_RE = re.compile(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}")


def plain(text: str) -> str:
    """Sem acentos, sem diferenca de maiusculas e com espacos simples."""
    stripped = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(stripped.casefold().split())


@dataclass
class Reply:
    """A resposta de uma integracao, antes de virar JSON."""

    saida: dict[str, Any] = field(default_factory=dict)
    resultado: str = "ok"
    motivo: str | None = None
    origem: str | None = None
    evidencias: list[tuple[str, str, str, bytes]] = field(default_factory=list)  # tipo, media_type, rotulo, conteudo


# --- cadastro.consultar_cnpj ---------------------------------------------------


def _line(lines: list[str], label: str) -> str | None:
    for line in lines:
        if line.startswith(label):
            return line[len(label) :].strip() or None
    return None


def parse_ficha(text: str, cnpj: str, origem: str, consultado_em: str) -> dict[str, Any]:
    """Le a ficha do texto visivel da pagina, pelos rotulos. Nao depende da marcacao HTML."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    base = {"origem": origem, "consultado_em": consultado_em}
    found = _CNPJ_RE.search(_line(lines, "CNPJ:") or "")
    if not found:
        return {"encontrado": False, "motivo": "a pagina nao e uma ficha de empresa", **base}
    if found[0] != cnpj:
        return {"encontrado": False, "motivo": f"a pagina mostra o CNPJ {found[0]}, diferente do pedido", **base}
    opened = re.search(r"(\d{2})/(\d{2})/(\d{4})", _line(lines, "Data da Abertura:") or "")
    principal = (_line(lines, "Principal:") or "").rstrip("⇩ ").strip()
    code, _, description = principal.partition(" - ")
    partners: list[dict[str, str]] = []
    free_text: list[str] = []
    if "Quadro de Sócios e Administradores" in lines:
        for line in lines[lines.index("Quadro de Sócios e Administradores") + 1 :]:
            if line.startswith("Qualificação do responsável") or line == "Sobre":
                break
            name, separator, role = line.rpartition(" - ")
            if separator and name and len(role) < 60:
                partners.append({"nome": name.strip(), "qualificacao": role.strip()})
            else:
                free_text.append(line)
    state = _line(lines, "Estado:")
    return {
        "encontrado": True,
        "motivo": None,
        "cnpj": cnpj,
        "razao_social": _line(lines, "Razão Social:"),
        "data_abertura": f"{opened[3]}-{opened[2]}-{opened[1]}" if opened else None,
        "municipio": _line(lines, "Município:"),
        "uf": UFS.get(plain(state)) if state else None,
        "tipo": _line(lines, "Tipo:"),
        "situacao": _line(lines, "Situação:"),
        "cnae_principal": code.strip() or None,
        "cnae_descricao": description.strip() or None,
        "quadro_societario": partners,
        "quadro_societario_texto": " ".join(free_text) or None,
        **base,
    }


class Browser:
    """Conexao com o Chrome da estacao (V-01). A janela e a do operador: o perfil guarda o que ele liberar."""

    def __init__(self, chrome: ChromeProcess) -> None:
        self._chrome = chrome
        self._playwright: Any = None
        self._browser: Any = None
        self._lock = asyncio.Lock()

    async def page(self) -> Any:
        async with self._lock:
            if self._browser is None or not self._browser.is_connected() or not self._chrome.is_open():
                from playwright.async_api import async_playwright

                self._playwright = self._playwright or await async_playwright().start()
                self._browser = await self._playwright.chromium.connect_over_cdp(await self._chrome.endpoint())
        context = self._browser.contexts[0] if self._browser.contexts else await self._browser.new_context()
        return await context.new_page()

    async def close(self) -> None:
        if self._browser is not None and self._browser.is_connected():
            await self._browser.close()  # desconecta. O Chrome continua aberto.
        if self._playwright is not None:
            await self._playwright.stop()
        self._browser = self._playwright = None


async def consultar_cnpj(
    entradas: dict[str, Any], base_url: str, browser: Browser, *, entry: dict[str, str] | None = None, secrets: Secrets | None = None
) -> Reply:
    cnpj = entradas["cnpj"]
    url = f"{base_url.rstrip('/')}/{re.sub(r'[^0-9]', '', cnpj)}"
    page = await browser.page()
    keep_open = False
    try:
        response = await page.goto(url, wait_until="domcontentloaded")
        status = response.status if response else 0
        text = await page.inner_text("body")
        refused = None
        if entry and entry["pagina"] in text and not is_access_check(status, text):
            # O site pediu a conta: entra com o segredo da estacao (D-55). A senha nao vai para as evidencias.
            secret = secrets.get(entry["segredo"]) if secrets else None
            if secret is None:
                refused = f"entrada_no_site: a estacao nao tem o segredo `{entry['segredo']}`"
            elif not await sign_in(page, entry, secret):
                refused = "entrada_no_site: o site recusou o segredo da estacao"
            text = await page.inner_text("body")
            if not refused and is_access_check(0, text):
                status = 403
        evidence = [
            ("pagina", "text/html", f"ficha {cnpj}", (await page.content()).encode("utf-8")),
            ("captura_de_tela", "image/png", f"ficha {cnpj}", await page.screenshot()),
        ]
        if is_access_check(status, text):
            # Nada e contornado (INT-40): a pagina fica aberta para o operador resolver na janela.
            keep_open = True
            await page.bring_to_front()
            return Reply(resultado="assistencia", motivo="verificacao_de_acesso", origem=url, evidencias=evidence)
        if refused:
            # Sem segredo valido, o operador entra na janela, como em uma verificacao de acesso.
            keep_open = True
            await page.bring_to_front()
            return Reply(resultado="assistencia", motivo=refused, origem=url, evidencias=evidence)
    finally:
        if not keep_open:
            await page.close()
    if status >= 500:
        return Reply(resultado="falha", motivo=f"o site respondeu {status}", origem=url, evidencias=evidence)
    ficha = parse_ficha(text, cnpj, url, datetime.now(UTC).isoformat(timespec="seconds"))
    return Reply(saida={"ficha": ficha}, origem=url, evidencias=evidence)


# --- bombeiros_rs.buscar_nome --------------------------------------------------

_ROW_RE = re.compile(r"^(?P<nr>\d+)\s+(?P<nome>.+?)\s+\d+\s*[°ºª]\s+.*\s\d{2}/\d{2}/\d{2,4}\s+(?P<situacao>\S.*)$")


def parse_document(content: bytes) -> list[dict[str, Any]]:
    """Linhas do documento: nome, situacao, pagina e linha. Texto extraivel, sem OCR (V-04)."""
    import pdfplumber

    rows = []
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        for page_number, page in enumerate(pdf.pages, start=1):
            for line_number, line in enumerate((page.extract_text() or "").splitlines(), start=1):
                match = _ROW_RE.match(line.strip())
                if match:
                    rows.append(
                        {"nome": match["nome"].strip(), "situacao": match["situacao"].strip(), "pagina": page_number, "linha": line_number}
                    )
    return rows


class Document:
    """O documento dos Bombeiros, baixado uma vez para o cache local. Nao entra no Git (D-28)."""

    def __init__(self, cache: Path) -> None:
        self._cache = Path(cache)
        self._loaded: dict[str, tuple[str, list[dict[str, Any]]]] = {}

    async def rows(self, url: str) -> tuple[str, list[dict[str, Any]]]:
        if url not in self._loaded:
            path = self._cache / f"bombeiros-{hashlib.sha256(url.encode()).hexdigest()[:16]}.pdf"
            # O conjunto controlado e sempre lido de novo: e local e pode mudar entre testes.
            if not path.exists() or "/controlado/" in url:
                async with httpx.AsyncClient(follow_redirects=True, timeout=60) as client:
                    response = await client.get(url)
                    response.raise_for_status()
                self._cache.mkdir(parents=True, exist_ok=True)
                path.write_bytes(response.content)
            content = path.read_bytes()
            self._loaded[url] = (hashlib.sha256(content).hexdigest(), await asyncio.to_thread(parse_document, content))
        return self._loaded[url]


async def buscar_nome(entradas: dict[str, Any], url: str, document: Document) -> Reply:
    try:
        digest, rows = await document.rows(url)
    except httpx.HTTPError as error:
        return Reply(resultado="falha", motivo=f"documento indisponivel: {error}", origem=url)
    if not rows:
        return Reply(resultado="falha", motivo="o documento nao tem linhas legiveis", origem=url)
    wanted = plain(entradas["nome"])
    found = [row for row in rows if plain(row["nome"]) == wanted]  # nome completo
    # A saida e a evidencia levam so nome, situacao, pagina e linha. E-mail, telefone e validade ficam de fora.
    evidence = {
        "documento": url,
        "documento_sha256": digest,
        "nome_buscado": entradas["nome"],
        "linhas": [{"pagina": r["pagina"], "linha": r["linha"], "trecho": f"{r['nome']} ... {r['situacao']}"} for r in found],
    }
    return Reply(
        saida={"correspondencias": [{k: row[k] for k in ("situacao", "pagina", "linha")} for row in found]},
        origem=url,
        evidencias=[
            (
                "documento",
                "application/json",
                "busca no documento dos Bombeiros",
                json.dumps(evidence, ensure_ascii=False, sort_keys=True).encode("utf-8"),
            )
        ],
    )


# --- manual.entregar_caso ------------------------------------------------------


def entregar_caso(entradas: dict[str, Any], folder: Path, key: str, meta: dict[str, Any]) -> Reply:
    """Simula o sistema do processo manual: grava o pacote em uma pasta e devolve o protocolo.

    A mesma chave de idempotencia devolve sempre o mesmo protocolo (INT-32).
    """
    protocol = "M-" + hashlib.sha256(key.encode()).hexdigest()[:10].upper()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{protocol}.json"
    if not path.exists():
        package = {"protocolo": protocol, "recebido_em": datetime.now(UTC).isoformat(timespec="seconds"), **meta, "caso": entradas}
        path.write_text(json.dumps(package, ensure_ascii=False, indent=2), encoding="utf-8")
    return Reply(
        saida={"protocolo": protocol},
        origem=str(path),
        evidencias=[("resposta", "application/json", "confirmacao de entrega", path.read_bytes())],
    )
