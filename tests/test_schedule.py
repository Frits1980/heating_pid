"""Tests for reading the next schedule block's setpoint (adaptive start)."""

from __future__ import annotations

from datetime import UTC, datetime

from homeassistant.core import HomeAssistant, SupportsResponse
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.heating_pid.schedule import ScheduleReader

SCHEDULE = "schedule.first_floor"
MONDAY_EVENING = datetime(2026, 12, 7, 20, 0, tzinfo=UTC)
TUESDAY_NIGHT = datetime(2026, 12, 8, 3, 0, tzinfo=UTC)

SCHEDULE_DATA = {
    "monday": [
        {"from": "06:00:00", "to": "13:30:00", "data": {"temp": 18}},
        {"from": "13:30:00", "to": "17:30:00", "data": {"temp": 19}},
    ],
    "tuesday": [
        {"from": "06:00:00", "to": "16:00:00", "data": {"temp": "19,5"}},
        {"from": "16:00:00", "to": "17:30:00", "data": {"temp": 19}},
    ],
}


def _reader_with_schedule_off(hass: HomeAssistant) -> ScheduleReader:
    hass.states.async_set(SCHEDULE, "off")
    async_mock_service(
        hass,
        "schedule",
        "get_schedule",
        response={SCHEDULE: SCHEDULE_DATA},
        supports_response=SupportsResponse.ONLY,
    )
    return ScheduleReader(hass, SCHEDULE, default_setpoint=15.0)


async def test_next_block_setpoint_known_while_schedule_off(hass: HomeAssistant) -> None:
    reader = _reader_with_schedule_off(hass)

    await reader.async_refresh()

    assert reader.get_next_block_setpoint(TUESDAY_NIGHT) == 19.5


async def test_next_block_setpoint_looks_at_tomorrow(hass: HomeAssistant) -> None:
    reader = _reader_with_schedule_off(hass)

    await reader.async_refresh()

    assert reader.get_next_block_setpoint(MONDAY_EVENING) == 19.5


async def test_next_block_setpoint_unknown_before_refresh(hass: HomeAssistant) -> None:
    reader = _reader_with_schedule_off(hass)

    assert reader.get_next_block_setpoint(TUESDAY_NIGHT) is None
