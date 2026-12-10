"""Look-ahead control around schedule steps.

Before a rising step (schedule start or a warmer block) the zone switches to
the next setpoint early enough to reach it on time, using the learned warmup
factor (minutes per °C of heating).

Before a falling step (schedule end or a cooler block) the zone switches to
the lower setpoint early, so heating stops while the room may only drop
EARLY_STOP_ALLOWED_DROP by the time of the step. The lead time uses the
learned cooldown factor (minutes per °C of passive cooling).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum

from .const import COOLDOWN_MEASURE_DROP, EARLY_STOP_ALLOWED_DROP, MAX_EARLY_STOP


class LookaheadMode(StrEnum):
    """Which look-ahead action is active for a zone."""

    NONE = "none"
    PREHEAT = "preheat"
    EARLY_STOP = "early_stop"


def lookahead_setpoint(
    scheduled_setpoint: float,
    next_setpoint: float,
    time_to_next: timedelta,
    current_temp: float,
    warmup_factor: float,
    cooldown_factor: float,
) -> tuple[float, LookaheadMode]:
    """Return the setpoint to use now, given the schedule's next step."""
    if next_setpoint > scheduled_setpoint:
        warmup_minutes = max(next_setpoint - current_temp, 0.0) * warmup_factor
        if time_to_next <= timedelta(minutes=warmup_minutes):
            return next_setpoint, LookaheadMode.PREHEAT
    elif next_setpoint < scheduled_setpoint:
        lead_minutes = min(EARLY_STOP_ALLOWED_DROP * cooldown_factor, MAX_EARLY_STOP)
        if time_to_next <= timedelta(minutes=lead_minutes):
            return next_setpoint, LookaheadMode.EARLY_STOP
    return scheduled_setpoint, LookaheadMode.NONE


class CooldownTracker:
    """Measures how fast a zone cools while no heat is added (minutes per °C)."""

    def __init__(self) -> None:
        """Initialize with no sample in progress."""
        self._started_at: datetime | None = None
        self._start_temp: float = 0.0

    def update(self, now: datetime, current_temp: float, passive: bool) -> float | None:
        """Feed one reading; return a measured factor when a sample completes.

        Args:
            now: Time of the reading
            current_temp: Zone temperature (°C)
            passive: True when the zone gets no heat (valve closed, window shut)
        """
        if not passive:
            self._started_at = None
            return None

        if self._started_at is None:
            self._started_at = now
            self._start_temp = current_temp
            return None

        drop = self._start_temp - current_temp
        if drop < COOLDOWN_MEASURE_DROP:
            return None

        minutes = (now - self._started_at).total_seconds() / 60
        self._started_at = now
        self._start_temp = current_temp
        return minutes / drop
