"""Identifiers of AOPs, versions and references."""

from __future__ import annotations

import re
from dataclasses import dataclass

NAME = r"[a-z_][a-z0-9_]*"
AOP_ID = rf"{NAME}\.{NAME}/{NAME}"
AOP_ID_RE = re.compile(rf"^{AOP_ID}$")
INST_ID_RE = re.compile(r"^inst/[ET]-\d{4,}/(?:ext|plano|diag)-\d+$")
REF_RE = re.compile(rf"^(?P<aop>{AOP_ID})\.v(?P<version>\d+)(?P<plus>\+)?$")
NAME_RE = re.compile(rf"^{NAME}$")


@dataclass(frozen=True)
class AopRef:
    aop: str
    version: int
    compatible: bool = False

    def __str__(self) -> str:
        return f"{self.aop}.v{self.version}{'+' if self.compatible else ''}"

    @property
    def domain(self) -> str:
        return self.aop.split(".", 1)[0]

    @property
    def short(self) -> str:
        return self.aop.split("/", 1)[1]


def parse_ref(text: str) -> AopRef:
    m = REF_RE.match(text.strip())
    if not m:
        raise ValueError(f"referência de AOP fora do formato: {text!r}")
    return AopRef(m["aop"], int(m["version"]), bool(m["plus"]))


def domain_of(aop: str) -> str:
    return aop.split(".", 1)[0]


def subdomain_of(aop: str) -> str:
    return aop.split("/", 1)[0].split(".", 1)[1]


def short_name(aop: str) -> str:
    return aop.rsplit("/", 1)[1]


def is_aop_id(text: str) -> bool:
    return bool(AOP_ID_RE.match(text)) or bool(INST_ID_RE.match(text))
