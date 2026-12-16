"""Tests that zones preheat before rising schedule steps and stop early before falling ones."""

from __future__ import annotations

from datetime import datetime, timedelta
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
    INITIAL_COOLDOWN_GUESS,
)
from custom_components.heating_pid.coordinator import (
    EmsZoneMasterCoordinator,
    ZoneState,
)
from custom_components.heating_pid.pid import PIDController
from custom_components.heating_pid.preheat import StepPreheat
from custom_components.heating_pid.schedule import WEEKDAY_NAMES, ScheduleReader
from custom_components.heating_pid.store import EmsZoneMasterStore

SCHEDULE = "schedule.first_floor"
DEFAULT_SETPOINT = 15.0
# Every day: 18°C from 06:00, rising to 19°C at 13:30, schedule off at 17:30
DAY_BLOCKS = [
    {"from": "06:00:00", "to": "13:30:00", "data": {"temp": 18}},
    {"from": "13:30:00", "to": "17:30:00", "data": {"temp": 19}},
]


def _local(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 8, hour, minute, tzinfo=dt_util.get_default_time_zone())


async def _setup(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    now: datetime,
    next_event: datetime,
    current_temp: float,
    active_temp: float | None = None,
) -> tuple[EmsZoneMasterCoordinator, ZoneState]:
    """Build a coordinator with one scheduled zone, frozen at `now`."""
    freezer.move_to(now)
    if active_temp is None:
        hass.states.async_set(SCHEDULE, "off", {"next_event": next_event})
    else:
        hass.states.async_set(
            SCHEDULE, "on", {"next_event": next_event, "temp": active_temp}
        )
    async_mock_service(
        hass,
        "schedule",
        "get_schedule",
        response={SCHEDULE: {day: DAY_BLOCKS for day in WEEKDAY_NAMES}},
        supports_response=SupportsResponse.ONLY,
    )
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
    coordinator = EmsZoneMasterCoordinator(hass, entry, MagicMock())
    zone = ZoneState(
        "first_floor", "sensor.temp", "switch.valve", DEFAULT_SETPOINT, PIDController()
    )
    zone.schedule_reader = ScheduleReader(hass, SCHEDULE, DEFAULT_SETPOINT)
    zone.current_temp = current_temp
    zone.warmup_factor = 80.0  # minutes per °C heating
    zone.cooldown_factor = 80.0  # minutes per °C passive cooling
    coordinator.zones = {zone.name: zone}
    await coordinator._async_refresh_schedules()
    return coordinator, zone


async def test_preheats_before_schedule_starts(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    # 1°C x 80 min = 80 min needed, 60 min left
    coordinator, zone = await _setup(hass, freezer, _local(5), _local(6), 17.0)

    coordinator._update_zone_demands(30.0)

    assert zone.adaptive_start_active is True
    assert zone.setpoint == 18.0
    assert zone.demand > 0


async def test_waits_when_warmup_fits_before_schedule_starts(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    # 0.5°C x 80 min = 40 min needed, 60 min left
    coordinator, zone = await _setup(hass, freezer, _local(5), _local(6), 17.5)

    coordinator._update_zone_demands(30.0)

    assert zone.adaptive_start_active is False
    assert zone.setpoint == DEFAULT_SETPOINT


async def test_preheats_before_rising_step_inside_schedule(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    # 18 -> 19°C at 13:30: 80 min needed, 30 min left
    coordinator, zone = await _setup(
        hass, freezer, _local(13), _local(13, 30), 18.0, active_temp=18.0
    )

    coordinator._update_zone_demands(30.0)

    assert zone.adaptive_start_active is True
    assert zone.setpoint == 19.0


async def test_stops_early_before_schedule_ends(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    # Allowed 0.5°C drop x 80 min/°C = stop 40 min early; 30 min left
    coordinator, zone = await _setup(
        hass, freezer, _local(17), _local(17, 30), 19.0, active_temp=19.0
    )

    coordinator._update_zone_demands(30.0)

    assert zone.adaptive_stop_active is True
    assert zone.setpoint == DEFAULT_SETPOINT
    assert zone.demand == 0


async def test_learns_cooldown_factor_while_cooling_without_heat(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    coordinator, zone = await _setup(hass, freezer, _local(20), _local(6), 20.0)
    zone.cooldown_factor = INITIAL_COOLDOWN_GUESS

    coordinator._update_zone_demands(30.0)
    freezer.tick(timedelta(minutes=40))
    zone.current_temp = 19.5
    coordinator._update_zone_demands(30.0)

    # Measured 80 min/°C, smoothed with alpha 0.3
    assert zone.cooldown_factor == 0.3 * 80.0 + 0.7 * INITIAL_COOLDOWN_GUESS


async def test_manual_setpoint_ends_when_preheat_starts(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    # Night button set a manual 16°C; 1°C x 80 min needed, 60 min left
    coordinator, zone = await _setup(hass, freezer, _local(5), _local(6), 17.0)
    zone.manual_setpoint = 16.0
    zone.manual_setpoint_schedule_state = False

    coordinator._update_zone_demands(30.0)

    assert zone.manual_setpoint is None
    assert zone.adaptive_start_active is True
    assert zone.setpoint == 18.0


async def test_manual_setpoint_kept_until_preheat_is_due(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    # 0.5°C x 80 min = 40 min needed, 60 min left
    coordinator, zone = await _setup(hass, freezer, _local(5), _local(6), 17.5)
    zone.manual_setpoint = 16.0
    zone.manual_setpoint_schedule_state = False

    coordinator._update_zone_demands(30.0)

    assert zone.manual_setpoint == 16.0
    assert zone.setpoint == 16.0


async def test_preheat_start_follows_measured_heating_time_of_the_step(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    # Warmup factor alone would start now (80 min needed, 60 left); history says 30 min
    coordinator, zone = await _setup(hass, freezer, _local(5), _local(6), 17.0)
    zone.preheat = StepPreheat({"06:00@18": [20.0, 40.0]})

    coordinator._update_zone_demands(30.0)
    assert zone.adaptive_start_active is False

    freezer.move_to(_local(5, 35))
    coordinator._update_zone_demands(30.0)
    assert zone.adaptive_start_active is True
    assert zone.setpoint == 18.0


async def test_step_heating_times_are_persisted(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    coordinator, zone = await _setup(hass, freezer, _local(5), _local(6), 17.0)
    coordinator.store = EmsZoneMasterStore(hass)
    zone.preheat = StepPreheat({"06:00@18": [42.0]})

    await coordinator._do_persist_state()

    assert coordinator.store.get_preheat_history("first_floor") == {"06:00@18": [42.0]}
