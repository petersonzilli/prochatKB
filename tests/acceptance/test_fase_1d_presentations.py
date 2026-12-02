"""Transport receipts, interruptions, and recovery of presentations (CNV-16)."""
from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from pathlib import Path
from threading import Event
from types import SimpleNamespace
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


@pytest.mark.parametrize(("transcription", "expected"), [
    ("1, 2, 3, 4, 5, 6", "123456"),
    ("12/34/56", "123456"),
    ("O código é 123 456.", "123456"),
    ("doze, trinta e quatro, cinquenta e seis", "123456"),
    ("cento e vinte e três quatrocentos e cinquenta e seis", "123456"),
    ("zero sete vinte e quatro noventa e três", "072493"),
    ("zero, setecentos e vinte e quatro, noventa e três", "072493"),
    ("7/24/93", None),
    ("vinte e quatro, noventa e três", None),
    ("123/456/7", None),
    ("C1-23-4-5", None),
    ("o código é 12a34 56", None),
    ("o código é dois mil", None),
])
def test_spoken_confirmation_code_requires_exactly_six_digits(transcription: str, expected: str | None) -> None:
    from aopkb.harness.conversation.confirmation_code import CodeInput, code_input

    assert code_input(transcription, spoken=True) == CodeInput(expected)
    assert code_input(transcription) is None


@pytest.mark.parametrize("text", ["Quero cancelar o Pix.", "Qual é a tarifa?", "Muda para R$ 123456."])
def test_spoken_code_keeps_other_requests_in_general_routing(text: str) -> None:
    from aopkb.harness.conversation.confirmation_code import code_input

    assert code_input(text, spoken=True) is None


@pytest.mark.parametrize("pending", [False, True])
def test_only_a_code_can_span_a_long_pause_between_spoken_groups(monkeypatch: pytest.MonkeyPatch, pending: bool) -> None:
    from aopkb.harness.conversation.channels import MacVoice

    silence = bytes(640)
    voice_frame = b"\x00\x04" * 320
    frames = iter([voice_frame] + [silence] * 35 + [voice_frame] + [silence] * 60)

    async def read_frame() -> bytes:
        return next(frames)

    async def transcribe(pcm: bytes) -> str:
        expected = voice_frame + silence * 25
        if pending:
            expected = voice_frame + silence * 35 + voice_frame + silence * 60
        assert pcm == expected
        return "12 34 56"

    async def scenario() -> None:
        voice = MacVoice.__new__(MacVoice)
        monkeypatch.setattr(voice, "transcribe", transcribe)
        events = voice._recognize(read_frame, code_pending=lambda: pending)
        try:
            assert [(await anext(events)).kind for _ in range(3)] == ["ready", "onset", "transcribing"]
            assert await anext(events) == ChannelInput("final", "12 34 56" if pending else "123456")
        finally:
            await events.aclose()

    run(scenario())


@pytest.mark.parametrize(("transcription", "expected"), [
    ("0, 3, 7, 4, 2, 1,", "037421"),
    ("[ruído] 0, 3, 7, 4, 2, 1,", "037421"),
    ("O valor é 123,456 reais.", "O valor é 123,456 reais."),
    ("[música de encerramento]", ""),
    ("[MÚSICA DE FUNDO] [ruído].", ""),
    ("Na verdade,[ruído]são R$ 200.", "Na verdade, são R$ 200."),
    ("♪ ♪ ♪", ""),
])
def test_mac_voice_filters_sound_annotations_and_keeps_spoken_text(
    monkeypatch: pytest.MonkeyPatch, transcription: str, expected: str
) -> None:
    from aopkb.harness.conversation.channels import MacVoice

    async def scenario() -> None:
        microphone = asyncio.StreamReader()
        microphone.feed_data(b"\x00\x04" * 320 + bytes(640 * 25))

        async def capture(*args: Any, **kwargs: Any) -> Any:
            return SimpleNamespace(stdout=microphone, returncode=0)

        async def transcribe(pcm: bytes) -> str:
            return transcription

        voice = MacVoice.__new__(MacVoice)
        voice.microphone = ":0"
        voice.aec = None
        monkeypatch.setattr(asyncio, "create_subprocess_exec", capture)
        monkeypatch.setattr(voice, "transcribe", transcribe)
        inputs = voice.inputs()
        try:
            assert (await anext(inputs)).kind == "ready"
            assert (await anext(inputs)).kind == "onset"
            assert (await anext(inputs)).kind == "transcribing"
            result = await anext(inputs)
            assert result.kind == "final"
            assert result.text == expected
        finally:
            await inputs.aclose()

    run(scenario())


def test_aec_filters_playback_peaks_and_keeps_the_start_of_speech(monkeypatch: pytest.MonkeyPatch) -> None:
    from aopkb.harness.conversation.channels import MacVoice

    quiet = bytes(640)
    consonant = b"\x50\x00" * 320
    vowel = b"\x00\x04" * 320
    echo_peak = b"\x00\x07" * 320
    user_speech = [consonant, vowel, consonant, vowel, vowel]
    frames = iter([echo_peak, echo_peak] + [quiet] * 15 + user_speech + [quiet] * 25)
    read = 0

    async def read_frame() -> bytes:
        nonlocal read
        read += 1
        return next(frames)

    async def transcribe(pcm: bytes) -> str:
        assert pcm == quiet * 6 + b"".join(user_speech) + quiet * 25
        return "Tiago."

    async def scenario() -> None:
        voice = MacVoice.__new__(MacVoice)
        monkeypatch.setattr(voice, "transcribe", transcribe)
        events = voice._recognize(read_frame, preroll=10, playback_active=lambda: True)
        try:
            assert await anext(events) == ChannelInput("ready")
            assert await anext(events) == ChannelInput("onset")
            assert read == 22
            assert await anext(events) == ChannelInput("transcribing")
            assert await anext(events) == ChannelInput("final", "Tiago.")
        finally:
            await events.aclose()

    run(scenario())


def test_aec_stop_records_partial_playback_and_requires_fresh_completion(monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    from aopkb.harness.conversation.macos_audio import MacAec

    async def scenario() -> None:
        transport = MacAec()
        wire = asyncio.StreamReader()
        reader = asyncio.create_task(transport._read(wire))
        submitted = asyncio.Event()
        commands = []

        def packet(kind: str, id: int, frames: int) -> None:
            wire.feed_data(json.dumps({"kind": kind, "id": id, "frames": frames}).encode() + b"\n")

        async def send(kind: str, **fields: Any) -> None:
            commands.append((kind, fields.get("id")))
            if kind == "end":
                submitted.set()
            if kind == "stop":
                packet("stopped", fields["id"], 2400)

        async def blocks() -> AsyncIterator[bytes]:
            yield bytes(15360)

        monkeypatch.setattr(transport, "_send", send)
        positions: list[Position] = []
        try:
            speech = asyncio.create_task(transport.play(blocks(), positions.append))
            await submitted.wait()
            packet("played", 1, 7680)
            await asyncio.sleep(0)
            assert not speech.done()
            speech.cancel()
            with pytest.raises(asyncio.CancelledError):
                await speech
            assert commands[-1] == ("stop", 1)
            assert positions == [0.1]
            submitted.clear()
            speech = asyncio.create_task(transport.play(blocks(), positions.append))
            await submitted.wait()
            packet("done", 1, 7680)
            await asyncio.sleep(0)
            assert not speech.done()
            packet("done", 2, 7680)
            await speech
            assert positions == [0.1, 0.32]
        finally:
            reader.cancel()
            with suppress(asyncio.CancelledError):
                await reader

    run(scenario())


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
        route = [e for e in conv.events(cv) if e.type == "dialogue_routed"][-1]
        assert route.data["origem"] == "confirmacao_local" and route.data["execucao"] is None
        assert not _controlado(st).state().get("transferencias")
        await send(stream, _controlado(st).last_code("C-1001"))
        assert [row["valor"] for row in _controlado(st).state()["transferencias"]] == [200]
    run(scenario())
    assert {"interrupcao", "primeira_resposta"} <= {
        e.data["medida"] for e in conv.events(cv) if e.type == "channel_measurement"}
    assert run(verify_conversation(st.trail, cv, st.functions)).matches


def test_nonspeech_interrupt_does_not_create_a_turn_and_restores_the_confirmation(st: Any) -> None:
    conv, cv = setup(st, "voz")

    async def scenario() -> None:
        started = asyncio.Event()

        async def play(text: str, mark: Callable[[Position], None]) -> None:
            if text.startswith("Confirma um Pix de R$ 100") and not started.is_set():
                mark(0.12)
                started.set()
                await asyncio.Future()
            mark(1.0)

        stream = PresentationStream(conv, cv, play, channel="voz")
        await send(stream, REQUEST)
        await stream.input(ChannelInput("onset"))
        await stream.input(ChannelInput("final", ACCOUNT))
        await asyncio.wait_for(started.wait(), timeout=5)

        await stream.input(ChannelInput("onset"))
        await stream.input(ChannelInput("final"))
        assert stream.pending is not None
        await stream.pending

        assert conv.state(cv).turns == 2
        events = conv.events(cv)
        interrupted = [e for e in events if e.type == "presentation_interrupted"][-1]
        delivered = [e for e in events if e.type == "presentation_delivered"][-1]
        assert delivered.data["texto_entregue"].startswith("Confirma um Pix de R$ 100")
        assert interrupted.data["confirmacao"] == delivered.data["confirmacao"]
        assert interrupted.data["id"] != delivered.data["id"]
        assert not _controlado(st).state().get("transferencias")

    run(scenario())
    assert run(verify_conversation(st.trail, cv, st.functions)).matches


@pytest.mark.parametrize("width", [2, 3])
def test_voice_checks_grouped_codes_and_keeps_partial_codes_out_of_routing(st: Any, width: int) -> None:
    conv, cv = setup(st, "voz")
    bank = _controlado(st)

    async def play(text: str, mark: Callable[[Position], None]) -> None:
        mark(1.0)

    async def scenario() -> None:
        stream = PresentationStream(conv, cv, play, channel="voz")
        for text in (REQUEST, ACCOUNT, "Confirmo."):
            await send(stream, text)
        code = bank.last_code("C-1001")
        assert code is not None

        partial = "O código é " + code[:width]
        response = await conv.turn(cv, partial, turn_id="codigo-incompleto")
        assert any("código completo de seis dígitos" in text for text in response)
        assert not [event for event in conv.events(cv) if event.type == "confirmation_code_checked"]
        assert not bank.state().get("transferencias")
        assert await conv.turn(cv, partial, turn_id="codigo-incompleto")

        wrong = str((int(code[0]) + 1) % 10) + code[1:]
        grouped_wrong = "/".join(wrong[i:i + width] for i in range(0, 6, width))
        await send(stream, grouped_wrong)
        assert not bank.state().get("transferencias")
        grouped = "/".join(code[i:i + width] for i in range(0, 6, width))
        await conv.turn(cv, grouped, turn_id="codigo-correto")
        await conv.turn(cv, grouped, turn_id="codigo-correto")
        assert [row["valor"] for row in bank.state()["transferencias"]] == [100]

        events = conv.events(cv)
        turns = [event for event in events if event.type == "turn_received" and event.data.get("desafio")]
        assert len(turns) == 3
        assert all(st.trail.read_evidence(event.evidence[0]).decode() == "[código de confirmação]" for event in turns)
        assert not [event for event in events if event.type == "dialogue_routed" and event.data.get("turno", 0) > 3]
        assert [event.data["valido"] for event in events if event.type == "confirmation_code_checked"] == [False, True]

    run(scenario())
    assert run(verify_conversation(st.trail, cv, st.functions)).matches


@pytest.mark.parametrize("after_retry", [False, True])
def test_replay_stops_at_the_in_flight_attempt_of_an_interrupted_voice_turn(
    st: Any, monkeypatch: pytest.MonkeyPatch, after_retry: bool,
) -> None:
    from aopkb.core.ports import Observation
    from aopkb.executor.engine import Executor
    from aopkb.harness.conversation.session import ConversationSession
    from aopkb.replay.engine import replay

    conv, cv = setup(st, "voz")

    async def scenario() -> None:
        await conv.turn(cv, REQUEST)
        completed_router = next(row["run_id"] for row in st.trail.conversation_runs(cv)
                                if row["aop"] == "atendimento.roteamento/rotear")
        original_events = st.trail.events
        with monkeypatch.context() as patch:
            def without_observation(run_id: str, after: int = 0) -> list[Any]:
                events = original_events(run_id, after)
                return [e for e in events if e.type != "attempt_finished"] if run_id == completed_router else events

            patch.setattr(st.trail, "events", without_observation)
            damaged = await replay(st.trail, completed_router, st.functions)
            assert not damaged.matches
            assert any("sem observação gravada" in step.detail for step in damaged.steps)

        pending = asyncio.Event()
        original_invoke = Executor.invoke_port
        failed_once = False

        async def invoke(executor: Executor, spec: Any, request: Any) -> Observation:
            nonlocal failed_once
            if executor.decider.replaying():
                return await original_invoke(executor, spec, request)
            assert spec.name == "agente.interpretar"
            if after_retry and not failed_once:
                failed_once = True
                return Observation("falha", reason="indisponibilidade temporária", error_kind="falha")
            pending.set()
            await asyncio.Future()
            raise AssertionError("a sessão deveria ser interrompida")

        async def inputs() -> AsyncIterator[ChannelInput]:
            yield ChannelInput("onset")
            yield ChannelInput("final", "Como está o meu pedido?")

        async def play(text: str, mark: Callable[[Position], None]) -> None:
            mark(1.0)

        monkeypatch.setattr(Executor, "invoke_port", invoke)
        session = ConversationSession(conv, cv, play)
        task = asyncio.create_task(session.run(inputs()))
        try:
            await asyncio.wait_for(pending.wait(), timeout=5)
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

        check = await verify_conversation(st.trail, cv, st.functions)
        interrupted = next(row["run_id"] for row in st.trail.conversation_runs(cv)
                           if row["aop"] == "atendimento.roteamento/rotear" and row["run_id"] != completed_router)
        events = st.trail.events(interrupted)
        assert events[-1].type == "attempt_started"
        assert events[-1].data["attempt"] == (2 if after_retry else 1)
        assert check.runs[completed_router].matches
        unfinished = check.runs[interrupted]
        assert check.matches, unfinished.steps
        assert (unfinished.state_recorded, unfinished.state_replayed) == ("em_andamento", "em_andamento")
        assert unfinished.counts() == {"em_aberto": 1}

    run(scenario())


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
        route = [e for e in recovered.events(cv) if e.type == "dialogue_routed"][-1]
        assert route.data["execucao"] and "origem" not in route.data
        await send(second, "Confirmo.")
        code = _controlado(st).last_code("C-1001")
        assert code
        await send(second, code)
        assert len(_controlado(st).state()["transferencias"]) == 1

    run(scenario())
    assert run(verify_conversation(st.trail, cv, st.functions)).matches


def test_local_pix_confirmation_rechecks_terms_and_routes_a_mixed_turn(st: Any) -> None:
    conv, cv = setup(st, "voz")
    mixed = "Confirmo, mas tem tarifa?"
    _routes(st, {mixed: [{"ato": "termos"}]})

    async def full(text: str, mark: Callable[[Position], None]) -> None:
        mark(1.0)

    async def scenario() -> None:
        stream = PresentationStream(conv, cv, full, channel="voz")
        await send(stream, REQUEST)
        await send(stream, ACCOUNT)
        await send(stream, mixed)
        routes = [e for e in conv.events(cv) if e.type == "dialogue_routed"]
        assert routes[-1].data["execucao"] and "origem" not in routes[-1].data
        assert _controlado(st).last_code("C-1001") is None
        before = conv.pending(conv.state(cv))
        receipt = conv.presentation_receipt(before)
        assert receipt
        _controlado(st).set_clock("2026-11-30T10:03:00-03:00")
        await send(stream, 'Confirmo o "Pix".')
        route = [e for e in conv.events(cv) if e.type == "dialogue_routed"][-1]
        assert route.data["origem"] == "confirmacao_local"
        assert route.data["aplicar"][0]["confirmacao_local"]["apresentacao"] == receipt
        assert _controlado(st).last_code("C-1001") is None
        assert not _controlado(st).state()["transferencias"]
        assert conv.presentation_receipt(conv.pending(conv.state(cv))) != receipt
        await send(stream, "Confirmo.")
        assert _controlado(st).last_code("C-1001")

    run(scenario())
    assert run(verify_conversation(st.trail, cv, st.functions)).matches


def test_redelivered_local_pix_confirmation_cannot_use_a_new_receipt(
    st: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    conv, cv = setup(st, "voz")
    repeat = "Repita a confirmação."
    _routes(st, {repeat: [{"ato": "repeticao"}]})

    async def full(text: str, mark: Callable[[Position], None]) -> None:
        mark(1.0)

    async def stop_before_apply(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("interrompida antes de aplicar")

    async def scenario() -> None:
        stream = PresentationStream(conv, cv, full, channel="voz")
        await send(stream, REQUEST)
        await send(stream, ACCOUNT)
        old_receipt = conv.presentation_receipt(conv.pending(conv.state(cv)))
        with monkeypatch.context() as patch:
            patch.setattr(conv, "apply", stop_before_apply)
            with pytest.raises(RuntimeError, match="interrompida antes de aplicar"):
                await conv.turn(cv, "Confirmo o Pix.", turn_id="confirma-1")
        recovered = ConversationalHarness(st)
        stream = PresentationStream(recovered, cv, full, channel="voz")
        await send(stream, repeat)
        assert recovered.presentation_receipt(recovered.pending(recovered.state(cv))) not in (None, old_receipt)
        await recovered.turn(cv, "Confirmo o Pix.", turn_id="confirma-1")
        assert any(e.type == "confirmation_ignored" and e.data["motivo"] == "apresentação substituída"
                   for e in recovered.events(cv))
        assert _controlado(st).last_code("C-1001") is None
        assert not _controlado(st).state()["transferencias"]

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
                self.prepared = False

            async def prepare(self) -> None:
                self.prepared = True

            async def close(self) -> None:
                self.prepared = False

            async def play(self, text: str, mark: Callable[[Position], None]) -> None:
                assert self.prepared
                spoken.append(text)
                mark(0.25)

            async def inputs(self, *, code_pending: Callable[[], bool] | None = None) -> AsyncIterator[ChannelInput]:
                assert self.prepared
                assert code_pending is not None and not code_pending()
                yield ChannelInput("ready")
                for text in ("", REQUEST, ACCOUNT):
                    yield ChannelInput("onset")
                    yield ChannelInput("transcribing")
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
        statuses = ("Preparando a voz", "Microfone ativo · Pode falar", "Ouvindo…", "Transcrevendo…",
                    "Nenhuma fala reconhecida.", "Entendendo seu pedido…", "Banco respondendo…")
        positions = [result.output.index(status) for status in statuses]
        assert positions == sorted(positions)
    assert run(verify_conversation(st.trail, cv, st.functions)).matches


def test_kokoro_pronounces_pix_confirmation_with_correct_digits_and_name() -> None:
    pytest.importorskip("num2words")
    from aopkb.harness.conversation.kokoro import spoken_text

    assert spoken_text(
        "Confirma um Pix de R$ 1.200,50 da conta corrente final 0042 "
        "para Thiago Moreira (+55 11 9****-4321)?"
    ) == (
        "Confirma um Pix de mil e duzentos reais e cinquenta centavos da conta corrente final zero, zero, quatro, dois "
        "para Tiago Moreira (telefone mais cinquenta e cinco, DDD onze, começa com nove, quatro dígitos ocultos, "
        "final quatro três dois um)?"
    )


def test_mac_voice_prepares_qwen_by_default_once(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from aopkb.harness.conversation import channels, qwen

    voice = qwen.QwenParaiba.__new__(qwen.QwenParaiba)
    voice._prepared = False
    warmups = []

    def chunks(text: str):
        warmups.append(text)
        yield b"\x01\x00"

    monkeypatch.setattr(voice, "_chunks", chunks)
    monkeypatch.setattr(qwen, "QwenParaiba", lambda: voice)
    monkeypatch.delenv("AOPKB_TTS", raising=False)
    monkeypatch.delenv("AOPKB_KOKORO_VOICE", raising=False)
    with monkeypatch.context() as system:
        system.setattr(channels.sys, "platform", "darwin")
        system.setattr(channels.platform, "machine", lambda: "arm64")
        channel = channels.MacVoice(tmp_path / "whisper.bin")

    async def scenario() -> None:
        assert channel.qwen is voice
        await channel.prepare()
        await channel.prepare()

    run(scenario())
    assert len(warmups) == 1


@pytest.mark.parametrize("interrupt", [False, True])
def test_qwen_plays_before_finishing_synthesis(monkeypatch: pytest.MonkeyPatch, interrupt: bool) -> None:
    from aopkb.harness.conversation.qwen import QwenParaiba

    finish_generation = Event()
    actions = []

    class EndOfAudio(Exception):
        pass

    class Output:
        def __init__(self, *, callback: Callable[..., None], finished_callback: Callable[[], None], **_: Any):
            self.render = callback
            self.finished = finished_callback

        def start(self) -> None:
            self.task = asyncio.create_task(self.play_buffers())

        async def play_buffers(self) -> None:
            while True:
                try:
                    self.render(bytearray(960), 480, None, None)
                except EndOfAudio:
                    actions.append("delivered")
                    self.finished()
                    return
                await asyncio.sleep(0.002)

        def abort(self) -> None:
            self.task.cancel()
            actions.append("aborted")

        def close(self) -> None:
            actions.append("closed")

    def chunks(_: str):
        yield b"\x01\x00" * 480
        assert finish_generation.wait(5)
        yield b"\x01\x00" * 480

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(RawOutputStream=Output, CallbackStop=EndOfAudio))
    voice = QwenParaiba.__new__(QwenParaiba)
    monkeypatch.setattr(voice, "_chunks", chunks)

    async def scenario() -> None:
        first_audio = asyncio.Event()
        positions = []

        def mark(value: Position) -> None:
            positions.append(value)
            first_audio.set()

        task = asyncio.create_task(voice.play("Confirma o Pix?", mark))
        try:
            async with asyncio.timeout(5):
                await first_audio.wait()
                assert not task.done()
                if interrupt:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
                    assert "delivered" not in actions
                else:
                    finish_generation.set()
                    await task
                    assert actions[0] == "delivered"
                    assert positions[-1] == 0.04
        finally:
            finish_generation.set()
        assert actions[-2:] == ["aborted", "closed"]

    run(scenario())
