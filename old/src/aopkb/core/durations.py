"""Duracoes no formato do portugues estruturado: `30s`, `5min`, `24h`, `3min10s`."""

from __future__ import annotations

import re
from typing import Annotated

from pydantic import AfterValidator

_DURATION_RE = re.compile(r"^(?:(?P<h>\d+)h)?(?:(?P<min>\d+)min)?(?:(?P<s>\d+)s)?$")


def to_seconds(text: str) -> int:
    match = _DURATION_RE.match(text) if text else None
    if not match:
        raise ValueError(f"duracao invalida: {text!r} (exemplos: 30s, 5min, 24h, 3min10s)")
    return int(match["h"] or 0) * 3600 + int(match["min"] or 0) * 60 + int(match["s"] or 0)


def from_seconds(seconds: int) -> str:
    if seconds < 0:
        raise ValueError("duracao negativa")
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    text = (f"{hours}h" if hours else "") + (f"{minutes}min" if minutes else "") + (f"{secs}s" if secs else "")
    return text or "0s"


def _check(text: str) -> str:
    to_seconds(text)
    return text


# O texto escrito pelo arquiteto e preservado. `to_seconds` da o valor.
Duration = Annotated[str, AfterValidator(_check)]
