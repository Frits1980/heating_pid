"""Tests that adaptive start preheats a zone before its schedule starts."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import MagicMock

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.heating_pid.const import (
    CONF_FLOW_TEMP_ENTITY,
    CONF_HEATER_ENTITY,
    CONF_MAX_EGRESS,
    CONF_MIN_EGRESS,
    CONF_MIN_IGNITION_LEVEL,
    CONF_OUTDOOR_TEMP_ENTITY,
    CONF_RETURN_TEMP_ENTITY,
    CONF_SOLAR_THRESHOLD,
    DOMAIN,
)
from custom_components.heating_pid.coordinator import (
    EmsZoneMasterCoordinator,
    ZoneState,
)
from custom_components.heating_pid.pid import PIDController
from custom_components.heating_pid.schedule import WEEKDAY_NAMES, ScheduleReader

SCHEDULE = "schedule.first_floor"
MORNING_BLOCK = [{"from": "06:00:00", "to": "17:30:00", "data": {"temp": 19}}]


def _coordinator(hass: HomeAssistant) -> EmsZoneMasterCoordinator:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HEATER_ENTITY: "number.boiler_flowtemp",
            CONF_FLOW_TEMP_ENTITY: "sensor.flow",
            CONF_RETURN_TEMP_ENTITY: "sensor.return",
            CONF_OUTDOOR_TEMP_ENTITY: "sensor.outdoor",
            CONF_MIN_EGRESS: 25.0,
            CONF_MAX_EGRESS: 60.0,
            CONF_MIN_IGNITION_LEVEL: 20.0,
            CONF_SOLAR_THRESHOLD: 2000.0,
        },
    )
    return EmsZoneMasterCoordinator(hass, entry, MagicMock())


def _zone(hass: HomeAssistant, current_temp: float) -> ZoneState:
    zone = ZoneState("first_floor", "sensor.temp", "switch.valve", 15.0, PIDController())
    zone.schedule_reader = ScheduleReader(hass, SCHEDULE, default_setpoint=15.0)
    zone.current_temp = current_temp
    zone.warmup_factor = 80.0  # minutes per °C
    return zone


async def _night_before_schedule(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Freeze at 05:00 local with the schedule off until its 06:00 block."""
    tz = dt_util.get_default_time_zone()
    freezer.move_to(datetime(2026, 12, 8, 5, 0, tzinfo=tz))
    next_event = datetime(2026, 12, 8, 6, 0, tzinfo=tz)
    hass.states.async_set(SCHEDULE, "off", {"next_event": next_event})
    async_mock_service(
        hass,
        "schedule",
        "get_schedule",
        response={SCHEDULE: {day: MORNING_BLOCK for day in WEEKDAY_NAMES}},
        supports_response=SupportsResponse.ONLY,
    )


async def test_preheats_when_warmup_needs_longer_than_time_left(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _night_before_schedule(hass, freezer)
    coordinator = _coordinator(hass)
    zone = _zone(hass, current_temp=18.0)  # 1°C x 80 min > 60 min left
    coordinator.zones = {zone.name: zone}

    await coordinator._async_refresh_schedules()
    coordinator._update_zone_demands(30.0)

    assert zone.adaptive_start_active is True
    assert zone.setpoint == 19.0
    assert zone.demand > 0


async def test_waits_when_warmup_fits_in_time_left(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _night_before_schedule(hass, freezer)
    coordinator = _coordinator(hass)
    zone = _zone(hass, current_temp=18.5)  # 0.5°C x 80 min = 40 min < 60 min left
    coordinator.zones = {zone.name: zone}

    await coordinator._async_refresh_schedules()
    coordinator._update_zone_demands(30.0)

    assert zone.adaptive_start_active is False
    assert zone.setpoint == 15.0
