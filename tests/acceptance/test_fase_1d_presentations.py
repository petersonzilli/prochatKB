"""Transport receipts, interruptions, and recovery of presentations (CNV-16)."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from aopkb.cli.app import app
from aopkb.harness.conversation import ConversationalHarness
from aopkb.harness.conversation.presentation import ChannelInput, Position, PresentationStream
from aopkb.replay.conversation import verify_conversation

from .conftest import actor, harness, run
from .test_fase_1d import PIX, _controlado, _pix_runs, _routes

pytestmark = pytest.mark.medium
REQUEST = "Pix de 100 para Thiago Moreira."
ACCOUNT = "Da conta corrente."
CORRECTION = "Pera, são R$ 200."


def setup(st: Any, channel: str) -> tuple[ConversationalHarness, str]:
    _controlado(st).set_clock("2026-11-30T10:00:00-03:00")
    _routes(st, {
        REQUEST: [{"ato": "nova_intencao", "aop": PIX, "valores": [
            {"campo": "valor", "numero": 100}, {"campo": "destinatario_informado", "texto": "Thiago Moreira"}]}],
        ACCOUNT: [{"ato": "resposta_pendente", "valores": [{"campo": "conta_origem", "opcao": 1}]}],
        CORRECTION: [{"ato": "correcao", "valores": [{"campo": "valor", "numero": 200}]}],
    })
    conversation = ConversationalHarness(st, poll_interval=0.02)
    return conversation, conversation.start("C-1001", channel, actor("ana"), mode="controlado")


async def send(stream: PresentationStream, text: str) -> None:
    await stream.input(ChannelInput("onset"))
    await stream.input(ChannelInput("final", text))
    if stream.pending is not None:
        await stream.pending


@pytest.mark.parametrize("channel", ["chat", "voz"])
def test_s1d_20_to_22_interrupting_a_confirmation(channel: str, st: Any) -> None:
    conv, cv = setup(st, channel)

    async def scenario() -> None:
        first = asyncio.Event()
        heard: list[str] = []

        async def play(text: str, mark: Callable[[Position], None]) -> None:
            if text.startswith("Confirma um Pix de R$ 100"):
                mark(0.12 if channel == "voz" else 15)
                first.set()
                await asyncio.Future()
            mark(1.0 if channel == "voz" else len(text))
            heard.append(text)

        stream = PresentationStream(conv, cv, play, channel=channel)
        await send(stream, REQUEST)
        await stream.input(ChannelInput("onset"))
        await stream.input(ChannelInput("final", ACCOUNT))
        await asyncio.wait_for(first.wait(), timeout=5)
        old_run = _pix_runs(st, cv)[0]
        await stream.input(ChannelInput("onset"))
        interrupted = [e for e in conv.events(cv) if e.type == "presentation_interrupted"][-1]
        assert float(interrupted.data["parte"]) == (0.12 if channel == "voz" else 15)
        opening = conv.pending(conv.state(cv)).data["aberto"]
        h = harness(st)
        h.confirm(old_run, "C-01", conv.customer(conv.state(cv)), authenticated=True, opening=opening,
                  presentation=interrupted.data["id"])
        await h.conduct(old_run)
        assert any(e.type == "confirmation_rejected" for e in st.trail.events(old_run))
        before = conv.state(cv).turns
        await stream.input(ChannelInput("interim", "São R$ 999,00."))
        assert conv.state(cv).turns == before
        await stream.input(ChannelInput("final", CORRECTION))
        assert stream.pending
        await stream.pending
        assert any("Confirma um Pix de R$ 200" in text for text in heard)
        assert not any("Confirma um Pix de R$ 100" in text for text in heard)
        await send(stream, "Confirmo.")
        await send(stream, _controlado(st).last_code("C-1001"))
        assert [row["valor"] for row in _controlado(st).state()["transferencias"]] == [200]
    run(scenario())
    assert {"interrupcao", "primeira_resposta"} <= {
        e.data["medida"] for e in conv.events(cv) if e.type == "channel_measurement"}
    assert run(verify_conversation(st.trail, cv, st.functions)).matches


def test_s1d_23_unknown_delivery_after_restart_requires_a_complete_presentation(st: Any) -> None:
    conv, cv = setup(st, "chat")

    async def full(text: str, mark: Callable[[Position], None]) -> None:
        mark(len(text))

    async def scenario() -> None:
        first = PresentationStream(conv, cv, full, channel="chat")
        await send(first, REQUEST)
        await conv.turn(cv, ACCOUNT)  # process stops after preparing the text and before storing a delivery receipt
        recovered = ConversationalHarness(st)
        second = PresentationStream(recovered, cv, full, channel="chat")
        assert any(e.type == "presentation_interrupted" and e.data["parte"] == "desconhecido" for e in recovered.events(cv))
        await send(second, "Confirmo.")
        assert _controlado(st).last_code("C-1001") is None
        await send(second, "Confirmo.")
        code = _controlado(st).last_code("C-1001")
        assert code
        await send(second, code)
        assert len(_controlado(st).state()["transferencias"]) == 1

    run(scenario())
    assert run(verify_conversation(st.trail, cv, st.functions)).matches


@pytest.mark.parametrize("channel", ["chat", "voz"])
def test_s1d_23_long_task_records_intervals_per_channel(st: Any, channel: str) -> None:
    from .test_fase_1d_progresso import ASK, GASTOS

    conv, cv = setup(st, channel)
    _routes(st, {ASK: [{"ato": "nova_intencao", "aop": GASTOS,
                       "valores": [{"campo": "estabelecimento", "texto": "Uber"},
                                   {"campo": "ultimos_meses", "numero": 12}]}]})

    async def player(text: str, mark: Callable[[Position], None]) -> None:
        mark(len(text) if channel == "chat" else 0.02)

    async def scenario() -> None:
        stream = PresentationStream(conv, cv, player, channel=channel)
        await send(stream, ASK)
        async with asyncio.timeout(5):
            while conv.has_background(cv):
                await asyncio.sleep(0.02)
                await conv.background(cv)
                stream.start_output()
                if stream.pending:
                    await stream.pending

    run(scenario())
    measured = {e.data["medida"] for e in conv.events(cv)
                if e.type == "channel_measurement" and e.data["canal"] == channel}
    assert {"primeira_resposta", "intervalo_atualizacoes"} <= measured
    assert run(verify_conversation(st.trail, cv, st.functions)).matches


@pytest.mark.parametrize("mode", ["turnos", "terminal", "voz"])
def test_cli_session_reaches_the_same_pending_confirmation(
    st: Any, cli: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    spoken: list[str] = []
    conv, cv = setup(st, "voz" if mode == "voz" else "chat")
    login = cli.invoke(app, ["entrar", "ana"], env={"AOPKB_SENHA": "senha-inicial-1"})
    assert login.exit_code == 0, login.output
    args = ["conversa", "continuar", cv]
    stdin = f"{REQUEST}\n{ACCOUNT}\n/sair\n"
    if mode == "turnos":
        path = tmp_path / "turnos.txt"
        path.write_text(f"{REQUEST}\n—\n{ACCOUNT}\n")
        args += ["--turnos", str(path)]
    elif mode == "voz":
        class Voice:
            def __init__(self, model: Path, microphone: str) -> None:
                pass

            async def play(self, text: str, mark: Callable[[Position], None]) -> None:
                spoken.append(text)
                mark(0.25)

            async def inputs(self) -> AsyncIterator[ChannelInput]:
                for text in (REQUEST, ACCOUNT):
                    yield ChannelInput("onset")
                    yield ChannelInput("final", text)
                    await asyncio.sleep(0)

        model = tmp_path / "model.bin"
        model.touch()
        monkeypatch.setenv("AOPKB_WHISPER_MODEL", str(model))
        monkeypatch.setattr("aopkb.harness.conversation.channels.MacVoice", Voice)
    result = cli.invoke(app, args, input=stdin)
    assert result.exit_code == 0, result.output
    assert conv.state(cv).turns == 2
    assert conv.pending(conv.state(cv)).kind == "confirmacao"
    if mode == "turnos":
        assert "banco> Confirma um Pix de R$ 100" in result.output
    elif mode == "voz":
        assert any(text.startswith("Confirma um Pix de R$ 100") for text in spoken)
    assert run(verify_conversation(st.trail, cv, st.functions)).matches
