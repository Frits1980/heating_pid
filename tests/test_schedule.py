"""Tests for reading the setpoint of the schedule's next transition."""

from __future__ import annotations

from datetime import datetime

from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.heating_pid.schedule import ScheduleReader

SCHEDULE = "schedule.ground_floor"

SCHEDULE_DATA = {
    "monday": [
        {"from": "06:00:00", "to": "11:00:00", "data": {"temp": "18,5"}},
        {"from": "11:00:00", "to": "15:00:00", "data": {"temp": "19,5"}},
        {"from": "15:00:00", "to": "20:00:00", "data": {"temp": 20}},
    ],
    "tuesday": [
        {"from": "06:00:00", "to": "20:00:00", "data": {"temp": 19}},
    ],
}


def _at(day: int, hour: int) -> datetime:
    return datetime(2026, 12, day, hour, 0, tzinfo=dt_util.get_default_time_zone())


def _reader(hass: HomeAssistant, state: str, next_event: datetime) -> ScheduleReader:
    hass.states.async_set(SCHEDULE, state, {"next_event": next_event})
    async_mock_service(
        hass,
        "schedule",
        "get_schedule",
        response={SCHEDULE: SCHEDULE_DATA},
        supports_response=SupportsResponse.ONLY,
    )
    return ScheduleReader(hass, SCHEDULE, default_setpoint=15.0)


async def test_next_setpoint_while_off_is_next_block(hass: HomeAssistant) -> None:
    reader = _reader(hass, "off", next_event=_at(7, 6))  # Monday 06:00

    await reader.async_refresh()

    assert reader.get_next_setpoint() == (_at(7, 6), 18.5)


async def test_next_setpoint_inside_block_is_following_block(hass: HomeAssistant) -> None:
    reader = _reader(hass, "on", next_event=_at(7, 11))  # Monday 11:00 step

    await reader.async_refresh()

    assert reader.get_next_setpoint() == (_at(7, 11), 19.5)


async def test_next_setpoint_at_end_of_last_block_is_default(hass: HomeAssistant) -> None:
    reader = _reader(hass, "on", next_event=_at(7, 20))  # Monday 20:00 end

    await reader.async_refresh()

    assert reader.get_next_setpoint() == (_at(7, 20), 15.0)


async def test_next_setpoint_unknown_before_refresh(hass: HomeAssistant) -> None:
    reader = _reader(hass, "off", next_event=_at(7, 6))

    assert reader.get_next_setpoint() is None
