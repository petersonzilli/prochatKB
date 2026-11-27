"""Strict JSON Schema for answers of command-line agents, built from vocabulary types."""

from __future__ import annotations

from typing import Any

from .types import TypeRef, Vocabulary, parse_type


class _NoSchema(Exception):
    pass


def schema_object(props: dict[str, Any]) -> dict[str, Any]:
    """An object in strict mode: every property listed as required, nothing else allowed."""
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def nullable(schema: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": [schema, {"type": "null"}]}


def _schema(ref: TypeRef, vocab: Vocabulary, seen: frozenset[str]) -> dict[str, Any]:
    inner = _required(ref, vocab, seen)
    return nullable(inner) if ref.optional else inner


def _required(ref: TypeRef, vocab: Vocabulary, seen: frozenset[str]) -> dict[str, Any]:
    basic = {"Texto": {"type": "string"}, "Inteiro": {"type": "integer"}, "Decimal": {"type": "number"},
             "Dinheiro": {"type": "number"}, "Logico": {"type": "boolean"},
             "Data": {"type": "string", "description": "data AAAA-MM-DD"},
             "DataHora": {"type": "string", "description": "data e hora ISO 8601"},
             "Duracao": {"type": "string", "description": "duração como 30s, 5min ou 24h"}}
    if ref.name in basic:
        return dict(basic[ref.name])
    if ref.name == "Lista" and ref.arg is not None:
        return {"type": "array", "items": _schema(ref.arg, vocab, seen)}
    tdef = vocab.types.get(ref.name)
    if tdef is None or ref.name in seen:
        raise _NoSchema(ref.name)  # Qualquer, unknown or recursive types have no strict schema
    if tdef.kind == "texto":
        out: dict[str, Any] = {"type": "string"}
        desc = tdef.significado or (f"formato {tdef.formato}" if tdef.formato else None)
        if desc:
            out["description"] = desc
        return out
    if tdef.kind == "enum":
        return {"type": "string", "enum": list(tdef.values)}
    return schema_object({m: _schema(mref, vocab, seen | {ref.name}) for m, mref in tdef.members.items()})


def strict_schema(fields: dict[str, str], vocab: Vocabulary) -> dict[str, Any] | None:
    """The output schema (field: type) as a strict JSON Schema, or None when a type has none."""
    if not fields:
        return None
    try:
        return schema_object({k: _schema(parse_type(v), vocab, frozenset()) for k, v in fields.items()})
    except (_NoSchema, ValueError):
        return None
