"""Terminal text and local macOS speech transport."""
from __future__ import annotations

import asyncio
import re
import sys
import tempfile
import time
import wave
from array import array
from collections.abc import AsyncGenerator, Callable
from contextlib import suppress
from pathlib import Path

from .presentation import ChannelInput, Position


class TextChannel:
    def __init__(self, pace: float, write: Callable[[str], None]) -> None:
        self.pace = pace
        self.write = write

    async def play(self, text: str, position: Callable[[Position], None]) -> None:
        self.write("banco> ")
        try:
            for chunk in re.finditer(r"\S+\s*", text):
                self.write(chunk.group())
                position(chunk.end())
                if self.pace and chunk.end() < len(text):
                    await asyncio.sleep(self.pace)
        finally:
            self.write("\n")

    async def inputs(self) -> AsyncGenerator[ChannelInput]:
        while line := await asyncio.to_thread(sys.stdin.readline):
            yield ChannelInput("onset")
            yield ChannelInput("final", line.strip())


async def _stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.terminate()
        await process.wait()


class MacVoice:
    def __init__(self, model: Path, microphone: str = ":0") -> None:
        self.model = model
        self.microphone = microphone

    async def play(self, text: str, position: Callable[[Position], None]) -> None:
        with tempfile.TemporaryDirectory(prefix="aopkb-voz-") as tmp:
            audio = str(Path(tmp) / "fala.aiff")
            synthesis = await asyncio.create_subprocess_exec("say", "-v", "Luciana", "-o", audio, text)
            try:
                if await synthesis.wait():
                    raise RuntimeError("say não conseguiu sintetizar a resposta")
            finally:
                await _stop(synthesis)
            player = await asyncio.create_subprocess_exec("afplay", audio)
            start = time.monotonic()
            try:
                while player.returncode is None:
                    position(round(time.monotonic() - start, 3))
                    await asyncio.sleep(0.02)
                if player.returncode:
                    raise RuntimeError("afplay não conseguiu reproduzir a resposta")
            finally:
                await _stop(player)

    async def transcribe(self, pcm: bytes) -> str:
        with tempfile.TemporaryDirectory(prefix="aopkb-voz-") as tmp:
            output = Path(tmp) / "transcricao"
            audio = output.with_suffix(".wav")
            with wave.open(str(audio), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes(pcm)
            process = await asyncio.create_subprocess_exec(
                "whisper-cli", "-m", str(self.model), "-f", str(audio), "-l", "pt", "-otxt", "-of", str(output),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                if await process.wait():
                    raise RuntimeError("whisper-cli não conseguiu transcrever a fala")
            finally:
                await _stop(process)
            return output.with_suffix(".txt").read_text().strip()

    async def inputs(self) -> AsyncGenerator[ChannelInput]:
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-loglevel", "error", "-f", "avfoundation", "-i", self.microphone,
            "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1", stdout=asyncio.subprocess.PIPE,
        )
        assert process.stdout is not None
        utterance = bytearray()
        quiet = 0
        try:
            while True:
                chunk = await process.stdout.readexactly(640)
                samples = array("h", chunk)
                voiced = sum(abs(sample) for sample in samples) / len(samples) >= 450
                if not utterance and not voiced:
                    continue
                if not utterance:
                    yield ChannelInput("onset")
                utterance.extend(chunk)
                quiet = 0 if voiced else quiet + 1
                if quiet >= 25 or len(utterance) >= 640 * 1500:
                    text = await self.transcribe(bytes(utterance))
                    utterance.clear()
                    quiet = 0
                    digits = re.sub(r"\D", "", text)
                    yield ChannelInput("final", digits if re.fullmatch(r"[0-9\s.-]+", text) and len(digits) == 6 else text)
        except asyncio.IncompleteReadError as exc:
            raise RuntimeError("ffmpeg encerrou a captura do microfone") from exc
        finally:
            await _stop(process)
