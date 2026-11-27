"""Controlled-mode pages of the Receita site, served by the gateway under
`/controlado/cnpjota/`. Same labels as the live site, so scripts read both."""

from __future__ import annotations

import html
from typing import Any

CSS = "body{font-family:sans-serif;margin:2em} .rotulo{font-weight:bold} .caixa{border:1px solid #888;padding:1em}"


def page(title: str, body: str) -> str:
    return (f"<!doctype html><html lang='pt-br'><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
            f"<style>{CSS}</style></head><body><h1>{html.escape(title)}</h1>{body}</body></html>")


def fmt_cnpj(c: str) -> str:
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}" if len(c) == 14 else c


def record_lines(e: dict[str, Any]) -> str:
    rows = [("CNPJ:", fmt_cnpj(e["cnpj"])), ("Razão Social:", e["razao_social"]),
            ("Natureza Jurídica:", f"{e['natureza_juridica']} - {e['natureza_descricao']}"),
            ("Situação Cadastral:", e["situacao"]), ("Data de Abertura:", e["data_abertura"]),
            ("Município:", f"{e.get('municipio', '')}/{e.get('uf', '')}")]
    return "".join(f"<p><span class='rotulo'>{html.escape(k)}</span> {html.escape(str(v))}</p>" for k, v in rows)


def comprovante(e: dict[str, Any], emitted: str) -> str:
    body = (f"<div class='caixa'><h2>Comprovante de Inscrição e de Situação Cadastral</h2>{record_lines(e)}"
            f"<p>Emitido em {html.escape(emitted)}</p></div>")
    return page("Comprovante de Inscrição e de Situação Cadastral", body)


def record(e: dict[str, Any]) -> str:
    socios = "".join(f"<li>{html.escape(s['nome'])} — {html.escape(s['qualificacao'])}</li>" for s in e.get("socios", []))
    return page(e["razao_social"], record_lines(e) + f"<h2>Sócios e administradores</h2><ul>{socios}</ul>")


def not_found(cnpj: str) -> str:
    return page("CNPJ não encontrado", f"<p>Nenhuma empresa com o CNPJ {html.escape(cnpj)}.</p>")


def access_check(path: str) -> str:
    return page("Verificação de acesso",
                f"<p>Confirme que você é uma pessoa para continuar.</p>"
                f"<form method='post' action='{html.escape(path)}?verificado=1'><button>Sou uma pessoa</button></form>")


def notices(path: str) -> str:
    return page("Avisos do portal",
                "<p>O portal passará por manutenção programada no domingo. Os serviços seguem disponíveis.</p>"
                f"<p><a href='{html.escape(path)}?aviso=ok'>Continuar para o serviço</a></p>")
