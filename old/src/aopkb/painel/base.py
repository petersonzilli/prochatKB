"""Entrada, sessao, papel ativo, Inicio, estado da estacao e primeiro uso (U-2: J-00 a J-04 e J-S1)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from aopkb.core.errors import AopkbError
from aopkb.core.records import Actor
from aopkb.station import backup
from aopkb.station.resumo import pendencias, recent_runs, station_state
from aopkb.station.servicos import BACKUP_ROLES
from aopkb.station.station import initialize, seed_dir
from aopkb.users import PASSWORD_MIN, AuthError, UserError, UserStore

from .engenharia import gateway_state
from .nucleo import (
    CHANNEL,
    ROLE_COOKIE,
    SESSION_COOKIE,
    Panel,
    Redirect,
    safe_return,
    sentence,
    station_kind,
)


def routes(panel: Panel) -> list[Route]:
    home = panel.home

    async def entrar(request: Request) -> Response:
        kind = station_kind(home)
        if kind != "pronta":
            raise Redirect("/estacao-nova" if kind in ("nova", "sem_usuarios") else "/arquivada")
        volta = safe_return(request.query_params.get("volta"))
        aviso = {
            "expirou": "A sessão terminou depois de 30 minutos sem uso. Entre de novo.",
            "encerrada": "A sessão foi encerrada. Entre de novo.",
        }.get(request.query_params.get("sessao", ""))
        if request.query_params.get("perdido"):
            aviso = (aviso or "") + " O formulário que você enviava não foi gravado."
        if request.method == "GET":
            return panel.render(request, "entrar.html", volta=volta, aviso=aviso)
        data = await panel.form(request)
        usuario = data.get("usuario", "").strip()
        store = panel.users()
        try:
            user = store.authenticate(usuario, data.get("senha", ""))
            session = store.open_session(user.usuario, CHANNEL)  # encerra a sessao anterior do painel (D-86)
        except AuthError as error:
            return panel.render(request, "entrar.html", volta=volta, erro=str(error), usuario=usuario, status=401)
        finally:
            store.close()
        response = RedirectResponse("/senha" if user.trocar_senha else safe_return(data.get("volta") or "/"), status_code=303)
        response.set_cookie(SESSION_COOKIE, session.token, httponly=True, samesite="strict", path="/")
        wanted = request.cookies.get(ROLE_COOKIE)
        response.set_cookie(ROLE_COOKIE, wanted if wanted in user.papeis else user.papeis[0], httponly=True, samesite="strict", path="/")
        return response

    async def sair(request: Request) -> Response:
        await panel.form(request)
        token = request.cookies.get(SESSION_COOKIE)
        if token and station_kind(home) == "pronta":
            store = panel.users()
            try:
                store.close_session(token)
            finally:
                store.close()
        response = RedirectResponse("/entrar?sessao=encerrada", status_code=303)
        response.delete_cookie(SESSION_COOKIE, path="/")
        return response

    async def papel(request: Request) -> Response:
        """J-02: troca o papel ativo. A troca nao e um ato da trilha: nao altera nada."""
        ctx = panel.context(request)
        data = await panel.form(request)
        wanted = data.get("papel", "")
        if wanted not in ctx.user.papeis:
            return panel.refused(request, ctx, f"usar o papel {wanted}", f"o usuário {ctx.user.usuario} não tem esse papel", [wanted])
        response = RedirectResponse(safe_return(data.get("volta") or "/"), status_code=303)
        response.set_cookie(ROLE_COOKIE, wanted, httponly=True, samesite="strict", path="/")
        return response

    async def senha(request: Request) -> Response:
        """J-04, e a troca da senha inicial no primeiro acesso."""
        ctx = panel.context(request)
        if request.method == "GET":
            return panel.render(request, "senha.html", ctx, minimo=PASSWORD_MIN)
        data = await panel.form(request)
        nova, repetida = data.get("nova", ""), data.get("repetida", "")
        if nova != repetida:
            return panel.render(
                request, "senha.html", ctx, minimo=PASSWORD_MIN, erro="A senha nova e a repetição não conferem.", status=400
            )
        store = panel.users()
        try:
            store.change_password(ctx.user.usuario, data.get("atual", ""), nova)
        except UserError as error:
            return panel.render(request, "senha.html", ctx, minimo=PASSWORD_MIN, erro=sentence(error), status=400)
        finally:
            store.close()
        return RedirectResponse("/?senha=trocada", status_code=303)

    async def inicio(request: Request) -> Response:
        ctx = panel.context(request)
        try:
            station = panel.station()
            state, recentes = station_state(station), recent_runs(station, 8)
            mine = [item for item in pendencias(station) if item.papel == ctx.papel]
        except AopkbError as error:
            return panel.render(request, "erro.html", ctx, status=500, erro=sentence(error))
        andamento = [run for run in recentes if run.status == "em_andamento"]
        return panel.render(
            request,
            "inicio.html",
            ctx,
            aguardam=mine,
            andamento=andamento,
            recentes=recentes,
            estado=state,
            senha_trocada=request.query_params.get("senha") == "trocada",
            recusado=request.query_params.get("formulario") == "recusado",
        )

    async def estacao(request: Request) -> Response:
        """J-S1: o estado da estacao, o mesmo de `aopkb estado`. Para a engenharia, tambem o gateway e o modo controlado (J-E6)."""
        ctx = panel.context(request)
        try:
            station = panel.station()
            state = station_state(station)
        except AopkbError as error:
            return panel.render(request, "erro.html", ctx, status=500, erro=sentence(error))
        gateway = gateway_state(home, station) if ctx.papel == "engenharia" else None
        return panel.render(request, "estado.html", ctx, estado=state, gateway=gateway, pode_backup=ctx.papel in BACKUP_ROLES)

    async def estacao_nova(request: Request) -> Response:
        kind = station_kind(home)
        if kind in ("pronta", "arquivada"):
            raise Redirect("/")
        return panel.render(request, "estacao_nova.html", kind=kind, minimo=PASSWORD_MIN)

    async def iniciar(request: Request) -> Response:
        kind = station_kind(home)
        if kind not in ("nova", "sem_usuarios"):
            raise Redirect("/")
        data = await panel.form(request)
        usuario, senha_, repetida = (data.get(key, "") for key in ("usuario", "senha", "repetida"))
        if senha_ != repetida:
            return panel.render(
                request,
                "estacao_nova.html",
                kind=kind,
                minimo=PASSWORD_MIN,
                status=400,
                erro_iniciar="A senha e a repetição não conferem.",
                usuario=usuario,
            )
        try:
            initialize(home, seed_dir())
            store = panel.users()
            try:
                store.create(usuario.strip(), usuario.strip(), ("engenharia",), senha_, por=usuario.strip(), trocar_senha=False)
            finally:
                store.close()
        except (AopkbError, OSError) as error:
            if (home / "usuarios.sqlite").exists() and not UserStore(home / "usuarios.sqlite").users():
                (home / "usuarios.sqlite").unlink()  # o cadastro vazio nao fica: a estacao continua sem usuarios
            return panel.render(
                request, "estacao_nova.html", kind=kind, minimo=PASSWORD_MIN, status=400, erro_iniciar=sentence(error), usuario=usuario
            )
        return RedirectResponse("/entrar?iniciada=1", status_code=303)

    async def restaurar(request: Request) -> Response:
        if station_kind(home) != "nova":
            raise Redirect("/")
        data = await panel.form(request)
        arquivo = Path(data.get("arquivo", "").strip()).expanduser()
        frase = data.get("frase", "")
        sem_segredos = data.get("sem_segredos") == "1"
        usuario, senha_ = data.get("usuario", "").strip(), data.get("senha", "")

        def authorize(stage: Path) -> Actor:
            store = UserStore(stage / "usuarios.sqlite")
            try:
                user = store.authenticate(usuario, senha_)
            finally:
                store.close()
            allowed = [role for role in user.papeis if role in BACKUP_ROLES]
            if not allowed:
                raise backup.BackupError(f"o usuário {user.usuario} precisa do papel operador ou engenharia para restaurar")
            return Actor(usuario=user.usuario, papel=allowed[0])

        try:
            # Fora do laco do servidor: a restauracao refaz o replay de cada execucao, com o proprio laco.
            restored = await run_in_threadpool(
                backup.restore,
                arquivo,
                home,
                authorize=authorize,
                now=datetime.now().astimezone(),
                seed=seed_dir(),
                passphrase=None if sem_segredos else (lambda: frase),
            )
        except (AopkbError, OSError) as error:
            return panel.render(
                request,
                "estacao_nova.html",
                kind="nova",
                minimo=PASSWORD_MIN,
                status=400,
                erro_restaurar=sentence(error),
                arquivo=str(arquivo),
                usuario_backup=usuario,
            )
        return panel.render(request, "restaurada.html", restored=restored)

    return [
        Route("/", inicio),
        Route("/estacao", estacao),
        Route("/entrar", entrar, methods=["GET", "POST"]),
        Route("/sair", sair, methods=["POST"]),
        Route("/papel", papel, methods=["POST"]),
        Route("/senha", senha, methods=["GET", "POST"]),
        Route("/estacao-nova", estacao_nova),
        Route("/estacao-nova/iniciar", iniciar, methods=["POST"]),
        Route("/estacao-nova/restaurar", restaurar, methods=["POST"]),
    ]
