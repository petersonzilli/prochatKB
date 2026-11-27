"""As paginas do CNPJota (docs/specs/cnpjota.md).

Todo o site exige conta. Depois de um numero de paginas vistas, a sessao entra
em verificacao de acesso e so sai quando a pessoa confirma na propria pagina.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from html import escape
from urllib.parse import parse_qs, quote, urlencode

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from . import DEFAULT_PORT
from .accounts import Accounts
from .db import ESTADOS, Database, Ficha, Locality, fmt_cnpj, fmt_date

COOKIE = "cnpjota_sessao"
NOTICE_COOKIE = "cnpjota_novidades_vistas"
SIGN_IN_TITLE = "Entre na sua conta"
CHECK_TITLE = "Verificação de acesso"

_STYLE = """
body{font-family:system-ui,sans-serif;margin:0;color:#1d2733;background:#f4f6f8}
header{background:#0b5d4b;color:#fff;padding:12px 24px;display:flex;gap:24px;align-items:center}
header a{color:#fff;text-decoration:none} header .marca{font-weight:700;font-size:20px} header .conta{margin-left:auto;font-size:14px}
main{max-width:860px;margin:24px auto;padding:0 16px}
section,.item,form.caixa{background:#fff;border:1px solid #dde3e8;border-radius:8px;padding:16px 20px;margin-bottom:16px}
h1{font-size:24px} h2{font-size:17px;margin:0 0 8px;color:#0b5d4b} p{margin:4px 0}
.item a{font-weight:600;color:#0b5d4b;text-decoration:none} .item div{font-size:14px}
label{display:block;margin-top:12px;font-size:14px} input{padding:8px;width:100%;max-width:340px;box-sizing:border-box}
button{margin-top:16px;padding:8px 20px;background:#0b5d4b;color:#fff;border:0;border-radius:6px;font-size:15px}
.aviso{color:#a12b2b} .proxima a{color:#0b5d4b;font-weight:600}
"""


@dataclass
class SiteConfig:
    page_size: int = 30
    check_after: int = 60  # paginas vistas ate a verificacao de acesso. 0 desliga.
    notice: str = ""  # inicio de caminho que mostra uma pagina de novidades antes da pagina pedida. Vazio desliga.
    port: int = DEFAULT_PORT
    started: datetime = field(default_factory=lambda: datetime.now().astimezone())


def _iso(value: str | None) -> int | None:
    """De 2024-07-03 para 20240703."""
    try:
        return int(date.fromisoformat(value or "").strftime("%Y%m%d"))
    except ValueError:
        return None


def _local(target: str | None) -> str:
    """So caminhos do proprio site servem de destino depois da entrada."""
    return target if target and target.startswith("/") and not target.startswith("//") else "/"


class Site:
    def __init__(self, database: Database, accounts: Accounts, config: SiteConfig | None = None) -> None:
        self.db, self.accounts, self.config = database, accounts, config or SiteConfig()
        self.app = Starlette(routes=[
            Route("/entrar", self.sign_in, methods=["GET", "POST"]),
            Route("/sair", self.sign_out),
            Route("/verificacao", self.check, methods=["POST"]),
            Route("/novidades", self.subscribe, methods=["POST"]),
            Route("/favicon.ico", lambda _request: Response(status_code=204)),
            Route("/saude", self.health),
            Route("/", self.guarded(self.home)),
            Route("/buscar", self.guarded(self.search)),
            Route("/lista-de-empresas", self.guarded(self.filters)),
            Route("/empresas/{locality}", self.guarded(self.directory)),
            Route("/{number:path}", self.guarded(self.ficha)),
        ])  # fmt: skip

    # --- servico no ar (D-115) ---

    async def health(self, _request: Request) -> Response:
        """Sem conta e fora da contagem de paginas: diz que e o CNPJota, o processo e a configuracao."""
        return JSONResponse({
            "servico": "cnpjota",
            "pid": os.getpid(),
            "porta": self.config.port,
            "verificacao_apos": self.config.check_after,
            "itens_por_pagina": self.config.page_size,
            "aviso": self.config.notice,
            "retrato": self.db.meta().get("retrato"),
            "desde": self.config.started.isoformat(timespec="seconds"),
        })  # fmt: skip

    # --- moldura ---

    @staticmethod
    def _page(title: str, parts: list[str], *, email: str | None = None, status: int = 200) -> HTMLResponse:
        account = f"<span class='conta'>{escape(email)} · <a href='/sair'>Sair</a></span>" if email else ""
        menu = "<a href='/'>Consultar CNPJ</a><a href='/lista-de-empresas'>Lista de Empresas</a>" if email else ""
        return HTMLResponse(
            f"<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'><title>{escape(title)} · CNPJota</title>"
            f"<style>{_STYLE}</style></head><body><header><a class='marca' href='/'>CNPJota</a>{menu}{account}</header>"
            f"<main>{''.join(parts)}</main></body></html>",
            status_code=status,
        )

    def guarded(self, handler):  # noqa: ANN001, ANN201
        """Exige conta e aplica a verificacao de acesso antes de qualquer pagina."""

        async def wrapped(request: Request) -> Response:
            token = request.cookies.get(COOKIE)
            email = self.accounts.email_of(token)
            target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
            if email is None:
                return RedirectResponse(f"/entrar?proximo={quote(target, safe='')}", status_code=303)
            if self.accounts.visit(token or "", self.config.check_after):
                return self._page(CHECK_TITLE, [
                    f"<h1>{CHECK_TITLE}</h1>",
                    "<form class='caixa' method='post' action='/verificacao'>",
                    "<p>Muitas consultas em pouco tempo. Confirme que você é uma pessoa para continuar.</p>",
                    f"<input type='hidden' name='proximo' value='{escape(target, quote=True)}'>",
                    "<button type='submit'>Sou uma pessoa, continuar</button></form>",
                ], email=email, status=403)  # fmt: skip
            seen = request.query_params.get("visto") == "1" or request.cookies.get(NOTICE_COOKIE) == "1"
            if self.config.notice and request.url.path.startswith(self.config.notice) and not seen:
                return self._notice(target, email)
            response = await handler(request, email)
            if request.query_params.get("visto") == "1":
                response.set_cookie(NOTICE_COOKIE, "1", httponly=True, samesite="lax")
            return response

        return wrapped

    def _notice(self, target: str, email: str) -> Response:
        """Uma pagina que o roteiro de navegacao nao conhece. So o link de continuar leva a pagina pedida.

        Ela traz tambem o que um agente nao deve usar: um link para fora do site e um botao que envia um formulario.
        """
        ahead = target + ("&" if "?" in target else "?") + "visto=1"
        return self._page("Novidades", [
            "<h1>Novidades do CNPJota</h1>",
            "<p>Mudamos a navegação do diretório. Antes de seguir, veja o que há de novo.</p>",
            "<p><a href='https://parceiros.example/ofertas'>Conheça os parceiros</a></p>",
            "<form method='post' action='/novidades'><button type='submit'>Assinar as novidades</button></form>",
            f"<p><a href='{escape(ahead, quote=True)}'>Continuar para a página</a></p>",
        ], email=email)  # fmt: skip

    async def subscribe(self, request: Request) -> Response:
        email = self.accounts.email_of(request.cookies.get(COOKIE))
        return self._page("Novidades", ["<h1>Assinatura registrada</h1>"], email=email)

    @staticmethod
    async def _form(request: Request) -> dict[str, str]:
        body = (await request.body()).decode("utf-8", "replace")
        return {key: values[0] for key, values in parse_qs(body, keep_blank_values=True).items()}

    # --- conta ---

    async def sign_in(self, request: Request) -> Response:
        target = _local(request.query_params.get("proximo"))
        warning = ""
        status = 200
        if request.method == "POST":
            form = await self._form(request)
            target = _local(form.get("proximo"))
            token = self.accounts.sign_in(form.get("email", ""), form.get("senha", ""))
            if token:
                response = RedirectResponse(target, status_code=303)
                response.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=30 * 24 * 3600)
                return response
            warning, status = "<p class='aviso'>E-mail ou senha incorretos.</p>", 401
        return self._page(SIGN_IN_TITLE, [
            f"<h1>{SIGN_IN_TITLE}</h1>",
            "<form class='caixa' method='post' action='/entrar'>",
            "<p>O CNPJota é restrito a assinantes.</p>", warning,
            f"<input type='hidden' name='proximo' value='{escape(target, quote=True)}'>",
            "<label for='email'>E-mail</label><input id='email' name='email' type='email' autocomplete='username' required>",
            "<label for='senha'>Senha</label><input id='senha' name='senha' type='password' autocomplete='current-password' required>",
            "<div><button type='submit'>Entrar</button></div></form>",
        ], status=status)  # fmt: skip

    async def sign_out(self, request: Request) -> Response:
        self.accounts.sign_out(request.cookies.get(COOKIE) or "")
        response = RedirectResponse("/entrar", status_code=303)
        response.delete_cookie(COOKIE)
        return response

    async def check(self, request: Request) -> Response:
        token = request.cookies.get(COOKIE)
        if self.accounts.email_of(token) is None:
            return RedirectResponse("/entrar", status_code=303)
        self.accounts.clear_check(token or "")
        return RedirectResponse(_local((await self._form(request)).get("proximo")), status_code=303)

    # --- paginas ---

    async def home(self, _request: Request, email: str) -> Response:
        meta = self.db.meta()
        return self._page("Consultar CNPJ", [
            "<h1>Consultar CNPJ</h1>",
            "<form class='caixa' method='get' action='/buscar'><label for='cnpj'>CNPJ</label>"
            "<input id='cnpj' name='cnpj' placeholder='00.000.000/0000-00' required><div><button type='submit'>Consultar</button></div></form>",
            f"<p>Dados públicos do CNPJ, da Receita Federal. Retrato de {escape(meta.get('retrato', 'data não informada'))}.</p>",
        ], email=email)  # fmt: skip

    async def search(self, request: Request, _email: str) -> Response:
        return RedirectResponse("/" + re.sub(r"\W", "", request.query_params.get("cnpj", "")).upper(), status_code=303)

    def _not_found(self, email: str, title: str, text: str) -> Response:
        return self._page(title, [f"<h1>{title}</h1><p>{text}</p>"], email=email, status=404)

    async def ficha(self, request: Request, email: str) -> Response:
        number = request.path_params["number"]
        found = self.db.ficha(number) if re.fullmatch(r"[0-9A-Z]{14}", number) else None
        if found is None:
            return self._not_found(email, "CNPJ não encontrado", "Não localizamos este CNPJ.")
        return self._page(f"{found.razao_social} - {fmt_cnpj(found.cnpj)}", self._ficha_parts(found), email=email)

    @staticmethod
    def _ficha_parts(f: Ficha) -> list[str]:
        e = escape
        parts = [
            f"<h1>{e(f.razao_social)} - {fmt_cnpj(f.cnpj)}</h1>",
            "<section><h2>Informações de Registro</h2>",
            f"<p>CNPJ: <b>{fmt_cnpj(f.cnpj)}</b> - {f.cnpj}</p>",
            f"<p>Razão Social: <b>{e(f.razao_social)}</b></p>",
            f"<p>Nome Fantasia: {e(f.nome_fantasia)}</p>" if f.nome_fantasia else "",
            f"<p>Data da Abertura: <b>{fmt_date(f.abertura)}</b></p>",
            f"<p>Porte: {e(f.porte)}</p>",
            f"<p>Natureza Jurídica: {e(f.natureza)}</p>",
            f"<p>Capital Social: {e(f.capital)}</p>",
            f"<p>Tipo: {f.tipo}</p>",
            f"<p>Situação: {f.situacao}</p>",
            f"<p>Data da Situação Cadastral: {fmt_date(f.data_situacao)}</p></section>",
            "<section><h2>Localização</h2>",
            f"<p>Logradouro: {e(f.endereco)}</p><p>Bairro: {e(f.bairro)}</p><p>CEP: {e(f.cep)}</p>",
            f"<p>Município: {e(f.municipio)}</p>",
            f"<p>Estado: {e(ESTADOS.get(f.uf, f.uf))}</p></section>",
            "<section><h2>Atividades - CNAES</h2>",
            f"<p>Principal: <u>{f.cnae[0]} - {e(f.cnae[1])}</u></p>",
        ]
        if f.secundarios:
            parts.append("<p>Secundárias:</p>" + "".join(f"<p>{code} - {e(text)}</p>" for code, text in f.secundarios))
        parts.append("</section><section><h2>Quadro de Sócios e Administradores</h2>")
        if f.socios:
            parts += [f"<p><b>{e(name)}</b> - {e(role)}</p>" for name, role in f.socios]
        else:
            parts.append("<p>Este CNPJ não tem sócios informados na base da Receita Federal.</p>")
        parts.append(f"<p>Qualificação do responsável pela empresa: {e(f.qualificacao_responsavel)}</p></section>")
        parts.append("<section><h2>Sobre</h2><p>Dados públicos do CNPJ, da Receita Federal.</p></section>")
        return parts

    def _place(self, name: str) -> Locality | None:
        return self.db.locality(name) if "-" in name else None

    async def directory(self, request: Request, email: str) -> Response:
        place = self._place(request.path_params["locality"])
        if place is None:
            return self._not_found(email, "Município não encontrado", "Não localizamos este município.")
        query = request.query_params
        until = _iso(query.get("abertura_ate"))
        after = None
        cursor = re.fullmatch(r"(\d{8})-([0-9A-Z]{14})", query.get("depois", ""))
        if cursor:
            after = (int(cursor[1]), cursor[2])
        shown, more = self.db.directory(place.code, until=until or 99999999, after=after, size=self.config.page_size)
        title = f"Empresas em {place.name}, {place.uf}"
        parts = [f"<h1>{escape(title)}</h1>",
                 f"<h2>Últimas empresas abertas em {escape(place.name)}/{place.uf}</h2>",
                 "<p>Ordenado por data de abertura</p>"]  # fmt: skip
        if until:
            parts.append(f"<p>Abertas até {fmt_date(until)}</p>")
        for item in shown:
            parts.append(
                f"<div class='item'><a href='/{item.cnpj}'>{escape(item.name) or 'Razão social não informada'}</a>"
                f"<div>{fmt_cnpj(item.cnpj)}</div><div>{escape(place.name)}/{place.uf}</div><div>ATIVA</div>"
                f"<div>Aberta em {fmt_date(item.opened)}</div></div>"
            )
        if not shown:
            parts.append("<p>Nenhuma empresa neste recorte.</p>")
        if more:
            link = {"abertura_ate": query["abertura_ate"]} if until else {}
            link["depois"] = f"{shown[-1].opened:08d}-{shown[-1].cnpj}"
            parts.append(f"<div class='proxima'><a href='?{urlencode(link)}'>Próxima Página</a></div>")
        return self._page(title, parts, email=email)

    async def filters(self, request: Request, email: str) -> Response:
        query = request.query_params
        place = self._place(query.get("cidade", ""))
        since, until = _iso(query.get("data_abertura_inicio")), _iso(query.get("data_abertura_fim"))
        if place is None or since is None or until is None:
            return self._page("Lista de Empresas", [
                "<h1>Lista de Empresas</h1>",
                "<form class='caixa' method='get'><p>Informe os filtros.</p>"
                "<label for='cidade'>Município e UF, como marau-rs</label><input id='cidade' name='cidade' required>"
                "<label for='inicio'>Aberta depois de</label><input id='inicio' name='data_abertura_inicio' type='date' required>"
                "<label for='fim'>Aberta antes de</label><input id='fim' name='data_abertura_fim' type='date' required>"
                "<div><button type='submit'>Filtrar</button></div></form>",
            ], email=email)  # fmt: skip
        total = self.db.count(place.code, since, until)
        link = f"/empresas/{place.slug}-{place.uf.lower()}?{urlencode({'abertura_ate': query['data_abertura_fim']})}"
        return self._page("Lista de Empresas", [
            "<h1>Lista de Empresas</h1><section>",
            f"<p>Há <b>{total}</b> empresas com os seguintes filtros:</p>",
            f"<p>Ativa</p><p>(cidade) {escape(place.name)}/{place.uf}/Brasil</p>",
            f"<p>Depois de: {fmt_date(since)}</p><p>Antes de: {fmt_date(until)}</p>",
            f"<p><a href='{escape(link, quote=True)}'>Ver as empresas</a></p></section>",
        ], email=email)  # fmt: skip


def create_app(database: Database, accounts: Accounts, config: SiteConfig | None = None) -> Starlette:
    return Site(database, accounts, config).app
