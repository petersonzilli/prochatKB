"""As telas da engenharia e as tarefas da estacao (U-6: J-E1 a J-E6, J-S2 e J-S3).

Usuarios, integracoes, agentes, segredos, gateway e modo controlado sao da engenharia. Conferir a estacao e de todos os
papeis; o backup, do operador e da engenharia (users-experiences 3.2). Os catalogos da engenharia (J-E2) usam as telas
de catalogo de `arquiteto`. Cada ato chama a mesma rotina da linha de comando: `users`, `station.servicos.test_integration`,
`station.servicos.test_agent`, `browser.Secrets`, `gateway.server`, `backup`. Um teste de integracao, de agente ou um backup roda
fora do laco do servidor, e a tela espera o resultado (D-92).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from aopkb.adapters import agents
from aopkb.browser import Secrets
from aopkb.core.errors import AopkbError
from aopkb.core.records import Actor
from aopkb.gateway import server
from aopkb.gateway.controlado import Switches
from aopkb.station import backup
from aopkb.station.horario import localize
from aopkb.station.servicos import BACKUP_ROLES, test_agent, test_integration
from aopkb.station.station import Station
from aopkb.station.valores import TEXT_TYPES, read_value
from aopkb.users import PASSWORD_MIN, ROLES, UserError

from .nucleo import Context, Panel, sentence

ENGENHARIA = ("engenharia",)


def _input_spec(station: Station, name: str, tipo: str) -> dict[str, Any]:
    """Um campo de entrada de uma integracao, pelo tipo do contrato dela (D-77)."""
    base = tipo.removesuffix("?")
    definition = station.catalog.contracts.types.get(base)
    field = station.catalog.contracts.fields.get(name)
    return {
        "name": name,
        "tipo": tipo,
        "significado": field.significado if field else "",
        "opcoes": list(definition.enum) if definition is not None and definition.enum else None,
        "longo": base not in TEXT_TYPES and not (definition is not None and definition.enum),
        "opcional": tipo.endswith("?"),
    }


def routes(panel: Panel) -> list[Route]:
    def need(request: Request, ctx: Context, roles: tuple[str, ...], ato: str) -> Response | None:
        if ctx.papel in roles:
            return None
        return panel.refused(request, ctx, ato, f"o papel ativo é {ctx.papel}", roles)

    # --- J-E1 · usuarios ---------------------------------------------------------------

    async def usuarios(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, ENGENHARIA, "administrar usuários")) is not None:
            return refused
        store = panel.users()
        try:
            found = store.users()
        finally:
            store.close()
        return panel.render(request, "usuarios.html", ctx, usuarios=found)

    async def usuario_novo(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, ENGENHARIA, "criar um usuário")) is not None:
            return refused
        page: dict[str, Any] = {"papeis": ROLES, "minimo": PASSWORD_MIN}
        if request.method == "GET":
            return panel.render(request, "usuario_novo.html", ctx, **page, valores={}, marcados=[])
        data = await panel.form(request)
        marcados = list(request.state.lists.get("papel", []))
        usuario = data.get("usuario", "").strip()
        if data.get("senha", "") != data.get("repetida", ""):
            return panel.render(
                request,
                "usuario_novo.html",
                ctx,
                **page,
                valores=data,
                marcados=marcados,
                status=400,
                erro="A senha inicial e a repetição não conferem.",
            )
        store = panel.users()
        try:
            store.create(usuario, data.get("nome", "").strip() or usuario, marcados, data.get("senha", ""), por=ctx.user.usuario)
        except UserError as error:
            return panel.render(
                request, "usuario_novo.html", ctx, **page, valores=data, marcados=marcados, status=400, erro=sentence(error)
            )
        finally:
            store.close()
        return RedirectResponse(f"/usuarios/{usuario}?criado=1", status_code=303)

    async def usuario(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, ENGENHARIA, "ver a ficha de um usuário")) is not None:
            return refused
        nome = request.path_params["usuario"]
        store = panel.users()
        try:
            user = store.get(nome)
            history = store.history(nome)
        except UserError as error:
            return panel.render(request, "erro.html", ctx, status=404, erro=sentence(error))
        finally:
            store.close()
        return panel.render(
            request,
            "usuario.html",
            ctx,
            usuario=user,
            historico=list(reversed(history)),
            papeis=ROLES,
            minimo=PASSWORD_MIN,
            feito=request.query_params.get("feito"),
            criado=request.query_params.get("criado"),
            erro=request.query_params.get("erro"),
        )

    async def usuario_ato(request: Request) -> Response:
        """Dar e tirar papeis, redefinir a senha, desativar e reativar. Cada ato vai para o historico de usuarios."""
        ctx = panel.context(request)
        if (refused := need(request, ctx, ENGENHARIA, "administrar usuários")) is not None:
            return refused
        data = await panel.form(request)
        nome, ato = request.path_params["usuario"], request.path_params["ato"]
        store = panel.users()
        try:
            if ato == "papeis":
                store.set_roles(nome, list(request.state.lists.get("papel", [])), por=ctx.user.usuario)
                feito = "Papéis salvos."
            elif ato == "senha":
                if data.get("senha", "") != data.get("repetida", ""):
                    raise UserError("a senha inicial e a repetição não conferem")
                store.reset_password(nome, data.get("senha", ""), por=ctx.user.usuario)
                feito = "Senha redefinida. A pessoa troca a senha inicial no próximo acesso, e as sessões dela foram encerradas."
            elif ato in ("desativar", "reativar"):
                store.set_active(nome, ato == "reativar", por=ctx.user.usuario)
                feito = "Usuário reativado." if ato == "reativar" else "Usuário desativado, e as sessões dele foram encerradas."
            else:
                return panel.render(request, "erro.html", ctx, status=404, erro="Ato desconhecido.")
        except UserError as error:
            return panel.refused(request, ctx, f"{ato.replace('papeis', 'mudar os papéis')} de {nome}", sentence(error).rstrip("."))
        finally:
            store.close()
        return RedirectResponse(f"/usuarios/{nome}?feito={feito}", status_code=303)

    # --- J-E3 · integracoes ------------------------------------------------------------

    async def integracoes(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, ENGENHARIA, "testar integrações")) is not None:
            return refused
        station = panel.station()
        items = [
            {"nome": name, "via": spec.via, "efeito": spec.effect, "recurso": spec.resource or "—"}
            for name, spec in sorted(station.catalog.contracts.integrations.items())
        ]
        return panel.render(request, "integracoes.html", ctx, itens=items)

    def _test_integration(actor: Actor, nome: str, values: dict[str, Any], modo: str, instrucao: str | None) -> Any:
        station = Station(panel.home)  # na thread do teste: o SQLite nao divide a conexao entre threads
        try:
            return test_integration(station, actor, nome, values, modo, instrucao)
        finally:
            station.close()

    async def integracao(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, ENGENHARIA, "testar uma integração")) is not None:
            return refused
        station = panel.station()
        nome = request.path_params["nome"]
        try:
            spec = station.catalog.contracts.integration(nome)
        except KeyError as error:
            return panel.render(request, "erro.html", ctx, status=404, erro=sentence(KeyError(error.args[0])))
        campos = [_input_spec(station, name, tipo) for name, tipo in spec.inputs.items()]
        page = {"nome": nome, "spec": spec, "campos": campos}
        if request.method == "GET":
            return panel.render(request, "integracao.html", ctx, **page, valores={}, erros={})
        data = await panel.form(request)
        modo = data.get("modo", "controlado")
        values: dict[str, Any] = {}
        errors: dict[str, str] = {}
        for field in campos:
            text = data.get(f"campo_{field['name']}", "")
            if text == "" and field["opcional"]:
                continue
            try:
                values[field["name"]] = read_value(field["name"], text, contracts=station.catalog.contracts, types=spec.inputs)
            except yaml.YAMLError as error:
                errors[field["name"]] = f"não se lê: {str(error).splitlines()[0]}"
        if errors or modo not in ("controlado", "ao_vivo"):
            return panel.render(request, "integracao.html", ctx, **page, valores=data, erros=errors, status=400)
        actor = ctx.actor
        instrucao = data.get("instrucao", "").strip() or None
        try:
            observation = await run_in_threadpool(_test_integration, actor, nome, values, modo, instrucao)
        except (ValueError, AopkbError, OSError, TimeoutError) as error:
            return panel.render(request, "integracao.html", ctx, **page, valores=data, erros={}, status=400, erro=sentence(error))
        shown = json.dumps(localize(observation.model_dump(mode="json")), ensure_ascii=False, indent=2)
        return panel.render(request, "integracao.html", ctx, **page, valores=data, erros={}, observacao=observation, mostrada=shown)

    # --- J-E4 · agentes ----------------------------------------------------------------

    async def agentes(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, ENGENHARIA, "ver os agentes")) is not None:
            return refused
        station = panel.station()
        choice = station.catalog.agents
        por_integracao = [
            (name, choice.agent_for(name)) for name, spec in sorted(station.catalog.contracts.integrations.items()) if spec.via == "modelo"
        ]
        instalados = [{"nome": name, "instalado": agents.available(name), "modelo": choice.modelos.get(name)} for name in agents.AGENTS]
        return panel.render(
            request, "agentes.html", ctx, padrao=choice.padrao, por_integracao=por_integracao, instalados=instalados, resultado=None
        )

    async def agente_testar(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, ENGENHARIA, "testar um agente")) is not None:
            return refused
        await panel.form(request)
        nome = request.path_params["nome"]
        if nome not in agents.AGENTS:
            return panel.render(request, "erro.html", ctx, status=404, erro=f"Agente desconhecido: {nome}.")
        try:
            ok, seconds, detail = await run_in_threadpool(test_agent, panel.home, nome)
        except (AopkbError, OSError, TimeoutError) as error:
            ok, seconds, detail = False, 0.0, sentence(error)
        resultado = {"nome": nome, "ok": ok, "segundos": seconds, "detalhe": detail}
        station = panel.station()
        choice = station.catalog.agents
        por_integracao = [
            (name, choice.agent_for(name)) for name, spec in sorted(station.catalog.contracts.integrations.items()) if spec.via == "modelo"
        ]
        instalados = [{"nome": name, "instalado": agents.available(name), "modelo": choice.modelos.get(name)} for name in agents.AGENTS]
        return panel.render(
            request, "agentes.html", ctx, padrao=choice.padrao, por_integracao=por_integracao, instalados=instalados, resultado=resultado
        )

    # --- J-E5 · segredos ---------------------------------------------------------------

    async def segredos(request: Request) -> Response:
        """Nome e conta de cada segredo. A senha nunca volta para a tela (INT-36)."""
        ctx = panel.context(request)
        if (refused := need(request, ctx, ENGENHARIA, "ver os segredos")) is not None:
            return refused
        store = Secrets(panel.home / "segredos.yaml")
        if request.method == "POST":
            data = await panel.form(request)
            nome, conta, senha = data.get("nome", "").strip(), data.get("conta", "").strip(), data.get("senha", "")
            if not (nome and conta and senha):
                items = [(item, (store.get(item) or {}).get("usuario", "incompleto")) for item in store.names()]
                return panel.render(
                    request,
                    "segredos.html",
                    ctx,
                    itens=items,
                    status=400,
                    erro="Informe o nome, a conta e a senha.",
                    valores={"nome": nome, "conta": conta},
                )
            store.set(nome, conta, senha)
            return RedirectResponse(f"/segredos?definido={nome}", status_code=303)
        items = [(item, (store.get(item) or {}).get("usuario", "incompleto")) for item in store.names()]
        return panel.render(request, "segredos.html", ctx, itens=items, valores={}, definido=request.query_params.get("definido"))

    # --- J-E6 · gateway e modo controlado; J-S2 e J-S3 · conferir e backup ----------------

    async def gateway(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, ENGENHARIA, "iniciar ou parar o gateway")) is not None:
            return refused
        await panel.form(request)
        acao = request.path_params["acao"]
        if acao == "iniciar":
            await run_in_threadpool(server.start, panel.home)
        elif acao == "parar":
            await run_in_threadpool(server.stop, panel.home)
        return RedirectResponse("/estacao", status_code=303)

    async def falha(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, ENGENHARIA, "ligar ou desligar uma falha do modo controlado")) is not None:
            return refused
        data = await panel.form(request)
        recurso = data.get("recurso", "")
        if recurso not in panel.station().catalog.resources:
            return panel.render(request, "erro.html", ctx, status=400, erro=f"Recurso desconhecido: {recurso}.")
        Switches(panel.home / "controlado_falhas.json").set(recurso, data.get("ligar") == "1")
        return RedirectResponse("/estacao", status_code=303)

    async def conferir(request: Request) -> Response:
        """J-S2: as mesmas conferencias de `estacao conferir`."""
        ctx = panel.context(request)
        checks = await run_in_threadpool(backup.readiness, panel.home)
        return panel.render(request, "conferir.html", ctx, checks=checks, faltam=sum(1 for check in checks if not check.ok))

    async def fazer_backup(request: Request) -> Response:
        """J-S3: o mesmo backup de `estacao backup`. Recusado enquanto um comando conduz uma execucao (D-79)."""
        ctx = panel.context(request)
        if (refused := need(request, ctx, BACKUP_ROLES, "fazer backup")) is not None:
            return refused
        tem_segredos = (panel.home / "segredos.yaml").exists()
        if request.method == "GET":
            return panel.render(request, "backup.html", ctx, tem_segredos=tem_segredos, valores={}, **_auto(panel.home))
        data = await panel.form(request)
        destino = Path(data.get("destino", "").strip()).expanduser()
        com_segredos = tem_segredos and data.get("segredos") == "1"
        frase = data.get("frase", "")
        erro = None
        if not data.get("destino", "").strip():
            erro = "Informe a pasta de destino."
        elif com_segredos and (not frase or frase != data.get("frase_repetida", "")):
            erro = "Informe a frase-senha dos segredos duas vezes, igual."
        if erro:
            return panel.render(
                request,
                "backup.html",
                ctx,
                tem_segredos=tem_segredos,
                valores={"destino": data.get("destino", "")},
                erro=erro,
                status=400,
                **_auto(panel.home),
            )
        actor = ctx.actor
        try:
            made = await run_in_threadpool(
                lambda: backup.create(
                    panel.home, destino, actor=actor, now=datetime.now().astimezone(), passphrase=frase if com_segredos else None
                )
            )
        except (AopkbError, OSError) as error:
            return panel.render(
                request,
                "backup.html",
                ctx,
                tem_segredos=tem_segredos,
                valores={"destino": data.get("destino", "")},
                erro=sentence(error),
                status=400,
                **_auto(panel.home),
            )
        diverge = [run for run, item in made.manifest["replay"].items() if not item["confere"]]
        return panel.render(request, "backup_feito.html", ctx, made=made, diverge=diverge)

    def _auto(home: Path) -> dict[str, Any]:
        return {"automatico": backup.auto_config(home), "ultima_automatica": backup.auto_state(home)}

    async def backup_automatico(request: Request) -> Response:
        """PL-07: liga, muda ou desliga o backup automatico, que o painel faz enquanto esta aberto (D-99)."""
        ctx = panel.context(request)
        if (refused := need(request, ctx, BACKUP_ROLES, "configurar o backup automático")) is not None:
            return refused
        data = await panel.form(request)
        tem_segredos = (panel.home / "segredos.yaml").exists()
        if data.get("acao") == "desligar":
            backup.disable_auto(panel.home)
            return RedirectResponse("/estacao/backup", status_code=303)
        try:
            horas = int(data.get("intervalo_horas", "") or 0)
            backup.configure_auto(panel.home, Path(data.get("destino_auto", "").strip()), horas, ctx.actor)
        except (AopkbError, ValueError, OSError) as error:
            motivo = "Informe o intervalo em horas, um número inteiro." if isinstance(error, ValueError) else sentence(error)
            return panel.render(
                request, "backup.html", ctx, tem_segredos=tem_segredos, valores={}, erro_auto=motivo, status=400, **_auto(panel.home)
            )
        return RedirectResponse("/estacao/backup", status_code=303)

    return [
        Route("/estacao/backup/automatico", backup_automatico, methods=["POST"]),
        Route("/usuarios", usuarios),
        Route("/usuarios/novo", usuario_novo, methods=["GET", "POST"]),
        Route("/usuarios/{usuario}", usuario),
        Route("/usuarios/{usuario}/{ato}", usuario_ato, methods=["POST"]),
        Route("/integracoes", integracoes),
        Route("/integracoes/{nome}", integracao, methods=["GET", "POST"]),
        Route("/agentes", agentes),
        Route("/agentes/{nome}/testar", agente_testar, methods=["POST"]),
        Route("/segredos", segredos, methods=["GET", "POST"]),
        Route("/estacao/gateway/{acao}", gateway, methods=["POST"]),
        Route("/estacao/controlado/falha", falha, methods=["POST"]),
        Route("/estacao/conferir", conferir),
        Route("/estacao/backup", fazer_backup, methods=["GET", "POST"]),
    ]


def gateway_state(home: Path, station: Station) -> dict[str, Any]:
    """O que a tela da estacao mostra do gateway e dos interruptores de falha do modo controlado (J-E6)."""
    info = server.status(home)
    ligadas = Switches(home / "controlado_falhas.json").read()
    return {
        "no_ar": bool(info),
        "url": server.url_of(info["port"]) if info else None,
        "pid": info["pid"] if info else None,
        "falhas": [(name, bool(ligadas.get(name))) for name in sorted(station.catalog.resources)],
    }
