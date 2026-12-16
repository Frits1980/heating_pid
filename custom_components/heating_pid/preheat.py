"""Preheat timing from the measured heating time of each schedule step.

Every rising step of a schedule (e.g. "06:00 to 18°C") keeps the heating
times of its last MAX_STEP_SAMPLES preheats. Preheat starts the average of
those times before the step and stops as soon as the room reaches the step's
temperature. The heating time is measured from preheat start until the room
reaches that temperature, also when that happens after the step began.

A step without measurements yet starts after a fallback lead time
(the caller passes it, based on the zone's warmup factor).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

MAX_STEP_SAMPLES = 7


def step_key(step_time: datetime, setpoint: float) -> str:
    """Identify a schedule step by its time of day and temperature."""
    return f"{step_time:%H:%M}@{setpoint:g}"


@dataclass
class _PreheatRun:
    key: str
    step_time: datetime
    target: float
    started_at: datetime


class StepPreheat:
    """Decides when a zone preheats and records how long each step took."""

    def __init__(self, history: dict[str, list[float]] | None = None) -> None:
        """Initialize with stored heating times (minutes) per step key."""
        self.history: dict[str, list[float]] = history if history is not None else {}
        self._run: _PreheatRun | None = None
        self._done_step_time: datetime | None = None

    def update(
        self,
        now: datetime,
        current_temp: float,
        scheduled_setpoint: float,
        next_time: datetime,
        next_setpoint: float,
        fallback_minutes: float,
    ) -> bool:
        """Feed one cycle; return True while the zone should preheat.

        Args:
            now: Current time
            current_temp: Zone temperature (°C)
            scheduled_setpoint: Setpoint the schedule asks for right now
            next_time: Time of the schedule's next step
            next_setpoint: Setpoint from the next step on
            fallback_minutes: Lead time when the step has no measurements yet
        """
        run = self._run
        if run is not None:
            if current_temp >= run.target:
                self._record(run.key, (now - run.started_at).total_seconds() / 60)
                self._done_step_time = run.step_time
                self._run = None
            elif run.step_time != next_time and scheduled_setpoint != run.target:
                # Step passed and the schedule moved on before the target was reached
                self._run = None

        if self._run is not None:
            return self._run.step_time == next_time

        if (
            next_setpoint <= scheduled_setpoint
            or current_temp >= next_setpoint
            or next_time == self._done_step_time
        ):
            return False

        key = step_key(next_time, next_setpoint)
        samples = self.history.get(key)
        lead = sum(samples) / len(samples) if samples else fallback_minutes
        if next_time - now > timedelta(minutes=lead):
            return False

        self._run = _PreheatRun(key, next_time, next_setpoint, now)
        return True

    def _record(self, key: str, minutes: float) -> None:
        samples = [*self.history.get(key, []), minutes]
        self.history[key] = samples[-MAX_STEP_SAMPLES:]
