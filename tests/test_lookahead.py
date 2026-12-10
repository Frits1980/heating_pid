"""Tests for preheat / early-stop decisions and passive cooldown learning."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.heating_pid.lookahead import (
    CooldownTracker,
    LookaheadMode,
    lookahead_setpoint,
)

START = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


def _decide(
    scheduled: float, upcoming: float, minutes_left: float, current: float
) -> tuple[float, LookaheadMode]:
    return lookahead_setpoint(
        scheduled_setpoint=scheduled,
        next_setpoint=upcoming,
        time_to_next=timedelta(minutes=minutes_left),
        current_temp=current,
        warmup_factor=60.0,
        cooldown_factor=80.0,
    )


def test_preheats_rising_step_when_warmup_needs_the_time_left() -> None:
    # 1°C to go at 60 min/°C, 45 min left
    assert _decide(18.0, 19.0, 45, current=18.0) == (19.0, LookaheadMode.PREHEAT)


def test_waits_for_rising_step_when_time_is_ample() -> None:
    assert _decide(18.0, 19.0, 90, current=18.0) == (18.0, LookaheadMode.NONE)


def test_no_preheat_when_already_at_next_setpoint() -> None:
    assert _decide(18.0, 19.0, 5, current=19.2) == (18.0, LookaheadMode.NONE)


def test_stops_early_before_falling_step() -> None:
    # Allowed 0.5°C drop at 80 min/°C cooling = 40 min early
    assert _decide(20.0, 15.0, 35, current=20.0) == (15.0, LookaheadMode.EARLY_STOP)


def test_keeps_heating_until_early_stop_window() -> None:
    assert _decide(20.0, 15.0, 45, current=20.0) == (20.0, LookaheadMode.NONE)


def test_early_stop_lead_is_capped() -> None:
    slow_cooling = lookahead_setpoint(
        scheduled_setpoint=20.0,
        next_setpoint=15.0,
        time_to_next=timedelta(minutes=70),
        current_temp=20.0,
        warmup_factor=60.0,
        cooldown_factor=400.0,  # 0.5°C x 400 = 200 min, capped at 60
    )
    assert slow_cooling == (20.0, LookaheadMode.NONE)


def test_cooldown_tracker_measures_minutes_per_degree() -> None:
    tracker = CooldownTracker()

    assert tracker.update(START, 20.0, passive=True) is None
    assert tracker.update(START + timedelta(minutes=20), 19.8, passive=True) is None
    measured = tracker.update(START + timedelta(minutes=40), 19.5, passive=True)

    assert measured == 80.0


def test_cooldown_tracker_restarts_when_heat_is_added() -> None:
    tracker = CooldownTracker()

    tracker.update(START, 20.0, passive=True)
    tracker.update(START + timedelta(minutes=10), 19.9, passive=False)
    tracker.update(START + timedelta(minutes=20), 19.9, passive=True)
    measured = tracker.update(START + timedelta(minutes=50), 19.4, passive=True)

    assert measured == 60.0
