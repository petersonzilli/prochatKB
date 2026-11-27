"""Horarios nas saidas: no fuso do computador, com o fuso indicado (INT-63). A trilha grava em UTC."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any


def _local(at: datetime | str) -> datetime:
    value = datetime.fromisoformat(at) if isinstance(at, str) else at
    return value.astimezone()


def zone(at: datetime | str | None = None) -> str:
    """O fuso do computador, como `UTC-03:00`."""
    offset = _local(at or datetime.now().astimezone()).strftime("%z")
    return f"UTC{offset[:3]}:{offset[3:]}"


def local(at: datetime | str, fmt: str = "%d/%m/%Y %H:%M") -> str:
    """O horario no fuso do computador, com o fuso: `17/11/2026 13:55 (UTC-03:00)`."""
    return f"{_local(at):{fmt}} ({zone(at)})"


def local_iso(at: datetime | str) -> str:
    """O horario em ISO 8601 no fuso do computador, com o deslocamento: `2026-11-17T13:55:02-03:00`."""
    return _local(at).isoformat(timespec="seconds")


_ISO_INSTANT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$")


def localize(value: Any) -> Any:
    """Uma saida em JSON com cada instante no fuso do computador. Datas sem horario e instantes sem fuso ficam como estao."""
    if isinstance(value, datetime) and value.tzinfo is not None:
        return local_iso(value)
    if isinstance(value, str) and _ISO_INSTANT.match(value):
        return local_iso(value)
    if isinstance(value, dict):
        return {key: localize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [localize(item) for item in value]
    return value
