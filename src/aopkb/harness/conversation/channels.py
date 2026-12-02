"""Terminal text and local macOS speech transport."""
from __future__ import annotations

import asyncio
import os
import platform
import re
import sys
import tempfile
import time
import wave
from array import array
from collections import deque
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing, suppress
from pathlib import Path

from aopkb.core.errors import AopkbError

from .macos_audio import FRAME_BYTES, MacAec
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
        self.synthesizer = None
        self.qwen = None
        self.aec: MacAec | None = None
        apple_silicon = sys.platform == "darwin" and platform.machine() == "arm64"
        custom_voice = os.environ.get("AOPKB_KOKORO_VOICE")
        default_engine = "qwen-paraiba" if apple_silicon and not custom_voice else "kokoro"
        voice_engine = os.environ.get("AOPKB_TTS") or default_engine
        if voice_engine not in {"kokoro", "qwen-paraiba"}:
            raise AopkbError("AOPKB_TTS deve ser kokoro ou qwen-paraiba.")
        if apple_silicon:
            if voice_engine == "qwen-paraiba":
                from .qwen import QwenParaiba

                self.qwen = QwenParaiba()
            else:
                from .kokoro import KokoroVoice

                self.synthesizer = KokoroVoice(Path(custom_voice).expanduser() if custom_voice else None)
        elif voice_engine == "qwen-paraiba":
            raise AopkbError("A voz paraibana do Qwen3-TTS requer um Mac com chip Apple.")
        audio_mode = os.environ.get("AOPKB_AUDIO", "")
        if audio_mode not in ("", "macos-aec"):
            raise AopkbError("AOPKB_AUDIO deve ser macos-aec ou ficar sem valor.")
        if audio_mode == "macos-aec":
            if self.qwen is None:
                raise AopkbError("O modo macos-aec requer o Qwen Paraíba em um Mac com chip Apple.")
            if microphone != ":0":
                raise AopkbError("No modo macos-aec, selecione o microfone em Ajustes do Sistema → Som e retire AOPKB_MICROFONE.")
            self.aec = MacAec()

    async def prepare(self) -> None:
        if self.qwen is not None:
            await self.qwen.prepare()
        if self.aec is not None:
            await self.aec.start()

    async def close(self) -> None:
        if self.aec is not None:
            await self.aec.close()

    async def play(self, text: str, position: Callable[[Position], None]) -> None:
        if self.qwen is not None:
            if self.aec is None:
                await self.qwen.play(text, position)
            else:
                async with aclosing(self.qwen.audio_blocks(text)) as blocks:
                    await self.aec.play(blocks, position)
            return
        with tempfile.TemporaryDirectory(prefix="aopkb-voz-") as tmp:
            if self.synthesizer is not None:
                audio = Path(tmp) / "fala.wav"
                await self.synthesizer.write(text, audio)
            else:
                audio = Path(tmp) / "fala.aiff"
                synthesis = await asyncio.create_subprocess_exec("say", "-v", "Luciana", "-o", str(audio), text)
                try:
                    if await synthesis.wait():
                        raise RuntimeError("say não conseguiu sintetizar a resposta")
                finally:
                    await _stop(synthesis)
            player = await asyncio.create_subprocess_exec("afplay", str(audio))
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

    async def inputs(self, *, code_pending: Callable[[], bool] | None = None) -> AsyncGenerator[ChannelInput]:
        if (aec := self.aec) is not None:
            aec.reset_capture()
            async with aclosing(self._recognize(
                aec.read_frame, preroll=10, playback_active=lambda: aec.playing, code_pending=code_pending,
            )) as source:
                async for item in source:
                    yield item
            return
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-loglevel", "error", "-f", "avfoundation", "-i", self.microphone,
            "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1", stdout=asyncio.subprocess.PIPE,
        )
        stream = process.stdout
        assert stream is not None
        try:
            async with aclosing(self._recognize(
                lambda: stream.readexactly(FRAME_BYTES), code_pending=code_pending,
            )) as source:
                async for item in source:
                    yield item
        except asyncio.IncompleteReadError as exc:
            raise RuntimeError("ffmpeg encerrou a captura do microfone") from exc
        finally:
            await _stop(process)

    async def _recognize(
        self, read_frame: Callable[[], Awaitable[bytes]], *, preroll: int = 0,
        playback_active: Callable[[], bool] | None = None, code_pending: Callable[[], bool] | None = None,
    ) -> AsyncGenerator[ChannelInput]:
        before: deque[bytes] = deque(maxlen=preroll)
        recent: deque[bool] = deque(maxlen=5)
        utterance = bytearray()
        quiet = 0
        end_silence = 25
        ready = False
        while True:
            chunk = await read_frame()
            if not chunk:
                before.clear()
                recent.clear()
                if utterance:
                    utterance.clear()
                    quiet = 0
                    yield ChannelInput("final")
                continue
            if not ready:
                ready = True
                yield ChannelInput("ready")
            samples = array("h", chunk)
            level = sum(abs(sample) for sample in samples) / len(samples)
            voiced = level >= 450
            if not utterance:
                if playback_active is not None and playback_active():
                    # Residual speaker echo can peak briefly even after cancellation.
                    recent.append(level >= 900)
                    onset = voiced and sum(recent) >= 3
                else:
                    recent.clear()
                    onset = voiced
                if not onset:
                    before.append(chunk)
                    continue
                utterance.extend(b"".join(before))
                before.clear()
                recent.clear()
                end_silence = 60 if code_pending is not None and code_pending() else 25
                yield ChannelInput("onset")
            utterance.extend(chunk)
            quiet = 0 if voiced else quiet + 1
            if quiet >= end_silence or len(utterance) >= FRAME_BYTES * 1500:
                yield ChannelInput("transcribing")
                text = await self.transcribe(bytes(utterance))
                utterance.clear()
                quiet = 0
                # Whisper puts descriptions of non-speech sounds in square brackets.
                text = " ".join(re.sub(r"\[[^\[\]\r\n]*\]", " ", text).split())
                if not any(char.isalnum() for char in text):
                    yield ChannelInput("final")
                    continue
                digits = re.sub(r"\D", "", text)
                yield ChannelInput("final", digits if re.fullmatch(r"[0-9\s.,-]+", text) and len(digits) == 6 else text)
