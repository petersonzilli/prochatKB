"""Backup das contas do CNPJota. O banco de CNPJ nao vai junto: ele e remontado a partir do retrato (docs/specs/cnpjota.md)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path

FORMAT = 1
MANIFEST = "manifesto.json"
ACCOUNTS = "contas.sqlite"


class BackupError(Exception):
    """O backup ou a restauracao foi recusado."""


def create(home: Path, destination: Path, *, now: datetime, snapshot: dict[str, str]) -> Path:
    """Grava as contas e o nome do retrato ingerido. `snapshot` e o `meta` do banco, ou vazio se nao houver banco."""
    source_path = home / ACCOUNTS
    if not source_path.exists():
        raise BackupError(f"nao ha contas em {home}")
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cnpjota-backup-") as temp:
        copy = Path(temp) / ACCOUNTS
        source, target = sqlite3.connect(source_path), sqlite3.connect(copy)
        with target:
            source.backup(target)
        source.close()
        target.close()
        content = copy.read_bytes()
    manifest = {"formato": FORMAT, "criado_em": now.isoformat(timespec="seconds"), "retrato": snapshot.get("retrato"),
                "ufs": snapshot.get("ufs"), "arquivos": {ACCOUNTS: hashlib.sha256(content).hexdigest()}}  # fmt: skip
    data = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    path = destination / f"cnpjota-backup-{now:%Y%m%d-%H%M%S}.tar.gz"
    partial = destination / f".{path.name}.parcial"
    with tarfile.open(partial, "w:gz") as tar:
        for name, payload in ((MANIFEST, data), (ACCOUNTS, content)):
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode = len(payload), int(now.timestamp()), 0o600
            tar.addfile(info, io.BytesIO(payload))
    partial.chmod(0o600)
    os.replace(partial, path)
    return path


def restore(archive: Path, home: Path) -> dict:
    """Restaura as contas numa pasta sem contas. Devolve o manifesto, que diz qual retrato ingerir."""
    if (home / ACCOUNTS).exists():
        raise BackupError(f"{home / ACCOUNTS} ja existe. A restauracao so vai para uma pasta sem contas.")
    try:
        with tarfile.open(archive, "r:gz") as tar:
            files = {member.name: tar.extractfile(member).read() for member in tar.getmembers() if member.isfile()}  # type: ignore[union-attr]
    except (OSError, tarfile.TarError) as error:
        raise BackupError(f"{archive} nao e um backup do CNPJota: {error}") from error
    if set(files) != {MANIFEST, ACCOUNTS}:
        raise BackupError(f"{archive} nao e um backup do CNPJota")
    manifest = json.loads(files[MANIFEST])
    if manifest.get("formato") != FORMAT:
        raise BackupError(f"o backup e do formato {manifest.get('formato')}, e esta versao le so o formato {FORMAT}")
    if hashlib.sha256(files[ACCOUNTS]).hexdigest() != manifest["arquivos"][ACCOUNTS]:
        raise BackupError("as contas do backup nao conferem com o manifesto")
    home.mkdir(parents=True, exist_ok=True)
    target = home / ACCOUNTS
    target.touch(mode=0o600)
    target.write_bytes(files[ACCOUNTS])
    return manifest
