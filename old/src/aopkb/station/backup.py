"""Backup, restauracao e conferencia da estacao (D-79, docs/specs/cli.md, "Backup e restauracao").

O backup e um arquivo `.tar.gz` com a trilha, o cadastro de usuarios, as evidencias, a base e os rascunhos, e um manifesto com o hash
de cada arquivo. Os segredos vao cifrados com uma frase-senha. A restauracao so vai para uma estacao vazia,
confere tudo antes de por a estacao no lugar e grava o ato na cadeia de custodia da trilha.
"""

from __future__ import annotations

import base64
import fcntl
import hashlib
import io
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import tarfile
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import aopkb
from aopkb.core import history
from aopkb.core.errors import AopkbError, NotFoundError
from aopkb.core.ids import sha256_hex
from aopkb.core.records import Actor
from aopkb.replay import ReplayError
from aopkb.trail import SCHEMA_VERSION, SqliteTrail
from aopkb.users import UserStore

from .station import replay_run

FORMAT = 2  # formato do pacote: 2 leva o cadastro de usuarios (D-86). Muda junto com o esquema da trilha e de quem le o pacote (sem retrocompatibilidade).
MANIFEST = "manifesto.json"
SEALED_SECRETS = "segredos.cifrados"
USERS = "usuarios.sqlite"
PASSPHRASE_MIN = 10
_COPIED = ("base", "rascunhos", "evidencias")  # alem da trilha. O resto da pasta e refeito ou e da maquina.
_SCRYPT = {"n": 2**15, "r": 8, "p": 1}


class BackupError(AopkbError):
    """O backup ou a restauracao foi recusado. A mensagem diz por que e o que fazer."""


@dataclass(frozen=True)
class Made:
    path: Path
    manifest: dict[str, Any]
    digest: str  # sha256 do manifesto: identifica o backup na cadeia de custodia


@dataclass(frozen=True)
class Restored:
    home: Path
    manifest: dict[str, Any]
    digest: str
    secrets: bool
    waiting: dict[str, list[str]] = field(default_factory=dict)  # execucao -> o que cada chamada aguarda


# --- segredos ----------------------------------------------------------------


def _key(passphrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, dklen=32, maxmem=64 * 1024 * 1024, **_SCRYPT)


def seal(content: bytes, passphrase: str) -> bytes:
    """Cifra com AES-GCM, chave derivada da frase-senha por scrypt. Sem a frase, o conteudo nao se le."""
    if len(passphrase) < PASSPHRASE_MIN:
        raise BackupError(f"a frase-senha precisa de pelo menos {PASSPHRASE_MIN} caracteres")
    salt, nonce = os.urandom(16), os.urandom(12)
    sealed = AESGCM(_key(passphrase, salt)).encrypt(nonce, content, b"aopkb-segredos")
    encode = lambda value: base64.b64encode(value).decode("ascii")  # noqa: E731
    return json.dumps({"kdf": "scrypt", **_SCRYPT, "sal": encode(salt), "nonce": encode(nonce), "cifrado": encode(sealed)}).encode()


def unseal(blob: bytes, passphrase: str) -> bytes:
    data = json.loads(blob)
    salt, nonce, sealed = (base64.b64decode(data[key]) for key in ("sal", "nonce", "cifrado"))
    try:
        return AESGCM(_key(passphrase, salt)).decrypt(nonce, sealed, b"aopkb-segredos")
    except InvalidTag:
        raise BackupError("frase-senha errada: os segredos nao abriram. Nada foi restaurado.") from None


# --- partes comuns -------------------------------------------------------------


def driven_runs(home: Path) -> list[str]:
    """As execucoes que algum comando conduz agora: a trava de conducao esta tomada."""
    folder = home / "conducao"
    found = []
    for lock in sorted(folder.glob("*.lock")) if folder.exists() else []:
        descriptor = os.open(lock, os.O_RDWR)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        except OSError:
            found.append(lock.stem)
        finally:
            os.close(descriptor)
    return found


def _hashes(folder: Path) -> dict[str, str]:
    found = {}
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise BackupError(f"a estacao tem um atalho, que o backup nao leva: {path.relative_to(folder)}")
        if path.is_file():
            found[path.relative_to(folder).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def _bad_evidence(trail: SqliteTrail) -> list[str]:
    """Evidencias registradas na trilha cujo arquivo falta ou nao tem o hash do nome."""
    bad = []
    for digest in trail.evidence_hashes():
        try:
            trail.read_evidence(digest)
        except NotFoundError:
            bad.append(digest)
    return bad


def replay_all(trail: SqliteTrail, home: Path) -> dict[str, dict[str, Any]]:
    """O replay de cada execucao: se confere e em que estado termina. Nao contata nada."""
    results: dict[str, dict[str, Any]] = {}
    for run in trail.list_runs():
        try:
            report = replay_run(trail, run.run_id, home)
            results[run.run_id] = {"confere": report.ok, "estado": report.recorded_status, "divergencias": len(report.divergences)}
        except (ReplayError, AopkbError, ValueError) as error:  # p.ex. revisao ou contratos gravados num formato antigo
            results[run.run_id] = {"confere": False, "estado": None, "erro": str(error)}
    return results


def _counts(db: Path, base: Path) -> dict[str, int]:
    raw = sqlite3.connect(db)
    try:
        tables = {row[0] for row in raw.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        count = lambda table: raw.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] if table in tables else 0  # noqa: E731
        counts = {
            "execucoes": count("runs"),
            "eventos": count("events"),
            "evidencias": count("evidence"),
            "revisoes": count("revisions"),
            "propostas": count("propostas"),
        }
    finally:
        raw.close()
    counts["aops_publicadas"] = len(list((base / "aops").rglob("*.blueprint.yaml"))) if (base / "aops").exists() else 0
    return counts


def _git_fsck(base: Path) -> str | None:
    """None se o repositorio esta integro; senao, o que o Git apontou."""
    if not (base / ".git").exists():
        return "a pasta base/ nao e um repositorio Git"
    result = subprocess.run(["git", "fsck", "--no-progress"], cwd=base, capture_output=True, text=True, check=False)
    return None if result.returncode == 0 else (result.stderr.strip() or result.stdout.strip())


def _head(base: Path) -> str | None:
    result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=base, capture_output=True, text=True, check=False)
    return result.stdout.strip() or None


# --- backup --------------------------------------------------------------------


def create(home: Path, destination: Path, *, actor: Actor, now: datetime, passphrase: str | None) -> Made:
    """Gera o pacote em `destination`. Sem `passphrase`, os segredos ficam fora."""
    home, destination = Path(home), Path(destination)
    if not (home / "trilha.sqlite").exists():
        raise BackupError(f"nao ha estacao em {home}: falta a trilha")
    driven = driven_runs(home)
    if driven:
        raise BackupError(f"um comando conduz agora {', '.join(driven)}. Espere ele terminar ou aguardar, e rode o backup de novo.")
    if destination.resolve().is_relative_to(home.resolve()):
        raise BackupError("o destino do backup nao pode ficar dentro da estacao")
    if not (home / USERS).exists():
        raise BackupError(f"a estacao em {home} nao tem o cadastro de usuarios. Crie o primeiro com aopkb iniciar.")
    secrets = home / "segredos.yaml"
    with_secrets = passphrase is not None and secrets.exists()
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="aopkb-backup-") as temp:
        stage = Path(temp) / "estacao"
        stage.mkdir()
        # A copia da trilha usa a API de backup do SQLite: uma fotografia consistente, mesmo em modo WAL.
        source, target = sqlite3.connect(home / "trilha.sqlite"), sqlite3.connect(stage / "trilha.sqlite")
        with target:
            source.backup(target)
        source.close()
        target.close()
        users = UserStore(home / USERS)
        try:
            users.copy_to(stage / USERS)  # sem as sessoes
        finally:
            users.close()
        for name in _COPIED:
            if (home / name).exists():
                shutil.copytree(home / name, stage / name, ignore=shutil.ignore_patterns(".tmp-*"))
        if with_secrets:
            (stage / SEALED_SECRETS).write_bytes(seal(secrets.read_bytes(), passphrase))  # type: ignore[arg-type]
        trail = SqliteTrail(stage / "trilha.sqlite", stage / "evidencias")
        try:
            bad, replays = _bad_evidence(trail), replay_all(trail, stage)
        finally:
            trail.close()
        raw = sqlite3.connect(stage / "trilha.sqlite")
        raw.execute("PRAGMA journal_mode = DELETE")  # um arquivo so, sem -wal e -shm
        raw.close()
        manifest: dict[str, Any] = {
            "formato": FORMAT,
            "aopkb": aopkb.__version__,
            "esquema_da_trilha": SCHEMA_VERSION,
            "criado_em": now.isoformat(timespec="seconds"),
            "maquina": socket.gethostname(),
            "por": actor.model_dump(),
            "base_commit": _head(stage / "base") if (stage / "base").exists() else None,
            "segredos": with_secrets,
            "contagens": _counts(stage / "trilha.sqlite", stage / "base"),
            "replay": replays,
            "evidencias_com_problema": bad,
            "arquivos": _hashes(stage),
        }
        data = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
        name = f"aopkb-backup-{now:%Y%m%d-%H%M%S}.tar.gz"
        partial = destination / f".{name}.parcial"
        with tarfile.open(partial, "w:gz") as tar:
            info = tarfile.TarInfo(MANIFEST)
            info.size, info.mtime, info.mode = len(data), int(now.timestamp()), 0o600
            tar.addfile(info, io.BytesIO(data))
            for relative in manifest["arquivos"]:
                tar.add(stage / relative, arcname=relative, recursive=False)
        partial.chmod(0o600)  # tem dados pessoais das execucoes ao vivo
        os.replace(partial, destination / name)
    digest = sha256_hex(data)
    trail = SqliteTrail(home / "trilha.sqlite", home / "evidencias")
    try:
        trail.put_custody(
            "backup",
            at=now,
            actor=actor,
            data={"arquivo": name, "manifesto": digest, "segredos": with_secrets, "contagens": manifest["contagens"]},
        )
    finally:
        trail.close()
    return Made(destination / name, manifest, digest)


# --- restauracao ---------------------------------------------------------------


def read_manifest(archive: Path) -> tuple[dict[str, Any], str]:
    try:
        with tarfile.open(archive, "r:gz") as tar:
            member = tar.extractfile(MANIFEST)
            data = member.read() if member else b""
    except (OSError, tarfile.TarError, KeyError) as error:
        raise BackupError(f"{archive} nao e um backup da estacao: {error}") from error
    return json.loads(data), sha256_hex(data)


def restore(
    archive: Path, home: Path, *, authorize: Callable[[Path], Actor], now: datetime, seed: Path, passphrase: Callable[[], str] | None
) -> Restored:
    """Restaura em uma estacao vazia. `passphrase` e pedida so se o backup tiver segredos; None os deixa fora.

    `authorize` recebe a pasta conferida, com o cadastro de usuarios do backup, e devolve quem restaura: um usuario
    do proprio backup, autenticado (D-86). Se ele recusa, nada e restaurado."""
    archive, home = Path(archive), Path(home)
    if home.exists() and any(home.iterdir()):
        raise BackupError(
            f"a pasta {home} ja tem conteudo. A restauracao so vai para uma estacao vazia: aponte AOPKB_HOME para uma pasta nova."
        )
    manifest, digest = read_manifest(archive)
    if (manifest.get("formato"), manifest.get("esquema_da_trilha")) != (FORMAT, SCHEMA_VERSION):
        raise BackupError(
            f"o backup e do formato {manifest.get('formato')} com a trilha no esquema {manifest.get('esquema_da_trilha')}, "
            f"e esta versao le so o formato {FORMAT} com o esquema {SCHEMA_VERSION}. "
            "Converta a estacao com a versao do aopkb que a gerou e faca um backup novo."
        )
    stage = home.parent / f".{home.name}.restaurando"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    try:
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar.getmembers():
                if not (member.isfile() or member.isdir()):
                    raise BackupError(f"o backup tem um item que nao e arquivo comum: {member.name}")
            tar.extractall(stage, filter="data")  # recusa caminhos absolutos e `..`
        (stage / MANIFEST).unlink()
        found, expected = _hashes(stage), manifest["arquivos"]
        missing = sorted(set(expected) - set(found))
        extra = sorted(set(found) - set(expected))
        changed = sorted(path for path in set(expected) & set(found) if expected[path] != found[path])
        if missing or extra or changed:
            parts = [
                f"{label}: {', '.join(paths[:5])}" + (" ..." if len(paths) > 5 else "")
                for label, paths in (("faltam", missing), ("sobram", extra), ("alterados", changed))
                if paths
            ]
            raise BackupError("o backup nao confere com o manifesto. " + "; ".join(parts))
        sealed = stage / SEALED_SECRETS
        with_secrets = False
        if sealed.exists():
            if passphrase is not None:
                content = unseal(sealed.read_bytes(), passphrase())
                target = stage / "segredos.yaml"
                target.touch(mode=0o600)
                target.write_bytes(content)
                with_secrets = True
            sealed.unlink()
        problem = _git_fsck(stage / "base") if (stage / "base").exists() else "o backup nao tem a base"
        if problem:
            raise BackupError(f"o repositorio base/ do backup nao esta integro: {problem}")
        trail = SqliteTrail(stage / "trilha.sqlite", stage / "evidencias")
        try:
            bad = _bad_evidence(trail)
            if bad:
                raise BackupError(f"{len(bad)} evidencias faltam ou nao conferem com o hash: {', '.join(item[:12] for item in bad[:5])}")
            replays = replay_all(trail, stage)
        finally:
            trail.close()
        # So conta como problema o que conferia no backup e deixou de conferir.
        worse = sorted(run for run, before in manifest["replay"].items() if before["confere"] and not replays.get(run, {}).get("confere"))
        if worse:
            raise BackupError(f"o replay conferia no backup e nao confere depois de restaurar: {', '.join(worse)}")
        if not (stage / USERS).exists():
            raise BackupError("o backup nao tem o cadastro de usuarios")
        actor = authorize(stage)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    if home.exists():
        home.rmdir()
    os.replace(stage, home)
    (home / "rascunhos").mkdir(exist_ok=True)
    if not (home / "controlado").exists() and (seed / "controlado").exists():
        shutil.copytree(seed / "controlado", home / "controlado")  # o conjunto controlado e ficticio e vem da semente
    trail = SqliteTrail(home / "trilha.sqlite", home / "evidencias")
    try:
        trail.put_custody(
            "restore",
            at=now,
            actor=actor,
            data={
                "arquivo": archive.name,
                "manifesto": digest,
                "backup_criado_em": manifest["criado_em"],
                "maquina_de_origem": manifest["maquina"],
                "maquina": socket.gethostname(),
                "segredos": with_secrets,
                "conferencia": {
                    "arquivos": len(expected),
                    "evidencias": manifest["contagens"]["evidencias"],
                    "execucoes_refeitas": len(replays),
                    "conferem": sum(1 for item in replays.values() if item["confere"]),
                },
            },
        )
        waiting: dict[str, list[str]] = {}
        for run in trail.list_runs():
            events, calls = trail.events(run.run_id), trail.calls(run.run_id)
            if history.run_status(events, calls) == "aguardando":
                waiting[run.run_id] = [item.status for item in history.waiting(events, calls)]
    finally:
        trail.close()
    return Restored(home, manifest, digest, with_secrets, waiting)


# --- conferencia da maquina ----------------------------------------------------


@dataclass(frozen=True)
class Check:
    ok: bool
    item: str
    detail: str


def readiness(home: Path) -> list[Check]:
    """O que a estacao precisa para operar nesta maquina. So le, e so contata servicos locais."""
    import httpx

    from aopkb.adapters import agents
    from aopkb.browser import ChromeProcess, Secrets
    from aopkb.catalog.loader import load_catalog, problems

    checks: list[Check] = []
    try:
        trail = SqliteTrail(home / "trilha.sqlite", home / "evidencias")
        runs, bad = len(trail.list_runs()), _bad_evidence(trail)
        trail.close()
        checks.append(
            Check(not bad, "trilha", f"{runs} execucoes" + (f", {len(bad)} evidencias com problema" if bad else ", evidencias conferem"))
        )
    except AopkbError as error:
        checks.append(Check(False, "trilha", str(error)))
    problem = _git_fsck(home / "base")
    checks.append(Check(problem is None, "base", problem or "repositorio Git integro"))
    try:
        catalog = load_catalog(home / "base" / "catalogos")
    except AopkbError as error:
        return [*checks, Check(False, "catalogos", str(error))]
    found = problems(catalog)
    checks.append(Check(not found, "catalogos", "; ".join(found) or "consistentes"))
    used = {catalog.agents.padrao} | {
        catalog.agents.agent_for(name) for name, spec in catalog.contracts.integrations.items() if spec.via == "modelo"
    }
    for name in sorted(used):
        installed = name in agents.AGENTS and agents.available(name)
        checks.append(Check(installed, f"agente {name}", "instalado" if installed else "nao encontrado: instale e entre na conta dele"))
    try:
        checks.append(Check(True, "chrome", ChromeProcess.binary()))
    except RuntimeError as error:
        checks.append(Check(False, "chrome", str(error)))
    secrets = Secrets(home / "segredos.yaml")
    for name, resource in sorted(catalog.resources.items()):
        if resource.entrada:
            present = secrets.get(resource.entrada.segredo) is not None
            checks.append(
                Check(
                    present,
                    f"segredo {resource.entrada.segredo}",
                    "presente" if present else f"falta: aopkb segredo definir {resource.entrada.segredo} --conta ... --papel engenharia",
                )
            )
        host = urlparse(resource.ao_vivo or "").hostname or ""
        if host == "localhost" or host.endswith(".localhost") or host == "127.0.0.1":  # nunca contata sites de fora
            try:
                status = httpx.get(resource.ao_vivo or "", timeout=3).status_code  # type: ignore[arg-type]
                checks.append(Check(status < 500, f"recurso {name}", f"{resource.ao_vivo} respondeu {status}"))
            except httpx.HTTPError as error:
                checks.append(Check(False, f"recurso {name}", f"{resource.ao_vivo} nao respondeu ({type(error).__name__})"))
    return checks


# --- backup automatico (PL-07, D-99) ----------------------------------------------

AUTO = "backup_automatico.yaml"  # o destino, o intervalo e quem ligou. Da maquina: nao entra no backup
AUTO_STATE = "backup_automatico.json"  # a ultima tentativa: feito, adiado ou falhou


@dataclass(frozen=True)
class AutoBackup:
    destino: Path
    intervalo_horas: int
    por: Actor


def auto_config(home: Path) -> AutoBackup | None:
    try:
        data = yaml.safe_load((Path(home) / AUTO).read_text(encoding="utf-8"))
    except OSError:
        return None
    return AutoBackup(Path(data["destino"]), int(data["intervalo_horas"]), Actor.model_validate(data["por"]))


def configure_auto(home: Path, destino: Path, intervalo_horas: int, actor: Actor) -> AutoBackup:
    """Liga o backup automatico. O destino fica fora da estacao, de preferencia em outro disco."""
    home, destino = Path(home), Path(destino).expanduser()
    if intervalo_horas < 1:
        raise BackupError("o intervalo e de ao menos 1 hora")
    if destino.resolve().is_relative_to(home.resolve()):
        raise BackupError("o destino do backup nao pode ficar dentro da estacao")
    data = {"destino": str(destino), "intervalo_horas": intervalo_horas, "por": actor.model_dump()}
    (home / AUTO).write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=True), encoding="utf-8")
    return AutoBackup(destino, intervalo_horas, actor)


def disable_auto(home: Path) -> None:
    (Path(home) / AUTO).unlink(missing_ok=True)
    (Path(home) / AUTO_STATE).unlink(missing_ok=True)


def auto_state(home: Path) -> dict[str, Any] | None:
    try:
        return json.loads((Path(home) / AUTO_STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _last_backup(home: Path) -> datetime | None:
    trail = SqliteTrail(home / "trilha.sqlite", home / "evidencias")
    try:
        return next((item.at for item in reversed(trail.custody()) if item.kind == "backup"), None)
    finally:
        trail.close()


def run_auto_if_due(home: Path, now: datetime) -> dict[str, Any] | None:
    """Faz o backup automatico quando o ultimo backup, manual ou automatico, passou do intervalo.

    Sem segredos: nao ha quem digite a frase-senha. Com um comando conduzindo uma execucao, adia para a proxima volta.
    Um backup que nao confere (replay divergente ou evidencia com problema) conta como falha, com o arquivo gerado.
    """
    home = Path(home)
    config = auto_config(home)
    if config is None or not (home / "trilha.sqlite").exists():
        return None
    last = _last_backup(home)
    if last is not None and now - last < timedelta(hours=config.intervalo_horas):
        return None
    state: dict[str, Any] = {"em": now.isoformat(timespec="seconds"), "destino": str(config.destino)}
    if driven_runs(home):
        state.update(resultado="adiado", motivo="um comando conduz uma execucao agora")
    else:
        try:
            made = create(home, config.destino, actor=config.por, now=now, passphrase=None)
        except (AopkbError, OSError) as error:
            state.update(resultado="falhou", motivo=str(error))
        else:
            diverge = [run for run, item in made.manifest["replay"].items() if not item["confere"]]
            bad = made.manifest["evidencias_com_problema"]
            problems = ([f"o replay diverge em {', '.join(diverge)}"] if diverge else []) + (
                [f"{len(bad)} evidencias com problema"] if bad else []
            )
            state.update(
                arquivo=made.path.name, resultado="falhou" if problems else "feito", motivo="; ".join(problems) if problems else None
            )
    (home / AUTO_STATE).write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return state
