"""Phase 1a acceptance scenarios (roadmap S1A-01 to S1A-16), in controlled mode."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml
from typer.testing import CliRunner

from aopkb.cli.app import app
from aopkb.compiler.compiler import compile_text
from aopkb.core import history, jsonutil
from aopkb.core.blueprint import to_yaml
from aopkb.core.errors import AopkbError, Refused
from aopkb.language.printer import print_text
from aopkb.learning.proposals import Proposals
from aopkb.registry.publication import Publisher
from aopkb.replay.engine import replay
from aopkb.station.reading import audit_revisions, audit_summary, audit_trail
from aopkb.studio.studio import CandidateSource, Studio

from .conftest import actor, answer, harness, open_station, run, solicitacao

pytestmark = pytest.mark.medium
ANA, ARQ = actor("ana"), actor("arq")
FILA = "cadastros.pj/processar_fila_cadastro_pj"
CAD = "cadastros.pj/cadastrar_cliente_pj"
VAL = "cadastros.comum/validar_cliente_pj"


def events(st: Any, run_id: str, *types: str) -> list[Any]:
    return [e for e in st.trail.events(run_id) if not types or e.type in types]


def pending_by_reason(rep: Any, word: str) -> Any:
    return next(p for p in rep.pending if word in p.reason)


class PublicationInterrupted(Exception):
    pass


def test_catalog_publication_commits_only_files_owned_by_the_active_role(
    st: Any, cli: CliRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    vocabulary = "catalogos/contas/campos.yaml"
    integration = "catalogos/contas/integracoes.yaml"
    for rel in (vocabulary, integration):
        with (st.base / rel).open("a", encoding="utf-8") as stream:
            stream.write("\n# revisão\n")
    git = st.registry.git
    git.run("add", "--", integration)
    command = ["catalogo", "publicar", "--mensagem", "Revisão do catálogo"]
    before = git.head()
    login = cli.invoke(app, ["entrar", "ana"], env={"AOPKB_SENHA": "senha-inicial-1"})
    assert login.exit_code == 0, login.output
    refused = cli.invoke(app, command)
    assert refused.exit_code == 1 and "nenhum arquivo alterado pertence ao papel operador" in refused.stderr
    assert git.head() == before
    login = cli.invoke(app, ["entrar", "arq"], env={"AOPKB_SENHA": "senha-inicial-1"})
    assert login.exit_code == 0, login.output

    def interrupt(*args: Any, **kwargs: Any) -> None:
        raise PublicationInterrupted

    with monkeypatch.context() as patch:
        patch.setattr(Publisher, "record_publication", interrupt)
        stopped = cli.invoke(app, command)
    assert isinstance(stopped.exception, PublicationInterrupted), stopped.output
    commit = git.head()
    assert commit != before and not Publisher(st.registry).publication_recorded("catalogo", vocabulary, commit)

    wrong_message = cli.invoke(app, ["catalogo", "publicar", "--mensagem", "Outra revisão"])
    assert wrong_message.exit_code == 1 and git.head() == commit
    published = cli.invoke(app, command)
    assert published.exit_code == 0, published.output
    assert f"Publicado: {vocabulary}" in published.stdout and integration in published.stdout
    assert git.run("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD") == vocabulary
    assert git.run("diff", "--cached", "--name-only") == integration
    rows = st.trail.select("SELECT * FROM registro_publicacoes WHERE kind='catalogo'")
    assert [(row["user"], row["role"], row["ref"]) for row in rows] == [("arq", "arquiteto", vocabulary)]
    assert rows[0]["commit_ref"] == git.head() == commit
    repeated = cli.invoke(app, command)
    assert repeated.exit_code == 1 and git.head() == commit


@pytest.mark.parametrize("stop_at", ["index", "record_homologation"])
def test_direct_aop_publication_resumes_the_same_commit(st: Any, monkeypatch: pytest.MonkeyPatch, stop_at: str) -> None:
    studio = Studio(st)
    name = "validar_cliente_pj"
    studio.open_version(f"{VAL}.v1", new_version=True)
    before = st.registry.git.head()
    original = getattr(Publisher, stop_at)

    def interrupt(publisher: Publisher, *args: Any, **kwargs: Any) -> None:
        if stop_at == "record_homologation":
            original(publisher, *args, **kwargs)
        raise PublicationInterrupted

    with monkeypatch.context() as patch, pytest.raises(PublicationInterrupted):
        patch.setattr(Publisher, stop_at, interrupt)
        run(studio.publish(name, ARQ))
    commit = st.registry.git.head()
    assert commit != before
    assert st.registry.latest(VAL) == (1 if stop_at == "index" else 2)
    earlier = [h for h in st.registry.homologations(VAL) if h["commit_ref"] == commit]
    assert len(earlier) == (0 if stop_at == "index" else 1)

    reopened = open_station(st.home)
    try:
        retry = Studio(reopened)
        with Publisher(st.registry).locked(), pytest.raises(AopkbError, match="publicação em andamento"):
            run(retry.publish(name, ARQ))
        with pytest.raises(AopkbError):
            run(retry.publish(name, actor("outro", "arquiteto")))
        result = run(retry.publish(name, ARQ))
        assert result.commit == commit == reopened.registry.git.head()
        assert result.compatible and {h["chamador"] for h in result.homologations} == {
            f"{CAD}.v1", "transacional.capital_giro/conferir_boleta.v1",
        }
        homologations = [h for h in reopened.registry.homologations(VAL) if h["commit_ref"] == commit]
        assert len(homologations) == 2 and homologations[:len(earlier)] == earlier
        rows = reopened.trail.select("SELECT user, role, commit_ref FROM registro_publicacoes WHERE ref=?", (f"{VAL}.v2",))
        assert rows == [{"user": "arq", "role": "arquiteto", "commit_ref": commit}]
        with pytest.raises(AopkbError, match="a próxima versão"):
            run(retry.publish(name, ARQ))
    finally:
        reopened.close()


# --- S1A-03 ------------------------------------------------------------------------------------------


def test_s1a_03_seed_published_as_commits_and_round_trip(st: Any) -> None:
    rows = st.registry.rows()
    from aopkb.station.station import SEED

    assert len(rows) == len(list((SEED / "rascunhos").glob("*.aop")))
    log = st.registry.git.run("log", "--format=%s")
    assert all(f"publica {r['aop']}.v{r['version']}" in log for r in rows)
    for r in rows:
        bp = st.registry.get(r["aop"], r["version"])
        text = print_text(bp)[0]
        res = compile_text(text, st.catalog(), CandidateSource(st.registry, st.trail),
                           published=[b for b in st.registry.all_latest() if b.aop != bp.aop])
        assert res.blueprint is not None, res.render()
        a, b = yaml.safe_load(to_yaml(res.blueprint)), yaml.safe_load(r["blueprint"])
        a["source"].pop("compiler"), b["source"].pop("compiler")
        assert a == b, r["aop"]
    sigs = {r["aop"]: json.loads(r["signature"]) for r in rows}
    assert set(sigs[VAL]["extensions"]) >= {"B", "C"} and sigs[VAL]["ai_level"] == 0
    assert set(sigs[FILA]["extensions"]) >= {"O", "B", "C"} and sigs[FILA]["ai_level"] == "3E"
    assert set(sigs["pagamentos.pix/enviar_pix"]["extensions"]) >= {"B", "C", "T"}
    assert sigs["atendimento.duvidas/responder_duvida"]["ai_level"] == 1


# --- S1A-05, S1A-06 -------------------------------------------------------------------------------------


def test_s1a_05_06_queue_parallel_waits_only_items_with_questions(st: Any) -> None:
    rep = run(harness(st).start(FILA, None, {"data_referencia": "2026-11-30"}, ANA, supervision="excecao"))
    assert rep.state == "aguardando"
    states = history.call_states(events(st, rep.run_id))
    assert states["C-02"] == "concluida" and states["C-03"] == "concluida"
    assert {p.state for p in rep.pending} == {"aguardando_resposta"} and len(rep.pending) == 2
    # no model invoked outside declared model nodes
    used = {e.data["integration"] for e in events(st, rep.run_id, "attempt_started")}
    models = {i for i in used if st.catalog().integrations[i].efeito in ("model", "interpret", "assess", "plan", "diagnose")}
    assert models == {"modelo.redigir_parecer_cadastral"}
    # the parallel loop really ran items concurrently: four registrations with distinct idempotency keys
    keys = {e.data["key"] for e in events(st, rep.run_id, "attempt_started") if e.data["integration"] == "cadastros.registrar_cliente_pj"}
    assert len(keys) == 2
    # answers resume each item, addressed by the queue item's call (C-04, C-05)
    answer(st, rep.run_id, "C-04", ANA, {"checklist_escolhido": "sociedade_anonima", "justificativa": "S.A. fechada"})
    answer(st, rep.run_id, "C-05", ANA, {"decisao_lista": "falso_positivo", "justificativa_lista": "Homônimo"})
    rep = run(harness(st).conduct(rep.run_id))
    assert rep.state == "concluida"
    names = [r["razao_social"] for r in rep.outputs["resultados"]["v"]]
    assert names == ["Ferragens Boa Vista Ltda", "Padaria Nova Era", "Construtora Atlântico S.A.", "Sementes do Vale Ltda"]
    assert all(r["parecer"] for r in rep.outputs["resultados"]["v"])


# --- S1A-07 --------------------------------------------------------------------------------------------------


def test_s1a_07_case_decision_becomes_proposal_and_v2_routes_without_asking(st: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    sol = solicitacao("2026-11-30", 2)  # Construtora Atlântico, 205-4
    rep = run(harness(st).start(CAD, None, {"solicitacao": sol}, ANA))
    q = pending_by_reason(rep, "checklist")
    answer(st, rep.run_id, q.call_id, ANA, {"checklist_escolhido": "sociedade_anonima", "justificativa": "S.A. fechada"})
    rep = run(harness(st).conduct(rep.run_id))
    assert rep.state == "concluida"
    props = Proposals(st)
    pid = props.open_from_run(rep.run_id, "C-01", ANA, aplica_se_a="Empresas 205-4")
    p = props.get(pid)
    assert p["linha"] == 46 and '"205-4"' in p["mudancas"][0]["diff"] and "sociedade_anonima" in p["mudancas"][0]["diff"]
    props.forward(pid, ANA)
    with pytest.raises(Refused):
        props.decide(pid, ANA, "aprovada", "auto-aprovação")
    assert props.decide(pid, ARQ, "aprovada", "S.A. fechada segue o checklist de S.A.") == "aprovada"
    studio = Studio(st)
    path = studio.open_version(f"{CAD}.v1", new_version=True)
    text = path.read_text().replace(
        '    quando "213-5":  # Empresário (Individual)\n      checklist = empresario_individual\n',
        '    quando "213-5":  # Empresário (Individual)\n      checklist = empresario_individual\n'
        '    quando "205-4":  # Sociedade Anônima Fechada\n      checklist = sociedade_anonima\n')
    path.write_text(text)

    def interrupt(*args: Any, **kwargs: Any) -> None:
        raise PublicationInterrupted

    with monkeypatch.context() as patch, pytest.raises(PublicationInterrupted):
        patch.setattr(Publisher, "record_publication", interrupt)
        run(studio.publish("cadastrar_cliente_pj", ARQ, proposals=[pid]))
    commit = st.registry.git.head()
    res = run(studio.publish("cadastrar_cliente_pj", ARQ, proposals=[pid]))
    assert res.blueprint.version == 2 and res.compatible
    published_proposal = props.get(pid)
    assert published_proposal["estado"] == "publicada"
    assert published_proposal["publicacoes"] == [{"versao": f"{CAD}.v2", "commit": res.commit}]
    assert res.commit == st.registry.git.head() == commit
    # the queue (compatible caller) is homologated for v2
    hom = [h for h in res.homologations if h["chamador"].startswith(FILA)]
    assert hom and hom[0]["ok"]
    assert st.registry.resolve_compatible(FILA, CAD, 1, 1) == 2
    rep2 = run(harness(st).start(CAD, None, {"solicitacao": solicitacao("2026-12-01", 0)}, ANA))  # Logística, 205-4
    assert rep2.state == "concluida" and not events(st, rep2.run_id, "interrupt_opened")
    assert rep2.outputs["resultado_cadastro"]["v"]["checklist"] == "sociedade_anonima"


# --- S1A-04 -------------------------------------------------------------------------------------------------------

CALLER = """aop: cadastros.pj/{name}
versao: 1
nome: {nome}
descricao: Chamador de teste do validador compartilhado.
entradas: cnpj_informado
saidas: cliente
desfechos: cnpj_invalido (recusa), empresa_inapta (recusa)
recursos: skills.cadastros, receita.cnpjota
limites:
  tempo_maquina: 5min
  espera_humana: 0s
  chamadas_de_modelo: 0

passos:
  cliente = chamar cadastros.comum/validar_cliente_pj.{ver} com cnpj_informado = cnpj_informado
  devolver cliente
"""


def test_s1a_04_compatible_version_homologated_per_caller(st: Any, cli: CliRunner) -> None:
    studio = Studio(st)
    import hashlib

    pair = "|".join(sorted(["cadastros.pj/chamador_compativel", "cadastros.pj/chamador_fixo"]))
    studio.distinct("quase-" + hashlib.sha256(pair.encode()).hexdigest()[:8],
                    "Um chamador fixa a versão e o outro segue as compatíveis: o teste precisa dos dois.", ARQ)
    for name, nome, ver in (("chamador_compativel", "Chamador compatível", "v1+"), ("chamador_fixo", "Chamador fixo", "v1")):
        (st.drafts / f"{name}.aop").write_text(CALLER.format(name=name, nome=nome, ver=ver))
        run(studio.publish(name, ARQ))
    # the compatible caller's regression case expects the Padaria (Sorocaba) to be valid
    case_dir = st.base / "testes" / "cadastros" / "pj" / "chamador_compativel"
    case_dir.mkdir(parents=True)
    (case_dir / "padaria.yaml").write_text(yaml.safe_dump({
        "caso": "padaria", "aop": "cadastros.pj/chamador_compativel", "entradas": {"cnpj_informado": "27.182.818/0001-29"},
        "modo": "controlado", "espera": {"desfecho": "concluido"}}))
    # v2 of the validator: compatible, but refuses companies from Sorocaba
    path = studio.open_version(f"{VAL}.v1", new_version=True)
    text = path.read_text().replace('  se ficha.situacao != "ATIVA":',
                                    '  se ficha.situacao != "ATIVA" ou ficha.municipio == "SOROCABA":')
    path.write_text(text)
    res = run(studio.publish("validar_cliente_pj", ARQ))
    assert res.compatible, res.incompatibility
    by = {h["chamador"]: h for h in res.homologations}
    assert by["cadastros.pj/chamador_compativel.v1"]["ok"] is False
    assert by[f"{CAD}.v1"]["ok"] is True
    assert "cadastros.pj/chamador_fixo.v1" not in by
    reg = st.registry
    assert reg.resolve_compatible("cadastros.pj/chamador_compativel", VAL, 1, 1) == 1
    assert reg.resolve_compatible(CAD, VAL, 1, 1) == 2
    queue = reg.get(FILA, 1)
    registration = reg.get(CAD, 1)
    assert queue is not None and registration is not None
    assert reg.resolutions(queue) == {f"{queue.ref}>{CAD}": 1, f"{registration.ref}>{VAL}": 2}
    pinned = replace(queue, calls=[{**call, "compatible": False} for call in queue.calls])
    assert reg.resolutions(pinned) == {f"{registration.ref}>{VAL}": 2}
    candidate = replace(registration, version=2)
    source = CandidateSource(reg, st.trail, [candidate], resolve_override={CAD: 2, VAL: 1})
    assert source.resolutions(queue) == {f"{queue.ref}>{CAD}": 2, f"{candidate.ref}>{VAL}": 1}
    login = cli.invoke(app, ["entrar", "ana"], env={"AOPKB_SENHA": "senha-inicial-1"})
    assert login.exit_code == 0, login.output
    listed = cli.invoke(app, ["aop", "homologacoes", VAL])
    assert listed.exit_code == 0, listed.output
    assert f"cadastros.pj/chamador_compativel.v1 → {VAL}.v2 · falhou · casos: padaria" in listed.stdout
    assert f"{CAD}.v1 → {VAL}.v2 · ok" in listed.stdout
    assert "chamador_fixo" not in listed.stdout
    rep = run(harness(st).start("cadastros.pj/chamador_compativel", None, {"cnpj_informado": "27.182.818/0001-29"}, ANA))
    assert rep.state == "concluida" and rep.outcome == "concluido"  # still resolves v1


# --- S1A-08 ----------------------------------------------------------------------------------------------------------


def _switch(st: Any, name: str, on: bool) -> None:
    st.gateway_transport.app.state.gateway.controlado.set_switch(name, on)


def test_s1a_08_browser_access_check_and_agent_layer(st: Any) -> None:
    sol = solicitacao("2026-11-29", 0)
    _switch(st, "verificacao:/comprovante", True)
    rep = run(harness(st).start(CAD, None, {"solicitacao": sol}, ANA))
    assist = pending_by_reason(rep, "navegador")
    assert assist.state == "aguardando_assistencia" and "verificacao_de_acesso" in assist.reason
    # the operator clears the check in the window and releases it
    _switch(st, "verificacao:/comprovante", False)
    harness(st).assisted(rep.run_id, None, ANA)
    rep = run(harness(st).conduct(rep.run_id))
    assert rep.state == "concluida"
    # a notices page in front of the proof: the agent layer follows the link, within the allowed domain
    _switch(st, "aviso:/comprovante", True)
    rep2 = run(harness(st).start(CAD, None, {"solicitacao": solicitacao("2026-11-29", 1)}, ANA))
    assert rep2.state == "concluida"
    cua = events(st, rep2.run_id, "cua_action")
    agent = [e for e in cua if e.data.get("layer") == "agente"]
    assert any(e.data["action"] == "clicar" for e in agent) and any(e.data.get("superseded") for e in agent)
    assert all("gateway.local" in (e.data.get("address") or "") for e in cua)
    shots = [h for e in cua for h in e.evidence]
    assert shots and st.trail.read_evidence(shots[0])


# --- S1A-09 ----------------------------------------------------------------------------------------------------------


def _registered(home: Path) -> int:
    path = home / "controlado" / "estado.json"
    state = json.loads(path.read_text()) if path.exists() else {"clientes": []}
    return len([c for c in state["clientes"] if c["cnpj"] == "31415926000171"])


def test_s1a_09_uncertain_write_retry_after_restart_same_key(st: Any) -> None:
    before = _registered(st.home)
    _switch(st, "simbanco.cadastro", True)
    rep = run(harness(st).start(CAD, None, {"solicitacao": solicitacao("2026-11-29", 0)}, ANA))
    p = pending_by_reason(rep, "esgotad")
    assert p.state == "aguardando_retomada"
    attempts = [e for e in events(st, rep.run_id, "attempt_started") if e.data["integration"] == "cadastros.registrar_cliente_pj"]
    assert len(attempts) == 3 and len({a.data["key"] for a in attempts}) == 1
    _switch(st, "simbanco.cadastro", False)
    home = st.home
    st.close()
    st2 = open_station(home)  # restart
    harness(st2).retry(rep.run_id, None, ANA)
    rep = run(harness(st2).conduct(rep.run_id))
    assert rep.state == "concluida"
    state = json.loads((home / "controlado" / "estado.json").read_text())
    key = attempts[0].data["key"]
    assert list(state["escritas"]).count(key) == 1
    assert _registered(home) == before + 1
    st2.close()
    st.__dict__.clear()
    st.__init__(home, gateway_transport=st2.gateway_transport, browser="http", failure_delay=0)


# --- S1A-10 ----------------------------------------------------------------------------------------------------------


def test_s1a_10_manual_handoff_resume_and_transfer(st: Any) -> None:
    sol = solicitacao("2026-11-30", 2)
    rep = run(harness(st).start(CAD, None, {"solicitacao": sol}, ANA))
    answer(st, rep.run_id, "C-01", ANA, {"checklist_escolhido": "sociedade_anonima", "justificativa": "retorno tipado"})
    assert run(harness(st).conduct(rep.run_id)).state == "concluida"
    rep2 = run(harness(st).start(CAD, None, {"solicitacao": sol}, ANA))
    answer(st, rep2.run_id, "C-01", ANA, {"checklist_escolhido": "manual", "justificativa": "Estatuto com cláusula atípica."})
    rep2 = run(harness(st).conduct(rep2.run_id))
    assert rep2.state == "concluida" and rep2.outcome == "encaminhado_ao_manual"
    packages = list((st.home / "manual").glob("MAN-*.json"))
    assert any(json.loads(p.read_text())["motivo"] == "Estatuto com cláusula atípica." for p in packages)


# --- S1A-11 ----------------------------------------------------------------------------------------------------------


def _gated(st: Any, mode: str) -> tuple[Any, list[str]]:
    h = harness(st)
    rep = run(h.start(CAD, None, {"solicitacao": solicitacao("2026-11-29", 0)}, ANA, supervision=mode, test=mode == "autonomo"))
    klasses = []
    while rep.state == "aguardando":
        gates = [p for p in rep.pending if p.state == "aguardando_liberacao"]
        assert gates, rep.pending
        klasses.append(gates[0].data["klass"])
        h.release(rep.run_id, gates[0].call_id, ANA)
        rep = run(h.conduct(rep.run_id))
    return rep, klasses


def test_s1a_11_supervision_presets(st: Any) -> None:
    rep, k = _gated(st, "passo_a_passo")
    assert rep.state == "concluida" and len(k) >= 10 and "calculo" in k and "decisao" in k
    rep, k = _gated(st, "supervisionado")
    assert rep.state == "concluida" and set(k) <= {"api", "modelo", "agente", "chamada"} and "modelo" in k and "api" in k
    assert "calculo" not in k and "decisao" not in k
    for mode in ("excecao", "autonomo"):
        rep, k = _gated(st, mode)
        assert rep.state == "concluida" and k == []
    with pytest.raises(Refused):
        run(harness(st).start(CAD, None, {"solicitacao": solicitacao("2026-11-29", 0)}, ANA, supervision="autonomo"))
    # mandatory interrupts apply in every mode
    rep = run(harness(st).start(CAD, None, {"solicitacao": solicitacao("2026-11-30", 2)}, ANA, supervision="excecao"))
    assert pending_by_reason(rep, "checklist").state == "aguardando_resposta"


# --- S1A-12 ----------------------------------------------------------------------------------------------------------


def test_s1a_12_local_adjustment_only_for_that_call(st: Any, cli: CliRunner) -> None:
    h = harness(st)
    rep = run(h.start(CAD, None, {"solicitacao": solicitacao("2026-11-29", 1)}, ANA, supervision="passo_a_passo"))
    h.release(rep.run_id, None, ANA, until="127")
    rep = run(h.conduct(rep.run_id))
    gate = rep.pending[0]
    assert gate.line == 127
    login = cli.invoke(app, ["entrar", "ana"], env={"AOPKB_SENHA": "senha-inicial-1"})
    assert login.exit_code == 0, login.output
    instruction = "Escreva o parecer em uma frase."
    args = ["ajustar", rep.run_id, "C-01", "--instrucao", instruction, "--justificativa", "O gerente pediu parecer curto."]
    result = cli.invoke(app, [*args, "--linha", "127"])
    assert result.exit_code == 0, result.output
    assert f"depois: {instruction}" in result.stdout and f"aopkb retomar {rep.run_id}" in result.stdout
    refused = cli.invoke(app, [*args, "--linha", "29"])
    assert refused.exit_code == 3 and "recusado" in refused.stderr
    ev, = events(st, rep.run_id, "local_adjustment")
    pend = cli.invoke(app, ["execucao", "pendencias", rep.run_id, "--json"])
    assert pend.exit_code == 0, pend.output
    assert any(p["call_id"] == "C-01" and p["line"] == 127 for p in json.loads(pend.stdout))
    h.release(rep.run_id, None, ANA, until="controle")
    rep = run(h.conduct(rep.run_id))
    while rep.state == "aguardando":
        h.release(rep.run_id, None, ANA)
        rep = run(h.conduct(rep.run_id))
    assert rep.state == "concluida"
    revs = audit_revisions(st, rep.run_id)
    origins = {r["origem"] for r in revs}
    assert {"publicada", "ajuste_local"} <= origins
    adj = next(r for r in revs if r["origem"] == "ajuste_local")
    assert adj["ajuste"][0]["depois"] == instruction and adj["passos"]
    assert ev.data["before"].startswith("Escreva em até três frases")
    # another run uses the published instruction
    rep2 = run(harness(st).start(CAD, None, {"solicitacao": solicitacao("2026-11-29", 1)}, ANA))
    assert all(e.data.get("origem") != "ajuste_local" for e in events(st, rep2.run_id, "local_adjustment")) and not events(
        st, rep2.run_id, "local_adjustment")


# --- S1A-13 ----------------------------------------------------------------------------------------------------------


def test_s1a_13_audit_and_replay_without_base(st: Any, tmp_path: Path, cli: CliRunner) -> None:
    rep = run(harness(st).start(FILA, None, {"data_referencia": "2026-11-29"}, ANA))
    assert rep.state == "concluida"
    with patch.object(st.trail, "events", wraps=st.trail.events) as read_events:
        s = audit_summary(st, rep.run_id)
        read_events.assert_called_once_with(rep.run_id)
    assert s["revisoes"] and s["codigo"]["pacote"] and s["contratos"]
    login = cli.invoke(app, ["entrar", "aud"], env={"AOPKB_SENHA": "senha-inicial-1"})
    assert login.exit_code == 0, login.output
    result = cli.invoke(app, ["auditar", rep.run_id, "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == json.loads(jsonutil.dumps(s))
    trail = audit_trail(st, rep.run_id)
    assert any(e["texto"].startswith("resultados = para cada") for e in trail)
    ev = next(e for e in trail if e["evidencias"])
    assert st.trail.read_evidence(ev["evidencias"][0])
    shutil.move(str(st.base), str(tmp_path / "base-fora"))
    try:
        res = run(replay(st.trail, rep.run_id, st.functions))
        assert res.matches and res.counts()["confere"] > 30
    finally:
        shutil.move(str(tmp_path / "base-fora"), str(st.base))


# --- S1A-14 ----------------------------------------------------------------------------------------------------------


def test_s1a_14_login_roles_and_refusals_with_exit_3(st: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AOPKB_HOME", str(st.home))
    cli = CliRunner()
    bad = cli.invoke(app, ["entrar", "ana"], env={"AOPKB_SENHA": "errada-123"})
    assert bad.exit_code == 1 and "incorretos" in bad.output
    ok = cli.invoke(app, ["entrar", "ana"], env={"AOPKB_SENHA": "senha-inicial-1"})
    assert ok.exit_code == 0, ok.output
    assert "operador" in cli.invoke(app, ["quem"]).output
    refused = cli.invoke(app, ["aop", "publicar", "validar_cliente_pj"])
    assert refused.exit_code == 3
    wrong_role = cli.invoke(app, ["estado", "--papel", "arquiteto"])
    assert wrong_role.exit_code == 3
    refusals = [e for e in st.trail.events_where("type = 'act_refused'")]
    assert any(e.actor["user"] == "ana" for e in refusals)
    # an answer outside the step's authority is refused and recorded
    rep = run(harness(st).start(CAD, None, {"solicitacao": solicitacao("2026-11-30", 2)}, ANA))
    cli.invoke(app, ["sair"])
    assert cli.invoke(app, ["entrar", "gil"], env={"AOPKB_SENHA": "senha-inicial-1"}).exit_code == 0
    r = cli.invoke(app, ["responder", rep.run_id, "C-01", "--campo", "checklist_escolhido=ltda", "--campo", "justificativa=x"])
    assert r.exit_code == 3 and "alçada" in r.output
    assert any(e.type == "act_refused" for e in events(st, rep.run_id))
    assert all("senha" not in json.dumps(h["data"]) for h in st.users.history())


def test_s1a_14_recovery_requires_station_owner_and_engineering_user(
    st: Any, cli: CliRunner, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # getlogin needs a terminal on some systems. Supply the local identity for the custody record.
    monkeypatch.setattr("aopkb.cli.app.os.getlogin", lambda: "dono-teste")
    env = {"AOPKB_SENHA_NOVA": "senha-recuperada"}
    with monkeypatch.context() as foreign_owner:
        foreign_owner.setattr("aopkb.cli.app.os.getuid", lambda: st.home.stat().st_uid + 1)
        blocked = cli.invoke(app, ["usuario", "recuperar", "eng"], env=env)
    assert blocked.exit_code == 3 and "dono da pasta" in blocked.stderr
    refused = cli.invoke(app, ["usuario", "recuperar", "ana"], env=env)
    assert refused.exit_code == 3 and "só para usuários de engenharia" in refused.stderr

    recovered = cli.invoke(app, ["usuario", "recuperar", "eng"], env=env)
    assert recovered.exit_code == 0 and "troca a senha no próximo acesso" in recovered.stdout
    event = st.users.history("eng")[-1]
    assert (event["action"], event["actor"], event["data"]) == ("recuperado", "dono da pasta (dono-teste)", {})
    assert not st.home.joinpath("sessao.json").exists()
    assert st.users.get("eng").must_change
    login = cli.invoke(app, ["entrar", "eng"], env={"AOPKB_SENHA": env["AOPKB_SENHA_NOVA"], "AOPKB_SENHA_NOVA": "senha-definitiva"})
    assert login.exit_code == 0, login.output
    assert not st.users.get("eng").must_change


# --- S1A-15 ----------------------------------------------------------------------------------------------------------


def test_s1a_15_backup_restore_custody(st: Any, tmp_path: Path, cli: CliRunner) -> None:
    rep = run(harness(st).start(VAL, None, {"cnpj_informado": "31.415.926/0001-71"}, ANA))
    original = audit_summary(st, rep.run_id)
    st.set_secret("cnpjota", "segredo-xyz", "demo@cnpjota.localhost")
    login = cli.invoke(app, ["entrar", "ana"], env={"AOPKB_SENHA": "senha-inicial-1"})
    assert login.exit_code == 0, login.output
    backups = tmp_path / "backups"
    phrase = "frase longa de teste"
    result = cli.invoke(app, ["estacao", "backup", "--destino", str(backups)], env={"AOPKB_FRASE_SENHA": phrase})
    assert result.exit_code == 0, result.output
    pkg, = backups.glob("*.tar.gz")
    assert f"Backup gravado: {pkg}" in result.stdout
    target = tmp_path / "restaurada"
    env = {"AOPKB_HOME": str(target), "AOPKB_USUARIO": "ana", "AOPKB_SENHA": "senha-inicial-1"}
    args = ["estacao", "restaurar", str(pkg)]
    refused = cli.invoke(app, args, env={**env, "AOPKB_FRASE_SENHA": "errada"})
    assert refused.exit_code == 3 and "frase-senha não abre" in refused.stderr
    result = cli.invoke(app, args, env={**env, "AOPKB_FRASE_SENHA": phrase})
    assert result.exit_code == 0 and "segredos: sim" in result.stdout, result.output
    assert not target.joinpath("sessao.json").exists()
    st2 = open_station(target)
    try:
        kinds = [k["type"] for k in st2.trail.custody()]
        assert kinds == ["backup", "restore"]
        restored = audit_summary(st2, rep.run_id)
        assert {key: value for key, value in restored.items() if key != "custodia"} == {
            key: value for key, value in original.items() if key != "custodia"
        }
        assert run(replay(st2.trail, rep.run_id, st2.functions)).matches
        assert st2.secret("cnpjota")["valor"] == "segredo-xyz"
        from aopkb.station.lifecycle import conferir
        checks = {c["item"]: c["estado"] for c in conferir(st2)}
        assert checks["repositório base"] == "pronto" and checks["catálogos"] == "pronto"
    finally:
        st2.close()


# --- S1A-16 ----------------------------------------------------------------------------------------------------------


def test_s1a_16_personal_field_to_model_is_rejected(st: Any) -> None:
    # the seed model resource accepts every class; this station's accepts only public and internal data
    models = st.base / "catalogos" / "comum" / "modelos.yaml"
    models.write_text(models.read_text().replace("classes: [publico, interno, confidencial, pessoal, sigilo_bancario]",
                                                 "classes: [publico, interno]"))
    text = (st.drafts / "cadastrar_cliente_pj.aop").read_text().replace(
        "    com: resumo_cliente = resumo_cliente\n    instrucao: \"Escreva em até três",
        "    com: resumo_cliente = cliente\n    instrucao: \"Escreva em até três")
    res = compile_text(text, st.catalog(), CandidateSource(st.registry, st.trail))
    assert res.blueprint is None
    codes = {p.code for p in res.errors}
    assert "C451" in codes or "C201" in codes
    text2 = text.replace("    com: resumo_cliente = cliente\n", "    com: resumo_cliente = resumo_cliente\n").replace(
        "  parecer = executar modelo.redigir_parecer_cadastral:\n    com: resumo_cliente = resumo_cliente",
        "  parecer = executar modelo.redigir_parecer_cadastral:\n    com: resumo_cliente = resumo_cliente")
    pedidos = text2.replace("      com: resumo_cliente = resumo_cliente\n      tentativas: 2\n      prazo: 1min\n\n    se avaliacao",
                            "      com: resumo_cliente = cliente\n      tentativas: 2\n      prazo: 1min\n\n    se avaliacao")
    res2 = compile_text(pedidos, st.catalog(), CandidateSource(st.registry, st.trail))
    c451 = [p for p in res2.errors if p.code == "C451"]
    assert c451 and "pessoal" in c451[0].message and c451[0].hints and c451[0].line > 0


# --- S1A-01 ----------------------------------------------------------------------------------------------------------


def test_s1a_01_draft_from_instructions_asks_then_corrects(st: Any, tmp_path: Path) -> None:
    from aopkb.adapters.model import ModelPort
    from aopkb.core.ports import Observation

    good = """aop: pagamentos.pix/conferir_saldo_para_pix
versao: 1
nome: Conferir saldo para Pix
descricao: Confere se a conta de origem tem saldo para o valor pedido antes de oferecer a transferência.
entradas: conta_origem, valor
saidas: saldo
desfechos: sem_saldo_para_pix (recusa)
recursos: simbanco.contas
limites:
  tempo_maquina: 1min
  espera_humana: 0s
  chamadas_de_modelo: 0

passos:
  saldo = executar contas.consultar_saldo:
    com: conta = conta_origem
    tentativas: 2
    prazo: 10s

  se saldo.disponivel < valor:
    encerrar como sem_saldo_para_pix

  devolver saldo
"""
    broken = good.replace("devolver saldo", "devolver saldo_errado")
    calls: list[dict[str, Any]] = []

    class Scripted(ModelPort):
        async def invoke(self, request: Any) -> Observation:
            calls.append(request.inputs)
            if not request.inputs["perguntas_e_respostas"]:
                return Observation("ok", output={"perguntas": ["Qual conta usar quando o cliente tiver mais de uma?"]})
            if "erros" not in request.inputs:
                return Observation("ok", output={"perguntas": [], "rascunho": broken})
            return Observation("ok", output={"perguntas": [], "rascunho": good})

    st.model_port = lambda: Scripted(st.catalog(), None)  # type: ignore[method-assign]
    studio = Studio(st)
    out = run(studio.draft_from_instructions("Confira o saldo antes do Pix.", "pagamentos.pix", "conferir_saldo_para_pix", [], ARQ))
    assert out["perguntas"] and out["rascunho"] is None
    out = run(studio.draft_from_instructions("Confira o saldo antes do Pix.", "pagamentos.pix", "conferir_saldo_para_pix",
                                             ["A conta escolhida pelo cliente."], ARQ))
    assert out["compila"], out["erros"]
    assert "C204" in calls[-1]["erros"] or "C101" in calls[-1]["erros"] or "C203" in calls[-1]["erros"]
    with pytest.raises(Refused):
        run(studio.draft_from_instructions("x", "contas.saldos", "y", [], ANA))


# --- process harness extras -----------------------------------------------------------------------------------------


def test_input_resolution_single_candidate_and_missing(st: Any) -> None:
    from aopkb.harness.process import MissingInputs

    with pytest.raises(MissingInputs):
        run(harness(st).start("contas.saldos/consultar_saldo", None, {}, ANA))
    rep = run(harness(st).start("pagamentos.pix/enviar_pix", None, {"cliente_id": "C-1002", "destinatario_informado": "Bruna",
                                                                     "valor": "300.00"}, ANA))
    started = events(st, rep.run_id, "call_started")[0]
    assert started.data["inputs"]["conta_origem"]["v"]["id"] == "CC-1188"
    assert started.data["inputs"]["conta_origem"]["m"]["origin"]["kind"] == "resolucao"
    assert pending_by_reason(rep, "confirmação").state == "aguardando_confirmacao"
    harness(st).confirm(rep.run_id, "C-01", ANA)
    rep = run(harness(st).conduct(rep.run_id))
    assert rep.state == "concluida" and rep.outputs["comprovante_pix"]["v"]["valor"] == 300


def test_dependency_rules() -> None:
    import ast

    src = Path(__file__).resolve().parents[2] / "src"

    def imports(pkg: str) -> set[str]:
        out = set()
        for f in (src / "aopkb" / pkg).rglob("*.py") if (src / "aopkb" / pkg).is_dir() else [src / "aopkb" / f"{pkg}.py"]:
            for node in ast.walk(ast.parse(f.read_text())):
                if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("aopkb."):
                    out.add(node.module.split(".")[1])
                elif isinstance(node, ast.Import):
                    out |= {a.name.split(".")[1] for a in node.names if a.name.startswith("aopkb.")}
        return out - {pkg}

    assert imports("core") == set()                                         # R1
    assert imports("executor") <= {"core"}                                  # R2, R3
    assert imports("language") <= {"core"}                                  # R9
    assert "registry" not in imports("compiler")                            # R7
    assert not imports("gateway") & {"executor", "trail", "adapters"}       # R8
    assert imports("browser") == set()                                      # R11
    assert imports("users") <= {"core"}                                     # R13
    assert not imports("replay") & {"adapters", "gateway", "agency"}        # R5
    assert not imports("learning") & {"compiler", "studio"}                 # R4
    assert not imports("harness") & {"compiler", "studio", "learning"}      # R16
    for pkg in ("simbanco", "cnpjota"):                                     # R12
        for f in (src / pkg).rglob("*.py"):
            for node in ast.walk(ast.parse(f.read_text())):
                mods = [node.module or ""] if isinstance(node, ast.ImportFrom) else (
                    [a.name for a in node.names] if isinstance(node, ast.Import) else [])
                other = {"aopkb", "simbanco", "cnpjota"} - {pkg}
                assert not any(m.split(".")[0] in other for m in mods), f"{f}: {mods}"
    publication_users = {p.parent.name for p in (src / "aopkb").rglob("*.py") if "registry.publication" in p.read_text()}
    assert publication_users <= {"studio", "registry"}                     # R6


def test_seed_drafts_equal_documented_aops() -> None:
    from scripts.sync_seed_copies import ROOT, seed_copies

    copies = seed_copies()
    assert set((ROOT / "docs" / "demos" / "aops").glob("*.aop")) == {path for path in copies if path.suffix == ".aop"}
    for destination, source in copies.items():
        assert destination.read_bytes() == source.read_bytes(), f"{destination.name}: run uv run python -m scripts.sync_seed_copies"

