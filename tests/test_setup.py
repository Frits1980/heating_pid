"""Tests for setting up the integration when entities appear late at startup."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.heating_pid.const import (
    CONF_FLOW_TEMP_ENTITY,
    CONF_HEATER_ENTITY,
    CONF_MAX_EGRESS,
    CONF_MIN_EGRESS,
    CONF_MIN_IGNITION_LEVEL,
    CONF_OUTDOOR_TEMP_ENTITY,
    CONF_RETURN_TEMP_ENTITY,
    CONF_SOLAR_THRESHOLD,
    CONF_ZONES,
    DOMAIN,
)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: Any) -> None:
    """Allow loading custom_components/heating_pid."""


async def test_setup_retries_while_boiler_entities_are_missing(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HEATER_ENTITY: "number.boiler_flowtemp",
            CONF_FLOW_TEMP_ENTITY: "sensor.boiler_flow",
            CONF_RETURN_TEMP_ENTITY: "sensor.boiler_return",
            CONF_OUTDOOR_TEMP_ENTITY: "sensor.outdoor",
            CONF_MIN_EGRESS: 25.0,
            CONF_MAX_EGRESS: 60.0,
            CONF_MIN_IGNITION_LEVEL: 20.0,
            CONF_SOLAR_THRESHOLD: 2000.0,
            CONF_ZONES: [],
        },
    )
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY
