"""Early stop before falling schedule steps.

Before a falling step (schedule end or a cooler block) the zone switches to
the lower setpoint early, so heating stops while the room may only drop
EARLY_STOP_ALLOWED_DROP by the time of the step. The lead time uses the
learned cooldown factor (minutes per °C of passive cooling).

Preheat before rising steps lives in preheat.py.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from .const import COOLDOWN_MEASURE_DROP, EARLY_STOP_ALLOWED_DROP, MAX_EARLY_STOP


def early_stop_due(
    scheduled_setpoint: float,
    next_setpoint: float,
    time_to_next: timedelta,
    cooldown_factor: float,
) -> bool:
    """Return True when heating should already drop to the next, lower setpoint."""
    if next_setpoint >= scheduled_setpoint:
        return False
    lead_minutes = min(EARLY_STOP_ALLOWED_DROP * cooldown_factor, MAX_EARLY_STOP)
    return time_to_next <= timedelta(minutes=lead_minutes)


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
