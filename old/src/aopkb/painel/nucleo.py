"""O que todas as telas do painel usam: sessao, papel ativo, formulario conferido, paginas e recusa (D-87, D-88).

Cada requisicao abre a estacao e o cadastro de novo: e uma pessoa por vez, na propria maquina.
"""

from __future__ import annotations

import secrets
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, quote

import jinja2
from starlette.requests import Request
from starlette.responses import Response
from starlette.templating import Jinja2Templates

from aopkb.core.errors import AopkbError
from aopkb.core.records import Actor
from aopkb.station.backup import auto_state
from aopkb.station.horario import local, zone
from aopkb.station.resumo import pendencias
from aopkb.station.station import Station
from aopkb.users import ROLES, SessionError, User, UserStore

if TYPE_CHECKING:
    from .conducao import Conductor

CHANNEL = "painel"
SESSION_COOKIE = "aopkb_sessao"
ROLE_COOKIE = "aopkb_papel"
CSRF_COOKIE = "aopkb_csrf"
HERE = Path(__file__).resolve().parent


# As estacoes montadas numa requisicao do painel. O middleware abre a lista e a fecha no fim (A-02).
_REQUEST_STATIONS: ContextVar[list[Station] | None] = ContextVar("estacoes_da_requisicao", default=None)


@dataclass(frozen=True)
class MenuItem:
    label: str
    path: str
    roles: tuple[str, ...] = ROLES


# O menu cresce a cada etapa da fase U (roadmap). Um item so aparece para os papeis que podem usa-lo (users-experiences 3.2).
MENU = (
    MenuItem("Início", "/"),
    MenuItem("Executar", "/executar", ("operador",)),
    MenuItem("Execuções", "/execucoes"),
    MenuItem("Propostas", "/propostas"),
    MenuItem("Indicadores", "/indicadores", ("operador", "arquiteto", "auditoria")),
    MenuItem("AOPs", "/aops"),
    MenuItem("Rascunhos", "/rascunhos"),
    MenuItem("Catálogos", "/catalogos"),
    MenuItem("Integrações", "/integracoes", ("engenharia",)),
    MenuItem("Agentes", "/agentes", ("engenharia",)),
    MenuItem("Segredos", "/segredos", ("engenharia",)),
    MenuItem("Usuários", "/usuarios", ("engenharia",)),
    MenuItem("Auditoria", "/auditoria"),
    MenuItem("Estação", "/estacao"),
    MenuItem("Minha senha", "/senha"),
)


@dataclass
class Context:
    """Quem esta no painel, com que papel e ate quando."""

    user: User
    papel: str
    until: datetime
    csrf: str
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def actor(self) -> Actor:
        return Actor(usuario=self.user.usuario, papel=self.papel)


class Redirect(Exception):
    def __init__(self, url: str) -> None:
        self.url = url


def station_kind(home: Path) -> str:
    """`nova` (sem nada), `sem_usuarios` (estacao anterior ao cadastro), `arquivada` ou `pronta`."""
    if (home / "arquivo.yaml").exists():
        return "arquivada"
    if (home / "usuarios.sqlite").exists():
        return "pronta"
    if any((home / part).exists() for part in ("trilha.sqlite", "base")):
        return "sem_usuarios"
    return "nova"


def safe_return(path: str | None) -> str:
    """So um caminho deste painel: nada de outro site nem de `//host`."""
    return path if path and path.startswith("/") and not path.startswith("//") else "/"


def sentence(error: BaseException) -> str:
    text = str(error).strip()
    return text[:1].upper() + text[1:] + ("" if text.endswith(".") else ".")


# Os atos de pessoa gravados na trilha, como a tela os chama. Os demais valores saem como estao, sem o sublinhado.
ROTULOS = {
    "answer_accepted": "resposta aceita",
    "answer_rejected": "resposta recusada",
    "answer_submitted": "resposta enviada",
    "local_adjustment": "ajuste local",
    "assistance_requested": "pedido de ato na janela",
    "assistance_finished": "ato na janela",
    "retry_requested": "retomada pedida",
    "interrupt_expired": "prazo vencido",
}


class Panel:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.templates = Jinja2Templates(env=jinja2.Environment(loader=jinja2.FileSystemLoader(HERE / "templates"), autoescape=True))
        self.templates.env.filters["local"] = lambda value, fmt="%d/%m/%Y %H:%M": local(value, fmt) if value else "—"
        self.templates.env.filters["estado"] = lambda value: ROTULOS.get(str(value or ""), str(value or "").replace("_", " "))
        self.templates.env.globals["zone"] = zone
        self.conductor: Conductor | None = None  # montado por create_app

    def users(self) -> UserStore:
        return UserStore(self.home / "usuarios.sqlite")

    def station(self) -> Station:
        """A estacao desta requisicao: montada na primeira vez, reaproveitada no resto dela e fechada no fim (A-02).

        Fora de uma requisicao (uma conducao, um teste), cada chamada monta uma, e quem pediu a fecha."""
        opened = _REQUEST_STATIONS.get()
        if opened:
            return opened[0]
        station = Station(self.home)
        if opened is not None:
            opened.append(station)
        return station

    def open_request(self) -> Token[list[Station] | None]:
        return _REQUEST_STATIONS.set([])

    def close_request(self, token: Token[list[Station] | None]) -> None:
        for station in _REQUEST_STATIONS.get() or []:
            station.close()
        _REQUEST_STATIONS.reset(token)

    def csrf_of(self, request: Request) -> str:
        """O token dos formularios: o do cookie, ou um novo, que a resposta grava no cookie."""
        if request.cookies.get(CSRF_COOKIE):
            return request.cookies[CSRF_COOKIE]
        if not getattr(request.state, "new_csrf", None):
            request.state.new_csrf = secrets.token_urlsafe(24)
        return request.state.new_csrf

    def awaiting(self, ctx: Context) -> list[Any]:
        try:
            return [item for item in pendencias(self.station()) if item.papel == ctx.papel]
        except AopkbError:
            return []

    def render(self, request: Request, name: str, ctx: Context | None = None, status: int = 200, **values: Any) -> Response:
        data = {
            "ctx": ctx,
            "csrf": ctx.csrf if ctx else self.csrf_of(request),
            "home": self.home,
            "now": datetime.now().astimezone(),
            "menu": [item for item in MENU if ctx and ctx.papel in item.roles],
            "path": request.url.path,
            "aguardam_o_papel": len(self.awaiting(ctx)) if ctx else 0,
            "backup_falhou": self.backup_failure() if ctx else None,
            **values,
        }
        return self.templates.TemplateResponse(request, name, data, status_code=status)

    def backup_failure(self) -> dict[str, Any] | None:
        """A ultima tentativa do backup automatico, se falhou: aparece no alto de todas as telas (PL-07)."""
        state = auto_state(self.home)
        return state if state and state.get("resultado") == "falhou" else None

    def refused(self, request: Request, ctx: Context, ato: str, motivo: str, exigidos: list[str] | tuple[str, ...] = ()) -> Response:
        """O estado recusado: o que, por que, o papel exigido e, se o usuario o tem, o botao para trocar."""
        return self.render(request, "recusado.html", ctx, status=403, ato=ato, motivo=motivo, exigidos=list(exigidos))

    async def form(self, request: Request) -> dict[str, str]:
        """O formulario, conferido contra o cookie do painel: um site de fora nao consegue envia-lo.

        Os formularios sao `application/x-www-form-urlencoded`, lidos sem dependencia nova (D-88). Um campo repetido
        vira uma lista em `getlist`."""
        body = (await request.body()).decode("utf-8", "replace")
        parsed = parse_qs(body, keep_blank_values=True)
        data = {key: values[0] for key, values in parsed.items()}
        sent, expected = data.get("csrf", ""), request.cookies.get(CSRF_COOKIE) or ""
        if not expected or not secrets.compare_digest(sent, expected):
            raise Redirect("/?formulario=recusado")
        request.state.lists = parsed
        return data

    def context(self, request: Request) -> Context:
        """A sessao do painel. Sem ela, volta para a entrada, que depois devolve a pessoa a este endereco."""
        kind = station_kind(self.home)
        if kind != "pronta":
            raise Redirect("/estacao-nova" if kind in ("nova", "sem_usuarios") else "/arquivada")
        back = quote(str(request.url.path) + (f"?{request.url.query}" if request.url.query else ""), safe="/?=&")
        token = request.cookies.get(SESSION_COOKIE)
        if not token:
            raise Redirect(f"/entrar?volta={back}")
        store = self.users()
        try:
            user, until = store.session_user(token, CHANNEL)
        except SessionError as error:
            motivo = "expirou" if "minutos" in str(error) else "encerrada"
            raise Redirect(f"/entrar?volta={back}&sessao={motivo}" + ("&perdido=1" if request.method == "POST" else "")) from error
        finally:
            store.close()
        if user.trocar_senha and request.url.path not in ("/senha", "/sair"):
            raise Redirect("/senha")
        wanted = request.cookies.get(ROLE_COOKIE)
        papel = wanted if wanted in user.papeis else user.papeis[0]
        return Context(user=user, papel=papel, until=until, csrf=self.csrf_of(request))
