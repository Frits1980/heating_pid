"""Flow-test mode for hydraulic balancing.

While active, the integration's own boiler and valve control is paused:
1. All configured test valves are opened (and kept open).
2. After the pump delay, the boiler gets a low flow setpoint so its
   circulation pump runs (EMS boilers only run the pump on heat demand).
3. On stop or timeout, valves that were closed before the test are closed
   again and the boiler setpoint is reset; normal control resumes.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from enum import StrEnum

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

_OPEN_STATES = {"on", "open", "opening"}

# domain -> (open service, close service)
_VALVE_SERVICES = {
    "switch": ("turn_on", "turn_off"),
    "valve": ("open_valve", "close_valve"),
}


class FlowTestPhase(StrEnum):
    """Phases of a flow test."""

    OFF = "off"
    VALVES_OPENING = "valves_opening"
    PUMP_RUNNING = "pump_running"


class FlowTestController:
    """Runs a timed valve-open + pump-run sequence for balancing zone flow."""

    def __init__(
        self,
        hass: HomeAssistant,
        heater_entity_id: str,
        valve_entity_ids: list[str],
        flow_temp: float,
        pump_delay: int,
        timeout: int,
    ) -> None:
        """Initialize the controller.

        Args:
            hass: Home Assistant instance
            heater_entity_id: Boiler flow setpoint number entity
            valve_entity_ids: Switch or valve entities to open during the test
            flow_temp: Flow setpoint used to make the boiler run its pump (°C)
            pump_delay: Minutes between opening valves and starting the pump
            timeout: Minutes after start when the test switches itself off
        """
        self.hass = hass
        self._heater_entity_id = heater_entity_id
        self._valve_entity_ids = valve_entity_ids
        self._flow_temp = flow_temp
        self._pump_delay = timedelta(minutes=pump_delay)
        self._timeout = timedelta(minutes=timeout)
        self._started_at: datetime | None = None
        self._valves_to_restore: list[str] = []

    @property
    def active(self) -> bool:
        """Return whether a flow test is running."""
        return self._started_at is not None

    @property
    def pump_starts_at(self) -> datetime | None:
        """Return when the pump phase starts."""
        return self._started_at + self._pump_delay if self._started_at else None

    @property
    def ends_at(self) -> datetime | None:
        """Return when the test switches itself off."""
        return self._started_at + self._timeout if self._started_at else None

    def phase(self, now: datetime) -> FlowTestPhase:
        """Return the test phase at the given time."""
        if self._started_at is None:
            return FlowTestPhase.OFF
        if now - self._started_at < self._pump_delay:
            return FlowTestPhase.VALVES_OPENING
        return FlowTestPhase.PUMP_RUNNING

    def start(self, now: datetime) -> None:
        """Start a flow test, remembering which valves were closed."""
        self._started_at = now
        self._valves_to_restore = [
            entity_id
            for entity_id in self._valve_entity_ids
            if not self._is_open(entity_id)
        ]
        _LOGGER.info("Flow test started; pump starts at %s", self.pump_starts_at)

    async def async_stop(self) -> None:
        """Stop the test, close valves that were closed before and reset the boiler."""
        if self._started_at is None:
            return
        self._started_at = None
        for entity_id in self._valves_to_restore:
            await self._set_valve(entity_id, open_valve=False)
        self._valves_to_restore = []
        await self._set_flow_temp(0.0)
        _LOGGER.info("Flow test stopped; normal control resumes")

    async def async_apply(self, now: datetime) -> bool:
        """Drive valves and boiler for the current phase.

        Returns:
            True when the test is active and normal control must be skipped.
        """
        if self._started_at is None:
            return False
        if now - self._started_at >= self._timeout:
            await self.async_stop()
            return False

        for entity_id in self._valve_entity_ids:
            if not self._is_open(entity_id):
                await self._set_valve(entity_id, open_valve=True)

        pump_on = self.phase(now) is FlowTestPhase.PUMP_RUNNING
        await self._set_flow_temp(self._flow_temp if pump_on else 0.0)
        return True

    def _is_open(self, entity_id: str) -> bool:
        state = self.hass.states.get(entity_id)
        return state is not None and state.state in _OPEN_STATES

    async def _set_valve(self, entity_id: str, open_valve: bool) -> None:
        domain = entity_id.split(".")[0]
        services = _VALVE_SERVICES.get(domain)
        if services is None:
            _LOGGER.warning("Flow test: unsupported valve entity %s", entity_id)
            return
        service = services[0] if open_valve else services[1]
        await self._safe_call(domain, service, {"entity_id": entity_id})

    async def _set_flow_temp(self, value: float) -> None:
        await self._safe_call(
            "number", "set_value", {"entity_id": self._heater_entity_id, "value": value}
        )

    async def _safe_call(self, domain: str, service: str, data: dict[str, str | float]) -> None:
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True)
        except Exception as err:  # noqa: BLE001 - one failing entity must not stop the test
            _LOGGER.error("Flow test: %s.%s failed for %s: %s", domain, service, data, err)
