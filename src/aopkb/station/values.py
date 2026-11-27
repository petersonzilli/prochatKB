"""Typed value parsing and time display (station §6)."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from aopkb.core.types import BASIC, Vocabulary


def parse_value(field: str, raw: str, vocab: Vocabulary, cwd: Path | None = None) -> Any:
    """Reads a value typed by a person by the field's type: texts and formats literally; numbers,
    logicals, records and lists as YAML; `@arquivo` reads a file."""
    if raw.startswith("@"):
        path = Path(raw[1:]).expanduser()
        if cwd and not path.is_absolute():
            path = cwd / path
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".json":
            return json.loads(text, parse_float=Decimal)
        return yaml.safe_load(text)
    fdef = vocab.fields.get(field)
    t = fdef.tipo if fdef else None
    if t is None:
        return yaml.safe_load(raw)
    name = t.name
    tdef = vocab.types.get(name)
    if name in ("Texto", "Data", "DataHora", "Duracao") or (tdef and tdef.kind in ("texto", "enum")):
        return raw
    if name in ("Decimal", "Dinheiro"):
        return Decimal(raw.replace(",", ".")) if raw.count(",") == 1 and "." not in raw else Decimal(raw)
    if name == "Inteiro":
        return int(raw)
    if name == "Logico":
        return {"sim": True, "verdadeiro": True, "true": True, "nao": False, "falso": False, "false": False}.get(raw.lower(), raw)
    if name not in BASIC or name == "Qualquer":
        return yaml.safe_load(raw)
    return raw


def show_time(iso: str | None) -> str:
    """Time in the computer's zone, with the zone indicated."""
    if not iso:
        return "-"
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
    off = dt.strftime("%z")
    return f"{dt.strftime('%d/%m/%Y %H:%M')} (UTC{off[:3]}:{off[3:]})"


def money(v: Any) -> str:
    try:
        d = Decimal(str(v)).quantize(Decimal("0.01"))
    except Exception:
        return str(v)
    s = f"{d:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"
