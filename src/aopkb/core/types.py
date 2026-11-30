"""Field types, the vocabulary model, value validation and data classes (catalogs §2)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from .durations import is_duration
from .errors import ContractError

BASIC = ("Texto", "Inteiro", "Decimal", "Dinheiro", "Data", "DataHora", "Duracao", "Logico", "Qualquer")
CLASSES = ("publico", "interno", "confidencial", "pessoal", "sigilo_bancario")
CLASS_RANK = {c: i for i, c in enumerate(CLASSES)}
NORMALIZERS = ("sem_pontuacao", "maiusculas", "aparar")

_TYPE_RE = re.compile(r"^\s*(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?:\[(?P<arg>.+)\])?\s*(?P<opt>\?)?\s*$")


@dataclass(frozen=True)
class TypeRef:
    name: str
    arg: TypeRef | None = None
    optional: bool = False

    def __str__(self) -> str:
        inner = f"[{self.arg}]" if self.arg else ""
        return f"{self.name}{inner}{'?' if self.optional else ''}"

    @property
    def required(self) -> TypeRef:
        return TypeRef(self.name, self.arg, False)

    @property
    def is_list(self) -> bool:
        return self.name == "Lista"


def parse_type(text: str) -> TypeRef:
    m = _TYPE_RE.match(str(text))
    if not m:
        raise ValueError(f"tipo fora do formato: {text!r}")
    arg = parse_type(m["arg"]) if m["arg"] else None
    if m["name"] == "Lista" and arg is None:
        raise ValueError("Lista precisa do tipo dos itens: Lista[T]")
    return TypeRef(m["name"], arg, bool(m["opt"]))


@dataclass
class TypeDef:
    name: str
    kind: str  # texto, enum, registro
    domain: str = "comum"
    formato: str | None = None
    normalizar: list[str] = field(default_factory=list)
    values: list[str] = field(default_factory=list)
    members: dict[str, TypeRef] = field(default_factory=dict)
    shared: bool = False
    classe: str | None = None
    significado: str | None = None
    validade: str | None = None
    rotulos: dict[str, str] = field(default_factory=dict)   # enum value → how the customer reads it

    def label(self, value: str) -> str:
        return self.rotulos.get(value) or value.replace("_", " ")


@dataclass
class Resolution:
    candidatos: str
    unica: str = "usar"  # usar | confirmar


@dataclass
class FieldDef:
    name: str
    tipo: TypeRef
    significado: str
    origem: str
    classe: str
    domain: str = "comum"
    validade: str | None = None
    resolucao: Resolution | None = None
    shared: bool = False
    padrao: Any = None          # the value a run takes when it starts without this input


@dataclass
class Vocabulary:
    types: dict[str, TypeDef] = field(default_factory=dict)
    fields: dict[str, FieldDef] = field(default_factory=dict)

    # -- lookup ------------------------------------------------------------
    def field_type(self, name: str) -> TypeRef:
        return self.fields[name].tipo

    def resolve(self, ref: TypeRef) -> TypeDef | None:
        return self.types.get(ref.name)

    def exists(self, ref: TypeRef) -> bool:
        if ref.name in BASIC:
            return True
        if ref.name == "Lista":
            return ref.arg is not None and self.exists(ref.arg)
        return ref.name in self.types

    def member_type(self, ref: TypeRef, member: str) -> TypeRef | None:
        """Type of `x.member` for a value of type `ref`. Lists expose `ids`-like members of their items? No:
        a list has no members."""
        tdef = self.types.get(ref.name)
        if tdef is None or tdef.kind != "registro":
            if ref.name == "Qualquer":
                return TypeRef("Qualquer")
            return None
        return tdef.members.get(member)

    def path_type(self, parts: list[str] | tuple[str, ...]) -> TypeRef | None:
        if parts[0] not in self.fields:
            return None
        t: TypeRef | None = self.fields[parts[0]].tipo
        for member in parts[1:]:
            if t is None:
                return None
            sub = self.member_type(t.required, member)
            if sub is None:
                return None
            # a member of an optional record is optional too
            t = TypeRef(sub.name, sub.arg, sub.optional or t.optional)
        return t

    def validity_of(self, name: str) -> str | None:
        fdef = self.fields.get(name)
        if fdef is None:
            return None
        if fdef.validade:
            return fdef.validade
        tdef = self.types.get(fdef.tipo.name)
        return tdef.validade if tdef else None

    # -- data classes --------------------------------------------------------
    def type_class(self, ref: TypeRef, _seen: frozenset[str] = frozenset()) -> str | None:
        """Explicit class of a type, or the most restrictive explicit class of its parts."""
        if ref.name == "Lista" and ref.arg is not None:
            return self.type_class(ref.arg, _seen)
        tdef = self.types.get(ref.name)
        if tdef is None or ref.name in _seen:
            return None
        if tdef.classe:
            return tdef.classe
        if tdef.kind == "registro":
            found = [self.type_class(m, _seen | {ref.name}) for m in tdef.members.values()]
            found = [c for c in found if c]
            return most_restrictive(found) if found else None
        return None

    def path_class(self, parts: list[str] | tuple[str, ...]) -> str:
        """Class of what a path sends: the field's declared class; a member whose type declares
        a class explicitly carries that class."""
        fdef = self.fields[parts[0]]
        cls = fdef.classe
        t: TypeRef | None = fdef.tipo
        for member in parts[1:]:
            if t is None:
                break
            sub = self.member_type(t.required, member)
            if sub is None:
                break
            tdef = self.types.get(sub.name if sub.name != "Lista" or sub.arg is None else sub.arg.name)
            if tdef is not None and tdef.classe:
                cls = tdef.classe
            t = sub
        return cls


def most_restrictive(classes: list[str]) -> str:
    return max(classes, key=lambda c: CLASS_RANK.get(c, 0)) if classes else "publico"


# --- validation ------------------------------------------------------------------


def normalize_text(value: str, rules: list[str]) -> str:
    for rule in rules:
        if rule == "sem_pontuacao":
            value = re.sub(r"[^0-9A-Za-z]", "", value)
        elif rule == "maiusculas":
            value = value.upper()
        elif rule == "aparar":
            value = value.strip()
    return value


def validate(value: Any, ref: TypeRef, vocab: Vocabulary, where: str = "valor") -> Any:
    """Returns the value normalized to its type, or raises ContractError.

    Records keep only declared members (minimization). Missing optional members are
    simply absent; a missing mandatory member is an error.
    """
    if value is None:
        if ref.optional:
            return None
        raise ContractError(f"{where}: valor ausente para {ref}")
    name = ref.name
    if name == "Qualquer":
        return value
    if name == "Texto":
        if isinstance(value, str):
            return value
        if isinstance(value, int | float | Decimal) and not isinstance(value, bool):
            return str(value)
        raise ContractError(f"{where}: esperado Texto, veio {type(value).__name__}")
    if name == "Inteiro":
        if isinstance(value, bool):
            raise ContractError(f"{where}: esperado Inteiro, veio lógico")
        if isinstance(value, int):
            return value
        if isinstance(value, Decimal | float) and value == int(value):
            return int(value)
        if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
            return int(value)
        raise ContractError(f"{where}: esperado Inteiro, veio {value!r}")
    if name in ("Decimal", "Dinheiro"):
        if isinstance(value, bool):
            raise ContractError(f"{where}: esperado {name}, veio lógico")
        try:
            if isinstance(value, float):
                return Decimal(str(value))
            if isinstance(value, int | Decimal):
                return Decimal(value)
            if isinstance(value, str):
                return Decimal(value.strip().replace(",", ".") if value.count(",") == 1 and "." not in value else value.strip())
        except InvalidOperation:
            pass
        raise ContractError(f"{where}: esperado {name}, veio {value!r}")
    if name == "Data":
        if isinstance(value, datetime):
            return value.date().isoformat()
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            try:
                date.fromisoformat(value)
                return value
            except ValueError:
                pass
        raise ContractError(f"{where}: esperado Data (AAAA-MM-DD), veio {value!r}")
    if name == "DataHora":
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, str):
            try:
                datetime.fromisoformat(value.replace("Z", "+00:00"))
                return value
            except ValueError:
                pass
        raise ContractError(f"{where}: esperado DataHora (ISO 8601), veio {value!r}")
    if name == "Duracao":
        if isinstance(value, str) and is_duration(value):
            return value
        raise ContractError(f"{where}: esperado Duracao (30s, 5min, 24h), veio {value!r}")
    if name == "Logico":
        if isinstance(value, bool):
            return value
        raise ContractError(f"{where}: esperado lógico, veio {value!r}")
    if name == "Lista":
        if not isinstance(value, list | tuple):
            raise ContractError(f"{where}: esperado lista, veio {type(value).__name__}")
        assert ref.arg is not None
        out = []
        for i, item in enumerate(value):
            if isinstance(item, dict) and set(item) == {"desfecho"}:
                out.append(item)  # an iteration that ended with another outcome
            else:
                out.append(validate(item, ref.arg, vocab, f"{where}[{i}]"))
        return out
    tdef = vocab.types.get(name)
    if tdef is None:
        raise ContractError(f"{where}: tipo desconhecido {name}")
    if tdef.kind == "texto":
        if not isinstance(value, str):
            if isinstance(value, int) and not isinstance(value, bool):
                value = str(value)
            else:
                raise ContractError(f"{where}: esperado {name} (texto), veio {type(value).__name__}")
        norm = normalize_text(value, tdef.normalizar)
        if tdef.formato and not re.fullmatch(tdef.formato, norm):
            raise ContractError(f"{where}: {value!r} não está no formato de {name}")
        return norm
    if tdef.kind == "enum":
        if isinstance(value, str) and value in tdef.values:
            return value
        raise ContractError(f"{where}: {value!r} não é um valor de {name} ({', '.join(tdef.values)})")
    if tdef.kind == "registro":
        if not isinstance(value, dict):
            raise ContractError(f"{where}: esperado registro {name}, veio {type(value).__name__}")
        out_rec: dict[str, Any] = {}
        for member, mref in tdef.members.items():
            if member in value and value[member] is not None:
                out_rec[member] = validate(value[member], mref, vocab, f"{where}.{member}")
            elif not mref.optional:
                raise ContractError(f"{where}: falta o membro obrigatório {member!r} de {name}")
        return out_rec
    raise ContractError(f"{where}: tipo {name} sem regra de validação")


# --- compatibility (compiler §3.3) ------------------------------------------------


def compatible(src: TypeRef, dst: TypeRef, vocab: Vocabulary) -> bool:
    """Whether a value of type `src` fits where `dst` is expected."""
    if dst.name == "Qualquer" or src.name == "Qualquer":
        return True
    if src.name == dst.name and src.name != "Lista":
        return True
    if src.name == "Lista" and dst.name == "Lista":
        assert src.arg and dst.arg
        return compatible(src.arg, dst.arg, vocab)
    if src.name == "Inteiro" and dst.name in ("Decimal", "Dinheiro"):
        return True
    if {src.name, dst.name} == {"Decimal", "Dinheiro"}:
        return True
    sdef, ddef = vocab.types.get(src.name), vocab.types.get(dst.name)
    if sdef and ddef and sdef.kind == "enum" and ddef.kind == "enum":
        return set(sdef.values) <= set(ddef.values)
    if sdef and sdef.kind == "texto" and dst.name == "Texto":
        return True
    return False


def literal_fits(kind: str, value: Any, dst: TypeRef, vocab: Vocabulary) -> bool:
    """Whether a literal of an expression fits a type."""
    if dst.name == "Qualquer":
        return True
    tdef = vocab.types.get(dst.name)
    if kind == "texto":
        if dst.name in ("Texto", "Data", "DataHora", "Duracao"):
            return True
        if tdef and tdef.kind == "texto":
            return not tdef.formato or bool(re.fullmatch(tdef.formato, normalize_text(value, tdef.normalizar)))
        if tdef and tdef.kind == "enum":
            return value in tdef.values
        return False
    if kind == "numero":
        return dst.name in ("Inteiro", "Decimal", "Dinheiro") and (dst.name != "Inteiro" or isinstance(value, int))
    if kind == "logico":
        return dst.name == "Logico"
    if kind == "data":
        return dst.name in ("Data", "DataHora")
    if kind == "datahora":
        return dst.name == "DataHora"
    if kind == "duracao":
        return dst.name == "Duracao"
    if kind == "enum":
        return bool(tdef and tdef.kind == "enum" and value in tdef.values)
    return False
