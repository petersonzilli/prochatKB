"""Domain credentials outside Git. The station and gateway use the same format."""

from __future__ import annotations

import fcntl
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

import yaml

from aopkb.core.errors import AopkbError

from .loader import Catalog


class Credentials:
    def __init__(self, path: Path, catalog: Catalog) -> None:
        self.path = path
        self.catalog = catalog

    def legacy_owner(self, name: str) -> str | None:
        owners = {r.domain for r in self.catalog.resources.values() if (r.entrada or {}).get("segredo") == name}
        return next(iter(owners or {"comum"})) if len(owners) <= 1 else None

    def _read(self) -> dict[str, Any]:
        try:
            return yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        except FileNotFoundError:
            return {"versao": 2, "dominios": {}}

    def _scoped(self, data: dict[str, Any]) -> dict[str, Any]:
        if data.get("versao") == 2:
            return data
        scoped: dict = {}
        unresolved = {}
        for name, secret in data.items():
            owner = self.legacy_owner(name)
            if owner is None:
                unresolved[name] = secret
            else:
                scoped.setdefault(owner, {})[name] = secret
        return {"versao": 2, "dominios": scoped, "legado_sem_dominio": unresolved}

    def list(self, domain: str) -> dict[str, dict[str, str]]:
        data = self._read()
        if data.get("versao") != 2:
            with self.path.with_suffix(".lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                current = self._read()
                data = self._scoped(current)
                if current.get("versao") != 2:
                    self._write(data)
        return data["dominios"].get(domain, {})

    def set(self, domain: str, name: str, value: str, account: str | None) -> None:
        with self.path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = self._scoped(self._read())
            data["dominios"].setdefault(domain, {})[name] = {"valor": value, **({"conta": account} if account else {})}
            self._write(data)

    def _write(self, data: dict[str, Any]) -> None:
        with NamedTemporaryFile(dir=self.path.parent, mode="w", encoding="utf-8", delete=False) as stream:
            temporary = Path(stream.name)
            try:
                yaml.safe_dump(data, stream, allow_unicode=True)
                stream.flush()
                os.replace(temporary, self.path)
            finally:
                temporary.unlink(missing_ok=True)

    def owner(self, name: str, domain: str | None) -> str:
        owner = domain or self.legacy_owner(name)
        if owner is None:
            raise AopkbError(f"o segredo {name} pede --dominio")
        return owner
