"""Config flow for EMS Zone Master integration.

Implements a 3-step configuration wizard:
1. Heater configuration - Select EMS-ESP entities for boiler control
2. Global settings - Configure temperature limits and thresholds
3. Zone configuration - Add heating zones with temperature sensors, valves, etc.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_AWAY_DELAY,
    CONF_BURNER_FLAME_ENTITY,
    CONF_COOLDOWN_HYSTERESIS,
    CONF_FLOW_TEMP_ENTITY,
    CONF_FLOW_TEST_FLOW_TEMP,
    CONF_FLOW_TEST_PUMP_DELAY,
    CONF_FLOW_TEST_TIMEOUT,
    CONF_FLOW_TEST_VALVES,
    CONF_HEATER_ENTITY,
    CONF_IGNITION_HYSTERESIS,
    CONF_KD,
    CONF_KE,
    CONF_KI,
    CONF_KP,
    CONF_MAX_EGRESS,
    CONF_MIN_BURNER_OFF_TIME,
    CONF_MIN_BURNER_RUNTIME,
    CONF_MIN_EGRESS,
    CONF_MIN_IGNITION_LEVEL,
    CONF_OUTDOOR_REFERENCE_TEMP,
    CONF_OUTDOOR_TEMP_ENTITY,
    CONF_PRESENCE_ENTITY,
    CONF_QUIET_MODE_MAX_FLOW,
    CONF_QUIET_MODE_RAMP_MINUTES,
    CONF_RETURN_TEMP_ENTITY,
    CONF_SOLAR_POWER_ENTITY,
    CONF_SOLAR_THRESHOLD,
    CONF_VALVE_MIN_OFF_TIME,
    CONF_VALVE_MIN_ON_TIME,
    CONF_ZONE_AWAY_TEMP,
    CONF_ZONE_DEFAULT_SETPOINT,
    CONF_ZONE_NAME,
    CONF_ZONE_SCHEDULE_ENTITY,
    CONF_ZONE_SOLAR_DROP,
    CONF_ZONE_TEMP_ENTITY,
    CONF_ZONE_VALVE_ENTITY,
    CONF_ZONE_WINDOW_ENTITY,
    CONF_ZONES,
    DEFAULT_AWAY_DELAY,
    DEFAULT_AWAY_TEMP,
    DEFAULT_COOLDOWN_HYSTERESIS,
    DEFAULT_FLOW_TEST_FLOW_TEMP,
    DEFAULT_FLOW_TEST_PUMP_DELAY,
    DEFAULT_FLOW_TEST_TIMEOUT,
    DEFAULT_IGNITION_HYSTERESIS,
    DEFAULT_KD,
    DEFAULT_KE,
    DEFAULT_KI,
    DEFAULT_KP,
    DEFAULT_MAX_EGRESS,
    DEFAULT_MIN_BURNER_OFF_TIME,
    DEFAULT_MIN_BURNER_RUNTIME,
    DEFAULT_MIN_EGRESS,
    DEFAULT_MIN_IGNITION_LEVEL,
    DEFAULT_OUTDOOR_REFERENCE_TEMP,
    DEFAULT_QUIET_MODE_MAX_FLOW,
    DEFAULT_QUIET_MODE_RAMP_MINUTES,
    DEFAULT_SETPOINT,
    DEFAULT_SOLAR_THRESHOLD,
    DEFAULT_VALVE_MIN_OFF_TIME,
    DEFAULT_VALVE_MIN_ON_TIME,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


def _validate_entity_exists(hass, entity_id: str | None) -> bool:
    """Check if an entity exists in Home Assistant.

    Args:
        hass: Home Assistant instance
        entity_id: Entity ID to validate

    Returns:
        True if entity exists or entity_id is None/empty, False otherwise
    """
    if not entity_id:
        return True
    return hass.states.get(entity_id) is not None


def _validate_schedule_format(hass, entity_id: str | None) -> dict[str, Any]:
    """Validate a schedule entity has valid temperature blocks.

    Args:
        hass: Home Assistant instance
        entity_id: Schedule entity ID to validate

    Returns:
        Dictionary with 'valid' bool, 'message' str, and 'temps' list
    """
    if not entity_id:
        return {"valid": True, "message": "", "temps": []}

    state = hass.states.get(entity_id)
    if state is None:
        return {"valid": False, "message": "Schedule entity not found", "temps": []}

    weekday_names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    attributes = dict(state.attributes)

    # Check for weekday data
    valid_days = [d for d in weekday_names if d in attributes]
    if not valid_days:
        return {
            "valid": False,
            "message": "No schedule blocks configured",
            "temps": [],
        }

    # Collect all temperature values
    temps: list[float] = []
    blocks_without_temp = 0
    total_blocks = 0

    for day in valid_days:
        day_schedule = attributes.get(day, [])
        for block in day_schedule:
            if not isinstance(block, dict):
                continue
            total_blocks += 1
            data = block.get("data", {})
            if isinstance(data, dict) and "temp" in data:
                try:
                    temps.append(float(data["temp"]))
                except (ValueError, TypeError):
                    pass
            else:
                blocks_without_temp += 1

    if total_blocks == 0:
        return {
            "valid": False,
            "message": "No time blocks found in schedule",
            "temps": [],
        }

    unique_temps = sorted(set(temps))

    if not temps:
        return {
            "valid": False,
            "message": f"Found {total_blocks} blocks but none have temperature values. "
                       "Add 'temp' to each block's data field.",
            "temps": [],
        }

    if blocks_without_temp > 0:
        return {
            "valid": True,
            "message": f"Found {len(temps)} temperature blocks ({', '.join(f'{t}°C' for t in unique_temps)}). "
                       f"Note: {blocks_without_temp} blocks have no temp (will use default).",
            "temps": unique_temps,
        }

    return {
        "valid": True,
        "message": f"Valid: {len(temps)} temperature blocks ({', '.join(f'{t}°C' for t in unique_temps)})",
        "temps": unique_temps,
    }


class EmsZoneMasterConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for EMS Zone Master.

    The flow progresses through three steps:
    1. async_step_user - Heater entity selection
    2. async_step_global - Global settings
    3. async_step_zones - Zone configuration (repeatable)
    """

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._data: dict[str, Any] = {}
        self._zones: list[dict[str, Any]] = []
        self._pending_zone_data: dict[str, Any] = {}
        self._pending_add_another: bool = False

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the heater configuration step.

        Collects EMS-ESP entity IDs for:
        - Heater control (number entity for flow temperature setpoint)
        - Flow temperature sensor
        - Return temperature sensor
        - Outdoor temperature sensor
        - Solar power sensor (optional)

        Args:
            user_input: Form data if submitted, None for initial display

        Returns:
            Flow result - either show form or proceed to next step
        """
        errors: dict[str, str] = {}

        if user_input is not None:
            # Validate required entities exist
            required_entities = [
                CONF_HEATER_ENTITY,
                CONF_FLOW_TEMP_ENTITY,
                CONF_RETURN_TEMP_ENTITY,
                CONF_OUTDOOR_TEMP_ENTITY,
            ]
            for entity_key in required_entities:
                if not _validate_entity_exists(self.hass, user_input.get(entity_key)):
                    errors[entity_key] = "entity_not_found"

            # Validate optional entity if provided
            for entity_key in (CONF_SOLAR_POWER_ENTITY, CONF_BURNER_FLAME_ENTITY):
                if not _validate_entity_exists(self.hass, user_input.get(entity_key)):
                    errors[entity_key] = "entity_not_found"

            if not errors:
                self._data.update(user_input)
                return await self.async_step_global()

        schema = vol.Schema(
            {
                vol.Required(CONF_HEATER_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="number")
                ),
                vol.Required(CONF_FLOW_TEMP_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Required(CONF_RETURN_TEMP_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Required(CONF_OUTDOOR_TEMP_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Optional(CONF_SOLAR_POWER_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Optional(CONF_BURNER_FLAME_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="binary_sensor")
                ),
            }
        )

        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
            description_placeholders={"name": "EMS Zone Master"},
        )

    async def async_step_global(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the global settings step.

        Collects global parameters:
        - Min/max egress (flow) temperatures
        - Minimum ignition level (demand threshold)
        - Solar threshold and temperature drop

        Args:
            user_input: Form data if submitted, None for initial display

        Returns:
            Flow result - either show form or proceed to zones step
        """
        errors: dict[str, str] = {}

        if user_input is not None:
            # Validate temperature range
            if user_input[CONF_MIN_EGRESS] >= user_input[CONF_MAX_EGRESS]:
                errors["base"] = "invalid_temp_range"
            else:
                self._data.update(user_input)
                return await self.async_step_zones()

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_MIN_EGRESS, default=DEFAULT_MIN_EGRESS
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=20, max=40, step=1, unit_of_measurement="°C"
                    )
                ),
                vol.Required(
                    CONF_MAX_EGRESS, default=DEFAULT_MAX_EGRESS
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=35, max=80, step=1, unit_of_measurement="°C"
                    )
                ),
                vol.Required(
                    CONF_MIN_IGNITION_LEVEL, default=DEFAULT_MIN_IGNITION_LEVEL
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=50, step=5, unit_of_measurement="%"
                    )
                ),
                vol.Required(
                    CONF_SOLAR_THRESHOLD, default=DEFAULT_SOLAR_THRESHOLD
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=10000, step=100, unit_of_measurement="W"
                    )
                ),
                vol.Required(
                    CONF_OUTDOOR_REFERENCE_TEMP, default=DEFAULT_OUTDOOR_REFERENCE_TEMP
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5, max=25, step=1, unit_of_measurement="°C"
                    )
                ),
                vol.Required(
                    CONF_VALVE_MIN_ON_TIME, default=DEFAULT_VALVE_MIN_ON_TIME
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=30, step=1, unit_of_measurement="min"
                    )
                ),
                vol.Required(
                    CONF_VALVE_MIN_OFF_TIME, default=DEFAULT_VALVE_MIN_OFF_TIME
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=30, step=1, unit_of_measurement="min"
                    )
                ),
                vol.Optional(
                    CONF_QUIET_MODE_MAX_FLOW, default=DEFAULT_QUIET_MODE_MAX_FLOW
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=60, step=1, unit_of_measurement="°C"
                    )
                ),
                vol.Optional(
                    CONF_QUIET_MODE_RAMP_MINUTES, default=DEFAULT_QUIET_MODE_RAMP_MINUTES
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=10, max=180, step=5, unit_of_measurement="min"
                    )
                ),
                vol.Optional(
                    CONF_IGNITION_HYSTERESIS, default=DEFAULT_IGNITION_HYSTERESIS
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=15, step=1, unit_of_measurement="%"
                    )
                ),
                vol.Optional(
                    CONF_COOLDOWN_HYSTERESIS, default=DEFAULT_COOLDOWN_HYSTERESIS
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=5, step=0.5, unit_of_measurement="°C"
                    )
                ),
                vol.Optional(
                    CONF_MIN_BURNER_RUNTIME, default=DEFAULT_MIN_BURNER_RUNTIME
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=30, step=1, unit_of_measurement="min"
                    )
                ),
                vol.Optional(
                    CONF_MIN_BURNER_OFF_TIME, default=DEFAULT_MIN_BURNER_OFF_TIME
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=30, step=1, unit_of_measurement="min"
                    )
                ),
            }
        )

        return self.async_show_form(
            step_id="global",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_zones(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the zone configuration step.

        Collects per-zone configuration:
        - Zone name
        - Temperature sensor entity
        - Valve entity (switch or climate)
        - Window sensor entity (optional)
        - Schedule entity (optional)
        - Default setpoint
        - PID gains (Kp, Ki, Kd, Ke)

        This step can be repeated to add multiple zones.

        Args:
            user_input: Form data if submitted, None for initial display

        Returns:
            Flow result - show form, add another zone, or complete setup
        """
        errors: dict[str, str] = {}

        if user_input is not None:
            # Validate required entities exist
            if not _validate_entity_exists(self.hass, user_input.get(CONF_ZONE_TEMP_ENTITY)):
                errors[CONF_ZONE_TEMP_ENTITY] = "entity_not_found"
            if not _validate_entity_exists(self.hass, user_input.get(CONF_ZONE_VALVE_ENTITY)):
                errors[CONF_ZONE_VALVE_ENTITY] = "entity_not_found"

            # Validate optional entities if provided
            if not _validate_entity_exists(self.hass, user_input.get(CONF_ZONE_WINDOW_ENTITY)):
                errors[CONF_ZONE_WINDOW_ENTITY] = "entity_not_found"
            if not _validate_entity_exists(self.hass, user_input.get(CONF_ZONE_SCHEDULE_ENTITY)):
                errors[CONF_ZONE_SCHEDULE_ENTITY] = "entity_not_found"

            if not errors:
                zone_data = {k: v for k, v in user_input.items() if k != "add_another"}

                # If schedule entity provided, show validation step
                if zone_data.get(CONF_ZONE_SCHEDULE_ENTITY):
                    self._pending_zone_data = zone_data
                    self._pending_add_another = user_input.get("add_another", False)
                    return await self.async_step_validate_schedule()

                # No schedule, proceed directly
                if user_input.get("add_another", False):
                    self._zones.append(zone_data)
                    return await self.async_step_zones()
                else:
                    self._zones.append(zone_data)
                    self._data[CONF_ZONES] = self._zones
                    return self.async_create_entry(
                        title="EMS Zone Master",
                        data=self._data,
                    )

        schema = vol.Schema(
            {
                vol.Required(CONF_ZONE_NAME): selector.TextSelector(),
                vol.Required(CONF_ZONE_TEMP_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Required(CONF_ZONE_VALVE_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["switch", "climate"])
                ),
                vol.Optional(CONF_ZONE_WINDOW_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["binary_sensor", "input_boolean"])
                ),
                vol.Optional(CONF_ZONE_SCHEDULE_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="schedule")
                ),
                vol.Required(
                    CONF_ZONE_DEFAULT_SETPOINT, default=DEFAULT_SETPOINT
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5, max=30, step=0.5, unit_of_measurement="°C"
                    )
                ),
                vol.Required(CONF_KP, default=DEFAULT_KP): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=100, step=0.5)
                ),
                vol.Required(CONF_KI, default=DEFAULT_KI): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=2, step=0.01)
                ),
                vol.Required(CONF_KD, default=DEFAULT_KD): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=500, step=5)
                ),
                vol.Required(CONF_KE, default=DEFAULT_KE): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=0.2, step=0.005)
                ),
                vol.Optional(CONF_ZONE_SOLAR_DROP): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=10, step=0.5, unit_of_measurement="°C"
                    )
                ),
                vol.Optional(CONF_ZONE_AWAY_TEMP, default=DEFAULT_AWAY_TEMP): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5, max=25, step=0.5, unit_of_measurement="°C"
                    )
                ),
                vol.Optional("add_another", default=False): selector.BooleanSelector(),
            }
        )

        return self.async_show_form(
            step_id="zones",
            data_schema=schema,
            errors=errors,
            description_placeholders={"zone_count": str(len(self._zones) + 1)},
        )

    async def async_step_validate_schedule(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show schedule validation result and allow proceeding.

        This step displays the validation result for the schedule entity
        and allows the user to continue with the zone configuration.
        """
        if user_input is not None:
            # User confirmed, proceed with stored zone data
            self._zones.append(self._pending_zone_data)
            if self._pending_add_another:
                return await self.async_step_zones()
            else:
                self._data[CONF_ZONES] = self._zones
                return self.async_create_entry(
                    title="EMS Zone Master",
                    data=self._data,
                )

        # Get the schedule entity from stored data
        schedule_entity = self._pending_zone_data.get(CONF_ZONE_SCHEDULE_ENTITY)
        validation = _validate_schedule_format(self.hass, schedule_entity)

        return self.async_show_form(
            step_id="validate_schedule",
            data_schema=vol.Schema({}),
            description_placeholders={
                "validation_result": validation["message"],
                "status_icon": "✓" if validation["valid"] else "⚠",
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Get the options flow for this handler.

        Returns:
            Options flow handler instance
        """
        return EmsZoneMasterOptionsFlow()


class EmsZoneMasterOptionsFlow(OptionsFlow):
    """Handle options flow for EMS Zone Master.

    Allows modification of:
    - Heater entities (boiler control, flow/return/outdoor temps, solar)
    - Global temperature settings
    - Adding new zones
    - Managing existing zones (edit/delete)
    """

    _selected_zone: str | None = None

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle options menu.

        Shows options to adjust heater entities, global settings, add, or manage zones.
        """
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "heater_entities",
                "global_settings",
                "flow_test",
                "add_zone",
                "manage_zones",
            ],
        )

    async def async_step_heater_entities(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle heater entity configuration.

        Allows changing the core heater and sensor entities after initial setup.
        """
        errors: dict[str, str] = {}

        if user_input is not None:
            # Validate all required entities exist
            for key in [
                CONF_HEATER_ENTITY,
                CONF_FLOW_TEMP_ENTITY,
                CONF_RETURN_TEMP_ENTITY,
                CONF_OUTDOOR_TEMP_ENTITY,
            ]:
                entity_id = user_input.get(key)
                if entity_id and self.hass.states.get(entity_id) is None:
                    errors[key] = "entity_not_found"

            # Validate optional entities
            for key in (CONF_SOLAR_POWER_ENTITY, CONF_BURNER_FLAME_ENTITY):
                entity_id = user_input.get(key)
                if entity_id and self.hass.states.get(entity_id) is None:
                    errors[key] = "entity_not_found"

            if not errors:
                # Merge with existing data and reload
                new_data = {**self.config_entry.data, **user_input}
                self.hass.config_entries.async_update_entry(
                    self.config_entry, data=new_data
                )
                await self.hass.config_entries.async_reload(self.config_entry.entry_id)
                return self.async_create_entry(title="", data={})

        schema = vol.Schema({
            vol.Required(
                CONF_HEATER_ENTITY,
                default=self.config_entry.data.get(CONF_HEATER_ENTITY),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="number")
            ),
            vol.Required(
                CONF_FLOW_TEMP_ENTITY,
                default=self.config_entry.data.get(CONF_FLOW_TEMP_ENTITY),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Required(
                CONF_RETURN_TEMP_ENTITY,
                default=self.config_entry.data.get(CONF_RETURN_TEMP_ENTITY),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Required(
                CONF_OUTDOOR_TEMP_ENTITY,
                default=self.config_entry.data.get(CONF_OUTDOOR_TEMP_ENTITY),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_SOLAR_POWER_ENTITY,
                description={"suggested_value": self.config_entry.data.get(CONF_SOLAR_POWER_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_BURNER_FLAME_ENTITY,
                description={"suggested_value": self.config_entry.data.get(CONF_BURNER_FLAME_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor")
            ),
        })

        return self.async_show_form(step_id="heater_entities", data_schema=schema, errors=errors)

    async def async_step_global_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle global settings modification."""
        errors: dict[str, str] = {}

        if user_input is not None:
            if user_input[CONF_MIN_EGRESS] >= user_input[CONF_MAX_EGRESS]:
                errors["base"] = "invalid_temp_range"
            else:
                # Merge with existing data
                new_data = {**self.config_entry.data, **user_input}
                self.hass.config_entries.async_update_entry(
                    self.config_entry, data=new_data
                )
                return self.async_create_entry(title="", data={})

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_MIN_EGRESS,
                    default=self.config_entry.data.get(CONF_MIN_EGRESS, DEFAULT_MIN_EGRESS),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=20, max=40, step=1, unit_of_measurement="°C"
                    )
                ),
                vol.Required(
                    CONF_MAX_EGRESS,
                    default=self.config_entry.data.get(CONF_MAX_EGRESS, DEFAULT_MAX_EGRESS),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=35, max=80, step=1, unit_of_measurement="°C"
                    )
                ),
                vol.Required(
                    CONF_MIN_IGNITION_LEVEL,
                    default=self.config_entry.data.get(CONF_MIN_IGNITION_LEVEL, DEFAULT_MIN_IGNITION_LEVEL),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=50, step=5, unit_of_measurement="%"
                    )
                ),
                vol.Required(
                    CONF_SOLAR_THRESHOLD,
                    default=self.config_entry.data.get(CONF_SOLAR_THRESHOLD, DEFAULT_SOLAR_THRESHOLD),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=10000, step=100, unit_of_measurement="W"
                    )
                ),
                vol.Required(
                    CONF_OUTDOOR_REFERENCE_TEMP,
                    default=self.config_entry.data.get(CONF_OUTDOOR_REFERENCE_TEMP, DEFAULT_OUTDOOR_REFERENCE_TEMP),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5, max=25, step=1, unit_of_measurement="°C"
                    )
                ),
                vol.Required(
                    CONF_VALVE_MIN_ON_TIME,
                    default=self.config_entry.data.get(CONF_VALVE_MIN_ON_TIME, DEFAULT_VALVE_MIN_ON_TIME),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=30, step=1, unit_of_measurement="min"
                    )
                ),
                vol.Required(
                    CONF_VALVE_MIN_OFF_TIME,
                    default=self.config_entry.data.get(CONF_VALVE_MIN_OFF_TIME, DEFAULT_VALVE_MIN_OFF_TIME),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=30, step=1, unit_of_measurement="min"
                    )
                ),
                vol.Optional(
                    CONF_QUIET_MODE_MAX_FLOW,
                    default=self.config_entry.data.get(CONF_QUIET_MODE_MAX_FLOW, DEFAULT_QUIET_MODE_MAX_FLOW),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=60, step=1, unit_of_measurement="°C"
                    )
                ),
                vol.Optional(
                    CONF_QUIET_MODE_RAMP_MINUTES,
                    default=self.config_entry.data.get(CONF_QUIET_MODE_RAMP_MINUTES, DEFAULT_QUIET_MODE_RAMP_MINUTES),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=10, max=180, step=5, unit_of_measurement="min"
                    )
                ),
                vol.Optional(
                    CONF_PRESENCE_ENTITY,
                    description={"suggested_value": self.config_entry.data.get(CONF_PRESENCE_ENTITY)},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain=["binary_sensor", "input_boolean", "person", "group"]
                    )
                ),
                vol.Optional(
                    CONF_AWAY_DELAY,
                    default=self.config_entry.data.get(CONF_AWAY_DELAY, DEFAULT_AWAY_DELAY),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=120, step=5, unit_of_measurement="min"
                    )
                ),
                vol.Optional(
                    CONF_IGNITION_HYSTERESIS,
                    default=self.config_entry.data.get(CONF_IGNITION_HYSTERESIS, DEFAULT_IGNITION_HYSTERESIS),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=15, step=1, unit_of_measurement="%"
                    )
                ),
                vol.Optional(
                    CONF_COOLDOWN_HYSTERESIS,
                    default=self.config_entry.data.get(CONF_COOLDOWN_HYSTERESIS, DEFAULT_COOLDOWN_HYSTERESIS),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=5, step=0.5, unit_of_measurement="°C"
                    )
                ),
                vol.Optional(
                    CONF_MIN_BURNER_RUNTIME,
                    default=self.config_entry.data.get(CONF_MIN_BURNER_RUNTIME, DEFAULT_MIN_BURNER_RUNTIME),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=30, step=1, unit_of_measurement="min"
                    )
                ),
                vol.Optional(
                    CONF_MIN_BURNER_OFF_TIME,
                    default=self.config_entry.data.get(CONF_MIN_BURNER_OFF_TIME, DEFAULT_MIN_BURNER_OFF_TIME),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=30, step=1, unit_of_measurement="min"
                    )
                ),
            }
        )

        return self.async_show_form(
            step_id="global_settings",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_flow_test(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure the flow-test (hydraulic balancing) switch."""
        if user_input is not None:
            new_data = {**self.config_entry.data, **user_input}
            self.hass.config_entries.async_update_entry(self.config_entry, data=new_data)
            return self.async_create_entry(title="", data={})

        data = self.config_entry.data
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_FLOW_TEST_VALVES,
                    default=data.get(CONF_FLOW_TEST_VALVES, []),
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["switch", "valve"], multiple=True)
                ),
                vol.Required(
                    CONF_FLOW_TEST_FLOW_TEMP,
                    default=data.get(CONF_FLOW_TEST_FLOW_TEMP, DEFAULT_FLOW_TEST_FLOW_TEMP),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=20, max=60, step=1, unit_of_measurement="°C"
                    )
                ),
                vol.Required(
                    CONF_FLOW_TEST_PUMP_DELAY,
                    default=data.get(CONF_FLOW_TEST_PUMP_DELAY, DEFAULT_FLOW_TEST_PUMP_DELAY),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=60, step=1, unit_of_measurement="min"
                    )
                ),
                vol.Required(
                    CONF_FLOW_TEST_TIMEOUT,
                    default=data.get(CONF_FLOW_TEST_TIMEOUT, DEFAULT_FLOW_TEST_TIMEOUT),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=15, max=480, step=15, unit_of_measurement="min"
                    )
                ),
            }
        )
        return self.async_show_form(step_id="flow_test", data_schema=schema)

    async def async_step_add_zone(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle adding a new zone."""
        errors: dict[str, str] = {}

        if user_input is not None:
            # Validate required entities exist
            if not _validate_entity_exists(self.hass, user_input.get(CONF_ZONE_TEMP_ENTITY)):
                errors[CONF_ZONE_TEMP_ENTITY] = "entity_not_found"
            if not _validate_entity_exists(self.hass, user_input.get(CONF_ZONE_VALVE_ENTITY)):
                errors[CONF_ZONE_VALVE_ENTITY] = "entity_not_found"

            # Validate optional entities if provided
            if not _validate_entity_exists(self.hass, user_input.get(CONF_ZONE_WINDOW_ENTITY)):
                errors[CONF_ZONE_WINDOW_ENTITY] = "entity_not_found"
            if not _validate_entity_exists(self.hass, user_input.get(CONF_ZONE_SCHEDULE_ENTITY)):
                errors[CONF_ZONE_SCHEDULE_ENTITY] = "entity_not_found"

            # Check for duplicate zone name
            existing_zones = self.config_entry.data.get(CONF_ZONES, [])
            existing_names = [z.get(CONF_ZONE_NAME) for z in existing_zones]

            if user_input[CONF_ZONE_NAME] in existing_names:
                errors["base"] = "zone_name_exists"

            if not errors:
                # Add new zone to existing zones
                new_zones = list(existing_zones)
                new_zones.append(user_input)

                # Update config entry with new zone
                new_data = {**self.config_entry.data, CONF_ZONES: new_zones}
                self.hass.config_entries.async_update_entry(
                    self.config_entry, data=new_data
                )

                # Trigger reload to pick up new zone
                await self.hass.config_entries.async_reload(self.config_entry.entry_id)

                return self.async_create_entry(title="", data={})

        schema = vol.Schema(
            {
                vol.Required(CONF_ZONE_NAME): selector.TextSelector(),
                vol.Required(CONF_ZONE_TEMP_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Required(CONF_ZONE_VALVE_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["switch", "climate"])
                ),
                vol.Optional(CONF_ZONE_WINDOW_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["binary_sensor", "input_boolean"])
                ),
                vol.Optional(CONF_ZONE_SCHEDULE_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="schedule")
                ),
                vol.Required(
                    CONF_ZONE_DEFAULT_SETPOINT, default=DEFAULT_SETPOINT
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5, max=30, step=0.5, unit_of_measurement="°C"
                    )
                ),
                vol.Required(CONF_KP, default=DEFAULT_KP): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=100, step=0.5)
                ),
                vol.Required(CONF_KI, default=DEFAULT_KI): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=2, step=0.01)
                ),
                vol.Required(CONF_KD, default=DEFAULT_KD): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=500, step=5)
                ),
                vol.Required(CONF_KE, default=DEFAULT_KE): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=0.2, step=0.005)
                ),
                vol.Optional(CONF_ZONE_SOLAR_DROP): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=10, step=0.5, unit_of_measurement="°C"
                    )
                ),
                vol.Optional(CONF_ZONE_AWAY_TEMP, default=DEFAULT_AWAY_TEMP): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5, max=25, step=0.5, unit_of_measurement="°C"
                    )
                ),
            }
        )

        return self.async_show_form(
            step_id="add_zone",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_manage_zones(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle zone selection for management."""
        errors: dict[str, str] = {}
        zones = self.config_entry.data.get(CONF_ZONES, [])

        if not zones:
            errors["base"] = "no_zones"
            return self.async_abort(reason="no_zones")

        if user_input is not None:
            self._selected_zone = user_input["selected_zone"]
            return await self.async_step_zone_action()

        zone_names = [z[CONF_ZONE_NAME] for z in zones]

        schema = vol.Schema(
            {
                vol.Required("selected_zone"): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=zone_names,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )

        return self.async_show_form(
            step_id="manage_zones",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_zone_action(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle zone action selection (edit/delete)."""
        # Redirect if no zone selected (prevents translation error)
        if not self._selected_zone:
            return await self.async_step_manage_zones()

        return self.async_show_menu(
            step_id="zone_action",
            menu_options=["edit_zone", "delete_zone"],
            description_placeholders={"zone_name": self._selected_zone},
        )

    async def async_step_delete_zone(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle zone deletion with confirmation."""
        errors: dict[str, str] = {}

        if user_input is not None:
            if user_input.get("confirm", False):
                # Clear stored data for this zone (warmup factors, PID integrals, etc.)
                coordinator = self.config_entry.runtime_data
                if coordinator and self._selected_zone:
                    coordinator.store.clear_zone(self._selected_zone)
                    await coordinator.store.async_save()

                # Remove zone from config
                zones = list(self.config_entry.data.get(CONF_ZONES, []))
                zones = [z for z in zones if z[CONF_ZONE_NAME] != self._selected_zone]

                new_data = {**self.config_entry.data, CONF_ZONES: zones}
                self.hass.config_entries.async_update_entry(
                    self.config_entry, data=new_data
                )

                # Reload to remove entities
                await self.hass.config_entries.async_reload(self.config_entry.entry_id)

                return self.async_create_entry(title="", data={})
            else:
                # User didn't confirm, go back to manage zones
                return await self.async_step_manage_zones()

        schema = vol.Schema(
            {
                vol.Required("confirm", default=False): selector.BooleanSelector(),
            }
        )

        return self.async_show_form(
            step_id="delete_zone",
            data_schema=schema,
            errors=errors,
            description_placeholders={"zone_name": self._selected_zone or ""},
        )

    async def async_step_edit_zone(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle zone editing."""
        errors: dict[str, str] = {}

        # Find the current zone data
        zones = self.config_entry.data.get(CONF_ZONES, [])
        current_zone = next(
            (z for z in zones if z[CONF_ZONE_NAME] == self._selected_zone),
            None,
        )

        if current_zone is None:
            return self.async_abort(reason="zone_not_found")

        if user_input is not None:
            # Validate required entities exist
            if not _validate_entity_exists(self.hass, user_input.get(CONF_ZONE_TEMP_ENTITY)):
                errors[CONF_ZONE_TEMP_ENTITY] = "entity_not_found"
            if not _validate_entity_exists(self.hass, user_input.get(CONF_ZONE_VALVE_ENTITY)):
                errors[CONF_ZONE_VALVE_ENTITY] = "entity_not_found"

            # Validate optional entities if provided
            if not _validate_entity_exists(self.hass, user_input.get(CONF_ZONE_WINDOW_ENTITY)):
                errors[CONF_ZONE_WINDOW_ENTITY] = "entity_not_found"
            if not _validate_entity_exists(self.hass, user_input.get(CONF_ZONE_SCHEDULE_ENTITY)):
                errors[CONF_ZONE_SCHEDULE_ENTITY] = "entity_not_found"

            # Check for duplicate zone name (if changed)
            existing_names = [
                z[CONF_ZONE_NAME] for z in zones if z[CONF_ZONE_NAME] != self._selected_zone
            ]

            if user_input[CONF_ZONE_NAME] in existing_names:
                errors["base"] = "zone_name_exists"

            if not errors:
                # If zone name changed, remove old device first to avoid orphaned entities
                old_zone_name = self._selected_zone
                new_zone_name = user_input[CONF_ZONE_NAME]

                if old_zone_name != new_zone_name:
                    # Remove old device from registry (cascades to entities)
                    from homeassistant.helpers import device_registry as dr

                    device_registry = dr.async_get(self.hass)
                    old_device_id = (DOMAIN, f"{self.config_entry.entry_id}_{old_zone_name}")
                    old_device = device_registry.async_get_device(identifiers={old_device_id})
                    if old_device:
                        device_registry.async_remove_device(old_device.id)

                # Update zone in config
                new_zones = [
                    user_input if z[CONF_ZONE_NAME] == self._selected_zone else z
                    for z in zones
                ]

                new_data = {**self.config_entry.data, CONF_ZONES: new_zones}
                self.hass.config_entries.async_update_entry(
                    self.config_entry, data=new_data
                )

                # Reload to apply changes
                await self.hass.config_entries.async_reload(self.config_entry.entry_id)

                return self.async_create_entry(title="", data={})

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_ZONE_NAME, default=current_zone.get(CONF_ZONE_NAME, "")
                ): selector.TextSelector(),
                vol.Required(
                    CONF_ZONE_TEMP_ENTITY, default=current_zone.get(CONF_ZONE_TEMP_ENTITY, "")
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Required(
                    CONF_ZONE_VALVE_ENTITY, default=current_zone.get(CONF_ZONE_VALVE_ENTITY, "")
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["switch", "climate"])
                ),
                vol.Optional(
                    CONF_ZONE_WINDOW_ENTITY,
                    description={"suggested_value": current_zone.get(CONF_ZONE_WINDOW_ENTITY) or None},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["binary_sensor", "input_boolean"])
                ),
                vol.Optional(
                    CONF_ZONE_SCHEDULE_ENTITY,
                    description={"suggested_value": current_zone.get(CONF_ZONE_SCHEDULE_ENTITY) or None},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="schedule")
                ),
                vol.Required(
                    CONF_ZONE_DEFAULT_SETPOINT,
                    default=current_zone.get(CONF_ZONE_DEFAULT_SETPOINT, DEFAULT_SETPOINT),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5, max=30, step=0.5, unit_of_measurement="°C"
                    )
                ),
                vol.Required(
                    CONF_KP, default=current_zone.get(CONF_KP, DEFAULT_KP)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=100, step=0.5)
                ),
                vol.Required(
                    CONF_KI, default=current_zone.get(CONF_KI, DEFAULT_KI)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=2, step=0.01)
                ),
                vol.Required(
                    CONF_KD, default=current_zone.get(CONF_KD, DEFAULT_KD)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=500, step=5)
                ),
                vol.Required(
                    CONF_KE, default=current_zone.get(CONF_KE, DEFAULT_KE)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=0.2, step=0.005)
                ),
                vol.Optional(
                    CONF_ZONE_SOLAR_DROP,
                    description={"suggested_value": current_zone.get(CONF_ZONE_SOLAR_DROP)},
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=10, step=0.5, unit_of_measurement="°C"
                    )
                ),
                vol.Optional(
                    CONF_ZONE_AWAY_TEMP,
                    description={"suggested_value": current_zone.get(CONF_ZONE_AWAY_TEMP, DEFAULT_AWAY_TEMP)},
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5, max=25, step=0.5, unit_of_measurement="°C"
                    )
                ),
            }
        )

        return self.async_show_form(
            step_id="edit_zone",
            data_schema=schema,
            errors=errors,
            description_placeholders={"zone_name": self._selected_zone or ""},
        )
