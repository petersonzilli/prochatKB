"""Os servicos da estacao que a linha de comando e o painel chamam igual: publicar catalogos, testar integracoes e
agentes, os papeis do backup e o relatorio do piloto (A-03, docs/revisao-engenharia.md)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aopkb.adapters import agents
from aopkb.adapters.llm import parse_json
from aopkb.catalog.loader import load_catalog
from aopkb.core.errors import AopkbError
from aopkb.core.records import ActionRequest, Actor, Observation
from aopkb.learning import Proposal, ProposalStore
from aopkb.registry.base import changed_catalogs, publish_catalog

from .horario import local
from .station import Station

BACKUP_ROLES = ("operador", "engenharia")


CATALOG_OWNERS = {
    "arquiteto": ("campos.yaml", "guardrails.yaml", "dominios.yaml"),
    "engenharia": ("integracoes.yaml", "recursos.yaml", "agentes.yaml", "roteiros/"),
}


class CatalogRefused(AopkbError):
    """O papel nao publica os catalogos que mudaram."""


def publish_catalogs(home: Path, actor: Actor, mensagem: str, propostas: tuple[str, ...] = ()) -> tuple[str | None, list[str], list[str]]:
    """O commit dos catalogos que o papel mantem: o commit (None, se nada mudou), os publicados e os de outro papel.

    A linha de comando e o painel chamam esta rotina depois de validar os catalogos."""
    base = home / "base"
    proposals = ProposalStore(home / "trilha.sqlite") if propostas else None
    if proposals:
        proposals.check_publishable(propostas)  # antes do commit: so proposta aprovada
    changed = changed_catalogs(base)
    mine = [name for name in changed if name.startswith(CATALOG_OWNERS[actor.papel])]
    others = [name for name in changed if name not in mine]
    if not changed:
        return None, [], []
    if not mine:
        raise CatalogRefused(f"o papel `{actor.papel}` nao publica {', '.join(others)}")
    cited = f"\nPropostas: {', '.join(propostas)}" if propostas else ""
    commit = publish_catalog(base, f"{mensagem}\n\nPor: {actor.usuario} ({actor.papel}){cited}", mine)
    if proposals:
        proposals.mark_catalog_published(propostas, files=mine, commit=commit, actor=actor)
    return commit, mine, others


def test_integration(station: Station, actor: Actor, nome: str, inputs: dict, modo: str, instrucao: str | None) -> Observation:
    """Aciona uma integracao fora de uma execucao (J-E3). Nada vai para a trilha. Entradas fora do contrato: ValueError.

    A linha de comando e o painel chamam esta rotina."""
    spec = station.catalog.contracts.integration(nome)
    errors = station.catalog.contracts.check_record(inputs, spec.inputs, nome)
    if errors:
        raise ValueError("; ".join(errors))
    request = ActionRequest(
        integration=nome,
        inputs=inputs,
        run_id="teste",
        call_id="teste",
        actor=actor,
        data_mode=modo,  # type: ignore[arg-type]
        timeout_seconds=300,
        idempotency_key=f"teste/{nome}",
        instruction=instrucao,
        resources_in_scope=frozenset({spec.resource} if spec.resource else ()),
    )
    try:
        return asyncio.run(asyncio.wait_for(station.port(nome).invoke(request), 300))
    finally:
        station.chrome.close()


AGENT_QUESTION = 'Responda so com um objeto JSON, sem texto antes ou depois: {"ok": true, "soma": <o resultado de 2+3>}'


def test_agent(home: Path, nome: str) -> tuple[bool, float, str]:
    """Envia a pergunta fixa ao agente, ao vivo (J-E4): se respondeu como pedido, em quantos segundos, e o que veio."""
    model = load_catalog(home / "base" / "catalogos").agents.modelos.get(nome)
    started = datetime.now(UTC)
    reply = asyncio.run(asyncio.wait_for(agents.ask(nome, AGENT_QUESTION, model=model), timeout=120))
    seconds = (datetime.now(UTC) - started).total_seconds()
    ok = parse_json(reply.text or "") == {"ok": True, "soma": 5}
    return ok, seconds, "" if ok else (reply.reason or (reply.text or "").strip()[:300])


def pilot_report(data: dict[str, Any], proposals: list[Proposal], aop_id: str | None) -> str:
    """O relatorio de indicadores do piloto, em Markdown. So mostra o que a trilha e as propostas registram."""
    manual = data["trabalho_manual_por_execucao_segundos"]
    corrections = data["correcoes_de_encaminhamento"]
    states: dict[str, int] = {}
    for item in proposals:
        states[item.estado] = states.get(item.estado, 0) + 1
    lines = [
        "# Relatório de indicadores do piloto",
        "",
        f"Gerado em {local(datetime.now().astimezone())}, a partir da trilha da estação."
        + (f" Só a AOP `{aop_id}`." if aop_id else "")
        + " As execuções de teste ficam de fora.",
        "",
        "## Resumo",
        "",
        "| Indicador | Valor |",
        "| --- | --- |",
        f"| Execuções consideradas | {data['execucoes']} |",
        f"| Intervenções | {sum(row['quantidade'] for row in data['intervencoes'])} |",
        f"| Trabalho manual, somado | {sum(manual.values()):.0f} s |",
        f"| Perguntas repetidas | {len(data['perguntas_repetidas'])} |",
        f"| Propostas rejeitadas | {len(corrections['propostas_rejeitadas'])} |",
        f"| Decisões contra a regra publicada | {len(corrections['decisoes_contra_regra_publicada'])} |",
        "",
        "## Onde há intervenção",
        "",
    ]
    if data["intervencoes"]:
        lines += ["| AOP | Passo | Linha | Intervenções |", "| --- | --- | --- | --- |"]
        lines += [
            f"| `{row['aop']}.v{row['versao']}` | {row['passo']} | {row['linha']} | {row['quantidade']} |" for row in data["intervencoes"]
        ]
    else:
        lines.append("Nenhuma intervenção registrada.")
    lines += ["", "## Trabalho manual por execução", ""]
    if manual:
        lines += ["| Execução | Espera por resposta |", "| --- | --- |"]
        lines += [f"| {run_id} | {seconds:.0f} s |" for run_id, seconds in manual.items()]
        lines += ["", "O tempo vai da abertura de cada pergunta à resposta aceita. Ele inclui a espera até alguém atender."]
    else:
        lines.append("Nenhuma execução considerada.")
    lines += ["", "## Perguntas repetidas", ""]
    if data["perguntas_repetidas"]:
        lines += ["| Execução | Chamada | Escolha conforme | Valor | Já respondida em |", "| --- | --- | --- | --- | --- |"]
        lines += [
            f"| {row['execucao']} | {row['chamada']} | {row['escolha']} | {row['valor']} | {row['respondida_em']} |"
            for row in data["perguntas_repetidas"]
        ]
    else:
        lines.append("Nenhuma pergunta foi feita de novo para um valor que já tinha resposta.")
    lines += ["", "## Correções de encaminhamento", ""]
    lines.append("Propostas rejeitadas: " + (", ".join(corrections["propostas_rejeitadas"]) or "nenhuma") + ".")
    if corrections["decisoes_contra_regra_publicada"]:
        lines += ["", "| Execução | Chamada | Valor | Escolhido | Regra publicada |", "| --- | --- | --- | --- | --- |"]
        lines += [
            f"| {row['execucao']} | {row['chamada']} | {row['valor']} | {row['escolhido']} | {row['regra_publicada']} |"
            for row in corrections["decisoes_contra_regra_publicada"]
        ]
        lines += ["", "Uma decisão anterior à regra aparece aqui: a comparação usa a versão publicada mais recente."]
    else:
        lines += ["", "Nenhuma decisão de caso contraria a regra publicada mais recente."]
    lines += ["", "## Propostas", ""]
    if proposals:
        lines += ["| Estado | Quantidade |", "| --- | --- |"] + [f"| {state} | {count} |" for state, count in sorted(states.items())]
    else:
        lines.append("Nenhuma proposta registrada.")
    return "\n".join(lines) + "\n"
