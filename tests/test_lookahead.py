"""Tests for early-stop decisions and passive cooldown learning."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.heating_pid.lookahead import CooldownTracker, early_stop_due

START = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


def _due(scheduled: float, upcoming: float, minutes_left: float, cooldown: float = 80.0) -> bool:
    return early_stop_due(
        scheduled_setpoint=scheduled,
        next_setpoint=upcoming,
        time_to_next=timedelta(minutes=minutes_left),
        cooldown_factor=cooldown,
    )


def test_stops_early_before_falling_step() -> None:
    # Allowed 0.5°C drop at 80 min/°C cooling = 40 min early
    assert _due(20.0, 15.0, 35) is True


def test_keeps_heating_until_early_stop_window() -> None:
    assert _due(20.0, 15.0, 45) is False


def test_no_early_stop_before_rising_step() -> None:
    assert _due(18.0, 19.0, 5) is False


def test_early_stop_lead_is_capped() -> None:
    # 0.5°C x 400 min/°C = 200 min, capped at 60
    assert _due(20.0, 15.0, 70, cooldown=400.0) is False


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
