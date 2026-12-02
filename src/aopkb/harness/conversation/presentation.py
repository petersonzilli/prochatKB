"""Receipt recording and interruption shared by conversational channels."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from aopkb.core.events import Event
from aopkb.core.presentations import presentation_id, presentations

Position = int | float | None
Player = Callable[[str, Callable[[Position], None]], Awaitable[None]]


@dataclass(frozen=True)
class ChannelInput:
    kind: str                     # ready, onset, interim, transcribing, final, wait
    text: str = ""


class PresentationStream:
    def __init__(self, harness: Any, cv: str, play: Player, *, channel: str,
                 on_output: Callable[[bool], None] | None = None) -> None:
        self.harness, self.cv, self.play = harness, cv, play
        self.channel = channel
        self.on_output = on_output
        self.pending: asyncio.Task[None] | None = None
        self.started_input: float | None = None
        self.last_output: float | None = None
        self.first_response = False
        self.receiving = False
        self.input_interrupted_output = False
        self.harness.attach_presentations(cv)
        # A process that stopped without a receipt cannot establish what reached the customer.
        state = presentations(harness.events(cv))
        for e in state.pending():
            self.close(e, "presentation_interrupted", None, discarded=presentation_id(e) not in state.started)

    def metric(self, name: str, seconds: float) -> None:
        self.harness.emit(self.cv, "channel_measurement", {
            "canal": self.channel, "medida": name, "ms": round(seconds * 1000),
        })

    def available(self) -> list[Event]:
        return presentations(self.harness.events(self.cv)).pending()

    def close(self, e: Event, kind: str, position: Position, *, discarded: bool = False) -> None:
        target = e.data.get("confirmacao") or {}
        text = e.data["texto"]
        data = {"id": presentation_id(e), "canal": self.channel, "parte": position if position is not None else "desconhecido",
                "descartada": discarded, "confirmacao": target}
        if kind == "presentation_delivered":
            data["texto_entregue"] = text
        elif self.channel != "voz" and isinstance(position, int):
            data["texto_entregue"] = text[:position]
        self.harness.emit(self.cv, kind, data)
        if kind == "presentation_delivered" and target.get("aberto"):
            self.harness.st.trail.append(Event("presentation_receipt", run_id=target["execucao"], conversation_id=self.cv,
                                              data={"id": data["id"], "aberto": target["aberto"]}))

    async def drain(self) -> None:
        events = self.available()
        if events and self.on_output is not None:
            self.on_output(True)
        for event in events:
            text = event.data["texto"]
            presentation = presentation_id(event)
            position: Position = None

            def update(value: Position) -> None:
                nonlocal position
                if position is None and value is not None:
                    now = time.monotonic()
                    if self.started_input is not None and not self.first_response:
                        self.metric("primeira_resposta", now - self.started_input)
                        self.first_response = True
                    if self.last_output is not None:
                        self.metric("intervalo_atualizacoes", now - self.last_output)
                    self.last_output = now
                position = value

            self.harness.emit(self.cv, "presentation_started", {"id": presentation, "canal": self.channel,
                                                               "partes": text.split()})
            try:
                await self.play(text, update)
            except BaseException:
                self.close(event, "presentation_interrupted", position)
                raise
            self.close(event, "presentation_delivered", position)
        if events and self.on_output is not None:
            self.on_output(False)

    def start_output(self) -> None:
        if self.pending and self.pending.done():
            self.pending.result()
            self.pending = None
        if not self.receiving and self.pending is None and self.available():
            self.pending = asyncio.create_task(self.drain())

    async def interrupt(self) -> bool:
        started = time.monotonic()
        self.started_input = started
        self.first_response = False
        self.last_output = None
        pending, self.pending = self.pending, None
        interrupted = False
        if pending is not None and not pending.done():
            interrupted = True
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
            self.metric("interrupcao", time.monotonic() - started)
        elif pending is not None:
            pending.result()
        queued = self.available()
        for event in queued:
            self.close(event, "presentation_interrupted", 0, discarded=True)
        return interrupted or bool(queued)

    async def input(self, value: ChannelInput) -> None:
        if value.kind == "onset":
            self.receiving = True
            self.input_interrupted_output = await self.interrupt()
        elif value.kind == "final":
            try:
                if value.text:
                    await self.harness.turn(self.cv, value.text)
                elif self.channel == "voz" and self.input_interrupted_output:
                    # A sound can stop playback before transcription identifies it as non-speech.
                    await self.harness.pump(self.cv, quiet_wait=False)
            finally:
                self.receiving = False
                self.input_interrupted_output = False
            self.start_output()
