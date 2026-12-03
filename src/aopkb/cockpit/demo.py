"""Prepare a fresh, controlled station for the guided boleta case."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
from pathlib import Path

import yaml

from aopkb.core.events import Actor
from aopkb.gateway.controlado import Controlado, cnpj_plain
from aopkb.station.lifecycle import demo
from aopkb.station.station import SEED, Station
from aopkb.studio.studio import Studio

VALIDATOR = "cadastros.comum/validar_cliente_pj"
PRIMARY = "receita.consultar_cnpj"
FALLBACK = "receita.consultar_cnpj_contingencia"


async def configure_case(st: Station, password: str) -> None:
    catalog = st.base / "catalogos/cadastros/integracoes.yaml"
    integrations = yaml.safe_load(catalog.read_text())
    integrations[FALLBACK] = integrations[PRIMARY].copy()
    catalog.write_text(yaml.safe_dump(integrations, allow_unicode=True))

    studio = Studio(st)
    draft = studio.open_version(f"{VALIDATOR}.v1", new_version=True)
    draft.write_text(draft.read_text().replace("limites:\n", f"""alcadas:
  autorizar_contingencia: operador
agencia:
  emergente: permitida
  capacidades: {FALLBACK}
  autorizacao: autorizar_contingencia
  investigacao: tempo_maquina 2min, chamadas_de_modelo 4, acoes 2
limites:
""", 1))
    await studio.publish(draft.stem, Actor("usuario", user="arq", role="arquiteto", domain="cadastros"))

    folder = st.home / "controlado"
    data_file = folder / "dados.yaml"
    data = yaml.safe_load(data_file.read_text())
    cnpjs = {"0457": "31.415.926/0001-71", "0458": "27.182.818/0001-29"}
    for number, name in (("0457", "boleta-cockpit.json"), ("0458", "boleta-cockpit-normal.json")):
        boleta = json.loads((SEED / "demo" / f"boleta_CG-2026-{number}.json").read_text())
        boleta["cnpj_cliente"] = cnpjs[number]
        operation = next(row for row in data["operacoes"] if row["numero"] == boleta["numero_operacao"])
        operation["cnpj_cliente"] = boleta["cnpj_cliente"]
        (folder / name).write_text(json.dumps(boleta, ensure_ascii=False, indent=2))
    data_file.write_text(yaml.safe_dump(data, allow_unicode=True))

    agency_file = folder / "agencia.yaml"
    agency = yaml.safe_load(agency_file.read_text())
    agency["investigacoes"].append({
        "quando": {"integracao": PRIMARY},
        "acoes": [{"acao": "consultar", "alvo": FALLBACK, "hipotese": "H1", "args": {"cnpj": "{cnpj}"}}],
        "conclusao": {
            "hipoteses": [{"descricao": "A consulta de contingência confirmou a ficha.", "evidencias": [1], "confirmada": True}],
            "lacuna": "A consulta primária devolveu um resultado fora do contrato.",
            "conclusivo": True,
        },
    })
    agency["planos"].append({"quando": {"integracao": PRIMARY}, "revisoes": [{"texto": f"""aop: inst/{{run}}/ext-1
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
  ficha = executar {FALLBACK}:
    com: cnpj = cnpj
    pos_condicao: nao ficha.encontrado ou ficha.cnpj == cnpj
    tentativas: 1
    prazo: 45s
  devolver ficha
"""}]})
    agency_file.write_text(yaml.safe_dump(agency, allow_unicode=True))
    Controlado(folder, st.home / "manual").set_switch(f"contrato:{PRIMARY}:{cnpj_plain(cnpjs['0457'])}", True)
    st.users.create("op_trans", ["operador@transacional"], password, by="eng", must_change=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepara uma estação nova para a boleta guiada no Cockpit.")
    parser.add_argument("pasta", type=Path)
    args = parser.parse_args()
    folder = args.pasta.expanduser().resolve()
    pwd = os.environ.get("AOPKB_SENHA_NOVA") or getpass.getpass("Senha da demonstração: ")
    demo(folder, pwd, publish=True)
    st = Station(folder)
    try:
        asyncio.run(configure_case(st, pwd))
    finally:
        st.close()
    print("Estação preparada em", folder)
    print("Usuário da boleta: op_trans")


if __name__ == "__main__":
    main()
