"""Low delta-T cooldown guard for EMS Zone Master.

Pauses the heater when the boiler burns steadily but the water returns
almost as hot as it left (low delta-T), which means heat is not being
taken up. Two rules keep the pause from becoming a lockout:

- Delta-T is only judged while the flame has burned steadily. Right after
  the boiler stops its own flame, or right after ignition, flow and return
  are close together by nature. Burn time comes from the flame sensor's
  last change, so flame gaps shorter than the update interval still count.
- A pause always ends after MAX_COOLDOWN_MINUTES. During a pause the pump
  stops, so delta-T cannot recover on its own.
"""

from __future__ import annotations

import logging
from datetime import datetime

from homeassistant.core import State

from .const import COOLDOWN_STEADY_FLAME_MINUTES, MAX_COOLDOWN_MINUTES, MIN_EFFICIENT_DELTA_T

_LOGGER = logging.getLogger(__name__)


def flame_minutes(state: State | None, now: datetime) -> float:
    """Return how many minutes the burner flame has been on (0 when off)."""
    if state is None or state.state != "on":
        return 0.0
    return (now - state.last_changed).total_seconds() / 60


class CooldownGuard:
    """Decides when the heater should pause for low delta-T."""

    def __init__(self, min_egress: float, hysteresis: float) -> None:
        """Initialize the guard.

        Args:
            min_egress: Flow temperature below which the boiler counts as cold (°C)
            hysteresis: Extra delta-T needed to leave cooldown (°C)
        """
        self._min_egress = min_egress
        self._hysteresis = hysteresis
        self._started_at: datetime | None = None

    @property
    def active(self) -> bool:
        """Return whether cooldown is active."""
        return self._started_at is not None

    def update(
        self,
        flow_temp: float | None,
        return_temp: float | None,
        max_demand: float,
        heater_was_active: bool,
        flame_minutes: float | None,
        now: datetime,
    ) -> bool:
        """Update and return the cooldown state.

        Args:
            flow_temp: Current flow temperature
            return_temp: Current return temperature
            max_demand: Current demand level
            heater_was_active: Whether heat was requested last cycle
            flame_minutes: Minutes the flame has burned, or None without a flame sensor
            now: Current time
        """
        if flow_temp is None or return_temp is None:
            self._started_at = None
            return False

        if self.active:
            if self._should_exit(flow_temp, return_temp, now):
                self._started_at = None
        elif self._should_enter(flow_temp, return_temp, max_demand, heater_was_active, flame_minutes):
            self._started_at = now
            _LOGGER.info(
                "Entering cooldown mode: delta-T=%.1f°C < %.1f°C threshold",
                flow_temp - return_temp,
                MIN_EFFICIENT_DELTA_T,
            )

        return self.active

    def _should_enter(
        self,
        flow_temp: float,
        return_temp: float,
        max_demand: float,
        heater_was_active: bool,
        flame_minutes: float | None,
    ) -> bool:
        if flame_minutes is not None and flame_minutes < COOLDOWN_STEADY_FLAME_MINUTES:
            return False

        return (
            heater_was_active
            and flow_temp >= self._min_egress
            and flow_temp - return_temp < MIN_EFFICIENT_DELTA_T
            and max_demand > 0
        )

    def _should_exit(self, flow_temp: float, return_temp: float, now: datetime) -> bool:
        assert self._started_at is not None
        minutes = (now - self._started_at).total_seconds() / 60
        if minutes >= MAX_COOLDOWN_MINUTES:
            reason = f"maximum duration of {MAX_COOLDOWN_MINUTES} min reached"
        elif flow_temp < self._min_egress:
            reason = f"boiler not responding (flow={flow_temp:.1f}°C < {self._min_egress:.1f}°C)"
        elif flow_temp - return_temp >= MIN_EFFICIENT_DELTA_T + self._hysteresis:
            reason = f"delta-T={flow_temp - return_temp:.1f}°C recovered"
        else:
            return False

        _LOGGER.info("Exiting cooldown mode: %s", reason)
        return True
