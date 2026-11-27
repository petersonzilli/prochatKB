"""JSON encoding used by the trail: decimals as numbers, read back as Decimal."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any


def _default(o: Any) -> Any:
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() and "." not in str(o) else float(o)
    if isinstance(o, datetime | date):
        return o.isoformat()
    if isinstance(o, set | frozenset | tuple):
        return list(o)
    raise TypeError(f"não serializável: {type(o).__name__}")


def dumps(obj: Any, *, indent: int | None = None) -> str:
    return json.dumps(obj, default=_default, ensure_ascii=False, indent=indent, sort_keys=False)


def loads(text: str) -> Any:
    return json.loads(text, parse_float=Decimal)


def normalized(obj: Any) -> str:
    """Canonical text for comparisons (replay): keys sorted, numbers normalized."""
    def norm(v: Any) -> Any:
        if isinstance(v, dict):
            return {k: norm(x) for k, x in sorted(v.items())}
        if isinstance(v, list | tuple):
            return [norm(x) for x in v]
        if isinstance(v, float | Decimal) and not isinstance(v, bool):
            d = Decimal(str(v)).normalize()
            return str(d)
        if isinstance(v, int) and not isinstance(v, bool):
            return str(v)
        return v
    return json.dumps(norm(obj), ensure_ascii=False, sort_keys=True, default=_default)
