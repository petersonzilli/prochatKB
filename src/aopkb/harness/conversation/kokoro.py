"""Local Brazilian Portuguese synthesis with Kokoro on Apple Silicon."""
from __future__ import annotations

import asyncio
import re
import textwrap
import wave
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

from aopkb.core.errors import AopkbError

REPO = "mlx-community/Kokoro-82M-bf16"
REVISION = "a71e4d38b236d968966a2002c4c895dbd12b1c3c"
DORA = "voices/pf_dora.safetensors"
SETUP = "Siga a preparação do Kokoro em docs/demos/validacao-entrega-5-voz.md."

# Keep MLX model loading and synthesis on the same worker. Playback can be
# cancelled while the worker finishes a synthesis whose audio will be discarded.
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kokoro")


def _digits(value: str, separator: str = ", ") -> str:
    words = ("zero", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove")
    return separator.join(words[int(digit)] for digit in value)


def spoken_text(text: str) -> str:
    from num2words import num2words

    def money(match: re.Match[str]) -> str:
        sign, amount = match.groups()
        number = Decimal(sign + amount.replace(".", "").replace(",", "."))
        return str(num2words(number, lang="pt_BR", to="currency"))

    def masked_phone(match: re.Match[str]) -> str:
        country, area, first, last = match.groups()
        country_words = num2words(int(country), lang="pt_BR")
        area_words = num2words(int(area), lang="pt_BR")
        return (f"telefone mais {country_words}, DDD {area_words}, começa com {_digits(first)}, "
                f"quatro dígitos ocultos, final {_digits(last, ' ')}")

    text = re.sub(r"(-?)R\$\s*([0-9]+(?:\.[0-9]{3})*(?:,[0-9]{2})?)", money, text)
    text = re.sub(r"\b(final) ([0-9]{4})\b", lambda m: f"{m[1]} {_digits(m[2])}", text, flags=re.IGNORECASE)
    # The pt-BR phonemizer produces the intended affricate for Tiago.
    text = re.sub(r"\bThiago\b", lambda m: m[0][0] + m[0][2:], text, flags=re.IGNORECASE)
    return re.sub(
        r"\+([1-9][0-9]) ([1-9][0-9]) ([0-9])\*{4}-([0-9]{4})\b",
        masked_phone,
        text,
    )


class KokoroVoice:
    def __init__(self, voice: Path | None = None) -> None:
        try:
            from huggingface_hub import snapshot_download
            from huggingface_hub.errors import LocalEntryNotFoundError
        except ImportError as exc:
            raise AopkbError(f"Kokoro indisponível. {SETUP}") from exc

        if voice is not None and (voice.suffix != ".safetensors" or not voice.is_file()):
            raise AopkbError(f"Arquivo de voz do Kokoro inválido: {voice}")
        assets = ["config.json", "kokoro-v1_0.safetensors"]
        if voice is None:
            assets.append(DORA)

        try:
            snapshot = snapshot_download(
                REPO, revision=REVISION, allow_patterns=assets, local_files_only=True,
            )
        except LocalEntryNotFoundError as exc:
            raise AopkbError(f"Modelo do Kokoro ausente no cache local. {SETUP}") from exc
        self.path = Path(snapshot)
        if not all((self.path / file).is_file() for file in assets):
            raise AopkbError(f"Modelo do Kokoro incompleto no cache local. {SETUP}")
        self.voice = voice if voice is not None else self.path / DORA
        self.model: Any = None

    def _synthesize(self, text: str) -> tuple[int, bytes]:
        import numpy as np
        from mlx_audio.tts.utils import load_model

        if self.model is None:
            self.model = load_model(self.path)
        segments = "\n".join(textwrap.wrap(spoken_text(text), width=220, break_on_hyphens=False))
        chunks = [
            (np.clip(np.asarray(result.audio), -1.0, 1.0) * 32767).astype("<i2").tobytes()
            for result in self.model.generate(segments, lang_code="p", voice=str(self.voice))
        ]
        if not any(chunks):
            raise AopkbError("Kokoro não gerou áudio para a resposta.")
        return int(self.model.sample_rate), b"".join(chunks)

    async def write(self, text: str, path: Path) -> None:
        sample_rate, pcm = await asyncio.get_running_loop().run_in_executor(_worker, self._synthesize, text)
        with wave.open(str(path), "wb") as wav:
            wav.setparams((1, 2, sample_rate, 0, "NONE", "not compressed"))
            wav.writeframes(pcm)
