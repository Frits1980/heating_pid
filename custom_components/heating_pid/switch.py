"""Switch entities for EMS Zone Master.

Provides the flow-test switch: opens all test valves, starts the boiler
pump after a delay and pauses the integration's own boiler/valve control.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from .coordinator import EmsZoneMasterCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the flow-test switch."""
    coordinator: EmsZoneMasterCoordinator = entry.runtime_data
    async_add_entities([FlowTestSwitch(coordinator)])


class FlowTestSwitch(CoordinatorEntity["EmsZoneMasterCoordinator"], SwitchEntity):
    """Switch that runs a flow test for balancing zone flow rates."""

    _attr_has_entity_name = True
    _attr_name = "Flow Test"
    _attr_icon = "mdi:pipe-valve"

    def __init__(self, coordinator: EmsZoneMasterCoordinator) -> None:
        """Initialize the switch."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_flow_test"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool:
        """Return True while a flow test is running."""
        return self.coordinator.flow_test.active

    @property
    def extra_state_attributes(self) -> dict[str, str | datetime | None]:
        """Return the current phase and schedule of the test."""
        flow_test = self.coordinator.flow_test
        return {
            "phase": flow_test.phase(dt_util.now()).value,
            "pump_starts_at": flow_test.pump_starts_at,
            "ends_at": flow_test.ends_at,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start the flow test."""
        self.coordinator.flow_test.start(dt_util.now())
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop the flow test and resume normal control."""
        await self.coordinator.flow_test.async_stop()
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()
