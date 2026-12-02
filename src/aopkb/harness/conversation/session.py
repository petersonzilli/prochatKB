"""Coordinate turns, presentation and progress for a channel session."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import suppress
from pathlib import Path
from typing import Literal

from .engine import ConversationalHarness
from .presentation import ChannelInput, Player, PresentationStream

VoiceStatus = Literal["ready", "listening", "transcribing", "understanding", "unrecognized", "responding"]


async def file_inputs(path: Path) -> AsyncGenerator[ChannelInput]:
    """A turn per line, with pause markers for progress or the attendant."""
    for raw in path.read_text(encoding="utf-8").splitlines():
        text = raw.strip()
        if not text or text in ("—", "-", "–", "..."):
            yield ChannelInput("wait")
        else:
            yield ChannelInput("onset")
            yield ChannelInput("final", text)


class ConversationSession:
    def __init__(self, harness: ConversationalHarness, cv: str, play: Player, *,
                 on_status: Callable[[VoiceStatus], None] | None = None) -> None:
        self.harness, self.cv = harness, cv
        self.on_status = on_status
        self.mic_ready = False
        self.stream = PresentationStream(harness, cv, play, channel=harness.state(cv).channel,
                                         on_output=self.output_status if on_status else None)

    def output_status(self, active: bool) -> None:
        if self.on_status is not None and (active or self.mic_ready):
            self.on_status("responding" if active else "ready")

    async def refresh(self) -> bool:
        """Render progress or a new attendant response if there is work to collect."""
        if self.harness.has_background(self.cv):
            await self.harness.background(self.cv)
        elif self.harness.waiting_attendant(self.cv):
            await self.harness.pump(self.cv)
        else:
            return False
        return True

    async def flush(self) -> None:
        self.stream.start_output()
        if self.stream.pending is not None:
            await self.stream.pending

    async def settle(self) -> None:
        deadline = time.monotonic() + 900
        while time.monotonic() < deadline:
            await self.flush()
            if not await self.refresh():
                return
            await asyncio.sleep(0.3)

    async def updates(self) -> None:
        while True:
            await asyncio.sleep(0.15)
            await self.refresh()
            self.stream.start_output()

    async def run(
        self, inputs: AsyncIterator[ChannelInput], *, scripted: bool = False, resume: bool = False
    ) -> None:
        if resume:
            await self.harness.pump(self.cv)
            self.stream.start_output()
        watcher = None if scripted else asyncio.create_task(self.updates())
        try:
            async for value in inputs:
                if value.kind == "ready":
                    self.mic_ready = True
                    if self.stream.pending is None or self.stream.pending.done():
                        self.output_status(False)
                    continue
                if value.kind == "wait":
                    await self.settle()
                    continue
                if scripted and value.kind == "onset":
                    await self.flush()
                if self.on_status is not None:
                    if value.kind == "onset":
                        self.on_status("listening")
                    elif value.kind == "transcribing":
                        self.on_status("transcribing")
                    elif value.kind == "final":
                        self.on_status("understanding" if value.text else "unrecognized")
                await self.stream.input(value)
                if value.kind == "final" and self.stream.pending is None:
                    self.output_status(False)
            if scripted:
                await self.settle()
        finally:
            try:
                if watcher is not None:
                    watcher.cancel()
                    with suppress(asyncio.CancelledError):
                        await watcher
            finally:
                await self.stream.interrupt()
