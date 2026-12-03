"""Run state can diverge even when the outcome and completed steps match."""

from datetime import UTC, datetime

from aopkb.core.events import Event
from aopkb.core.presentations import confirmation_delivery
from aopkb.executor.engine import Decider
from aopkb.replay.engine import ReplayDecider, ReplayResult, compare


def test_replay_detects_a_pending_item_lost_from_the_trail() -> None:
    started = Event("run_started", event_id=1)
    opened = Event("confirmation_requested", call_id="C-01", step_id="S-01", event_id=2)
    result = ReplayResult("execucao")
    compare([started, opened], [started], result)
    assert (result.state_recorded, result.state_replayed) == ("aguardando", "admitida")
    assert result.outcome_recorded == result.outcome_replayed is None
    assert not result.matches and result.counts() == {"diverge": 1}


def test_confirmation_uses_latest_delivery_available_at_the_time_of_the_act() -> None:
    opening = "C-01:S-01:#1"
    events = [
        Event("presentation_required", at="2026-12-02T10:00:00+00:00", data={"aberto": opening, "id": "P-1"}),
        Event("presentation_receipt", at="2026-12-02T10:00:01+00:00", data={"aberto": opening, "id": "P-1"}),
        Event("presentation_required", at="2026-12-02T10:00:02+00:00", data={"aberto": opening, "id": "P-2"}),
        Event("presentation_receipt", at="2026-12-02T10:00:04+00:00", data={"aberto": opening, "id": "P-2"}),
    ]
    assert confirmation_delivery(events, opening, through="2026-12-02T10:00:01+00:00") == ("P-1", True)
    assert confirmation_delivery(events, opening, through="2026-12-02T10:00:03+00:00") == (None, True)
    assert confirmation_delivery(events, opening) == ("P-2", True)


def test_live_staleness_uses_recorded_clock_rather_than_simulated_source_clock() -> None:
    now = datetime(2026, 12, 3, 2, 15, 0, tzinfo=UTC)
    decider = Decider(lambda: now)
    meta = {"observed_at": "2026-12-02T22:10:00-03:00", "recorded_at": "2026-12-03T02:14:30+00:00"}
    assert not decider.stale(("C-01", "p1", ""), "limite", meta, "1min")
    expired = {"observed_at": "2026-12-02T22:10:00-03:00", "recorded_at": "2026-12-03T02:13:00+00:00"}
    assert decider.stale(("C-01", "p1", ""), "limite", expired, "1min")
    legacy = {"observed_at": "2026-12-03T02:13:00+00:00"}
    assert decider.stale(("C-01", "p1", ""), "limite", legacy, "1min")


def test_replay_decider_reproduces_stale_input_pauses() -> None:
    paused = Event("step_paused", call_id="C-03", step_id="p2", iteration="",
                   data={"reason": "dado_vencido", "field": "limite", "class": "entrada_ausente"})
    decider = ReplayDecider([paused])
    assert decider.stale(("C-03", "p2", ""), "limite", {}, "1min")
    assert not decider.stale(("C-03", "p2", ""), "saldo", {}, "1min")
