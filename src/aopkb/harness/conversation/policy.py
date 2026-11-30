"""Conversation policies and approved answers of a channel (catalogs §9, §10), and how values are
written in a dialogue: amounts, dates, records and lists of options. Pure reading and formatting."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from aopkb.core.types import TypeRef, Vocabulary

SECTIONS = ("perguntas", "desambiguacao", "confirmacoes", "resultados", "recuperacao", "renderizacao", "parafrase",
            "conversa_social", "atendimento", "confirmacao_forte", "termos", "progresso", "apresentacao")
RENDER_DEFAULTS = {"perguntas": "literal", "confirmacoes": "modelo_fixo", "respostas": "literal", "resultados": "literal",
                   "social": "literal"}


def _versions(folder: Path, key: str) -> dict[str, list[tuple[int, Path, dict[str, Any]]]]:
    out: dict[str, list[tuple[int, Path, dict[str, Any]]]] = {}
    for path in sorted(folder.glob("**/*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if key not in data:
            continue
        out.setdefault(str(data[key]), []).append((int(data.get("versao", 1)), path, data))
    for v in out.values():
        v.sort(key=lambda x: x[0])
    return out


class Policies:
    """The latest version of each policy of a channel, merged: `<canal>.geral` first, then the others by name."""

    def __init__(self, base: Path, channel: str) -> None:
        self.channel = channel
        own = _versions(base / "politicas_conversa" / channel, "politica")
        parent = _versions(base / "politicas_conversa" / "chat", "politica") if channel == "voz" and own else {}
        self.all = parent | own
        names = sorted(self.all, key=lambda n: (n in own, not n.endswith(".geral"), n))
        self.precedence = list(reversed(names))
        self.used = {n: self.all[n][-1][0] for n in names}
        merged: dict[str, Any] = {k: {} for k in SECTIONS}
        for n in names:
            data = self.all[n][-1][2]
            for k in SECTIONS:
                merged[k].update(data.get(k) or {})
        self.data = merged

    def get(self, section: str, key: str, default: Any = None) -> Any:
        return (self.data.get(section) or {}).get(key, default)

    def mode(self, what: str) -> str:
        return str(self.get("renderizacao", what) or RENDER_DEFAULTS.get(what, "literal"))

    def owner_of(self, section: str, key: str) -> str | None:
        """Which policy (name.vN) supplies a key, for the record of a rendering."""
        for n in self.precedence:
            if key in ((self.all[n][-1][2].get(section)) or {}):
                return f"{n}.v{self.all[n][-1][0]}"
        return None


class Answers:
    """Approved answers (`respostas/`), latest version of each."""

    def __init__(self, base: Path) -> None:
        self.all = _versions(base / "respostas", "resposta")

    def latest(self, answer_id: str) -> dict[str, Any] | None:
        versions = self.all.get(answer_id)
        return dict(versions[-1][2]) if versions else None

    def get(self, answer_id: str, version: int | None = None) -> dict[str, Any] | None:
        found = None
        for v, _, data in self.all.get(answer_id, []):
            if version is None or v == version:
                found = dict(data)
        return found

    def listing(self) -> list[dict[str, Any]]:
        return [dict(v[-1][2], arquivo=str(v[-1][1])) for _, v in sorted(self.all.items())]


# --- writing values ------------------------------------------------------------------------------------

MONTHS = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
          "novembro", "dezembro")


def money(value: Any) -> str:
    d = Decimal(str(value)).quantize(Decimal("0.01"))
    sign = "-" if d < 0 else ""
    whole, cents = f"{abs(d):.2f}".split(".")
    groups = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    return f"{sign}R$ {'.'.join(groups)},{cents}"


def _when(value: Any) -> datetime | date | None:
    if isinstance(value, datetime | date):
        return value
    try:
        text = str(value)
        return datetime.fromisoformat(text) if "T" in text else date.fromisoformat(text)
    except ValueError:
        return None


def label(value: Any, show: list[str] | None = None) -> str:
    """How a record is named in a dialogue: the attributes the policy shows, or its usual name."""
    if isinstance(value, dict):
        if show:
            parts = [_attr(value.get(s)) for s in show if value.get(s) not in (None, "")]
            if parts:
                head, rest = parts[0], parts[1:]
                return head + (f" ({', '.join(rest)})" if rest else "")
        for k in ("apelido", "nome_exibicao", "nome", "rotulo", "id"):
            if value.get(k):
                return str(value[k])
        return ", ".join(f"{k}: {v}" for k, v in value.items())
    return fmt(value, None, None)


def _attr(value: Any) -> str:
    """An attribute shown in an option: ISO dates and times written the Brazilian way."""
    text = str(value)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return fmt(text, None, "data")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T[\d:.+-]+", text):
        return fmt(text, None, "data_hora")
    return fmt(value, None, None)


def options(labels: list[str]) -> str:
    """'A', 'A ou B', 'A, B ou C'."""
    labels = [x for x in labels if x]
    if len(labels) <= 1:
        return labels[0] if labels else ""
    return ", ".join(labels[:-1]) + " ou " + labels[-1]


def enumerate_options(labels: list[str]) -> str:
    return "; ".join(f"{i}) {x}" for i, x in enumerate(labels, 1))


def fmt(value: Any, ref: TypeRef | None, filt: str | None, vocab: Vocabulary | None = None) -> str:
    if value is None:
        return ""
    if filt == "cobrancas" and isinstance(value, list):
        return ". ".join(f"{fmt(item['data'], None, 'data')} — {money(item['valor'])}" for item in value)
    if filt == "mes" and isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}", value):
        return f"{MONTHS[int(value[5:]) - 1]} de {value[:4]}"
    tdef = vocab.types.get(ref.name) if vocab is not None and ref is not None else None
    if tdef is not None and tdef.kind == "enum" and isinstance(value, str):
        return tdef.label(value)
    if filt in ("hora", "data", "data_hora"):
        when = _when(value)
        if isinstance(when, datetime):
            if filt == "hora":
                return when.strftime("%H:%M")
            if filt == "data":
                return when.strftime("%d/%m/%Y")
            return f"{when.strftime('%d/%m/%Y')} às {when.strftime('%H:%M')}"
        if isinstance(when, date):
            return when.strftime("%d/%m/%Y")
    if filt == "moeda" or (ref is not None and ref.name == "Dinheiro"):
        try:
            return money(value)
        except Exception:  # noqa: BLE001 - a value that is not a number is written as it is
            return str(value)
    if ref is not None and ref.name in ("Data", "DataHora"):
        return fmt(value, None, "data" if ref.name == "Data" else "data_hora")
    if isinstance(value, bool):
        return "sim" if value else "não"
    if isinstance(value, dict):
        return label(value)
    if isinstance(value, list):
        item = ref.arg if ref is not None and ref.name == "Lista" else None
        parts = [label(v) if isinstance(v, dict) else fmt(v, item, filt, vocab) for v in value]
        return options(parts).replace(" ou ", " e ")
    if isinstance(value, Decimal | float):
        return f"{Decimal(str(value)):.2f}".replace(".", ",")
    return str(value)


SLOT = re.compile(r"\{([\w.]+)(?:\|(\w+))?\}")
OPTIONAL = re.compile(r"\[([^\[\]]*\{[^\[\]]*)\]")


def slots(template: str) -> list[str]:
    return [m.group(0) for m in SLOT.finditer(template)]


def fill(template: str, resolve: Any, vocab: Vocabulary | None = None, extra: dict[str, str] | None = None) -> str:
    """Fills `{path|filtro}` slots. `resolve(path)` gives the value; the vocabulary gives the type that decides
    how it is written. Unknown slots stay visible, so a broken template is never silent."""
    def rep(m: re.Match[str]) -> str:
        path, filt = m.group(1), m.group(2)
        if extra and path in extra:
            return extra[path]
        try:
            value = resolve(path)
        except KeyError:
            return m.group(0)
        ref = vocab.path_type(path.split(".")) if vocab is not None and path.split(".")[0] in vocab.fields else None
        return fmt(value, ref, filt, vocab)

    def optional(m: re.Match[str]) -> str:   # `[ ... {slot} ...]` appears only when each of its slots has a value
        for s in SLOT.finditer(m.group(1)):
            if extra and s.group(1) in extra:
                continue
            try:
                value = resolve(s.group(1))
            except KeyError:
                return ""
            if value in (None, "", [], {}):
                return ""
            if s.group(2) == "se_positivo" and Decimal(str(value)) <= 0:
                return ""
        return m.group(1)
    return SLOT.sub(rep, OPTIONAL.sub(optional, template))
