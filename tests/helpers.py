"""Test helpers: seed catalog, compiled seed AOPs, in-memory sources and fake integrations."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from aopkb.catalog.loader import Catalog, load
from aopkb.compiler.compiler import compile_text
from aopkb.core.blueprint import Blueprint, revision_id, to_yaml
from aopkb.core.ports import ActionRequest, Observation, Revision
from aopkb.language.printer import print_text

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "seed"
DEMO_AOPS = ROOT / "docs" / "demos" / "aops"
ORDER = [
    "cadastros.comum.validar_cliente_pj", "cadastros.pj.cadastrar_cliente_pj", "cadastros.pj.processar_fila_cadastro_pj",
    "transacional.capital_giro.conferir_boleta", "pagamentos.pix.identificar_destinatario", "contas.saldos.consultar_saldo",
    "pagamentos.pix.enviar_pix", "pagamentos.pix.agendar_pix", "contas.limites.solicitar_ajuste_limite_noturno",
    "atendimento.duvidas.responder_duvida", "atendimento.roteamento.rotear",
]


def seed_base(tmp: Path) -> Path:
    base = tmp / "base"
    base.mkdir(parents=True, exist_ok=True)
    shutil.copytree(SEED / "catalogos", base / "catalogos", dirs_exist_ok=True)
    shutil.copytree(SEED / "fontes", base / "fontes", dirs_exist_ok=True)
    return base


class MemSource:
    """BlueprintSource for the compiler and RuntimeSource for the executor."""

    def __init__(self) -> None:
        self.bps: dict[tuple[str, int], Blueprint] = {}
        self.revs: dict[str, Revision] = {}
        self.homolog: dict[tuple[str, str], int] = {}

    def add(self, bp: Blueprint) -> Revision:
        self.bps[(bp.aop, bp.version)] = bp
        text, _ = print_text(bp)
        y = to_yaml(bp)
        rev = Revision(revision_id(y), bp, text)
        self.revs[rev.revision_id] = rev
        return rev

    def get(self, aop: str, version: int) -> Blueprint | None:
        return self.bps.get((aop, version))

    def resolve_compatible(self, caller: str, callee: str, min_version: int) -> int | None:
        if (caller, callee) in self.homolog:
            return self.homolog[(caller, callee)]
        vs = [v for (a, v) in self.bps if a == callee and v >= min_version]
        return min(vs) if vs else None

    def revision_for(self, aop: str, version: int) -> Revision:
        bp = self.bps[(aop, version)]
        return self.revs[revision_id(to_yaml(bp))]

    def revision(self, rid: str) -> Revision:
        return self.revs[rid]


def compile_seed(catalog: Catalog, names: list[str] | None = None) -> MemSource:
    src = MemSource()
    for name in names or ORDER:
        text = (DEMO_AOPS / f"{name}.aop").read_text()
        r = compile_text(text, catalog, src, published=list(src.bps.values()))
        assert r.blueprint is not None, f"{name}:\n{r.render()}"
        src.add(r.blueprint)
    return src


class FakePort:
    """An IntegrationPort answering by integration name."""

    def __init__(self, handlers: dict[str, Callable[[ActionRequest], Any]]) -> None:
        self.handlers = handlers
        self.calls: list[ActionRequest] = []

    async def invoke(self, request: ActionRequest) -> Observation:
        self.calls.append(request)
        h = self.handlers.get(request.integration.name)
        if h is None:
            return Observation("falha", reason=f"sem resposta falsa para {request.integration.name}", error_kind="indisponivel")
        out = h(request)
        if isinstance(out, Observation):
            return out
        return Observation("ok", output=out, observed_at="2026-11-30T12:00:00+00:00")


def load_catalog(tmp: Path) -> Catalog:
    return load(seed_base(tmp) / "catalogos")
