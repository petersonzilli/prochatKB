"""The CNPJota site: sign-in, access check, notices, search, record, proof, directory.
Imports nothing from aopkb or simbanco (R12)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import signal
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

CSS = ("body{font-family:Georgia,serif;margin:2em;background:#f7f5ef;color:#222} .marca{color:#2b5d34;font-weight:bold}"
       " .rotulo{font-weight:bold} .caixa{border:2px solid #2b5d34;padding:1em;background:#fff} a{color:#2b5d34}")


def plain(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", text or "").upper()


def fmt(c: str) -> str:
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}" if len(c) == 14 else c


def page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(f"<!doctype html><html lang='pt-br'><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
                        f"<style>{CSS}</style></head><body><p class='marca'>CNPJota · consulta de empresas</p>"
                        f"<h1>{html.escape(title)}</h1>{body}</body></html>")


class Store:
    def __init__(self, home: Path) -> None:
        self.home = home
        home.mkdir(parents=True, exist_ok=True)
        self.companies_file = home / "empresas.json"
        self.accounts_file = home / "contas.json"

    def companies(self) -> dict[str, dict[str, Any]]:
        if not self.companies_file.exists():
            return {}
        return {e["cnpj"]: e for e in json.loads(self.companies_file.read_text(encoding="utf-8"))}

    def add_companies(self, items: list[dict[str, Any]]) -> int:
        current = self.companies()
        for e in items:
            current[plain(e["cnpj"])] = dict(e, cnpj=plain(e["cnpj"]))
        self.companies_file.write_text(json.dumps(list(current.values()), ensure_ascii=False, indent=1), encoding="utf-8")
        return len(items)

    def accounts(self) -> dict[str, str]:
        return json.loads(self.accounts_file.read_text()) if self.accounts_file.exists() else {}

    def add_account(self, email: str, password: str) -> None:
        salt = os.urandom(16)
        digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
        acc = self.accounts()
        acc[email] = f"{salt.hex()}${digest.hex()}"
        self.accounts_file.write_text(json.dumps(acc))
        os.chmod(self.accounts_file, 0o600)

    def check(self, email: str, password: str) -> bool:
        stored = self.accounts().get(email)
        if not stored:
            return False
        salt, digest = stored.split("$")
        test = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(test.hex(), digest)


def create_app(home: Path, *, check_after: int = 0, notice: str | None = None, port: int = 8790) -> Starlette:
    store = Store(home)
    sessions: dict[str, dict[str, Any]] = {}
    started = datetime.now(UTC).isoformat()

    def session(request: Request) -> dict[str, Any] | None:
        return sessions.get(request.cookies.get("sessao", ""))

    def record_lines(e: dict[str, Any]) -> str:
        rows = [("CNPJ:", fmt(e["cnpj"])), ("Razão Social:", e["razao_social"]),
                ("Natureza Jurídica:", f"{e['natureza_juridica']} - {e['natureza_descricao']}"),
                ("Situação Cadastral:", e["situacao"]), ("Data de Abertura:", e["data_abertura"]),
                ("Município:", f"{e.get('municipio', '')}/{e.get('uf', '')}")]
        return "".join(f"<p><span class='rotulo'>{html.escape(k)}</span> {html.escape(str(v))}</p>" for k, v in rows)

    async def guarded(request: Request, render: Any) -> Response:
        s = session(request)
        path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        if s is None:
            return RedirectResponse(f"/entrar?proximo={path}", status_code=303)
        s["paginas"] += 1
        if check_after and s["paginas"] > check_after and not s.get("verificado"):
            return page("Verificação de acesso",
                        "<p>Confirme que você é uma pessoa para continuar.</p>"
                        f"<form method='post' action='/verificar?proximo={html.escape(path)}'><button>Sou uma pessoa</button></form>")
        if notice and request.url.path.startswith(notice) and not s.get("aviso_visto") and request.query_params.get("aviso") != "ok":
            return page("Avisos do portal", "<p>O portal passará por manutenção programada no domingo. Os serviços seguem disponíveis.</p>"
                                            f"<p><a href='{html.escape(request.url.path)}?aviso=ok'>Continuar para o serviço</a></p>")
        if request.query_params.get("aviso") == "ok":
            s["aviso_visto"] = True
        return render()

    async def entrar(request: Request) -> Response:
        if request.method == "POST":
            form = await request.form()
            email, pwd, nxt = str(form.get("email", "")), str(form.get("senha", "")), str(form.get("proximo") or "/")
            if store.check(email, pwd):
                token = secrets.token_hex(16)
                sessions[token] = {"conta": email, "paginas": 0}
                resp = RedirectResponse(nxt if nxt.startswith("/") else "/", status_code=303)
                resp.set_cookie("sessao", token, httponly=True, samesite="lax")
                return resp
            return page("Entre na sua conta", "<p>E-mail ou senha incorretos.</p>" + _login_form(nxt))
        nxt = request.query_params.get("proximo", "/")
        return page("Entre na sua conta", _login_form(nxt))

    async def verificar(request: Request) -> Response:
        s = session(request)
        if s is not None:
            s["verificado"] = True
        return RedirectResponse(request.query_params.get("proximo", "/"), status_code=303)

    async def inicio(request: Request) -> Response:
        return await guarded(request, lambda: page("Consulta de CNPJ", "<form action='/pesquisar'><label>CNPJ <input name='termo'>"
                                                   "</label><button>Pesquisar</button></form><p><a href='/lista-de-empresas'>"
                                                   "Lista de empresas</a></p>"))

    async def pesquisar(request: Request) -> Response:
        termo = plain(request.query_params.get("termo", ""))

        def render() -> Response:
            found = [e for c, e in store.companies().items() if termo and termo in c]
            items = "".join(f"<li><a href='/{e['cnpj']}'>{fmt(e['cnpj'])}</a> {html.escape(e['razao_social'])}</li>" for e in found)
            return page("Pesquisa de CNPJ", f"<p>{len(found)} empresa(s)</p><ul>{items}</ul>")
        return await guarded(request, render)

    async def registro(request: Request) -> Response:
        cnpj = plain(request.path_params["cnpj"])

        def render() -> Response:
            e = store.companies().get(cnpj)
            if e is None:
                r = page("CNPJ não encontrado", f"<p>Nenhuma empresa com o CNPJ {html.escape(cnpj)}.</p>")
                r.status_code = 404
                return r
            socios = "".join(f"<li>{html.escape(s['nome'])} — {html.escape(s['qualificacao'])}</li>" for s in e.get("socios", []))
            return page(e["razao_social"], record_lines(e) + f"<h2>Sócios e administradores</h2><ul>{socios}</ul>"
                        f"<p><a href='/comprovante/{cnpj}'>Comprovante de inscrição</a></p>")
        return await guarded(request, render)

    async def comprovante(request: Request) -> Response:
        cnpj = plain(request.path_params["cnpj"])

        def render() -> Response:
            e = store.companies().get(cnpj)
            if e is None:
                r = page("CNPJ não encontrado", f"<p>Nenhuma empresa com o CNPJ {html.escape(cnpj)}.</p>")
                r.status_code = 404
                return r
            return page("Comprovante de Inscrição e de Situação Cadastral",
                        f"<div class='caixa'><h2>Comprovante de Inscrição e de Situação Cadastral</h2>{record_lines(e)}"
                        f"<p>Emitido em {datetime.now(UTC).astimezone().isoformat(timespec='seconds')}</p></div>")
        return await guarded(request, render)

    async def lista(request: Request) -> Response:
        def render() -> Response:
            ativas = [e for e in store.companies().values() if e["situacao"] == "ATIVA"]
            por = {}
            for e in ativas:
                key = f"{e.get('municipio', '')}-{e.get('uf', '')}"
                por[key] = por.get(key, 0) + 1
            items = "".join(f"<li><a href='/empresas/{k.lower().replace(' ', '-')}'>{k}</a>: {n}</li>" for k, n in sorted(por.items()))
            return page("Lista de empresas", f"<p>{len(ativas)} empresas ativas</p><ul>{items}</ul>")
        return await guarded(request, render)

    async def municipio(request: Request) -> Response:
        alvo = request.path_params["municipio"]
        pagina = int(request.query_params.get("pagina", "1"))

        def render() -> Response:
            found = sorted((e for e in store.companies().values() if e["situacao"] == "ATIVA" and
                            f"{e.get('municipio', '')}-{e.get('uf', '')}".lower().replace(" ", "-") == alvo),
                           key=lambda e: e["data_abertura"], reverse=True)
            chunk = found[(pagina - 1) * 20: pagina * 20]
            items = "".join(f"<li><a href='/{e['cnpj']}'>{fmt(e['cnpj'])}</a> {html.escape(e['razao_social'])} · "
                            f"aberta em {e['data_abertura']}</li>" for e in chunk)
            nxt = f"<p><a href='?pagina={pagina + 1}'>Próxima</a></p>" if len(found) > pagina * 20 else ""
            return page(f"Empresas em {alvo}", f"<ul>{items}</ul>{nxt}")
        return await guarded(request, render)

    async def saude(request: Request) -> Response:
        return JSONResponse({"servico": "cnpjota", "pid": os.getpid(), "porta": port, "dados": str(home),
                             "empresas": len(store.companies()), "contas": len(store.accounts()),
                             "verificacao_apos": check_after, "aviso": notice, "desde": started})

    async def parar(request: Request) -> Response:
        asyncio.get_running_loop().call_later(0.2, lambda: os.kill(os.getpid(), signal.SIGTERM))
        return JSONResponse({"parando": True})

    routes = [
        Route("/saude", saude), Route("/admin/parar", parar, methods=["POST"]),
        Route("/entrar", entrar, methods=["GET", "POST"]), Route("/verificar", verificar, methods=["POST"]),
        Route("/", inicio), Route("/pesquisar", pesquisar), Route("/lista-de-empresas", lista),
        Route("/empresas/{municipio}", municipio), Route("/comprovante/{cnpj}", comprovante), Route("/{cnpj}", registro),
    ]
    return Starlette(routes=routes)


def _login_form(nxt: str) -> str:
    return (f"<form method='post' action='/entrar'><input type='hidden' name='proximo' value='{html.escape(nxt)}'>"
            "<p><label for='email'>E-mail</label> <input id='email' name='email'></p>"
            "<p><label for='senha'>Senha</label> <input id='senha' name='senha' type='password'></p>"
            "<button>Entrar</button></form>")
