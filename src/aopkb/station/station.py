"""The station: one installation, all state in AOPKB_HOME, and the wiring of
concrete ports (R10: only `station` builds concrete dependencies)."""

from __future__ import annotations

import os
import stat
import subprocess
from functools import cached_property
from pathlib import Path
from typing import Any

import httpx
import yaml

import aopkb
from aopkb.adapters.browser import BrowserPort, deterministic_proposer
from aopkb.adapters.gateway_client import GatewayClient
from aopkb.adapters.knowledge import KnowledgePort
from aopkb.adapters.local import LocalFunctions
from aopkb.adapters.model import DeterministicModel, ModelPort
from aopkb.adapters.skills import SkillPort
from aopkb.browser import ChromeDriver, HttpPage
from aopkb.catalog.loader import Catalog, load
from aopkb.core.contracts import Contracts
from aopkb.core.ports import ActionRequest, GatePolicy, StepObserver
from aopkb.executor.engine import Executor
from aopkb.registry.index import Registry
from aopkb.skills.repo import SkillsRepo
from aopkb.skills.sandbox import Sandbox
from aopkb.trail.store import Trail
from aopkb.users.store import Users

SEED = Path(__file__).resolve().parents[3] / "seed"


def default_home() -> Path:
    return Path(os.environ.get("AOPKB_HOME") or Path.home() / ".aopkb").expanduser()


class Station:
    def __init__(self, home: Path | str | None = None, *, gateway_transport: httpx.AsyncBaseTransport | None = None,
                 browser: str | None = None, failure_delay: float = 1.0) -> None:
        self.home = Path(home).expanduser() if home else default_home()
        self.gateway_transport = gateway_transport
        self.browser_mode = browser or os.environ.get("AOPKB_NAVEGADOR", "chrome")
        self.failure_delay = failure_delay
        self._catalog: Catalog | None = None
        self._catalog_mtime = 0.0
        self._pages: list[Any] = []

    # -- folders ---------------------------------------------------------------------
    @property
    def base(self) -> Path:
        return self.home / "base"

    @property
    def drafts(self) -> Path:
        return self.home / "rascunhos"

    def initialized(self) -> bool:
        return (self.home / "trilha.sqlite").exists() and (self.base / ".git").exists()

    # -- stores ----------------------------------------------------------------------------
    @cached_property
    def trail(self) -> Trail:
        return Trail(self.home / "trilha.sqlite", self.home / "evidencias", self.home / "conducao")

    @cached_property
    def users(self) -> Users:
        return Users(self.home / "usuarios.sqlite", failure_delay=self.failure_delay)

    @cached_property
    def registry(self) -> Registry:
        return Registry(self.trail, self.base)

    @cached_property
    def skills(self) -> SkillsRepo:
        return SkillsRepo(self.home / "skills")

    @cached_property
    def sandbox(self) -> Sandbox:
        return Sandbox(self.skills, self.home / "sandbox", self.home)

    @cached_property
    def functions(self) -> LocalFunctions:
        return LocalFunctions()

    def close(self) -> None:
        for name in ("trail", "users"):
            if name in self.__dict__:
                getattr(self, name).close()
                del self.__dict__[name]

    # -- catalog -----------------------------------------------------------------------------
    def catalog(self) -> Catalog:
        root = self.base / "catalogos"
        mtime = max((p.stat().st_mtime for p in root.rglob("*.yaml")), default=0.0)
        if self._catalog is None or mtime != self._catalog_mtime:
            self._catalog = load(root)
            self._catalog_mtime = mtime
        return self._catalog

    def contracts(self) -> Contracts:
        return self.catalog().contracts

    # -- secrets ---------------------------------------------------------------------------------
    @property
    def secrets_file(self) -> Path:
        return self.home / "segredos.yaml"

    def secrets(self) -> dict[str, dict[str, Any]]:
        if not self.secrets_file.exists():
            return {}
        return yaml.safe_load(self.secrets_file.read_text(encoding="utf-8")) or {}

    def secret(self, name: str) -> dict[str, Any] | None:
        return self.secrets().get(name)

    def set_secret(self, name: str, value: str, account: str | None = None) -> None:
        data = self.secrets()
        data[name] = {"valor": value, **({"conta": account} if account else {})}
        self.secrets_file.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        os.chmod(self.secrets_file, stat.S_IRUSR | stat.S_IWUSR)

    # -- gateway and ports -----------------------------------------------------------------------------
    def gateway_url(self) -> str:
        if self.gateway_transport is not None:
            return "http://gateway.local"
        from aopkb.gateway.server import ensure
        return ensure(self.home)

    def base_for(self, resource: str, mode: str) -> str:
        res = self.catalog().resources.get(resource)
        if res is None:
            return ""
        addr = res.ao_vivo if mode == "ao_vivo" else res.controlado
        addr = (addr or "").replace("{estacao}", str(self.home))
        if "{controlado}" in addr:
            addr = addr.replace("{controlado}", self.gateway_url() + "/controlado")
        return addr

    async def page_for(self, request: ActionRequest) -> Any:
        if request.data_mode == "controlado" or self.browser_mode == "http":
            client = httpx.AsyncClient(transport=self.gateway_transport, follow_redirects=True, timeout=request.timeout)
            page = HttpPage(client)
            page._station_client = client  # type: ignore[attr-defined]
            return page
        driver = ChromeDriver(self.home / "perfis" / "navegador", self.home / "navegador.json")
        page = await driver.page()
        page._station_driver = driver  # type: ignore[attr-defined]
        return page

    async def release_page(self, page: Any, keep: bool = False) -> None:
        """Closes the action's tab, unless it waits for the operator in the window."""
        client = getattr(page, "_station_client", None)
        if client is not None:
            await client.aclose()
        driver = getattr(page, "_station_driver", None)
        if driver is not None:
            if not keep and hasattr(page, "close"):
                await page.close()
            await driver.close()

    def proposer(self, request: ActionRequest) -> Any:
        async def det(ctx: dict[str, Any]) -> dict[str, Any]:
            return deterministic_proposer(ctx)

        if request.data_mode == "controlado":
            return det
        model = self.model_port()

        async def live(ctx: dict[str, Any]) -> dict[str, Any]:
            spec = self.catalog().integrations["agente.interpretar"]
            req = ActionRequest(integration=spec, inputs={"pagina": ctx}, timeout=60, idempotency_key="navegador",
                                data_mode="ao_vivo", actor=request.actor,
                                objective="Propor uma única ação (clicar, abrir, voltar ou desistir) que leve ao objetivo, "
                                          "só dentro dos domínios permitidos. Nunca digite, envie formulários ou resolva verificações.",
                                output_schema={"acao": "Texto", "alvo": "Texto?", "motivo": "Texto"})
            obs = await model.invoke(req)
            return obs.output or {"acao": "desistir", "motivo": obs.reason or "sem proposta"}

        return live

    def model_port(self) -> ModelPort:
        rules_file = self.home / "controlado" / "modelo.yaml"
        rules = (yaml.safe_load(rules_file.read_text(encoding="utf-8")) or {}).get("regras") if rules_file.exists() else []
        return ModelPort(self.catalog(), lambda n: (self.secret(n) or {}).get("valor") or os.environ.get("ANTHROPIC_API_KEY"),
                         DeterministicModel(rules or []))

    def ports(self) -> dict[str, Any]:
        cat = self.catalog()
        return {
            "gateway": GatewayClient(self.gateway_url, lambda r: r.scope, transport=self.gateway_transport),
            "skill": SkillPort(self.sandbox),
            "navegador": BrowserPort(catalog=cat, page_factory=self.page_for, base_for=self.base_for,
                                     secret=self.secret, proposer=self.proposer, release=self.release_page),
            "modelo": self.model_port(),
            "conhecimento": KnowledgePort(self.base, cat),
        }

    def executor(self, *, source: Any = None, gates: GatePolicy | None = None, observer: StepObserver | None = None,
                 poll_interval: float = 0.5) -> Executor:
        return Executor(trail=self.trail, source=source or self.registry, contracts=self.contracts(), ports=self.ports(),
                        functions=self.functions, gates=gates, observer=observer, poll_interval=poll_interval,
                        code_version=self.code_version())

    def code_version(self) -> dict[str, Any]:
        root = Path(aopkb.__file__).resolve().parents[2]
        commit, dirty = None, None
        if (root / ".git").exists():
            commit = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
            dirty = bool(subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", "src"], capture_output=True,
                                        text=True).stdout.strip())
        return {"pacote": aopkb.__version__, "commit": commit, "alteracoes_locais": dirty,
                "formatos": {"blueprint": 1, "trilha": self.trail.schema_version(), "linguagem": 1}}

    def log(self, message: str) -> None:
        from datetime import UTC, datetime
        with open(self.home / "aopkb.log", "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now(UTC).isoformat()} {message}\n")
