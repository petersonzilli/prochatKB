"""Relogios: o real e o de teste. Implementam a porta `Clock`."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class ManualClock:
    """Relogio de teste: so anda quando mandam. Cada leitura avanca um milissegundo,
    para que os eventos tenham horarios distintos e reprodutiveis."""

    def __init__(self, start: datetime | None = None) -> None:
        self._now = start or datetime(2026, 11, 15, 10, 0, tzinfo=UTC)

    def now(self) -> datetime:
        self._now += timedelta(milliseconds=1)
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)

    async def sleep(self, seconds: float) -> None:
        self.advance(seconds)
