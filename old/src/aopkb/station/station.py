"""A estacao: a pasta `AOPKB_HOME` e as dependencias concretas. So `cli` monta isto (R10)."""

from __future__ import annotations

import functools
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from pydantic import ValidationError

import aopkb
from aopkb.adapters.cua import AGENT_INTEGRATION, CuaAdapter
from aopkb.adapters.gateway_client import GatewayClient
from aopkb.adapters.llm import Llm
from aopkb.adapters.local import builtin
from aopkb.browser import ChromeProcess, Secrets
from aopkb.catalog.loader import load_catalog, validate
from aopkb.core import history
from aopkb.core.errors import AopkbError, BlueprintFormatError, NotFoundError
from aopkb.core.ids import AopRef
from aopkb.core.ports import Clock
from aopkb.core.records import DataMode, Revision
from aopkb.executor import Executor, SystemClock
from aopkb.gateway import server
from aopkb.language import text_of
from aopkb.learning import ProposalStore
from aopkb.registry.base import init_base
from aopkb.registry.git import GitRegistry
from aopkb.replay import ReplayError
from aopkb.studio import Studio
from aopkb.trail import SqliteTrail

from .horario import local


def home_dir() -> Path:
    return Path(os.environ.get("AOPKB_HOME", Path.home() / ".aopkb"))


def seed_dir() -> Path:
    return Path(os.environ.get("AOPKB_SEED", Path(aopkb.__file__).resolve().parents[2] / "seed"))


def initialize(home: Path, seed: Path) -> dict[str, bool]:
    """Cria a pasta da estacao: a base Git e o conjunto controlado."""
    home.mkdir(parents=True, exist_ok=True)
    created = {"base": init_base(home / "base", seed), "controlado": False, "rascunhos": False}
    if not (home / "rascunhos").exists() and (seed / "rascunhos").exists():
        shutil.copytree(seed / "rascunhos", home / "rascunhos")
        created["rascunhos"] = True
    if not (home / "controlado").exists() and (seed / "controlado").exists():
        shutil.copytree(seed / "controlado", home / "controlado")
        created["controlado"] = True
    return created


def replay_run(trail: Any, run_id: str, home: Path) -> Any:
    """O replay de uma execucao, com as funcoes de calculo local da estacao. Nao contata nada (INT-60)."""
    import asyncio

    from aopkb.replay import replay

    functions = builtin()

    def local(name: str) -> Any:
        if name not in functions:
            raise KeyError(name)
        return functions

    contracts = None
    catalog_dir = home / "base" / "catalogos"
    if catalog_dir.exists():  # so para execucoes anteriores ao registro dos contratos na trilha
        try:
            contracts = load_catalog(catalog_dir).contracts
        except AopkbError:
            contracts = None
    try:
        return asyncio.run(replay(trail, run_id, local=local, contracts=contracts))
    except (BlueprintFormatError, ValidationError) as error:
        raise ReplayError(unreadable(trail, run_id, error)) from error


@functools.cache
def code_identity() -> dict[str, Any]:
    """A versao do codigo que grava uma execucao, com os formatos que ele le (D-82).

    O commit vem do repositorio de onde o pacote roda. `modified` diz se havia alteracao nao commitada no codigo.
    """
    from importlib.metadata import PackageNotFoundError, version

    from aopkb.core.blueprint import FORMAT_VERSION
    from aopkb.trail import SCHEMA_VERSION

    source = Path(aopkb.__file__).resolve().parent
    git = ["git", "-C", str(source)]
    commit: str | None = None
    modified: bool | None = None
    try:
        commit = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True, timeout=10).stdout.strip()
        status = subprocess.run([*git, "status", "--porcelain", "--", "."], capture_output=True, text=True, check=True, timeout=10)
        modified = bool(status.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        commit = None
    try:
        package = version("aopkb")
    except PackageNotFoundError:
        package = None
    return {"version": package, "commit": commit, "modified": modified, "formats": {"blueprint": FORMAT_VERSION, "trail": SCHEMA_VERSION}}


def unreadable(trail: Any, run_id: str, error: Exception) -> str:
    """Uma execucao gravada num formato que esta versao nao le: diz com que codigo audita-la, sem ler o formato antigo (D-82)."""
    reason = str(error).splitlines()[0]
    started = next((event for event in trail.events(run_id) if event.type is history.EventType.RUN_STARTED), None)
    code = (started.data.get("code") if started else None) or {}
    text = f"a execucao {run_id} foi gravada num formato que esta versao nao le ({reason})"
    if code.get("commit"):
        text += f". Ela foi gravada pelo codigo do commit {code['commit'][:12]}"
        if code.get("modified"):
            text += ", com alteracoes nao commitadas"
        return text + f". Para audita-la: git worktree add <pasta> {code['commit'][:12]} e rode o comando de la, com a mesma AOPKB_HOME"
    when = local(started.at) if started else "data desconhecida"
    return text + (
        f". Ela e anterior ao registro da versao do codigo na trilha: use o commit do repositorio em vigor em {when}"
        " (veja o LEIA-ME da estacao arquivada, D-81)"
    )


def publication_order(drafts: Path) -> list[str]:
    """Os rascunhos de uma pasta, cada um depois das AOPs que ele chama. So o que esta na pasta conta."""
    from aopkb.language import parse

    def calls(steps: list[dict]) -> set[str]:
        found: set[str] = set()
        for step in steps:
            if step["kind"] == "call":
                found.add(step["aop"].split("/")[1])
            for block in [step.get("body") or [], *(branch["body"] for branch in step.get("branches") or [])]:
                found |= calls(block)
        return found

    needs = {path.stem: calls(parse(path.read_text(encoding="utf-8"))["body"]) for path in sorted(drafts.glob("*.aop"))}
    order: list[str] = []
    while len(order) < len(needs):
        ready = sorted(name for name, called in needs.items() if name not in order and called & set(needs) <= set(order))
        if not ready:
            raise AopkbError("os rascunhos se chamam em ciclo: " + ", ".join(sorted(set(needs) - set(order))))
        order += ready
    return order


class _WithCandidate:
    """Fonte de blueprints que entrega o candidato para a versao dele e o registro para o resto."""

    def __init__(self, source: Any, candidate: Revision) -> None:
        self._source, self._candidate = source, candidate

    def get(self, ref: AopRef) -> Revision:
        if (ref.aop, ref.version) == (self._candidate.aop, self._candidate.version):
            return self._candidate
        return self._source.get(ref)


class Station:
    def __init__(
        self, home: Path | None = None, *, gateway_url: str | None = None, headless: bool | None = None, clock: Clock | None = None
    ) -> None:
        self.home = Path(home or home_dir())
        self.base = self.home / "base"
        self.catalog = validate(load_catalog(self.base / "catalogos"))
        self.trail = SqliteTrail(self.home / "trilha.sqlite", self.home / "evidencias")
        self.registry = GitRegistry(self.base, self.home / "trilha.sqlite", render=text_of)
        self.source = self.registry
        self._clock = clock or SystemClock()
        self.proposals = ProposalStore(self.home / "trilha.sqlite", self._clock)
        self.studio = Studio(self.registry, self.catalog, self.home / "rascunhos", self.proposals)
        self.gateway_url = gateway_url
        if headless is None:
            headless = os.environ.get("AOPKB_CUA_HEADLESS") == "1"
        self.chrome = ChromeProcess(self.home / "perfis" / "cua", headless=headless)
        self.secrets = Secrets(self.home / "segredos.yaml")
        self._local = builtin()
        self._ports: dict[str, Any] = {}
        self.stepper: Any = None
        self.executor = Executor(
            source=self.source,
            trail=self.trail,
            integrations=self.port,
            contracts=self.catalog.contracts,
            clock=self._clock,
            code=code_identity(),
        )

    def observe(self, observer: Any) -> None:
        """Passa a conduzir as execucoes passo a passo, com o observador (D-78)."""
        self.stepper = observer
        self.executor = Executor(
            source=self.source,
            trail=self.trail,
            integrations=self.port,
            contracts=self.catalog.contracts,
            clock=self._clock,
            observer=observer,
            code=code_identity(),
        )

    def candidate_executor(self, candidate: Revision) -> Executor:
        """Um executor que usa o blueprint candidato no lugar da versao dele. Para `aop testar`: nada e publicado."""
        return Executor(
            source=_WithCandidate(self.source, candidate),
            trail=self.trail,
            integrations=self.port,
            contracts=self.catalog.contracts,
            clock=self._clock,
            observer=self.stepper,
            code=code_identity(),
        )

    def recorded_cases(self, aop: str, limit: int = 30) -> list[dict[str, Any]]:
        """As chamadas gravadas de uma AOP, da mais recente: para testar o candidato com um caso real (PL-03).

        Ficam de fora as execucoes de teste e os itens de um `para cada`, que nao recebem as entradas da AOP.
        """
        found: list[dict[str, Any]] = []
        for run in sorted(self.trail.list_runs(), key=lambda item: item.started_at, reverse=True):
            if run.test:
                continue
            for call in self.trail.calls(run.run_id):
                if call.aop == aop and call.item_index is None:
                    found.append(
                        {
                            "caso": f"{run.run_id}/{call.call_id}",
                            "execucao": run.run_id,
                            "chamada": call.call_id,
                            "versao": call.version,
                            "modo": run.data_mode,
                            "em": run.started_at,
                        }
                    )
            if len(found) >= limit:
                break
        return found[:limit]

    def recorded_case(self, caso: str, aop: str) -> tuple[dict[str, Any], DataMode]:
        """As entradas gravadas de uma chamada (`E-0001/C-03`) e o modo da execucao. A chamada precisa ser da AOP."""
        run_id, _, call_id = caso.partition("/")
        run = self.trail.get_run(run_id)
        call = next((item for item in self.trail.calls(run_id) if item.call_id == call_id), None)
        if call is None:
            raise NotFoundError(f"chamada nao encontrada: {caso}")
        if call.aop != aop or call.item_index is not None:
            raise AopkbError(
                f"a chamada {caso} e de {call.aop}, nao de {aop}"
                if call.aop != aop
                else f"a chamada {caso} e um item de um laco e nao recebe as entradas da AOP"
            )
        [started] = self.trail.events(run_id, call_id=call_id, types=[history.EventType.CALL_STARTED])
        return dict(started.data.get("inputs", {})), run.data_mode

    def gateway(self) -> str:
        """O endereco do gateway. O comando o inicia se ele nao estiver no ar."""
        if self.gateway_url is None:
            self.gateway_url = server.url_of(server.start(self.home)["port"])
        return self.gateway_url

    def port(self, name: str) -> Any:
        spec = self.catalog.contracts.integration(name)  # KeyError: fora do catalogo
        if spec.via == "local":
            if name not in self._local:
                raise KeyError(name)
            return self._local
        if spec.via not in self._ports:
            if spec.via == "gateway":
                self._ports[spec.via] = GatewayClient(self.gateway())
            elif spec.via == "cua":
                # A camada de agente so existe se o catalogo da estacao tiver a integracao dela.
                agent = (
                    Llm(self.catalog.contracts, self.catalog.agents) if AGENT_INTEGRATION in self.catalog.contracts.integrations else None
                )
                self._ports[spec.via] = CuaAdapter(
                    self.catalog, self.chrome, controlled_url=self.gateway() + "/controlado", secrets=self.secrets, agent=agent
                )
            else:
                self._ports[spec.via] = Llm(self.catalog.contracts, self.catalog.agents)
        return self._ports[spec.via]

    def close(self) -> None:
        """Fecha as conexoes da trilha, do indice do registro e das propostas. O navegador fica com `release_browser`."""
        self.trail.close()
        self.registry.close()
        self.proposals.close()

    def release_browser(self) -> None:
        """Fecha o navegador, a menos que alguma execucao aguarde o operador na janela."""
        if not self.chrome.is_open():
            return
        for run in self.trail.list_runs():
            events, calls = self.trail.events(run.run_id), self.trail.calls(run.run_id)
            if history.run_status(events, calls) == "aguardando" and any(
                pending.status == "aguardando_assistencia" for pending in history.waiting(events, calls)
            ):
                return
        self.chrome.close()
