"""Durations as written by architects: `30s`, `5min`, `24h`, `3min10s`, `2d`."""

from __future__ import annotations

import re

_PART = re.compile(r"(\d+)(d|h|min|s)")
_FULL = re.compile(r"^(?:\d+(?:d|h|min|s))+$")
_UNIT = {"d": 86400, "h": 3600, "min": 60, "s": 1}


def is_duration(text: str) -> bool:
    return bool(_FULL.match(text.strip()))


def to_seconds(text: str) -> int:
    text = text.strip()
    if not _FULL.match(text):
        raise ValueError(f"duração fora do formato: {text!r} (use 30s, 5min, 24h, 3min10s)")
    return sum(int(n) * _UNIT[u] for n, u in _PART.findall(text))


def fmt(seconds: float) -> str:
    """Canonical text of a computed duration."""
    s = int(round(seconds))
    if s == 0:
        return "0s"
    out = []
    for unit, size in (("d", 86400), ("h", 3600), ("min", 60), ("s", 1)):
        if s >= size:
            out.append(f"{s // size}{unit}")
            s %= size
    return "".join(out)
