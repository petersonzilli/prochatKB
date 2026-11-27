"""Um valor escrito por uma pessoa, lido pelo tipo do campo (D-77). A linha de comando e o painel leem igual (A-11)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import yaml

from aopkb.core.contracts import Contracts

# Tipos lidos como o texto escrito, sem interpretacao: o operador escreve `:`, `{` ou o que precisar (B-05).
TEXT_TYPES = ("Texto", "Cnpj", "Uf", "Data", "DataHora", "Duracao")


def type_of(name: str, *, contracts: Contracts | None = None, types: dict[str, str] | None = None) -> str | None:
    """O tipo de um campo: do contrato de uma integracao (`types`) ou do catalogo de campos."""
    return (types or {}).get(name) or (contracts.fields[name].tipo if contracts and name in contracts.fields else None)


def read_value(name: str, text: str, *, contracts: Contracts | None = None, types: dict[str, str] | None = None) -> Any:
    """Um valor escrito por uma pessoa, lido pelo tipo do campo (D-77). A linha de comando e o painel leem igual.

    Levanta `yaml.YAMLError` quando um valor lido como YAML nao se le."""
    base = (type_of(name, contracts=contracts, types=types) or "").removesuffix("?")
    definition = contracts.types.get(base) if contracts else None
    if base in TEXT_TYPES or (definition is not None and definition.enum):
        return text
    value = yaml.safe_load(text)
    # O YAML le `2024-07-01` como data. Os contratos tratam datas como texto ISO.
    return value.isoformat() if isinstance(value, (date, datetime)) else value
