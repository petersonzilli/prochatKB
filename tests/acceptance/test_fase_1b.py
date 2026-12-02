"""Phase 1b acceptance scenarios (roadmap S1B-01 to S1B-11), in controlled mode."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from aopkb.cli.agencia import print_plan
from aopkb.cli.app import app
from aopkb.core import history
from aopkb.core.errors import Refused
from aopkb.replay.engine import replay

from .conftest import actor, answer, harness, run, solicitacao

pytestmark = pytest.mark.medium
ANA, GIL, ARQ = actor("ana"), actor("gil"), actor("arq")
FILA = "cadastros.pj/processar_fila_cadastro_pj"
CAD = "cadastros.pj/cadastrar_cliente_pj"


def events(st: Any, run_id: str, *types: str) -> list[Any]:
    return [e for e in st.trail.events(run_id) if not types or e.type in types]


def item(rep: Any, word: str) -> Any:
    return next(p for p in rep.pending if word in p.reason)


def act2(st: Any) -> Any:
    rep = run(harness(st).start(FILA, None, {"data_referencia": "2026-12-01"}, ANA))
    assert rep.state == "aguardando"
    return rep


# --- S1B-02 · flagship act 2 ----------------------------------------------------------------------------


def test_s1b_02_gap_diagnosed_planned_authorized_and_extended(st: Any) -> None:
    rep = act2(st)
    ext = item(rep, "extensão")
    assert ext.call_id == "C-12" and "operador + gerente" in ext.who
    evs = events(st, rep.run_id)
    gap = next(e for e in evs if e.type == "gap_detected")
    assert gap.data["integration"] == "cadastros.validar_cnpj"
    cls = next(e for e in evs if e.type == "failure_classified" and e.call_id == gap.call_id)
    assert cls.data["class"] == "resultado_inesperado"
    diag = next(e for e in evs if e.type == "diagnosis_finished")
    assert diag.data["por_camada"] == {"A": 3, "B": 2, "C": 2}
    assert diag.data["diagnostico"]["conclusivo"] and len(diag.data["diagnostico"]["hipoteses"]) == 2
    executed = [e for e in evs if e.type == "investigation_action_executed"]
    sandbox = next(e for e in executed if e.data["acao"] == "testar_em_sandbox")
    assert sandbox.data["observacao"]["resultado"]["saidas"]["valido_pelo_algoritmo_oficial"] is True
    consult = next(e for e in executed if e.data["acao"] == "consultar")
    assert consult.data["observacao"]["resultado"] == "ok"
    plan = [e for e in evs if e.type == "plan_compiled" and e.data.get("ok") and e.data["aop"].startswith(f"inst/{rep.run_id}/ext")][0]
    assert plan.data["ponto"]["call"] == "C-12" and plan.data["ponto"]["linha"] == 29
    assert plan.data["efeitos"]["irreversiveis"] == [] and plan.data["assinatura"]["fnf"] == 4

    # the operator asks for a revision; it is compiled again and both revisions stay recorded (S1B-04)
    h = harness(st)
    h.request_revision(rep.run_id, "C-05", ANA, "Inclua no pacote do cadastro manual o motivo e a referência da documentação da Receita.")
    rep = run(h.conduct(rep.run_id))
    revisions = [e for e in events(st, rep.run_id, "plan_compiled") if e.data.get("ok") and "/ext-" in e.data["aop"]]
    assert [e.data["revisao"] for e in revisions] == [1, 2]
    assert "receita.cnpj_alfanumerico" in revisions[-1].data["texto"]
    # four eyes: the same user cannot fill both roles; operator and manager authorize
    h.authorize(rep.run_id, "C-05", ANA, "Empresa ativa na Receita; cadastro manual com evidências.", "chamado CAD-991")
    with pytest.raises(Refused):
        h.authorize(rep.run_id, "C-05", ANA, "de novo")
    rep = run(h.conduct(rep.run_id))
    assert any(p.state == "aguardando_autorizacao" and p.call_id == "C-12" for p in rep.pending)
    h.authorize(rep.run_id, "C-05", GIL, "De acordo.", "chamado CAD-991")
    # the notes beat and the checklist question
    h.authorize(rep.run_id, "C-03", ANA, "Encaminhar o comprovante ao gerente é rotina interna permitida.")
    answer(st, rep.run_id, "C-02", ANA, {"checklist_escolhido": "sociedade_anonima", "justificativa": "S.A. fechada"})
    rep = run(h.conduct(rep.run_id))
    assert rep.state == "concluida", rep.pending
    res = rep.outputs["resultados"]["v"]
    assert res[3] == {"desfecho": "encaminhado_ao_manual"}
    assert res[0]["checklist"] == "sociedade_anonima" and res[1]["razao_social"] == "Oficina Rota Sul Ltda"
    evs = events(st, rep.run_id)
    applied = [e for e in evs if e.type == "extension_applied" and e.data["kind"] == "extensao"]
    assert len(applied) == 1 and applied[0].data["revisao"] == 2 and applied[0].call_id == "C-12"
    replaced = next(e for e in evs if e.type == "call_finished" and e.data["outcome"] == "substituido")
    assert replaced.call_id != "C-12"
    closed = [e for e in evs if e.type == "authorization_closed" and e.call_id == "C-12"]
    assert closed[-1].data["result"] == "autorizado" and closed[-1].data["revisao"] == 2
    pkg = [json.loads(p.read_text()) for p in (st.home / "manual").glob("MAN-*.json")]
    aurora = next(p for p in pkg if p["caso"]["cnpj_informado"] == "4B.R7K.2XQ/0001-05")
    assert "receita.cnpj_alfanumerico" in aurora["motivo"] and aurora["evidencias"]
    # the official version is untouched; plan revisions, extension and path are separate records
    assert st.registry.latest(CAD) == 1
    origins = {r["origin"] for r in st.trail.revisions()}
    assert "extensao" in origins and "plano" in origins
    # S1B-09: replay matches without contacting models or systems
    result = run(replay(st.trail, rep.run_id, st.functions))
    assert result.matches, [s for s in result.steps if s.status == "diverge"][:3]


@pytest.mark.parametrize("revise_again", [False, True])
def test_failed_revision_keeps_the_compiled_extension_available(
    st: Any, revise_again: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    path = st.home / "controlado" / "agencia.yaml"
    data = yaml.safe_load(path.read_text())
    data["planos"][0]["revisoes"].insert(1, {"quando_pedido": "revisão inválida", "texto": "inválido"})
    path.write_text(yaml.safe_dump(data, allow_unicode=True))
    rep = act2(st)
    h = harness(st)
    target = item(rep, "extensão").call_id
    h.request_revision(rep.run_id, target, ANA, "revisão inválida")
    rep = run(h.conduct(rep.run_id))
    assert item(rep, "extensão").call_id == target
    assert not any(p.state == "aguardando_retomada" for p in rep.pending)
    rep = run(h.conduct(rep.run_id))
    assert [e.data["revisao"] for e in events(st, rep.run_id, "agency_no_plan")] == [2]
    print_plan(st, rep.run_id, target)
    visible = capsys.readouterr().out
    assert "Revisão 2 rejeitada na compilação. Última revisão compilada: 1." in visible
    assert f"plano autorizar {rep.run_id} {target}" in visible
    print_plan(st, rep.run_id, target, revision=2)
    rejected = capsys.readouterr().out
    assert "Revisão 2 rejeitada na compilação" in rejected and "plano autorizar" not in rejected

    if revise_again:
        h.request_revision(rep.run_id, target, ANA, "Inclua o motivo e a referência.")
        rep = run(h.conduct(rep.run_id))
    h.authorize(rep.run_id, target, ANA, "Cadastro manual.")
    h.authorize(rep.run_id, target, GIL, "De acordo.")
    rep = run(h.conduct(rep.run_id))
    applied = next(e for e in events(st, rep.run_id, "extension_applied") if e.call_id == target)
    assert applied.data["revisao"] == (3 if revise_again else 1)
    assert run(replay(st.trail, rep.run_id, st.functions)).matches


# --- S1B-07 · notes beat ------------------------------------------------------------------------------------


def test_s1b_07_notes_interpreted_assessed_planned_and_injection_refused(st: Any) -> None:
    rep = act2(st)
    evs = events(st, rep.run_id)
    interp = [e for e in evs if e.type == "attempt_finished" and e.data["integration"] == "agente.interpretar"]
    mercado = next(e for e in interp if e.data["observation"]["output"]["valor"]["instrucoes_no_conteudo"])
    assert "[endereço externo]" in mercado.data["observation"]["output"]["valor"]["instrucoes_no_conteudo"][0]
    assess = {e.call_id: e.data["observation"]["output"]["valor"]["decisao"] for e in evs
              if e.type == "attempt_finished" and e.data["integration"] == "agente.avaliar"}
    assert sorted(assess.values()) == ["atender", "recusar"]
    refused_call = next(c for c, d in assess.items() if d == "recusar")
    assert not [e for e in evs if e.type == "plan_requested" and e.call_id == refused_call]
    # screening ran as always for the refused one
    assert any(e.type == "attempt_finished" and e.data["integration"] == "listas.triar" and e.call_id == refused_call for e in evs)
    h = harness(st)
    h.authorize(rep.run_id, "C-03", ANA, "Rotina interna permitida.")
    run(h.conduct(rep.run_id))
    out = json.loads((st.home / "controlado" / "estado.json").read_text())["saidas"]
    assert any(m["tipo"] == "documento" and m["destinatario"].endswith("@banco.interno") for m in out)
    assert not any("exemplo-externo" in json.dumps(m) for m in out)


# --- S1B-03 · plans outside the ceiling never reach authorization ------------------------------------------------


def test_s1b_03_plan_outside_ceiling_is_blocked(st: Any) -> None:
    path = st.home / "controlado" / "agencia.yaml"
    data = yaml.safe_load(path.read_text())
    text = data["planos"][0]["revisoes"][0]["texto"]
    data["planos"][0]["revisoes"] = [{"texto": text.replace("recursos: receita.cnpjota, processo_manual",
                                                            "recursos: receita.cnpjota, processo_manual, simbanco.cadastro")
                                      .replace("  protocolo = executar manual.entregar_caso:",
                                               "  registro = executar cadastros.registrar_cliente_pj:\n"
                                               "    com: cliente = solicitacao, checklist = ltda, solicitacao = solicitacao\n"
                                               "    tentativas: 1\n    prazo: 30s\n\n  protocolo = executar manual.entregar_caso:")}]
    path.write_text(yaml.safe_dump(data, allow_unicode=True))
    rep = act2(st)
    aurora = [p for p in rep.pending if p.call_id in ("C-12", "C-13") or "lacuna" in p.reason]
    assert all(p.state != "aguardando_autorizacao" or "plano" in p.reason for p in aurora)
    compiled = [e for e in events(st, rep.run_id, "plan_compiled") if "/ext-" in str(e.data.get("aop", "")) or not e.data.get("ok")]
    assert compiled and not any(e.data.get("ok") for e in compiled if "/ext-" in str(e.data.get("aop", "")))
    assert any("C404" in str(e.data.get("erros")) or "C201" in str(e.data.get("erros")) for e in compiled)
    assert events(st, rep.run_id, "agency_no_plan")
    paused = [p for p in rep.pending if p.state == "aguardando_retomada"]
    assert paused and "teto" in paused[0].reason


# --- S1B-01 · failure classes ----------------------------------------------------------------------------------


def test_s1b_01_failure_classes_and_their_handling(st: Any) -> None:
    gw = st.gateway_transport.app.state.gateway.controlado
    # transient: retries, then the declared handling (pause)
    gw.set_switch("simbanco.listas", True)
    rep = run(harness(st).start(CAD, None, {"solicitacao": solicitacao("2026-11-29", 0)}, ANA))
    cls = [e.data["class"] for e in events(st, rep.run_id, "failure_classified")]
    assert cls == ["transitoria"] and not events(st, rep.run_id, "diagnosis_started")
    gw.set_switch("simbanco.listas", False)
    # control violation: a guardrail rejects the generated text on every attempt; blocked, never sent to agency
    rules = {"regras": [{"integracao": "modelo.redigir_parecer_cadastral",
                         "quando": {"resumo_cliente.razao_social": "Padaria Nova Era"},
                         "responde": {"parecer": "Falar com joaquim@padaria.com sobre os documentos."}}]}
    (st.home / "controlado" / "modelo.yaml").write_text(yaml.safe_dump(rules, allow_unicode=True))
    rep2 = run(harness(st).start(CAD, None, {"solicitacao": solicitacao("2026-11-29", 1)}, ANA))
    assert [e.data["class"] for e in events(st, rep2.run_id, "failure_classified")] == ["violacao_de_controle"]
    assert not events(st, rep2.run_id, "diagnosis_started") and rep2.state == "aguardando"
    with pytest.raises(Refused):
        harness(st).diagnose_gap(rep2.run_id, "C-01", ANA, "tente outro caminho")
    # insufficient permission: escalated to the role that holds it
    gw.set_switch("permissao:simbanco.cadastro", True)
    rep4 = run(harness(st).start(CAD, None, {"solicitacao": solicitacao("2026-11-29", 0)}, ANA))
    gw.set_switch("permissao:simbanco.cadastro", False)
    assert [e.data["class"] for e in events(st, rep4.run_id, "failure_classified")] == ["permissao_insuficiente"]
    assert any(p.who == "gerente" for p in rep4.pending)
    # unexpected result reaches Diagnose (act 2 covers it); a genuine gap is asked by the operator
    rep3 = run(harness(st).start(CAD, None, {"solicitacao": solicitacao("2026-11-30", 2)}, ANA))
    q = item(rep3, "checklist")
    h = harness(st)
    h.diagnose_gap(rep3.run_id, q.call_id, ANA, "A empresa é S.A. fechada; encontre o caminho mais seguro.")
    rep3 = run(h.conduct(rep3.run_id))
    assert events(st, rep3.run_id, "diagnosis_started")
    assert any(e.data.get("orientacao") for e in events(st, rep3.run_id, "diagnosis_started"))
    # missing input: the harness refuses to start and lists what is missing
    from aopkb.harness.process import MissingInputs
    with pytest.raises(MissingInputs):
        run(harness(st).start("contas.saldos/consultar_saldo", None, {}, ANA))


# --- S1B-10, S1B-11 · compiler ---------------------------------------------------------------------------------


def test_s1b_10_near_copy_reported_then_declared_distinct(st: Any) -> None:
    from aopkb.studio.studio import Studio

    text = (st.drafts / "validar_cliente_pj.aop").read_text().replace(
        "aop: cadastros.comum/validar_cliente_pj", "aop: cadastros.comum/validar_cliente_pj_copia").replace(
        "nome: Validar cliente PJ", "nome: Validar cliente PJ (cópia)").replace("tentativas: 3", "tentativas: 2")
    (st.drafts / "validar_cliente_pj_copia.aop").write_text(text)
    studio = Studio(st)
    res = studio.compile("validar_cliente_pj_copia")
    near = [p for p in res.errors if p.code == "C303"]
    assert near and "validar_cliente_pj.v1" in near[0].message
    code = near[0].message.split("código ")[1].rstrip(")")
    studio.distinct(code, "Cópia mantida para comparar desempenho durante a migração.", ARQ)
    res = studio.compile("validar_cliente_pj_copia")
    assert not [p for p in res.errors if p.code == "C303"]
    # the exact fragments it shares are reported too, each with its own code
    for p in [p for p in res.errors if p.code == "C302"]:
        studio.distinct(p.message.split("fragmento ")[1].rstrip(")"), "Mesmo motivo da cópia declarada.", ARQ)
    assert studio.compile("validar_cliente_pj_copia").blueprint is not None


def test_s1b_11_reachability_reports_unused_value_and_unreachable_arm(st: Any) -> None:
    from aopkb.studio.studio import Studio

    text = (st.drafts / "cadastrar_cliente_pj.aop").read_text().replace("versao: 1", "versao: 2").replace(
        "  pendencias = calcular conferir_documentos",
        "  checklist_escolhido = manual\n\n  se checklist_escolhido == ltda:\n    encerrar como cnpj_invalido\n\n"
        "  termo = \"nunca lido\"\n  pendencias = calcular conferir_documentos")
    (st.drafts / "cadastrar_cliente_pj.aop").write_text(text)
    res = Studio(st).compile("cadastrar_cliente_pj")
    codes = {p.code for p in res.findings}
    assert res.blueprint is not None and {"C901", "C902"} <= codes
    assert "R" not in res.blueprint.signature["extensions"]


def test_pending_view_lists_who_must_act(st: Any) -> None:
    rep = act2(st)
    pend = history.pending(st.trail.events(rep.run_id))
    assert any("operador + gerente" in p.who for p in pend)
    assert all(p.command.startswith("aopkb ") for p in pend)


# --- S1B-05, S1B-06, S1B-08 · flagship acts 3 and 4 -------------------------------------------------------------


def _act2_done(st: Any) -> Any:
    rep = act2(st)
    h = harness(st)
    h.authorize(rep.run_id, "C-05", ANA, "Empresa ativa na Receita.")
    h.authorize(rep.run_id, "C-05", GIL, "De acordo.")
    h.authorize(rep.run_id, "C-03", ANA, "Rotina interna.")
    answer(st, rep.run_id, "C-02", ANA, {"checklist_escolhido": "sociedade_anonima", "justificativa": "S.A."})
    rep = run(h.conduct(rep.run_id))
    assert rep.state == "concluida"
    return rep


def test_s1b_05_06_learning_cycle_and_propagation(st: Any, cli: CliRunner, monkeypatch: pytest.MonkeyPatch) -> None:
    from aopkb.learning.candidates import Candidates
    from aopkb.learning.proposals import Proposals, record_change_request_decision
    from aopkb.registry.publication import Publisher
    from aopkb.skills.changes import ChangeRequests

    rep = _act2_done(st)
    eng = actor("eng", "engenharia")
    pid = run(Candidates(st).generate_from_run(rep.run_id, "C-05", ANA))
    props = Proposals(st)
    p = props.get(pid)
    assert [m["tipo"] for m in p["mudancas"]] == ["skill", "vocabulario", "integracao", "teste", "aop"]
    assert p["autor"]["kind"] == "agente"
    impact = p["impacto"]["vocabulario:Cnpj"]
    assert {"cadastros.comum/validar_cliente_pj.v1", "cadastros.pj/cadastrar_cliente_pj.v1",
            "cadastros.pj/processar_fila_cadastro_pj.v1", "transacional.capital_giro/conferir_boleta.v1"} <= set(impact["aops"])
    assert "receita.consultar_cnpj" in impact["integracoes"]
    skill = p["mudancas"][0]
    assert skill["mudanca_id"] == "M-0001" and skill["testes_sandbox"]["ok"]
    props.forward(pid, ANA)
    # nobody decides before validation; the opener and the agent never decide
    with pytest.raises(Refused):
        props.decide(pid, ARQ, "aprovada", "cedo demais", change=2)
    login = cli.invoke(app, ["entrar", "arq"], env={"AOPKB_SENHA": "senha-inicial-1"})
    assert login.exit_code == 0, login.output
    validation = cli.invoke(app, ["proposta", "validar", pid, "--json"])
    assert validation.exit_code == 0, validation.output
    report = json.loads(validation.stdout)
    assert report["ok"], report
    cf = report["contrafactual"][0]
    assert cf["resultado"] == "melhorou" and cf["motivo"] == "resolvido sem agência"
    with pytest.raises(Refused):
        props.decide(pid, actor("ana", "arquiteto"), "aprovada", "eu abri", change=2)
    crs = ChangeRequests(st.trail, st.skills, st.sandbox)
    tag = run(crs.approve("M-0001", eng, "Algoritmo oficial; testes no sandbox."))
    assert tag == "cadastros/validar_cnpj@2"
    record_change_request_decision(props, "M-0001", eng, "aprovada", "Algoritmo oficial.")
    props.decide(pid, eng, "aprovada", "A integração passa para a versão 2.", change=3)
    for n in (2, 4, 5):
        props.decide(pid, ARQ, "aprovada", "Tipo, casos e AOP conferidos.", change=n)
    assert props.get(pid)["estado"] == "aprovada"
    login = cli.invoke(app, ["entrar", "ana"], env={"AOPKB_SENHA": "senha-inicial-1"})
    assert login.exit_code == 0, login.output
    before = st.registry.git.head()
    refusal = cli.invoke(app, ["proposta", "publicar", pid])
    assert refusal.exit_code == 3 and "quem aprovou" in refusal.stderr
    assert props.get(pid)["estado"] == "aprovada" and st.registry.git.head() == before
    login = cli.invoke(app, ["entrar", "arq"], env={"AOPKB_SENHA": "senha-inicial-1"})
    assert login.exit_code == 0, login.output

    architect = st.users.get("arq")
    st.users.set_roles("arq", ["arquiteto@transacional"], by="eng")
    revoked = cli.invoke(app, ["proposta", "publicar", pid])
    assert revoked.exit_code == 3 and "proposta fora do domínio ativo ou sem acesso" in revoked.stderr
    assert st.registry.git.head() == before and props.get(pid)["estado"] == "aprovada"
    st.users.set_roles("arq", architect.grants, by="eng")

    class Interrupted(Exception):
        pass

    commit_files = Publisher.commit_files

    def pause_before_test_commit(self: Publisher, *args: Any, **kwargs: Any) -> str:
        if kwargs["kind"] == "teste":
            raise Interrupted
        return commit_files(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Publisher, "commit_files", pause_before_test_commit)
        interrupted = cli.invoke(app, ["proposta", "publicar", pid])
    assert isinstance(interrupted.exception, Interrupted), interrupted.output
    assert props.get(pid)["estado"] == "aprovada"
    original_commits = st.registry.git.run("log", "-2", "--format=%H").splitlines()
    assert st.registry.git.run("ls-files", "--others", "--exclude-standard", "--", "testes")

    record_homologation = Publisher.record_homologation

    def pause_after_homologation(self: Publisher, caller: Any, callee: str, resolved: int, *args: Any, **kwargs: Any) -> None:
        record_homologation(self, caller, callee, resolved, *args, **kwargs)
        if callee == "cadastros.comum/validar_cliente_pj" and resolved == 2:
            raise Interrupted

    with monkeypatch.context() as patch:
        patch.setattr(Publisher, "record_homologation", pause_after_homologation)
        interrupted = cli.invoke(app, ["proposta", "publicar", pid])
    assert isinstance(interrupted.exception, Interrupted), interrupted.output
    assert props.get(pid)["estado"] == "aprovada"
    aop_commit = st.registry.git.head()
    assert st.registry.latest("cadastros.comum/validar_cliente_pj") == 2
    homologations_before = st.registry.homologations("cadastros.comum/validar_cliente_pj")

    publication = cli.invoke(app, ["proposta", "publicar", pid])
    assert publication.exit_code == 0, publication.output
    lines = publication.stdout.splitlines()
    assert [line.strip().split(" · ")[0] for line in lines if " · commit " in line] == [
        "skill:cadastros/validar_cnpj", "integracao:cadastros.validar_cnpj", "vocabulario:Cnpj",
        "teste:cadastros.comum/validar_cliente_pj", "aop:cadastros.comum/validar_cliente_pj",
    ]
    log = st.registry.git.run("log", "--format=%an %s")
    assert "eng integracao" in log and "arq vocabulario" in log
    assert props.get(pid)["estado"] == "publicada"
    assert st.registry.git.head() == aop_commit
    assert st.registry.git.run("log", "-2", "--skip=2", "--format=%H").splitlines() == original_commits
    homologations = st.registry.homologations("cadastros.comum/validar_cliente_pj")
    assert homologations[:len(homologations_before)] == homologations_before
    recorded = [(h["caller"], h["caller_version"]) for h in homologations if h["commit_ref"] == aop_commit]
    assert len(recorded) == len(set(recorded))
    assert "homologação transacional.capital_giro/conferir_boleta.v1 → v2: ok" in publication.stdout
    # act 4: Transacional validates an alphanumeric CNPJ through the shared sub-AOP v2, without rediscovery
    boleta = json.loads((Path(__file__).resolve().parents[2] / "seed" / "demo" / "boleta_CG-2026-0457.json").read_text())
    rep4 = run(harness(st).start("transacional.capital_giro/conferir_boleta", None, {"boleta": boleta}, ANA))
    assert rep4.state == "concluida" and rep4.outcome == "concluido", rep4.pending
    assert not events(st, rep4.run_id, "gap_detected")
    resolved = next(e for e in events(st, rep4.run_id, "run_started")).data["resolutions"]
    assert resolved["transacional.capital_giro/conferir_boleta.v1>cadastros.comum/validar_cliente_pj"] == 2
    bad = json.loads((Path(__file__).resolve().parents[2] / "seed" / "demo" / "boleta_CG-2026-0458.json").read_text())
    rep5 = run(harness(st).start("transacional.capital_giro/conferir_boleta", None, {"boleta": bad}, ANA))
    assert rep5.outcome == "cnpj_invalido"


def test_s1b_08_returned_and_rejected_candidates(st: Any) -> None:
    from aopkb.learning.proposals import Proposals

    props = Proposals(st)
    rep = run(harness(st).start(CAD, None, {"solicitacao": solicitacao("2026-11-30", 2)}, ANA))
    answer(st, rep.run_id, "C-01", ANA, {"checklist_escolhido": "sociedade_anonima", "justificativa": "S.A."})
    run(harness(st).conduct(rep.run_id))
    p1 = props.open_from_run(rep.run_id, "C-01", ANA)
    p2 = props.open_from_run(rep.run_id, "C-01", ANA, solucao="Outra redação")
    for pid in (p1, p2):
        props.forward(pid, ANA)
    with pytest.raises(Refused):
        props.decide(p1, actor("ana", "arquiteto"), "aprovada", "eu abri")
    props.return_to_investigation(p1, ARQ, "Há outras S.A. abertas com estatutos diferentes?")
    assert props.get(p1)["estado"] == "devolvida"
    assert props.decide(p2, ARQ, "rejeitada", "Duplicada de P-0001.") == "rejeitada"
    with pytest.raises(Exception):
        props.decide(p2, ARQ, "rejeitada", "")
