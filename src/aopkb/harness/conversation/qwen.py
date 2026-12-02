"""The original Paraíba voice in Qwen3-TTS, streamed locally on Apple Silicon."""
from __future__ import annotations

import asyncio
import textwrap
from collections.abc import AsyncGenerator, Callable, Generator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event
from typing import Any

from aopkb.core.errors import AopkbError

from .kokoro import spoken_text
from .presentation import Position

REPO = "acidente/fala_pb_checkpoints"
REVISION = "2a35881bcb7996d46533f88914c18b386b9d1ee3"
CHECKPOINT = "QwenTTS/checkpoint-step-015000"
SPEAKER = "pb_sotaque"
SAMPLE_RATE = 24000
SETUP = "Siga a preparação da voz paraibana em docs/demos/validacao-entrega-5-voz.md."
ASSETS = (
    "config.json", "generation_config.json", "merges.txt", "model.safetensors", "tokenizer_config.json",
    "vocab.json", "speech_tokenizer/config.json", "speech_tokenizer/model.safetensors",
)

_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qwen-tts")


class QwenParaiba:
    def __init__(self) -> None:
        try:
            from huggingface_hub import snapshot_download
            from huggingface_hub.errors import LocalEntryNotFoundError
        except ImportError as exc:
            raise AopkbError(f"Qwen3-TTS indisponível. {SETUP}") from exc

        try:
            snapshot = snapshot_download(
                REPO, revision=REVISION, allow_patterns=[f"{CHECKPOINT}/{file}" for file in ASSETS],
                local_files_only=True,
            )
        except LocalEntryNotFoundError as exc:
            raise AopkbError(f"Modelo paraibano do Qwen3-TTS ausente no cache local. {SETUP}") from exc
        self.path = Path(snapshot) / CHECKPOINT
        if not all((self.path / file).is_file() for file in ASSETS):
            raise AopkbError(f"Modelo paraibano do Qwen3-TTS incompleto no cache local. {SETUP}")
        self.model: Any = None
        self._prepared = False

    async def prepare(self) -> None:
        await asyncio.get_running_loop().run_in_executor(_worker, self._warm_up)

    def _warm_up(self) -> None:
        if self._prepared:
            return
        # Decode a short utterance on the same MLX worker used for playback.
        # Drain the generator so it clears the decoder's streaming state.
        for _ in self._chunks("Olá, como posso ajudar?"):
            pass
        self._prepared = True

    def _chunks(self, text: str) -> Generator[bytes]:
        import numpy as np
        from mlx_audio.tts.utils import load_model

        if self.model is None:
            self.model = load_model(self.path)
        for segment in textwrap.wrap(spoken_text(text), width=220, break_on_hyphens=False):
            for result in self.model.generate_custom_voice(
                text=segment, speaker=SPEAKER, language="portuguese", max_tokens=320,
                temperature=0.8, top_k=30, top_p=0.85, repetition_penalty=1.05,
                stream=True, streaming_interval=0.32,
            ):
                assert result.sample_rate == SAMPLE_RATE
                samples = np.clip(np.asarray(result.audio), -1.0, 1.0)
                yield (samples * 32767).astype("<i2").tobytes()

    async def audio_blocks(self, text: str) -> AsyncGenerator[bytes]:
        """Stream PCM on the MLX worker for a separate audio transport."""
        loop = asyncio.get_running_loop()
        chunks = self._chunks(text)
        try:
            while (block := await loop.run_in_executor(_worker, next, chunks, None)) is not None:
                yield block
        finally:
            await asyncio.shield(loop.run_in_executor(_worker, chunks.close))

    async def play(self, text: str, position: Callable[[Position], None]) -> None:
        import sounddevice as sd

        queue: SimpleQueue[bytes | None] = SimpleQueue()
        cancelled = Event()
        finished = Event()
        pending = b""
        bytes_played = 0
        end_reached = False

        def produce() -> None:
            for chunk in self._chunks(text):
                if cancelled.is_set():
                    return
                if chunk:
                    queue.put(chunk)
            queue.put(None)

        def render(outdata: Any, frames: int, time_info: Any, status: Any) -> None:
            nonlocal pending, bytes_played, end_reached
            outdata[:] = bytes(len(outdata))
            written = 0
            while written < len(outdata):
                if not pending:
                    try:
                        chunk = queue.get_nowait()
                    except Empty:
                        break
                    if chunk is None:
                        end_reached = True
                        bytes_played += written
                        raise sd.CallbackStop
                    pending = chunk
                size = min(len(pending), len(outdata) - written)
                outdata[written:written + size] = pending[:size]
                written += size
                pending = pending[size:]
            bytes_played += written

        stream = sd.RawOutputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16", latency="low",
            callback=render, finished_callback=finished.set,
        )
        try:
            stream.start()
            generation = asyncio.get_running_loop().run_in_executor(_worker, produce)
            try:
                while not finished.is_set():
                    if generation.done():
                        generation.result()
                    if bytes_played:
                        position(round(bytes_played / (2 * SAMPLE_RATE), 3))
                    await asyncio.sleep(0.02)
                await generation
                if not bytes_played or not end_reached:
                    raise AopkbError("A reprodução da voz paraibana não foi concluída.")
                position(round(bytes_played / (2 * SAMPLE_RATE), 3))
            finally:
                cancelled.set()
                generation.cancel()
        finally:
            stream.abort()
            stream.close()
