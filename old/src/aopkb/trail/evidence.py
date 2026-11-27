"""Arquivos de evidencia, nomeados pelo hash do conteudo."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from aopkb.core.errors import NotFoundError
from aopkb.core.ids import sha256_hex
from aopkb.core.records import Evidencia


class EvidenceStore:
    """`<pasta>/<2 primeiros caracteres>/<sha256>`. Um arquivo nunca e regravado."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def path(self, sha256: str) -> Path:
        return self.root / sha256[:2] / sha256

    def put(self, content: bytes, *, kind: str, media_type: str, label: str | None = None) -> Evidencia:
        digest = sha256_hex(content)
        target = self.path(digest)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            handle, temp = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")
            try:
                with os.fdopen(handle, "wb") as file:
                    file.write(content)
                os.chmod(temp, 0o444)
                os.replace(temp, target)  # atomico: nunca ha arquivo pela metade
            except BaseException:
                Path(temp).unlink(missing_ok=True)
                raise
        return Evidencia(sha256=digest, kind=kind, media_type=media_type, size=len(content), label=label)

    def read(self, sha256: str) -> bytes:
        target = self.path(sha256)
        if not target.exists():
            raise NotFoundError(f"evidencia nao encontrada: {sha256}")
        content = target.read_bytes()
        if sha256_hex(content) != sha256:
            raise NotFoundError(f"evidencia corrompida: {sha256}")
        return content
