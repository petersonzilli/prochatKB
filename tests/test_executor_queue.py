"""Executor over the flagship queue with fake integrations (S1A-05, S1A-06 in memory)."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

from aopkb.adapters.local import LocalFunctions
from aopkb.core import history
from aopkb.core.events import Actor, Event
from aopkb.core.ports import Observation
from aopkb.executor.engine import Executor
from aopkb.trail.store import memory_trail

from .helpers import FakePort, compile_seed, load_catalog

pytestmark = pytest.mark.small

COMPANIES = {
    "31415926000171": ("Ferragens Boa Vista Ltda", "206-2", "Sociedade Empresária Limitada", []),
    "27182818000129": ("Padaria Nova Era", "213-5", "Empresário (Individual)", []),
    "16180339000157": ("Construtora Atlântico S.A.", "205-4", "Sociedade Anônima Fechada", []),
    "14142135000104": ("Sementes do Vale Ltda", "206-2", "Sociedade Empresária Limitada", ["Joao Batista Sementeiro"]),
}


def dv(base12: str) -> str:
    vals = [ord(c) - 48 for c in base12]

    def d(vs, ws):
        r = sum(v * w for v, w in zip(vs, ws, strict=False)) % 11
        return 0 if r < 2 else 11 - r

    d1 = d(vals, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    return f"{d1}{d(vals + [d1], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])}"


def handlers():
    def listar(req):
        sols = []
        for i, (cnpj, (nome, *_)) in enumerate(COMPANIES.items(), 1):
            fmt = f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"
            sols.append({"id": f"S-{i}", "data": "2026-11-30", "cnpj_informado": fmt, "razao_social_informada": nome,
                         "gerente_comercial": "g.comercial", "documentos": ["contrato_social", "cartao_cnpj"]})
        return {"solicitacoes": sols}

    def validar(req):
        raw = req.inputs["cnpj_informado"]
        n = re.sub(r"[^0-9]", "", raw)
        int(n)  # legacy: numeric only
        ok = len(n) == 14 and dv(n[:12]) == n[12:]
        return {"cnpj": n if ok else None, "validacao": {"valido": ok, "motivo": None if ok else "dígito"}}

    def ficha(req):
        cnpj = req.inputs["cnpj"]
        nome, nat, desc, socios = COMPANIES[cnpj]
        quadro = [{"nome": s, "qualificacao": "Sócio-Administrador"} for s in socios] or [
            {"nome": "Maria Exemplo", "qualificacao": "Sócio-Administrador"}]
        return {"ficha": {"encontrado": True, "cnpj": cnpj, "razao_social": nome, "natureza_juridica": nat,
                          "natureza_descricao": desc, "situacao": "ATIVA", "data_abertura": "2010-01-01",
                          "quadro_societario": quadro}}

    def comprovante(req):
        cnpj = req.inputs["cnpj"]
        return {"comprovante": {"cnpj": cnpj, "razao_social": COMPANIES[cnpj][0], "situacao": "ATIVA",
                                "emitido_em": "2026-11-30T12:00:00+00:00"}}

    def triar(req):
        oc = [{"lista": "PEP", "entrada": "L-77", "nome": s["nome"], "alvo": "socio", "pontuacao": 0.82}
              for s in req.inputs["quadro"] if "Sementeiro" in s["nome"]]
        return {"ocorrencias": oc}

    def registrar(req):
        c = req.inputs["cliente"]
        return {"registro": {"codigo_cliente": "PJ-" + c["cnpj"][:6], "cnpj": c["cnpj"], "checklist": req.inputs["checklist"],
                             "registrado_em": "2026-11-30T12:00:00+00:00"}}

    def parecer(req):
        r = req.inputs["resumo_cliente"]
        return {"parecer": f"{r['razao_social']}: ativa; checklist {r['checklist']}; {len(r['pendencias'])} pendências."}

    def notificar(req):
        return {"aviso": {"mensagem_id": "M-" + req.idempotency_key[-6:], "entregue": True}}

    return {"cadastros.listar_solicitacoes": listar, "cadastros.validar_cnpj": validar, "receita.consultar_cnpj": ficha,
            "receita.emitir_comprovante": comprovante, "listas.triar": triar, "cadastros.registrar_cliente_pj": registrar,
            "modelo.redigir_parecer_cadastral": parecer, "comunicacao.notificar_gerente": notificar}


def build(tmp_path: Path):
    cat = load_catalog(tmp_path)
    src = compile_seed(cat, ORDER3)
    port = FakePort(handlers())
    trail = memory_trail()
    ex = Executor(trail=trail, source=src, contracts=cat.contracts, ports={v: port for v in ("gateway", "skill", "navegador", "modelo")},
                  functions=LocalFunctions(), poll_interval=0.01)
    return cat, src, port, trail, ex


ORDER3 = ["cadastros.comum.validar_cliente_pj", "cadastros.pj.cadastrar_cliente_pj", "cadastros.pj.processar_fila_cadastro_pj"]
ANA = Actor("usuario", user="ana", role="operador")


def test_queue_waits_only_on_questions_and_resumes(tmp_path: Path) -> None:
    cat, src, port, trail, ex = build(tmp_path)
    rep = asyncio.run(ex.start(aop="cadastros.pj/processar_fila_cadastro_pj", version=1,
                               inputs={"data_referencia": "2026-11-30"}, actor=ANA))
    assert rep.state == "aguardando", rep
    waiting = {p.call_id: p for p in rep.pending}
    assert len(waiting) == 2, waiting
    # no model invoked outside declared model nodes (only the opinion)
    models = [c for c in port.calls if c.integration.efeito in ("model", "interpret", "assess")]
    assert {c.integration.name for c in models} == {"modelo.redigir_parecer_cadastral"}
    events = trail.events(rep.run_id)
    states = history.call_states(events)
    assert states["C-02"] == "concluida" and states["C-03"] == "concluida"
    # answer the two questions (acts recorded by another command)
    by_q = {p.data["question"][:10]: p for p in rep.pending}
    q1 = [p for p in rep.pending if "checklist" in p.reason][0]
    q2 = [p for p in rep.pending if "lista restritiva" in p.reason][0]
    trail.append(Event("answer_submitted", run_id=rep.run_id, call_id=q1.call_id, step_id=q1.step_id, iteration=q1.iteration,
                       actor=ANA.to_obj(), data={"values": {"checklist_escolhido": "sociedade_anonima", "justificativa": "S.A. fechada"}}))
    trail.append(Event("answer_submitted", run_id=rep.run_id, call_id=q2.call_id, step_id=q2.step_id, iteration=q2.iteration,
                       actor=ANA.to_obj(), data={"values": {"decisao_lista": "falso_positivo", "justificativa_lista": "Homônimo"}}))
    rep2 = asyncio.run(ex.conduct(rep.run_id))
    assert rep2.state == "concluida", rep2
    results = rep2.outputs["resultados"]["v"]
    assert [r["razao_social"] for r in results] == [v[0] for v in COMPANIES.values()]
    assert results[2]["checklist"] == "sociedade_anonima"
    del by_q


def test_wrong_role_answer_is_refused(tmp_path: Path) -> None:
    cat, src, port, trail, ex = build(tmp_path)
    rep = asyncio.run(ex.start(aop="cadastros.pj/processar_fila_cadastro_pj", version=1,
                               inputs={"data_referencia": "2026-11-30"}, actor=ANA))
    q1 = [p for p in rep.pending if "checklist" in p.reason][0]
    gil = Actor("usuario", user="gil", role="gerente")
    trail.append(Event("answer_submitted", run_id=rep.run_id, call_id=q1.call_id, step_id=q1.step_id, iteration=q1.iteration,
                       actor=gil.to_obj(), data={"values": {"checklist_escolhido": "sociedade_anonima", "justificativa": "x"}}))
    rep2 = asyncio.run(ex.conduct(rep.run_id))
    assert rep2.state == "aguardando"
    rejected = [e for e in trail.events(rep.run_id) if e.type == "answer_rejected"]
    assert rejected and "alçada" in rejected[0].data["reason"]


def test_replay_matches_without_contacting_anything(tmp_path: Path) -> None:
    from aopkb.replay.engine import replay

    cat, src, port, trail, ex = build(tmp_path)
    rep = asyncio.run(ex.start(aop="cadastros.pj/processar_fila_cadastro_pj", version=1,
                               inputs={"data_referencia": "2026-11-30"}, actor=ANA))
    for p in rep.pending:
        values = ({"checklist_escolhido": "sociedade_anonima", "justificativa": "S.A."} if "checklist" in p.reason
                  else {"decisao_lista": "falso_positivo", "justificativa_lista": "Homônimo"})
        trail.append(Event("answer_submitted", run_id=rep.run_id, call_id=p.call_id, step_id=p.step_id,
                           iteration=p.iteration, actor=ANA.to_obj(), data={"values": values}))
    asyncio.run(ex.conduct(rep.run_id))
    calls_before = len(port.calls)
    res = asyncio.run(replay(trail, rep.run_id, LocalFunctions()))
    assert len(port.calls) == calls_before
    assert res.matches, [s for s in res.steps if s.status != "confere"][:5]
    assert res.counts().get("confere", 0) > 20
