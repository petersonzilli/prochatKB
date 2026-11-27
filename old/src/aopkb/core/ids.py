"""Identificadores e hashes."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

_AOP = r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*/[a-z][a-z0-9_]*"
AOP_NAME_RE = re.compile(rf"^{_AOP}$")
AOP_REF_RE = re.compile(rf"^(?P<aop>{_AOP})\.v(?P<version>[1-9][0-9]*)$")
STEP_ID_RE = re.compile(r"^p[1-9][0-9]*(?:\.[1-9][0-9]*)*$")


@dataclass(frozen=True, order=True)
class AopRef:
    """Uma versao de uma AOP: `dominio.subdominio/nome.vN`."""

    aop: str
    version: int

    def __post_init__(self) -> None:
        if not AOP_NAME_RE.match(self.aop):
            raise ValueError(f"identificador de AOP invalido: {self.aop!r}")
        if self.version < 1:
            raise ValueError(f"versao invalida: {self.version!r}")

    @classmethod
    def parse(cls, text: str) -> AopRef:
        match = AOP_REF_RE.match(text)
        if not match:
            raise ValueError(f"esperado `dominio.subdominio/nome.vN`, recebido {text!r}")
        return cls(match["aop"], int(match["version"]))

    @property
    def domain(self) -> str:
        return self.aop.split("/", 1)[0]

    @property
    def name(self) -> str:
        return self.aop.split("/", 1)[1]

    def __str__(self) -> str:
        return f"{self.aop}.v{self.version}"


def sha256_hex(content: bytes | str) -> str:
    if isinstance(content, str):
        content = content.encode("utf-8")
    return hashlib.sha256(content).hexdigest()
