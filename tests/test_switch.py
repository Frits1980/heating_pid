"""Tests for the flow-test switch entity."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.heating_pid.flow_test import FlowTestController
from custom_components.heating_pid.switch import FlowTestSwitch


class _StubCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(self, hass: HomeAssistant) -> None:
        self.entry = MockConfigEntry(domain="heating_pid", entry_id="entry1")
        super().__init__(
            hass,
            MagicMock(),
            config_entry=self.entry,
            name="stub",
            update_interval=timedelta(seconds=30),
        )
        self.device_info = None
        self.flow_test = FlowTestController(
            hass, "number.boiler", ["switch.valve_a"], 30.0, 15, 120
        )
        self.refreshes = 0

    async def _async_update_data(self) -> dict[str, Any]:
        self.refreshes += 1
        return {}


async def test_switch_starts_and_stops_flow_test(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.valve_a", "off")
    async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "switch", "turn_off")
    async_mock_service(hass, "number", "set_value")
    coordinator = _StubCoordinator(hass)
    entity = FlowTestSwitch(coordinator)
    entity.hass = hass
    entity.async_write_ha_state = MagicMock()

    assert entity.unique_id == "entry1_flow_test"
    assert entity.is_on is False

    await entity.async_turn_on()
    assert entity.is_on is True
    assert coordinator.refreshes == 1
    attrs = entity.extra_state_attributes
    assert attrs["phase"] == "valves_opening"
    assert attrs["pump_starts_at"] is not None

    await entity.async_turn_off()
    assert entity.is_on is False
    assert coordinator.flow_test.phase(dt_util.now()) == "off"
