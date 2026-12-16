"""Tests for preheat timing from the measured heating time of each schedule step."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.heating_pid.preheat import MAX_STEP_SAMPLES, StepPreheat

T0 = datetime(2026, 12, 8, 5, 0, tzinfo=UTC)
STEP = datetime(2026, 12, 8, 6, 0, tzinfo=UTC)  # Schedule turns on at 06:00 to 18°C
KEY = "06:00@18"


def _update(
    preheat: StepPreheat,
    minutes: float,
    temp: float,
    scheduled: float = 15.0,
    step: datetime = STEP,
    target: float = 18.0,
    fallback: float = 0.0,
) -> bool:
    return preheat.update(
        now=T0 + timedelta(minutes=minutes),
        current_temp=temp,
        scheduled_setpoint=scheduled,
        next_time=step,
        next_setpoint=target,
        fallback_minutes=fallback,
    )


def test_starts_the_average_heating_time_before_the_step() -> None:
    preheat = StepPreheat({KEY: [30.0, 50.0]})  # average 40 min

    assert _update(preheat, 15, 17.0) is False  # 45 min left
    assert _update(preheat, 25, 17.0) is True  # 35 min left


def test_uses_fallback_for_a_step_without_history() -> None:
    preheat = StepPreheat({})

    assert _update(preheat, 0, 17.0, fallback=50.0) is False  # 60 min left
    assert _update(preheat, 15, 17.0, fallback=50.0) is True  # 45 min left


def test_no_preheat_when_room_is_already_warm() -> None:
    preheat = StepPreheat({KEY: [90.0]})

    assert _update(preheat, 30, 18.2) is False
    assert preheat.history == {KEY: [90.0]}


def test_stops_at_target_and_records_heating_time() -> None:
    preheat = StepPreheat({KEY: [90.0]})

    assert _update(preheat, 0, 17.0) is True
    assert _update(preheat, 20, 18.0) is False

    assert preheat.history == {KEY: [90.0, 20.0]}
    # Room drifts below target again before the step: no second preheat
    assert _update(preheat, 25, 17.9) is False


def test_measures_until_target_when_reached_after_the_step() -> None:
    preheat = StepPreheat({KEY: [60.0]})
    later_step = STEP.replace(hour=13, minute=30)

    assert _update(preheat, 0, 17.0) is True
    # 06:00: schedule is on at 18°C, next step is 13:30 to 19°C
    assert _update(preheat, 60, 17.5, scheduled=18.0, step=later_step, target=19.0) is False
    _update(preheat, 70, 18.0, scheduled=18.0, step=later_step, target=19.0)

    assert preheat.history == {KEY: [60.0, 70.0]}


def test_keeps_only_the_last_samples() -> None:
    samples = [float(m) for m in range(10, 10 * MAX_STEP_SAMPLES + 1, 10)]
    preheat = StepPreheat({KEY: samples})

    _update(preheat, 25, 17.0)  # average 40 min, 35 min left
    _update(preheat, 50, 18.0)

    assert preheat.history[KEY] == [*samples[1:], 25.0]


def test_same_step_preheats_again_the_next_day() -> None:
    preheat = StepPreheat({KEY: [60.0]})
    _update(preheat, 0, 17.0)
    _update(preheat, 20, 18.0)

    next_day = timedelta(days=1)
    started = preheat.update(
        now=T0 + next_day + timedelta(minutes=30),
        current_temp=17.0,
        scheduled_setpoint=15.0,
        next_time=STEP + next_day,
        next_setpoint=18.0,
        fallback_minutes=0.0,
    )

    assert started is True
