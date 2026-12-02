"""Domain ownership and versioned sharing (S2-01)."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
import yaml
from typer.testing import CliRunner

from aopkb.cli.app import app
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
