"""HTTP routes of simbanco: one path prefix per system."""

from __future__ import annotations

import asyncio
import json
import os
import signal
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .banco import SYSTEMS, Banco


def create_app(home: Path, seed: Path, port: int) -> Starlette:
    b = Banco(home, seed)
    started = datetime.now(UTC).isoformat()

    def down(system: str) -> Response | None:
        if b.failing(system):
            return JSONResponse({"motivo": f"{system} com falha ligada"}, status_code=503)
        return None

    def written(system: str, result: tuple[dict[str, Any], bool]) -> Response:
        data, drop = result
        if drop:
            return JSONResponse({"motivo": "resposta perdida (falha ligada)"}, status_code=503)
        return JSONResponse(data)

    async def body(request: Request) -> dict[str, Any]:
        raw = await request.body()
        return json.loads(raw) if raw.strip() else {}

    async def saude(request: Request) -> Response:
        return JSONResponse({"servico": "simbanco", "pid": os.getpid(), "porta": port, "dados": str(home),
                             "desde": started, "relogio": b.now().isoformat(), "falhas": b.state()["falhas"],
                             "carregado": {k: len(v) for k, v in b.data.items() if isinstance(v, list | dict)}})

    async def solicitacoes(request: Request) -> Response:
        return down("cadastro") or JSONResponse({"solicitacoes": b.solicitacoes(request.query_params.get("data", ""))})

    async def clientes(request: Request) -> Response:
        return written("cadastro", b.registrar(await body(request)))

    async def sql(request: Request) -> Response:
        d = await body(request)
        return down("cadastro") or JSONResponse(b.sql(d.get("consulta", ""), d.get("parametros") or {}))

    async def triagem(request: Request) -> Response:
        d = await body(request)
        return down("listas") or JSONResponse({"ocorrencias": b.triagem(d["cnpj"], d.get("quadro") or [])})

    async def responsavel(request: Request) -> Response:
        g = b.gerente(request.query_params.get("cnpj", ""))
        if g is None:
            return JSONResponse({"falha": {"tipo": "nao_encontrado", "motivo": "gerente não encontrado"}})
        return down("gerentes") or JSONResponse({"gerente": g})

    async def documentos(request: Request) -> Response:
        return written("comunicacao", b.documento(await body(request)))

    async def notificacoes(request: Request) -> Response:
        return written("comunicacao", b.notificar(await body(request)))

    async def caixa(request: Request) -> Response:
        return JSONResponse({"saidas": b.state()["saidas"]})

    async def operacao(request: Request) -> Response:
        num = request.path_params["numero"]
        op = next((o for o in b.data.get("operacoes", []) if o["numero"] == num), None)
        if op is None:
            return JSONResponse({"falha": {"tipo": "nao_encontrado", "motivo": f"operação não encontrada: {num}"}})
        return down("operacoes") or JSONResponse({"operacao": op})

    async def contas(request: Request) -> Response:
        cs = b.contas(request.path_params["cliente"])
        if cs is None:
            return JSONResponse({"falha": {"tipo": "nao_encontrado", "motivo": "cliente não encontrado"}})
        return down("contas") or JSONResponse({"contas": cs})

    async def saldo(request: Request) -> Response:
        d = await body(request)
        cid = d["conta"]["id"]
        return down("contas") or JSONResponse({"saldo": {"conta_id": cid, "disponivel": float(b.saldo(cid)),
                                                         "observado_em": b.now().isoformat()}, "observado_em": b.now().isoformat()})

    async def periodo_extrato(request: Request) -> Response:
        d = await body(request)
        return down("extrato") or JSONResponse({"periodo_extrato": b.periodo_extrato(int(d["ultimos_meses"])),
                                                "observado_em": b.now().isoformat()})

    async def lancamentos(request: Request) -> Response:
        d = await body(request)
        await asyncio.sleep(float(b.data.get("extrato_atraso") or 0))   # each month takes a while (CNV-17 demo)
        if b.failing(f"extrato:{d['mes']}"):
            return JSONResponse({"motivo": f"extrato de {d['mes']} indisponível"}, status_code=503)
        return down("extrato") or JSONResponse({"lote_mes": b.lancamentos(d["cliente_id"], d["mes"], d["estabelecimento"],
                                                                          d["instrumento"])})

    async def cobrancas(request: Request) -> Response:
        d = await body(request)
        result = b.charges(d["cliente_id"], d["estabelecimento"], d["de"], d["ate"])
        return down("extrato") or JSONResponse({"janela": result, "observado_em": b.now().isoformat()})

    async def contatos(request: Request) -> Response:
        q = request.query_params
        return down("dict") or JSONResponse({"candidatos": b.contatos(q.get("cliente_id", ""), q.get("termo", ""))})

    async def limite(request: Request) -> Response:
        d = await body(request)
        from decimal import Decimal
        return down("pix") or JSONResponse({"limite": b.limite(d["conta"]["id"], Decimal(str(d["valor"])), b.now()),
                                            "observado_em": b.now().isoformat()})

    async def limite_agendado(request: Request) -> Response:
        d = await body(request)
        from decimal import Decimal
        when = datetime.fromisoformat(str(d["quando"]))
        return down("pix") or JSONResponse({"limite_agendado": b.limite(d["conta"]["id"], Decimal(str(d["valor"])), when),
                                            "observado_em": b.now().isoformat()})

    async def cotacoes(request: Request) -> Response:
        d = await body(request)
        return down("pix") or JSONResponse({"cotacao_pix": b.quote(d), "observado_em": b.now().isoformat()})

    async def transferencias(request: Request) -> Response:
        return written("pix", b.transferir(await body(request)))

    async def transferencia(request: Request) -> Response:
        return down("pix") or JSONResponse({"comprovante_pix": b.transferencia(request.path_params["chave"])})

    async def codigos(request: Request) -> Response:
        return written("canal", b.emitir_codigo(await body(request)))

    async def verificar(request: Request) -> Response:
        return written("canal", b.verificar_codigo(await body(request)))

    async def agendamentos(request: Request) -> Response:
        return written("pix", b.agendar(await body(request)))

    async def ajustes(request: Request) -> Response:
        return written("pix", b.ajuste(await body(request)))

    async def busca(request: Request) -> Response:
        return down("conhecimento") or JSONResponse({"resultados": b.busca(request.query_params.get("q", ""))})

    async def admin(request: Request) -> Response:
        d = await body(request) if request.method == "POST" else {}
        act = request.path_params["acao"]
        if act == "relogio":
            b.set_clock(d.get("agora"))
            return JSONResponse({"relogio": b.now().isoformat(), "fixo": bool(d.get("agora"))})
        if act == "falha":
            if str(d.get("sistema")).split(":", 1)[0] not in SYSTEMS:   # extrato:2026-08 fails one month
                return JSONResponse({"motivo": f"sistema desconhecido; sistemas: {', '.join(SYSTEMS)}"}, status_code=400)
            b.set_failure(d["sistema"], bool(d.get("ligar")))
            return JSONResponse({"falhas": b.state()["falhas"]})
        if act == "codigo":
            cliente = request.query_params.get("cliente") or d.get("cliente", "")
            code = b.ultimo_codigo(cliente)
            if code is None:
                return JSONResponse({"motivo": f"nenhum código emitido para {cliente}"}, status_code=404)
            return JSONResponse({"cliente": cliente, "codigo": code})
        if act == "estado":
            st = b.state()
            return JSONResponse({k: st[k] for k in ("clientes", "saidas", "transferencias", "agendamentos", "ajustes", "falhas")})
        if act == "parar":
            asyncio.get_running_loop().call_later(0.2, lambda: os.kill(os.getpid(), signal.SIGTERM))
            return JSONResponse({"parando": True})
        return JSONResponse({"motivo": "ação desconhecida"}, status_code=404)

    routes = [
        Route("/saude", saude),
        Route("/cadastro/solicitacoes", solicitacoes), Route("/cadastro/clientes", clientes, methods=["POST"]),
        Route("/cadastro/sql", sql, methods=["POST"]),
        Route("/listas/triagem", triagem, methods=["POST"]),
        Route("/gerentes/responsavel", responsavel),
        Route("/comunicacao/documentos", documentos, methods=["POST"]),
        Route("/comunicacao/notificacoes", notificacoes, methods=["POST"]), Route("/comunicacao/caixa", caixa),
        Route("/operacoes/{numero}", operacao),
        Route("/contas/clientes/{cliente}/contas", contas), Route("/contas/saldo", saldo, methods=["POST"]),
        Route("/contas/extrato/periodo", periodo_extrato, methods=["POST"]),
        Route("/contas/extrato/cobrancas", cobrancas, methods=["POST"]),
        Route("/contas/extrato/lancamentos", lancamentos, methods=["POST"]),
        Route("/dict/contatos", contatos),
        Route("/pix/limite", limite, methods=["POST"]), Route("/pix/limite-agendado", limite_agendado, methods=["POST"]),
        Route("/pix/cotacoes", cotacoes, methods=["POST"]),
        Route("/pix/transferencias", transferencias, methods=["POST"]),
        Route("/pix/transferencias/{chave}", transferencia),
        Route("/pix/agendamentos", agendamentos, methods=["POST"]), Route("/pix/ajustes-limite", ajustes, methods=["POST"]),
        Route("/conhecimento/busca", busca),
        Route("/canal/codigos", codigos, methods=["POST"]), Route("/canal/codigos/verificar", verificar, methods=["POST"]),
        Route("/admin/{acao}", admin, methods=["GET", "POST"]),
    ]
    return Starlette(routes=routes)
