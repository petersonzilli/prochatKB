"""Duplex Core Audio I/O for the optional macOS echo-cancelled channel."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import shutil
import tempfile
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aopkb.core.errors import AopkbError

from .presentation import Position

FRAME_BYTES = 640  # 20 ms at 16 kHz, mono signed PCM
PLAY_RATE = 24_000


async def _executable() -> Path:
    source = Path(__file__).with_name("macos_audio.swift")
    revision = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    cache = Path.home() / ".cache" / "aopkb" / "macos-aec" / revision
    binary = cache / "aopkb-audio"
    if binary.is_file() and os.access(binary, os.X_OK):
        return binary
    compiler = shutil.which("swiftc")
    if compiler is None:
        raise AopkbError("O áudio macos-aec requer o compilador Swift das ferramentas de linha de comando do Xcode.")
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as temp:
        built = Path(temp) / binary.name
        proc = await asyncio.create_subprocess_exec(
            compiler, "-swift-version", "5", "-O", str(source), "-o", str(built),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, diagnostics = await proc.communicate()
        finally:
            if proc.returncode is None:
                with suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
        if proc.returncode:
            detail = diagnostics.decode(errors="replace").strip()
            raise AopkbError(f"Não foi possível compilar o áudio macos-aec. {detail}")
        os.replace(built, binary)
    return binary


@dataclass
class _Playback:
    id: int
    position: Callable[[Position], None]
    credits: asyncio.Semaphore
    done: asyncio.Future[int]
    stopped: asyncio.Future[int]

    def mark(self, frames: int) -> None:
        if frames > 0:
            self.position(round(frames / PLAY_RATE, 3))


class MacAec:
    def __init__(self) -> None:
        self._process: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._errors: asyncio.Task[None] | None = None
        self._started = asyncio.Event()
        self._failure: str | None = None
        self._closing = False
        self._diagnostics: deque[str] = deque(maxlen=4)
        self._mic: asyncio.Queue[tuple[int, bytes] | None] = asyncio.Queue(maxsize=250)
        self._sequence: int | None = None
        self._frames = bytearray()
        self._id = 0
        self._play: _Playback | None = None

    @property
    def playing(self) -> bool:
        return self._play is not None

    async def start(self) -> None:
        binary = await _executable()
        self._process = await asyncio.create_subprocess_exec(
            str(binary), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        assert self._process.stdout is not None and self._process.stderr is not None
        self._errors = asyncio.create_task(self._read_errors(self._process.stderr))
        self._reader = asyncio.create_task(self._read(self._process.stdout))
        try:
            await asyncio.wait_for(self._started.wait(), timeout=15)
            self._check()
        except TimeoutError as exc:
            await self.close()
            raise AopkbError("O microfone macos-aec não ficou pronto. Verifique a permissão de microfone do terminal.") from exc
        except BaseException:
            await self.close()
            raise

    async def _read_errors(self, stream: asyncio.StreamReader) -> None:
        while line := await stream.readline():
            self._diagnostics.append(line.decode(errors="replace").strip())

    def _mic_packet(self, value: tuple[int, bytes] | None) -> None:
        if self._mic.full():
            self._mic.get_nowait()
        self._mic.put_nowait(value)

    def _fail(self, message: str) -> None:
        self._failure = message
        self._started.set()
        self._mic_packet(None)
        active = self._play
        if active:
            active.credits.release()
            for reply in (active.done, active.stopped):
                if not reply.done():
                    reply.set_result(0)

    async def _read(self, stream: asyncio.StreamReader) -> None:
        try:
            while line := await stream.readline():
                event = json.loads(line)
                kind = event["kind"]
                if kind == "ready":
                    self._started.set()
                elif kind == "mic":
                    self._mic_packet((event["sequence"], base64.b64decode(event["pcm"], validate=True)))
                elif kind == "error":
                    self._fail(event["message"])
                    return
                elif (active := self._play) is not None and event.get("id") == active.id:
                    if kind == "position":
                        active.mark(event["frames"])
                    elif kind == "played":
                        active.credits.release()
                    elif kind == "done" and not active.done.done():
                        active.done.set_result(event["frames"])
                    elif kind == "stopped" and not active.stopped.done():
                        active.stopped.set_result(event["frames"])
            if not self._closing:
                if self._errors:
                    with suppress(TimeoutError):
                        await asyncio.wait_for(asyncio.shield(self._errors), timeout=0.2)
                self._fail(" ".join(self._diagnostics) or "o processo encerrou")
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self._fail(str(exc))

    def _check(self) -> None:
        if self._failure is not None:
            raise AopkbError(f"Falha no áudio macos-aec: {self._failure}")

    async def _send(self, kind: str, **fields: Any) -> None:
        self._check()
        process = self._process
        assert process is not None and process.stdin is not None
        try:
            process.stdin.write(json.dumps({"kind": kind, **fields}).encode() + b"\n")
            await asyncio.wait_for(process.stdin.drain(), timeout=3)
        except (OSError, TimeoutError) as exc:
            raise AopkbError("O processo de áudio macos-aec deixou de receber comandos.") from exc

    def reset_capture(self) -> None:
        self._frames.clear()
        self._sequence = None
        while not self._mic.empty():
            self._mic.get_nowait()

    async def read_frame(self) -> bytes:
        self._check()
        while len(self._frames) < FRAME_BYTES:
            packet = await self._mic.get()
            self._check()
            assert packet is not None
            sequence, data = packet
            missing = self._sequence is not None and sequence != self._sequence + 1
            self._sequence = sequence
            if missing:
                self._frames[:] = data
                return b""  # tell recognition the input clock jumped
            self._frames.extend(data)
        pcm = bytes(self._frames[:FRAME_BYTES])
        del self._frames[:FRAME_BYTES]
        return pcm

    async def play(self, blocks: AsyncIterator[bytes], position: Callable[[Position], None]) -> None:
        loop = asyncio.get_running_loop()
        assert self._play is None
        self._id += 1
        active = _Playback(self._id, position, asyncio.Semaphore(3), loop.create_future(), loop.create_future())
        self._play = active
        try:
            await self._send("start", id=active.id)
            async for pcm in blocks:
                if pcm:
                    await asyncio.wait_for(active.credits.acquire(), timeout=4)
                    await self._send("chunk", id=active.id, pcm=base64.b64encode(pcm).decode("ascii"))
            await self._send("end", id=active.id)
            frames = await asyncio.wait_for(asyncio.shield(active.done), timeout=4)
            self._check()
            active.mark(frames)
        except BaseException as exc:
            if self._failure is None:
                try:
                    await self._send("stop", id=active.id)
                    frames = await asyncio.wait_for(asyncio.shield(active.stopped), timeout=2)
                    active.mark(frames)
                except (AopkbError, TimeoutError):
                    await self.close()
            if isinstance(exc, TimeoutError):
                raise AopkbError("O player macos-aec excedeu o tempo de espera pela saída de áudio.") from exc
            raise
        finally:
            self._play = None

    async def close(self) -> None:
        process = self._process
        if process is None:
            return
        self._closing = True
        if process.returncode is None:
            try:
                await self._send("shutdown")
                await asyncio.wait_for(process.wait(), timeout=1)
            except (AopkbError, TimeoutError):
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
        for task in (self._reader, self._errors):
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        self._process = None
