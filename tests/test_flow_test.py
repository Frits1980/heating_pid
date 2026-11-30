"""Tests for the flow-test (hydraulic balancing) controller."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.heating_pid.flow_test import FlowTestController, FlowTestPhase

HEATER = "number.boiler_selflowtemp"
START = datetime(2026, 11, 28, 10, 0, tzinfo=UTC)


def _controller(hass: HomeAssistant, valves: list[str]) -> FlowTestController:
    return FlowTestController(
        hass,
        heater_entity_id=HEATER,
        valve_entity_ids=valves,
        flow_temp=30.0,
        pump_delay=15,
        timeout=120,
    )


async def test_inactive_apply_does_nothing(hass: HomeAssistant) -> None:
    number_calls = async_mock_service(hass, "number", "set_value")
    controller = _controller(hass, ["switch.valve_a"])

    assert await controller.async_apply(START) is False
    assert controller.phase(START) is FlowTestPhase.OFF
    assert number_calls == []


async def test_start_opens_closed_valves_and_holds_boiler_off(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.valve_a", "off")
    hass.states.async_set("switch.valve_b", "on")
    hass.states.async_set("valve.valve_c", "closed")
    switch_on = async_mock_service(hass, "switch", "turn_on")
    valve_open = async_mock_service(hass, "valve", "open_valve")
    number_calls = async_mock_service(hass, "number", "set_value")
    controller = _controller(hass, ["switch.valve_a", "switch.valve_b", "valve.valve_c"])

    controller.start(START)
    assert await controller.async_apply(START) is True

    assert controller.phase(START) is FlowTestPhase.VALVES_OPENING
    assert [c.data["entity_id"] for c in switch_on] == ["switch.valve_a"]
    assert [c.data["entity_id"] for c in valve_open] == ["valve.valve_c"]
    assert number_calls[-1].data == {"entity_id": HEATER, "value": 0.0}


async def test_pump_starts_after_delay(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.valve_a", "on")
    number_calls = async_mock_service(hass, "number", "set_value")
    controller = _controller(hass, ["switch.valve_a"])

    controller.start(START)
    await controller.async_apply(START + timedelta(minutes=14, seconds=59))
    assert number_calls[-1].data["value"] == 0.0

    later = START + timedelta(minutes=15)
    assert await controller.async_apply(later) is True
    assert controller.phase(later) is FlowTestPhase.PUMP_RUNNING
    assert number_calls[-1].data == {"entity_id": HEATER, "value": 30.0}


async def test_reopens_valve_closed_by_something_else(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.valve_a", "on")
    switch_on = async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "number", "set_value")
    controller = _controller(hass, ["switch.valve_a"])

    controller.start(START)
    await controller.async_apply(START)
    assert switch_on == []

    hass.states.async_set("switch.valve_a", "off")
    await controller.async_apply(START + timedelta(minutes=1))
    assert [c.data["entity_id"] for c in switch_on] == ["switch.valve_a"]


async def test_stop_restores_only_valves_that_were_closed(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.valve_a", "off")
    hass.states.async_set("switch.valve_b", "on")
    hass.states.async_set("valve.valve_c", "closed")
    async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "valve", "open_valve")
    switch_off = async_mock_service(hass, "switch", "turn_off")
    valve_close = async_mock_service(hass, "valve", "close_valve")
    number_calls = async_mock_service(hass, "number", "set_value")
    controller = _controller(hass, ["switch.valve_a", "switch.valve_b", "valve.valve_c"])

    controller.start(START)
    await controller.async_apply(START)
    await controller.async_stop()

    assert controller.active is False
    assert [c.data["entity_id"] for c in switch_off] == ["switch.valve_a"]
    assert [c.data["entity_id"] for c in valve_close] == ["valve.valve_c"]
    assert number_calls[-1].data == {"entity_id": HEATER, "value": 0.0}


async def test_times_out_and_resumes_normal_control(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.valve_a", "off")
    async_mock_service(hass, "switch", "turn_on")
    switch_off = async_mock_service(hass, "switch", "turn_off")
    async_mock_service(hass, "number", "set_value")
    controller = _controller(hass, ["switch.valve_a"])

    controller.start(START)
    await controller.async_apply(START)

    expired = START + timedelta(minutes=120)
    assert await controller.async_apply(expired) is False
    assert controller.active is False
    assert [c.data["entity_id"] for c in switch_off] == ["switch.valve_a"]


async def test_attributes_report_schedule(hass: HomeAssistant) -> None:
    controller = _controller(hass, ["switch.valve_a"])
    hass.states.async_set("switch.valve_a", "on")

    controller.start(START)

    assert controller.pump_starts_at == START + timedelta(minutes=15)
    assert controller.ends_at == START + timedelta(minutes=120)
