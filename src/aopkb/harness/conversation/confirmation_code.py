"""Recognize six-digit confirmation codes as typed digits or spoken groups."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_SMALL = dict(zip(
    ["zero", "um", "dois", "tres", "quatro", "cinco", "seis", "sete", "oito", "nove",
     "dez", "onze", "doze", "treze", "quatorze", "quinze", "dezesseis", "dezessete", "dezoito", "dezenove"],
    range(20), strict=True,
)) | {"uma": 1, "duas": 2, "meia": 6, "catorze": 14}
_TENS = dict(zip(
    ["vinte", "trinta", "quarenta", "cinquenta", "sessenta", "setenta", "oitenta", "noventa"],
    range(20, 100, 10), strict=True,
))
_HUNDREDS = dict(zip(
    ["cento", "duzentos", "trezentos", "quatrocentos", "quinhentos", "seiscentos", "setecentos", "oitocentos", "novecentos"],
    range(100, 1000, 100), strict=True,
))
_BELOW_HUNDRED = _SMALL | _TENS | {
    f"{tens} e {units}": tens_value + units_value
    for tens, tens_value in _TENS.items()
    for units, units_value in _SMALL.items()
    if 1 <= units_value <= 9
}
_SPOKEN = _BELOW_HUNDRED | {"cem": 100} | {word: n for word, n in _HUNDREDS.items() if n != 100} | {
    f"{hundreds} e {rest}": hundreds_value + rest_value
    for hundreds, hundreds_value in _HUNDREDS.items()
    for rest, rest_value in _BELOW_HUNDRED.items()
    if rest_value > 0
}
_NUMBER_WORDS = set(_SMALL) | set(_TENS) | set(_HUNDREDS) | {"cem", "e"}
_CODE_PREFIX = re.compile(r"^(?:o )?(?:meu )?codigo(?: do app)?\b[\s:,-]*")
_SEPARATORS = re.compile(r"[\s.,/;:–—-]+")


@dataclass(frozen=True)
class CodeInput:
    digits: str | None = None  # None when a code was attempted but cannot be read as six digits.


def compact_numeric_transcript(text: str) -> str:
    """Join six recognized digits in a standalone numeric transcript."""
    if re.fullmatch(r"[0-9\s.,-]+", text):
        digits = re.sub(r"\D", "", text)
        if len(digits) == 6:
            return digits
    return text


def code_input(text: str, *, spoken: bool = False) -> CodeInput | None:
    """Return None for unrelated speech. An unreadable code still stays out of general routing."""
    if spoken:
        text = compact_numeric_transcript(text)
    if re.fullmatch(r"\s*\d{6}\s*", text):
        return CodeInput(text.strip())
    if not spoken:
        return None

    plain = "".join(char for char in unicodedata.normalize("NFKD", text.casefold())
                    if not unicodedata.combining(char))
    plain = " ".join(plain.split())
    payload = _CODE_PREFIX.sub("", plain)
    explicitly_code = payload != plain
    payload = re.sub(r"^e\b[\s:,-]*", "", payload).rstrip(".!?")
    compact = _SEPARATORS.sub("", payload)
    if len(compact) > 1 and re.fullmatch(r"[0-9]*[a-z][0-9]*", compact):
        return CodeInput()  # A stray letter in an otherwise numeric capture cannot be guessed.
    words = re.findall(r"[0-9]+|[a-z]+", payload)
    if not explicitly_code and (not words or any(word not in _NUMBER_WORDS and not word.isdigit() for word in words)):
        return None
    if not re.fullmatch(r"[0-9a-z\s.,/;:–—-]+", payload):
        return CodeInput()

    groups = re.findall(r"[0-9]+|[a-z]+(?: e [a-z]+){0,2}", " ".join(_SEPARATORS.split(payload)))
    digits = []
    for group in groups:
        if group.isdigit():
            digits.append(group)
        elif group in _SPOKEN:
            digits.append(str(_SPOKEN[group]))
        else:
            return CodeInput()
    value = "".join(digits)
    return CodeInput(value if len(value) == 6 else None)
