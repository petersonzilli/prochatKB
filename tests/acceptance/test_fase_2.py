"""Domain ownership, sharing, per-execution extensions, access and indicators."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from aopkb.browser import ChromeDriver
from aopkb.cli.app import app
from aopkb.core.events import Event
from aopkb.core.ports import ActionRequest
from aopkb.gateway.common import Reply, fail
from aopkb.gateway.controlado import Controlado
from aopkb.language.printer import print_text
from aopkb.station.station import SEED, Station
from aopkb.studio.studio import Studio

from .conftest import actor, harness, open_station, run

pytestmark = pytest.mark.medium
VALIDATOR = "cadastros.comum/validar_cliente_pj"
BOLETA = "transacional.capital_giro/conferir_boleta"
PASSWORD = "senha-inicial-1"


def test_s2_01_only_owner_publishes_and_only_shared_versions_cross_domains(st: Station, cli: CliRunner) -> None:
    for domain in ("cadastros", "transacional"):
        st.users.create(f"arq_{domain}", [f"arquiteto@{domain}"], PASSWORD, by="eng", must_change=False)
    studio = Studio(st)
    draft = studio.open_version(f"{VALIDATOR}.v1", new_version=True)
    draft.write_text(draft.read_text().replace("compartilhada: sim", "compartilhada: nao"))
    publish = ["aop", "publicar", draft.stem]

    def login(domain: str) -> None:
        result = cli.invoke(app, ["entrar", f"arq_{domain}"], env={"AOPKB_SENHA": PASSWORD})
        assert result.exit_code == 0, result.output

    login("transacional")
    head = st.registry.git.head()
    denied = cli.invoke(app, publish + ["--dominio", "cadastros"])
    assert denied.exit_code == 3 and "papel arquiteto no domínio cadastros" in denied.stderr
    assert st.registry.git.head() == head and st.registry.latest(VALIDATOR) == 1
    refusal = st.trail.select("SELECT actor FROM events WHERE type='act_refused' ORDER BY event_id DESC LIMIT 1")[0]
    assert json.loads(refusal["actor"])["domain"] == "cadastros"

    login("cadastros")
    other_domain = cli.invoke(app, publish + ["--dominio", "transacional"])
    assert other_domain.exit_code == 3 and "o domínio ativo é transacional" in other_domain.stderr
    private = cli.invoke(app, publish)
    assert private.exit_code == 0 and f"Publicada {VALIDATOR}.v2" in private.stdout, private.output
    private_version = st.registry.row(VALIDATOR, 2)
    assert private_version is not None and (private_version["publisher"], private_version["shared"]) == ("arq_cadastros", 0)
    assert st.registry.resolve_compatible(BOLETA, VALIDATOR, 1, 1) == 1
    assert st.registry.resolve_compatible("cadastros.pj/cadastrar_cliente_pj", VALIDATOR, 1, 1) == 2

    consumer = studio.open_version(f"{BOLETA}.v1", new_version=True)
    consumer.write_text(consumer.read_text().replace(f"{VALIDATOR}.v1+", f"{VALIDATOR}.v2"))
    login("transacional")
    denied_call = cli.invoke(app, ["aop", "compilar", consumer.stem])
    assert denied_call.exit_code == 2 and "C106" in denied_call.stderr and "não está compartilhada" in denied_call.stderr

    boleta = json.loads((SEED / "demo" / "boleta_CG-2026-0457.json").read_text())
    boleta["cnpj_cliente"] = "31.415.926/0001-71"
    fixtures = st.home / "controlado" / "dados.yaml"
    data = yaml.safe_load(fixtures.read_text())
    operation = next(op for op in data["operacoes"] if op["numero"] == boleta["numero_operacao"])
    operation["cnpj_cliente"] = boleta["cnpj_cliente"]
    fixtures.write_text(yaml.safe_dump(data, allow_unicode=True))
    normal = run(harness(st).start(BOLETA, 1, {"boleta": boleta}, actor("ana")))
    assert normal.state == "concluida" and normal.outcome == "concluido"
    assert st.trail.call_rows(normal.run_id)[1]["version"] == 1
    forced = run(harness(st).start(BOLETA, 1, {"boleta": boleta}, actor("ana"),
                                  resolutions={f"{BOLETA}.v1>{VALIDATOR}": 2}))
    assert forced.state == "falhou" and "não está compartilhada" in (forced.error or "")
    assert len(st.trail.call_rows(forced.run_id)) == 1

    stored = st.registry.get(VALIDATOR, 2)
    assert stored is not None
    draft.write_text(print_text(replace(stored, version=3, shared=True))[0])
    login("cadastros")
    shared = cli.invoke(app, publish + ["--dominio", "cadastros"])
    assert shared.exit_code == 0 and f"Publicada {VALIDATOR}.v3" in shared.stdout, shared.output
    assert st.registry.resolve_compatible(BOLETA, VALIDATOR, 1, 1) == 3
    result = run(harness(st).start(BOLETA, 1, {"boleta": boleta}, actor("ana")))
    assert result.state == "concluida" and st.trail.call_rows(result.run_id)[1]["version"] == 3
    from aopkb.learning.indicators import compute

    assert compute(st)["uso_compartilhado"] == {
        f"{VALIDATOR}.v1": {"transacional": {"chamadas": 1, "execucoes": 1}},
        f"{VALIDATOR}.v3": {"transacional": {"chamadas": 1, "execucoes": 1}},
    }


def test_existing_architects_keep_configured_domains_only(st: Station) -> None:
    st.users.db.execute("UPDATE users SET roles=? WHERE username='arq'", (json.dumps(["arquiteto"]),))
    migrated = open_station(st.home)
    try:
        user = migrated.users.get("arq")
        assert user is not None and user.roles == ["arquiteto"]
        assert user.grants == [f"arquiteto@{domain}" for domain in sorted(migrated.catalog().domains)]
        assert migrated.users.history("arq")[-1]["data"] == {"de": ["arquiteto"], "para": user.grants}
    finally:
        migrated.close()

    path = st.base / "catalogos" / "comum" / "dominios.yaml"
    catalog = yaml.safe_load(path.read_text())
    catalog["dominios"]["outro"] = {"nome": "Outro", "subdominios": ["comum"]}
    path.write_text(yaml.safe_dump(catalog))
    reopened = open_station(st.home)
    try:
        user = reopened.users.get("arq")
        assert user is not None and not user.has_domain_role("arquiteto", "outro")
        assert [log["action"] for log in reopened.users.history("arq")].count("papeis") == 1
    finally:
        reopened.close()


def test_s2_02_two_boletas_need_separate_local_extensions(st: Station, cli: CliRunner, monkeypatch: pytest.MonkeyPatch) -> None:
    primary = "receita.consultar_cnpj"
    fallback = "receita.consultar_cnpj_contingencia"
    catalog = st.base / "catalogos/cadastros/integracoes.yaml"
    integrations = yaml.safe_load(catalog.read_text())
    integrations[fallback] = integrations[primary]
    catalog.write_text(yaml.safe_dump(integrations, allow_unicode=True))
    studio = Studio(st)
    draft = studio.open_version(f"{VALIDATOR}.v1", new_version=True)
    draft.write_text(draft.read_text().replace("limites:\n", f"""alcadas:
  autorizar_contingencia: operador
agencia:
  emergente: permitida
  capacidades: {fallback}
  autorizacao: autorizar_contingencia
  investigacao: tempo_maquina 2min, chamadas_de_modelo 4, acoes 2
limites:
""", 1))
    run(studio.publish(draft.stem, actor("arq")))
    assert st.registry.resolve_compatible(BOLETA, VALIDATOR, 1, 1) == 2
    for name, grant in (("op_trans", "operador@transacional"), ("op_cad", "operador@cadastros"),
                        ("arq_trans", "arquiteto@transacional"), ("arq_cad", "arquiteto@cadastros")):
        st.users.create(name, [grant], PASSWORD, by="eng", must_change=False)

    data_file = st.home / "controlado/dados.yaml"
    controlled = yaml.safe_load(data_file.read_text())
    boletas = [json.loads((SEED / "demo" / f"boleta_CG-2026-{number}.json").read_text()) for number in ("0457", "0458")]
    for boleta, cnpj in zip(boletas, ("31.415.926/0001-71", "27.182.818/0001-29"), strict=True):
        boleta["cnpj_cliente"] = cnpj
        next(row for row in controlled["operacoes"] if row["numero"] == boleta["numero_operacao"])["cnpj_cliente"] = cnpj
    data_file.write_text(yaml.safe_dump(controlled, allow_unicode=True))
    agency_file = st.home / "controlado/agencia.yaml"
    agency_file.write_text(yaml.safe_dump({
        "investigacoes": [{"quando": {"integracao": primary}, "acoes": [
            {"acao": "consultar", "alvo": fallback, "hipotese": "H1", "args": {"cnpj": "{cnpj}"}},
        ], "conclusao": {"hipoteses": [{"descricao": "A consulta de contingência confirmou a ficha.",
                                        "evidencias": [1], "confirmada": True}],
                         "lacuna": "A consulta primária devolveu um resultado fora do contrato.", "conclusivo": True}}],
        "planos": [{"quando": {"integracao": primary}, "revisoes": [{"texto": f"""aop: inst/{{run}}/ext-1
versao: 1
nome: Consultar a ficha pela contingência
descricao: Obtém a ficha do mesmo CNPJ pela consulta de contingência autorizada.
entradas: cnpj
saidas: ficha
recursos: receita.cnpjota
limites:
  tempo_maquina: 45s
  espera_humana: 0s
  chamadas_de_modelo: 0
passos:
  ficha = executar {fallback}:
    com: cnpj = cnpj
    pos_condicao: nao ficha.encontrado ou ficha.cnpj == cnpj
    tentativas: 1
    prazo: 45s
  devolver ficha
"""}]}],
    }, allow_unicode=True))

    handle = Controlado.handle

    def contingency(self: Controlado, integration: str, resource: str, writes: bool,
                    inputs: dict[str, Any], key: str) -> Reply:
        if integration == primary:
            return fail("contrato", "A consulta primária devolveu uma ficha fora do contrato.")
        if integration == fallback:
            return self.h_receita__consultar_cnpj(inputs, key)
        return handle(self, integration, resource, writes, inputs, key)

    monkeypatch.setattr(Controlado, "handle", contingency)

    def command(*args: str, code: int = 0) -> str:
        result = cli.invoke(app, list(args), env={"AOPKB_SENHA": PASSWORD})
        assert result.exit_code == code, result.output
        return result.output

    proposals = []
    revisions = []
    for i, boleta in enumerate(boletas):
        report = run(harness(st).start(BOLETA, 1, {"boleta": boleta}, actor("op_trans", "operador")))
        events = st.trail.events(report.run_id)
        assert not any(e.type == "extension_applied" for e in events)
        target = next(p.call_id for p in report.pending if p.state == "aguardando_autorizacao")
        command("entrar", "op_cad")
        assert "execução fora do domínio ativo" in command(
            "plano", "autorizar", report.run_id, target, "--justificativa", "Consulta de contingência.", code=3)
        command("entrar", "op_trans")
        assert "concluida" in command("plano", "autorizar", report.run_id, target, "--justificativa",
                                      f"Boleta {boleta['numero']}: ficha do mesmo CNPJ na consulta de contingência.")
        events = st.trail.events(report.run_id)
        grant, = [e for e in events if e.type == "authorization_granted"]
        assert grant.actor and grant.actor["domain"] == "transacional"
        applied, = [e for e in events if e.type == "extension_applied"]
        revisions.append(applied.revision_id)
        assert (diagnosis := applied.data["diagnostico"]) and diagnosis["evidencias"]
        assert st.registry.latest(VALIDATOR) == 2
        if i == 0:
            proposal = command("proposta", "abrir", "--execucao", report.run_id, "--chamada", target)
            pid = proposal.split()[1]
            proposals.append(pid)
            command("proposta", "encaminhar", pid)

    assert len(set(revisions)) == 2
    pid, = proposals
    command("entrar", "arq_trans")
    assert pid not in command("proposta", "listar", "--estado", "em_revisao")
    assert "proposta fora do domínio ativo" in command("proposta", "editar", pid, "--mudanca", "1", code=3)
    assert "proposta fora do domínio ativo" in command("proposta", "devolver", pid, "--pergunta", "Revise a evidência.", code=3)
    decide = ("proposta", "decidir", pid, "--decisao", "aprovada", "--justificativa", "A consulta de contingência é válida.")
    assert "proposta fora do domínio ativo" in command(*decide, code=3)
    command("entrar", "arq_cad")
    assert "curadoria cadastros" in command("proposta", "listar", "--estado", "em_revisao")
    review = json.loads(command("proposta", "ver", pid, "--json"))
    linked = review["evidencias"][0]
    origin_run = review["origens"][0]["execucao"]
    assert st.trail.read_evidence(linked).decode().strip() in command("proposta", "ver", pid, "--evidencia", linked)
    unrelated = next(e.evidence[0] for e in st.trail.events(origin_run) if e.type == "run_started")
    assert "não está vinculada à proposta" in command("proposta", "ver", pid, "--evidencia", unrelated, code=3)
    assert "execução fora do domínio ativo" in command("auditar", origin_run, "--evidencia", linked, code=3)
    command(*decide)
    official = studio.open_version(f"{VALIDATOR}.v2", new_version=True)
    official.write_text(official.read_text().replace(f"executar {primary}:", f"executar {fallback}:"))
    command("aop", "publicar", official.stem, "--proposta", pid)

    command("entrar", "op_trans")
    listing = command("proposta", "listar", "--minhas")
    assert f"{pid} · publicada" in listing and "há aviso" not in listing
    details = command("proposta", "ver", pid)
    assert "aprovada" in details and f"Publicada em {VALIDATOR}.v3" in details
    assert "Aviso para" not in details
    proposal = json.loads(command("proposta", "ver", pid, "--json"))
    assert (proposal["dominio_origem"], proposal["dominio_curadoria"]) == ("transacional", "cadastros")
    assert proposal["evidencias"] and proposal["aop"] == VALIDATOR
    assert "notificacoes" not in proposal
    decision, publication = [event for event in proposal["historico"] if event["type"] in ("decisao", "publicacao")]
    assert decision["data"]["decisao"] == "aprovada" and decision["actor"]["domain"] == "cadastros"
    assert publication["data"]["versao"] == f"{VALIDATOR}.v3"

    official_run = run(harness(st).start(BOLETA, 1, {"boleta": boletas[0]}, actor("op_trans", "operador")))
    assert official_run.state == "concluida" and official_run.outcome == "concluido"
    assert st.trail.call_rows(official_run.run_id)[1]["version"] == 3
    assert not any(e.type == "extension_applied" for e in st.trail.events(official_run.run_id))


def test_s2_03_active_domain_controls_runs_trails_and_evidence(st: Station, cli: CliRunner, tmp_path: Path) -> None:
    st.users.create("dois_dominios", ["operador@transacional", "arquiteto@cadastros"], PASSWORD, by="eng", must_change=False)

    def command(*args: str, code: int = 0) -> str:
        result = cli.invoke(app, list(args), env={"AOPKB_SENHA": PASSWORD})
        assert result.exit_code == code, result.output
        return result.output

    cnpj = "31.415.926/0001-71"
    cadastro = run(harness(st).start(VALIDATOR, 1, {"cnpj_informado": cnpj}, actor("ana")))
    boleta = json.loads((SEED / "demo" / "boleta_CG-2026-0457.json").read_text())
    boleta["cnpj_cliente"] = cnpj
    fixture = st.home / "controlado/dados.yaml"
    data = yaml.safe_load(fixture.read_text())
    next(op for op in data["operacoes"] if op["numero"] == boleta["numero_operacao"])["cnpj_cliente"] = cnpj
    fixture.write_text(yaml.safe_dump(data, allow_unicode=True))
    boleta_file = tmp_path / "boleta.json"
    boleta_file.write_text(json.dumps(boleta))

    command("entrar", "dois_dominios")
    trans = ("--dominio", "transacional")
    cad = ("--dominio", "cadastros")
    result = json.loads(command(*trans, "executar", BOLETA, "--entrada", f"boleta=@{boleta_file}", "--json"))
    trans_run = result["execucao"]
    assert (result["ator"]["role"], result["ator"]["domain"]) == ("operador", "transacional")
    assert result["estado"] == "concluida"
    assert "pede o papel operador" in command(*cad, "executar", VALIDATOR, "--papel", "operador", code=3)
    assert "exige uma concessão no domínio cadastros" in command(*trans, "executar", VALIDATOR, code=3)

    for scope, visible, hidden in ((trans, trans_run, cadastro.run_id), (cad, cadastro.run_id, trans_run)):
        listed = {item["execucao"] for item in json.loads(command(*scope, "execucao", "listar", "--json"))}
        assert visible in listed and hidden not in listed
        assert "execução fora do domínio ativo" in command(*scope, "execucao", "ver", hidden, code=3)
        assert "execução fora do domínio ativo" in command(*scope, "execucao", "pendencias", hidden, code=3)
        assert "execução fora do domínio ativo" in command(*scope, "auditar", hidden, "--trilha", code=3)
        assert "execução fora do domínio ativo" in command(*scope, "replay", hidden, code=3)
        assert visible in command(*scope, "execucao", "ver", visible)

    own = st.trail.put_evidence(b"evidencia visivel em transacional", kind="teste", media_type="text/plain")
    foreign = st.trail.put_evidence(b"evidencia reservada de cadastros", kind="teste", media_type="text/plain")
    st.trail.append(Event("auditoria_teste", run_id=trans_run, evidence=[own.sha256]))
    st.trail.append(Event("auditoria_teste", run_id=cadastro.run_id, evidence=[foreign.sha256]))
    assert "evidencia visivel" in command(*trans, "auditar", trans_run, "--evidencia", own.sha256)
    assert "não está vinculada" in command(*trans, "auditar", trans_run, "--evidencia", foreign.sha256, code=3)
    assert "acesso à estação inteira" in command(*trans, "conversa", "listar", code=3)
    assert "acesso à estação inteira" in command(*trans, "estacao", "backup", "--destino", str(tmp_path / "backup"), code=3)
    st.users.set_roles("dois_dominios", ["operador@transacional", "operador@cadastros"], by="eng")
    assert "escolha o domínio ativo" in command("execucao", "listar", code=1)

    command("entrar", "aud")
    listed = {item["execucao"] for item in json.loads(command("execucao", "listar", "--json"))}
    assert {trans_run, cadastro.run_id} <= listed
    assert "evidencia reservada" in command("auditar", cadastro.run_id, "--evidencia", foreign.sha256)
    assert "confere" in command("replay", trans_run, "--verificar")


def test_s2_04_domain_engineering_owns_credentials_catalogs_and_browser(
    st: Station, cli: CliRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    st.users.create("eng_cad", ["engenharia@cadastros"], PASSWORD, by="eng", must_change=False)
    st.users.create("eng_trans", ["engenharia@transacional"], PASSWORD, by="eng", must_change=False)
    st.users.create("eng_plat", ["engenharia"], PASSWORD, by="eng", must_change=False)
    st.secrets_file.write_text("cnpjota: {conta: legado@example.test, valor: senha-legada}\n", encoding="utf-8")

    def command(*args: str, code: int = 0) -> str:
        result = cli.invoke(app, list(args), env={"AOPKB_SENHA": PASSWORD, "AOPKB_SEGREDO_SENHA": "senha-ficticia"})
        assert result.exit_code == code, result.output
        return result.output

    cad = ("--dominio", "cadastros")
    trans = ("--dominio", "transacional")
    command("entrar", "eng_cad")
    listing = command(*cad, "segredo", "listar")
    assert "legado@example.test" in listing and "senha-legada" not in listing
    assert st.secrets_file.stat().st_mode & 0o777 == 0o600
    assert "acesso à estação inteira" in command("usuario", "desativar", "eng", code=3)
    assert "acesso à estação inteira" in command("modelo", "testar", "modelo", code=3)
    assert "não tem papel" in command(*trans, "navegador", "parar", code=3)
    assert "perfis/cadastros/navegador" in command(*cad, "navegador", "perfil")

    command("entrar", "eng_trans")
    assert not command(*trans, "segredo", "listar").strip()
    assert "engenharia@cadastros" in command("integracao", "testar", "receita.consultar_cnpj", code=3)
    assert "engenharia@cadastros" in command("skill", "testar", "cadastros/validar_cnpj@1", code=3)
    assert "senha-ficticia" not in command(*trans, "segredo", "definir", "cnpjota", "--conta", "trans@example.test")
    assert "perfis/transacional/navegador" in command(*trans, "navegador", "perfil")
    assert st.secret("cnpjota", "cadastros") == {"conta": "legado@example.test", "valor": "senha-legada"}
    assert st.secret("cnpjota", "transacional") == {"conta": "trans@example.test", "valor": "senha-ficticia"}

    common, local = "catalogos/comum/modelos.yaml", "catalogos/cadastros/recursos.yaml"
    for rel in (common, local):
        with (st.base / rel).open("a", encoding="utf-8") as stream:
            stream.write("\n# revisão de engenharia\n")
    command("entrar", "eng_cad")
    command(*cad, "catalogo", "publicar", "--mensagem", "Revisão de Cadastros")
    git = st.registry.git
    assert git.run("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD") == local
    command("entrar", "eng_plat")
    assert "engenharia@cadastros" in command(*cad, "segredo", "listar", code=3)
    assert "engenharia@cadastros" in command(*cad, "navegador", "perfil", code=3)
    assert not command("segredo", "listar").strip()
    command("catalogo", "publicar", "--mensagem", "Revisão da plataforma")
    assert git.run("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD") == common

    async def page(driver: ChromeDriver) -> SimpleNamespace:
        return SimpleNamespace(profile=driver.profile, state_file=driver.state_file)

    monkeypatch.setattr(ChromeDriver, "page", page)
    st.browser_mode = "chrome"
    spec = st.catalog().integrations["receita.emitir_comprovante"]
    req = ActionRequest(integration=spec, inputs={}, timeout=5, idempotency_key="perfil", data_mode="ao_vivo",
                        actor=replace(actor("ana"), domain="transacional"))
    borrowed = run(st.page_for(req))
    own = run(st.page_for(replace(req, integration=replace(spec, domain="transacional"))))
    assert borrowed.profile == st.home / "perfis/cadastros/navegador"
    assert own.profile == st.home / "perfis/transacional/navegador"
    assert own.state_file != borrowed.state_file


def test_s2_05_indicators_attribute_shared_calls_to_the_immediate_caller(st: Station, cli: CliRunner, tmp_path: Path) -> None:
    studio = Studio(st)
    contas = "contas.saldos/checar_cliente"
    transacional = "transacional.capital_giro/checar_boleta"
    studio.draft_path("checar_cliente").write_text(f"""aop: {contas}
versao: 1
nome: Checar cliente em Contas
descricao: Confere o cliente duas vezes para registrar múltiplas chamadas na mesma execução.
compartilhada: sim
entradas: cnpj_informado
saidas: cliente
desfechos: cnpj_invalido (recusa), empresa_inapta (recusa)
recursos: skills.cadastros, receita.cnpjota
limites:
  tempo_maquina: 10min
  espera_humana: 0s
  chamadas_de_modelo: 0

passos:
  cliente = chamar {VALIDATOR}.v1 com cnpj_informado = cnpj_informado
  cliente = chamar {VALIDATOR}.v1 com cnpj_informado = cnpj_informado
  devolver cliente
""")
    run(studio.publish("checar_cliente", actor("arq")))
    studio.draft_path("checar_boleta").write_text(f"""aop: {transacional}
versao: 1
nome: Checar cliente da boleta
descricao: Usa o serviço compartilhado de Contas e também valida diretamente em Cadastros.
entradas: boleta
saidas: cliente
desfechos: cnpj_invalido (recusa), empresa_inapta (recusa)
recursos: skills.cadastros, receita.cnpjota
limites:
  tempo_maquina: 10min
  espera_humana: 0s
  chamadas_de_modelo: 0

passos:
  cliente = chamar {contas}.v1 com cnpj_informado = boleta.cnpj_cliente
  cliente = chamar {VALIDATOR}.v1 com cnpj_informado = boleta.cnpj_cliente
  devolver cliente
""")
    run(studio.publish("checar_boleta", actor("arq")))

    h = harness(st)
    cnpj_input = {"cnpj_informado": "31.415.926/0001-71"}
    boleta = json.loads((SEED / "demo" / "boleta_CG-2026-0457.json").read_text())
    boleta["cnpj_cliente"] = "31.415.926/0001-71"
    boleta_input = {"boleta": boleta}
    for ref, data, test in (
        (contas, cnpj_input, False),
        (transacional, boleta_input, False),
        (transacional, boleta_input, True),
        (VALIDATOR, cnpj_input, False),
    ):
        assert run(h.start(ref, 1, data, actor("ana"), test=test)).state == "concluida"
    st.users.create("op_contas", ["operador@contas"], PASSWORD, by="eng", must_change=False)
    st.users.create("arq_cad", ["arquiteto@cadastros"], PASSWORD, by="eng", must_change=False)

    def command(*args: str) -> str:
        result = cli.invoke(app, list(args), env={"AOPKB_SENHA": PASSWORD})
        assert result.exit_code == 0, result.output
        return result.stdout

    command("entrar", "aud")
    ind = json.loads(command("indicadores", "--json"))
    assert set(ind["por_dominio"]) == {"cadastros", "contas", "transacional"}
    assert ind["por_dominio"]["transacional"]["por_aop"][f"{transacional}.v1"]["execucoes"] == 1
    expected = {
        f"{VALIDATOR}.v1": {"contas": {"chamadas": 4, "execucoes": 2}, "transacional": {"chamadas": 1, "execucoes": 1}},
        f"{contas}.v1": {"transacional": {"chamadas": 1, "execucoes": 1}},
    }
    assert ind["uso_compartilhado"] == expected
    path = tmp_path / "indicadores.md"
    filtered = json.loads(command("indicadores", "--aop", VALIDATOR, "--relatorio", str(path), "--json"))
    assert set(filtered["por_aop"]) == {f"{VALIDATOR}.v1"}
    assert set(filtered["por_dominio"]) == {"cadastros"}
    assert filtered["uso_compartilhado"] == {f"{VALIDATOR}.v1": expected[f"{VALIDATOR}.v1"]}
    report_text = path.read_text(encoding="utf-8")
    assert "## Indicadores por domínio" in report_text
    assert "## Uso de AOPs compartilhadas" in report_text
    assert f"| {VALIDATOR}.v1 | contas | 4 | 2 |" in report_text
    assert f"| {VALIDATOR}.v1 | transacional | 1 | 1 |" in report_text

    command("entrar", "op_contas")
    scoped = json.loads(command("--dominio", "contas", "indicadores", "--json"))
    assert set(scoped["por_dominio"]) == {"contas"}
    assert scoped["uso_compartilhado"] == {
        f"{VALIDATOR}.v1": {"contas": {"chamadas": 2, "execucoes": 1}},
        f"{contas}.v1": {"transacional": {"chamadas": 1, "execucoes": 1}},
    }

    command("entrar", "arq_cad")
    owner_view = json.loads(command("--dominio", "cadastros", "indicadores", "--json"))
    assert set(owner_view["por_dominio"]) == {"cadastros"}
    assert owner_view["uso_compartilhado"] == {f"{VALIDATOR}.v1": expected[f"{VALIDATOR}.v1"]}

    # Calls from inside an extension or foreach iteration resolve to the enclosing AOP's domain.
    from aopkb.learning.indicators import _add_shared_usage

    synthetic_usage: dict[str, dict[str, dict[str, int]]] = {}
    _add_shared_usage(
        synthetic_usage,
        [
            Event("call_started", call_id="C-01", revision_id="r-root", data={"aop": transacional, "version": 1, "parent_call": None}),
            Event("call_started", call_id="C-02", revision_id="r-loop", data={"aop": transacional, "version": 1, "parent_call": "C-01", "item": 0}),
            Event("call_started", call_id="C-03", revision_id="r-ext", data={"aop": "inst/E-0001/ext-1", "version": 1, "parent_call": "C-02", "item": -1, "extension": True}),
            Event("call_started", call_id="C-04", revision_id="r-shared", data={"aop": VALIDATOR, "version": 1, "parent_call": "C-03", "item": None}),
        ],
        None,
        lambda rev: rev == "r-shared",
    )
    assert synthetic_usage == {f"{VALIDATOR}.v1": {"transacional": {"chamadas": 1, "execucoes": 1}}}
