"""Backup and restore with chain of custody (station §4, AUD-10)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import platform
import shutil
import sqlite3
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import aopkb
from aopkb.core.errors import AopkbError, Refused
from aopkb.registry.git import Git
from aopkb.users.store import Users

from .station import SEED, Station

FORMAT = 1
INCLUDE_DIRS = ("evidencias", "base", "skills", "rascunhos")


def _hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _key(passphrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passphrase.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)


def encrypt(data: bytes, passphrase: str) -> bytes:
    salt, nonce = os.urandom(16), os.urandom(12)
    return b"AOPKB1" + salt + nonce + AESGCM(_key(passphrase, salt)).encrypt(nonce, data, None)


def decrypt(blob: bytes, passphrase: str) -> bytes:
    if not blob.startswith(b"AOPKB1"):
        raise AopkbError("arquivo de segredos em formato desconhecido")
    salt, nonce, ct = blob[6:22], blob[22:34], blob[34:]
    try:
        return AESGCM(_key(passphrase, salt)).decrypt(nonce, ct, None)
    except Exception as exc:
        raise Refused("a frase-senha não abre os segredos do backup", "frase_senha") from exc


def backup(st: Station, dest: Path, *, user: str, secrets: bool = True, passphrase: str | None = None) -> Path:
    if any((st.home / "conducao").glob("*.lock")) and any(st.trail.is_conducted(p.stem) for p in (st.home / "conducao").glob("*.lock")):
        raise AopkbError("um comando conduz uma execução agora; tente o backup depois")
    if secrets and st.secrets_file.exists() and not passphrase:
        raise AopkbError("informe a frase-senha dos segredos (AOPKB_FRASE_SENHA) ou use --sem-segredos")
    dest.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    name = f"aopkb-backup-{now.strftime('%Y%m%d-%H%M%S')}.tar.gz"
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "estacao"
        stage.mkdir()
        src = sqlite3.connect(st.home / "trilha.sqlite")
        dst = sqlite3.connect(stage / "trilha.sqlite")
        src.backup(dst)
        dst.close()
        src.close()
        # the package carries its own custody record, so a restored station receives it
        from aopkb.trail.store import Trail
        staged = Trail(stage / "trilha.sqlite")
        staged.add_custody("backup", {"arquivo": name, "segredos": bool(secrets and st.secrets_file.exists()),
                                      "quem": user, "maquina": platform.node()})
        staged.close()
        for extra in ("trilha.sqlite-wal", "trilha.sqlite-shm"):
            (stage / extra).unlink(missing_ok=True)
        users_copy = stage / "usuarios.sqlite"
        src = sqlite3.connect(st.home / "usuarios.sqlite")
        dst = sqlite3.connect(users_copy)
        src.backup(dst)
        src.close()
        dst.execute("DELETE FROM sessions")
        dst.commit()
        dst.close()
        for d in INCLUDE_DIRS:
            if (st.home / d).exists():
                shutil.copytree(st.home / d, stage / d, symlinks=True)
        if secrets and st.secrets_file.exists() and passphrase:
            (stage / "segredos.cifrados").write_bytes(encrypt(st.secrets_file.read_bytes(), passphrase))
        replays = {}
        from aopkb.replay.engine import replay
        for run in st.trail.runs():
            res = asyncio.run(replay(st.trail, run["run_id"], st.functions))
            replays[run["run_id"]] = "confere" if res.matches else "diverge"
        files = {str(p.relative_to(stage)): _hash(p) for p in sorted(stage.rglob("*")) if p.is_file()}
        manifest = {
            "formato": FORMAT, "aopkb": aopkb.__version__, "trilha_schema": st.trail.schema_version(),
            "data": now.isoformat(), "maquina": platform.node(), "quem": user,
            "commits": {"base": Git(st.base).head(), "skills": st.skills.git.head()},
            "contagens": {"execucoes": len(st.trail.runs()), "evidencias": len(list((st.home / "evidencias").rglob("*")))},
            "segredos": "segredos.cifrados" in files, "arquivos": files, "replay": replays,
        }
        (stage / "manifesto.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        out = dest / name
        with tarfile.open(out, "w:gz") as tar:
            tar.add(stage, arcname="estacao")
    mhash = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    st.trail.add_custody("backup", {"arquivo": name, "manifesto": mhash, "segredos": manifest["segredos"],
                                    "contagens": manifest["contagens"], "quem": user, "maquina": platform.node()})
    return out


def restore(archive: Path, home: Path, *, username: str, password: str, secrets: bool = True,
            passphrase: str | None = None) -> dict[str, Any]:
    if home.exists() and any(home.iterdir()):
        raise AopkbError(f"a restauração exige uma estação vazia: {home}")
    side = Path(tempfile.mkdtemp(prefix="aopkb-restauracao-"))
    try:
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(side, filter="data")
        root = side / "estacao"
        manifest = json.loads((root / "manifesto.json").read_text(encoding="utf-8"))
        if manifest.get("formato") != FORMAT:
            raise AopkbError(f"formato de backup {manifest.get('formato')} diferente do atual ({FORMAT})")
        present = {str(p.relative_to(root)): p for p in root.rglob("*") if p.is_file() and p.name != "manifesto.json"}
        if set(present) != set(manifest["arquivos"]):
            extra, missing = set(present) - set(manifest["arquivos"]), set(manifest["arquivos"]) - set(present)
            raise AopkbError(f"o pacote não confere: sobram {sorted(extra)[:3]}, faltam {sorted(missing)[:3]}")
        for rel, h in manifest["arquivos"].items():
            if _hash(present[rel]) != h:
                raise AopkbError(f"arquivo alterado no pacote: {rel}")
        secrets_restored = False
        if secrets and (root / "segredos.cifrados").exists():
            if not passphrase:
                raise AopkbError("informe a frase-senha (AOPKB_FRASE_SENHA) ou use --sem-segredos")
            (root / "segredos.yaml").write_bytes(decrypt((root / "segredos.cifrados").read_bytes(), passphrase))
            os.chmod(root / "segredos.yaml", 0o600)
            secrets_restored = True
        (root / "segredos.cifrados").unlink(missing_ok=True)
        for repo in ("base", "skills"):
            if not Git(root / repo).fsck():
                raise AopkbError(f"git fsck falhou em {repo}")
        st = Station(root)
        if st.trail.schema_version() != manifest["trilha_schema"]:
            raise AopkbError("esquema da trilha diferente do atual")
        for ev in st.trail.select("SELECT sha256 FROM evidence"):
            p = root / "evidencias" / ev["sha256"][:2] / ev["sha256"]
            if not p.exists() or _hash(p) != ev["sha256"]:
                raise AopkbError(f"evidência ausente ou alterada: {ev['sha256']}")
        from aopkb.replay.engine import replay
        for run_id, before in manifest.get("replay", {}).items():
            if before == "confere" and not asyncio.run(replay(st.trail, run_id, st.functions)).matches:
                raise AopkbError(f"a execução {run_id} reproduzia antes e agora diverge")
        users = Users(root / "usuarios.sqlite")
        user = users.authenticate(username, password, allow_must_change=True)
        users.close()
        if not {"operador", "engenharia"} & set(user.grants):
            raise Refused("restaurar exige um usuário do backup com papel de operador ou engenharia na estação inteira", "papel")
        st.close()
        for d in ("sandbox", "perfis/navegador", "cache", "controlado", "manual", "conducao"):
            (root / d).mkdir(parents=True, exist_ok=True)
        for fixture in sorted((SEED / "controlado").glob("*")):
            shutil.copy2(fixture, root / "controlado" / fixture.name)
        (root / "manifesto.json").rename(root / "manifesto-da-restauracao.json")
        home.parent.mkdir(parents=True, exist_ok=True)
        if home.exists():
            home.rmdir()
        shutil.move(str(root), str(home))
        st = Station(home)
        mhash = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        info = {"arquivo": archive.name, "manifesto": mhash, "backup_em": manifest["data"],
                "maquina_backup": manifest["maquina"], "maquina": platform.node(), "segredos": secrets_restored,
                "verificacoes": "hashes, segredos, git fsck, evidências, replay", "quem": username}
        st.trail.add_custody("restore", info)
        st.close()
        return info
    finally:
        shutil.rmtree(side, ignore_errors=True)
