"""Tests for the flow-test step of the options flow."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.heating_pid.const import (
    CONF_FLOW_TEST_FLOW_TEMP,
    CONF_FLOW_TEST_PUMP_DELAY,
    CONF_FLOW_TEST_TIMEOUT,
    CONF_FLOW_TEST_VALVES,
    DOMAIN,
)


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Allow loading the heating_pid custom integration."""


async def test_flow_test_options_saved_to_entry_data(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={"heater_entity": "number.boiler"})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert "flow_test" in result["menu_options"]

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "flow_test"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "flow_test"

    user_input = {
        CONF_FLOW_TEST_VALVES: ["valve.zone_a", "switch.zone_b"],
        CONF_FLOW_TEST_FLOW_TEMP: 28,
        CONF_FLOW_TEST_PUMP_DELAY: 10,
        CONF_FLOW_TEST_TIMEOUT: 90,
    }
    result = await hass.config_entries.options.async_configure(result["flow_id"], user_input)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.data["heater_entity"] == "number.boiler"
    assert entry.data[CONF_FLOW_TEST_VALVES] == ["valve.zone_a", "switch.zone_b"]
    assert entry.data[CONF_FLOW_TEST_TIMEOUT] == 90
