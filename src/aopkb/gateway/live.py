"""Live mode: the gateway calls the simulated bank (`simbanco`) over HTTP, reads
the Receita site (`cnpjota`) signing in with the station secret, and writes
manual-process packages in the station's `manual/` folder."""

from __future__ import annotations

import hashlib
import html as htmllib
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from .common import Reply, fail, ok

# integration -> (method, path under the resource address, how inputs travel)
SIMBANCO = {
    "cadastros.listar_solicitacoes": ("GET", "/solicitacoes", "query"),
    "cadastros.registrar_cliente_pj": ("POST", "/clientes", "json"),
    "cadastros.consultar_sql_leitura": ("POST", "/sql", "json"),
    "listas.triar": ("POST", "/triagem", "json"),
    "gerentes.localizar_responsavel": ("GET", "/responsavel", "query"),
    "comunicacao.enviar_documento_interno": ("POST", "/documentos", "json"),
    "comunicacao.notificar_gerente": ("POST", "/notificacoes", "json"),
    "operacoes.consultar_operacao": ("GET", "/{numero}", "path"),
    "contas.listar_contas": ("GET", "/clientes/{cliente_id}/contas", "path"),
    "contas.consultar_saldo": ("POST", "/saldo", "json"),
    "contas.definir_periodo_extrato": ("POST", "/extrato/periodo", "json"),
    "contas.buscar_cobrancas": ("POST", "/extrato/cobrancas", "json"),
    "contas.listar_lancamentos": ("POST", "/extrato/lancamentos", "json"),
    "contatos.buscar_destinatarios": ("GET", "/contatos", "query"),
    "pix.consultar_limite": ("POST", "/limite", "json"),
    "pix.consultar_limite_agendado": ("POST", "/limite-agendado", "json"),
    "pix.cotar": ("POST", "/cotacoes", "json"),
    "pix.efetivar": ("POST", "/transferencias", "json"),
    "pix.consultar_transferencia": ("GET", "/transferencias/{chave_idempotencia}", "path"),
    "pix.agendar": ("POST", "/agendamentos", "json"),
    "pix.solicitar_ajuste_limite": ("POST", "/ajustes-limite", "json"),
    "canal.emitir_codigo": ("POST", "/codigos", "json"),
    "canal.verificar_codigo": ("POST", "/codigos/verificar", "json"),
}

_BLOCK = re.compile(r"<\s*/?\s*(p|div|h[1-6]|li|ul|ol|tr|table|br|section|article|header|footer|form)[^>]*>", re.I)


def visible_text(html: str) -> str:
    html = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", html, flags=re.S | re.I)
    html = _BLOCK.sub("\n", html)
    text = re.sub(r"<[^>]+>", "", html)
    text = htmllib.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.split("\n")]
    return "\n".join(ln for ln in lines if ln)


def read_label(text: str, label: str) -> str | None:
    m = re.search(rf"{re.escape(label)}\s*(.+)", text)
    return m.group(1).strip() if m else None


def parse_record(text: str) -> dict[str, Any]:
    cnpj = read_label(text, "CNPJ:")
    if not cnpj:
        return {"encontrado": False}
    nat = read_label(text, "Natureza Jurídica:") or ""
    code, _, desc = nat.partition(" - ")
    mun = read_label(text, "Município:") or "/"
    municipio, _, uf = mun.partition("/")
    socios = []
    if "Sócios e administradores" in text:
        for line in text.split("Sócios e administradores", 1)[1].split("\n"):
            if " — " in line:
                nome, qual = line.split(" — ", 1)
                socios.append({"nome": nome.strip(), "qualificacao": qual.strip()})
    return {"encontrado": True, "cnpj": re.sub(r"[^0-9A-Z]", "", cnpj.upper()), "razao_social": read_label(text, "Razão Social:"),
            "natureza_juridica": code.strip(), "natureza_descricao": desc.strip(),
            "situacao": (read_label(text, "Situação Cadastral:") or "").split()[0] if read_label(text, "Situação Cadastral:") else None,
            "data_abertura": read_label(text, "Data de Abertura:"), "municipio": municipio.strip() or None,
            "uf": uf.strip() or None, "quadro_societario": socios}


class AoVivo:
    def __init__(self, resources: dict[str, dict[str, Any]], secrets: Callable[[str], dict[str, dict[str, str]]],
                 manual_dir: Path) -> None:
        self.resources = resources
        self.secrets = secrets
        self.manual_dir = manual_dir
        self.site_clients: dict[tuple[str, str], httpx.AsyncClient] = {}

    async def handle(self, integration: str, resource: str, inputs: dict[str, Any], key: str, timeout: float, domain: str) -> Reply:
        if integration == "manual.entregar_caso":
            return self.manual(inputs, key)
        if integration.startswith("receita."):
            return await self.receita(integration, resource, inputs, timeout, domain)
        if integration not in SIMBANCO:
            return Reply("indisponivel", status=404, reason=f"integração sem implementação ao vivo: {integration}")
        base = (self.resources.get(resource) or {}).get("ao_vivo")
        if not base:
            return Reply("indisponivel", status=503, reason=f"recurso {resource} sem endereço ao vivo")
        method, path, mode = SIMBANCO[integration]
        body = dict(inputs)
        for k in list(body):
            if "{" + k + "}" in path:
                path = path.replace("{" + k + "}", quote(str(body.pop(k)), safe=""))
        url = base.rstrip("/") + path
        headers = {"Idempotency-Key": key}
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                if method == "GET":
                    r = await client.get(url, params={k: _q(v) for k, v in body.items()} if mode == "query" else None,
                                         headers=headers)
                else:
                    r = await client.post(url, content=json.dumps(dict(body, chave_idempotencia=key), default=str), headers={
                        **headers, "Content-Type": "application/json"})
        except httpx.TimeoutException:
            return Reply("indisponivel", status=504, reason="o sistema não respondeu no prazo")
        except httpx.HTTPError as exc:
            return Reply("indisponivel", status=503, reason=f"sistema indisponível: {exc}")
        if r.status_code >= 500:
            return Reply("indisponivel", status=503, reason=f"{resource} respondeu {r.status_code}")
        data = r.json()
        if r.status_code == 403:
            return fail("permissao", data.get("motivo", "recusado por permissão"))
        if "falha" in data:
            return fail(data["falha"].get("tipo", "falha"), data["falha"].get("motivo", ""))
        return ok(data.get("saidas", data), origin=url, observed_at=data.get("observado_em"))

    # -- Receita site ---------------------------------------------------------------------
    async def site(self, domain: str, base: str) -> httpx.AsyncClient:
        key = (domain, base)
        if key not in self.site_clients:
            self.site_clients[key] = httpx.AsyncClient(base_url=base, follow_redirects=True)
        return self.site_clients[key]

    async def fetch(self, resource: str, path: str, timeout: float, domain: str) -> tuple[int, str, str] | Reply:
        res = self.resources.get(resource) or {}
        base = res.get("ao_vivo", "")
        client = await self.site(domain, base)
        try:
            r = await client.get(path, timeout=timeout)
            text = visible_text(r.text)
            if "Entre na sua conta" in text:
                entrada = res.get("entrada") or {}
                secret = self.secrets(domain).get(entrada.get("segredo", ""))
                if not secret:
                    return Reply("assistencia", status=428, reason="entrada_no_site", resume_point={"url": base + path})
                r = await client.post("/entrar", data={"email": secret.get("conta", ""), "senha": secret.get("valor", ""),
                                                        "proximo": path}, timeout=timeout)
                text = visible_text(r.text)
                if "Entre na sua conta" in text:
                    return Reply("assistencia", status=428, reason="entrada_no_site", resume_point={"url": base + path})
        except httpx.TimeoutException:
            return Reply("indisponivel", status=504, reason="o site não respondeu no prazo")
        except httpx.HTTPError as exc:
            return Reply("indisponivel", status=503, reason=f"site indisponível: {exc}")
        if r.status_code >= 500:
            return Reply("indisponivel", status=503, reason=f"o site respondeu {r.status_code}")
        if r.status_code == 403 or "Verificação de acesso" in text:
            return Reply("assistencia", status=428, reason="verificacao_de_acesso", resume_point={"url": base + path})
        return r.status_code, text, base + path

    async def receita(self, integration: str, resource: str, inputs: dict[str, Any], timeout: float, domain: str) -> Reply:
        if integration == "receita.consultar_cnpj":
            got = await self.fetch(resource, f"/{inputs['cnpj']}", timeout, domain)
            if isinstance(got, Reply):
                return got
            status, text, url = got
            if status == 404:
                return ok({"ficha": {"encontrado": False}}, origin=url, observed_at=_now())
            return ok({"ficha": parse_record(text)}, origin=url, observed_at=_now())
        if integration == "receita.pesquisar_cnpj":
            termo = re.sub(r"[^0-9A-Za-z]", "", str(inputs["termo"])).upper()
            got = await self.fetch(resource, f"/pesquisar?termo={quote(termo)}", timeout, domain)
            if isinstance(got, Reply):
                return got
            _, text, url = got
            found = sorted(set(re.findall(r"\b[0-9A-Z]{2}\.[0-9A-Z]{3}\.[0-9A-Z]{3}/[0-9A-Z]{4}-[0-9]{2}\b", text)))[:5]
            fichas = []
            for cnpj in found:
                sub = await self.fetch(resource, "/" + re.sub(r"[^0-9A-Z]", "", cnpj), timeout, domain)
                if isinstance(sub, Reply):
                    return sub
                fichas.append(parse_record(sub[1]))
            return ok({"fichas": fichas}, origin=url, observed_at=_now())
        return Reply("indisponivel", status=404, reason=f"integração da Receita sem implementação: {integration}")

    def manual(self, inputs: dict[str, Any], key: str) -> Reply:
        protocolo = "MAN-" + hashlib.sha256(key.encode()).hexdigest()[:8].upper()
        self.manual_dir.mkdir(parents=True, exist_ok=True)
        path = self.manual_dir / f"{protocolo}.json"
        now = _now()
        if path.exists():
            now = json.loads(path.read_text(encoding="utf-8")).get("entregue_em", now)
        else:
            pkg = {"protocolo": protocolo, "chave": key, "motivo": inputs.get("motivo"), "caso": inputs.get("caso"),
                   "evidencias": inputs.get("evidencias"), "entregue_em": now}
            path.write_text(json.dumps(pkg, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        return ok({"protocolo": {"protocolo": protocolo, "destino": "cadastro manual", "entregue_em": now}})


def _q(v: Any) -> str:
    if isinstance(v, dict | list):
        return json.dumps(v, default=str)
    return str(v)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
