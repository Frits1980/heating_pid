"""Tests for the heater-entities step of the options flow."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.heating_pid.const import CONF_BURNER_FLAME_ENTITY, DOMAIN

ENTITIES = {
    "heater_entity": "number.boiler_selflowtemp",
    "flow_temp_entity": "sensor.boiler_curflowtemp",
    "return_temp_entity": "sensor.boiler_rettemp",
    "outdoor_temp_entity": "sensor.outdoor",
}


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Allow loading the heating_pid custom integration."""


async def _open_heater_step(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "heater_entities"}
    )
    assert result["step_id"] == "heater_entities"
    return result["flow_id"]


async def test_burner_flame_entity_saved(hass: HomeAssistant) -> None:
    for entity_id in [*ENTITIES.values(), "binary_sensor.boiler_burngas"]:
        hass.states.async_set(entity_id, "1")
    entry = MockConfigEntry(domain=DOMAIN, data=dict(ENTITIES))
    entry.add_to_hass(hass)
    flow_id = await _open_heater_step(hass, entry)

    with patch.object(hass.config_entries, "async_reload", return_value=True):
        result = await hass.config_entries.options.async_configure(
            flow_id, {**ENTITIES, CONF_BURNER_FLAME_ENTITY: "binary_sensor.boiler_burngas"}
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.data[CONF_BURNER_FLAME_ENTITY] == "binary_sensor.boiler_burngas"


async def test_missing_burner_flame_entity_rejected(hass: HomeAssistant) -> None:
    for entity_id in ENTITIES.values():
        hass.states.async_set(entity_id, "1")
    entry = MockConfigEntry(domain=DOMAIN, data=dict(ENTITIES))
    entry.add_to_hass(hass)
    flow_id = await _open_heater_step(hass, entry)

    result = await hass.config_entries.options.async_configure(
        flow_id, {**ENTITIES, CONF_BURNER_FLAME_ENTITY: "binary_sensor.missing"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_BURNER_FLAME_ENTITY: "entity_not_found"}
