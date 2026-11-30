"""Run state can diverge even when the outcome and completed steps match."""

from aopkb.core.events import Event
from aopkb.core.presentations import confirmation_delivery
from aopkb.replay.engine import ReplayResult, compare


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
