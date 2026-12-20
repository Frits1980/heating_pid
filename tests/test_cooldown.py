"""Tests for the low delta-T cooldown guard.

Scenarios use values measured on the live boiler on 2026-12-20, when the
old logic locked the heating out from 09:55 to 12:02 while all zones
were below their setpoint.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from homeassistant.core import HomeAssistant, State
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.heating_pid.const import MAX_COOLDOWN_MINUTES
from custom_components.heating_pid.cooldown import CooldownGuard, flame_minutes
from custom_components.heating_pid.heater_controller import HeaterController

START = datetime(2026, 12, 20, 8, 55, tzinfo=UTC)
FLAME = "binary_sensor.boiler_burngas"


def _guard() -> CooldownGuard:
    return CooldownGuard(min_egress=30.0, hysteresis=2.0)


def test_flame_off_does_not_enter_cooldown() -> None:
    # 08:55: boiler stopped its own flame at setpoint, flow falls to return.
    assert _guard().update(38.8, 36.5, 100.0, True, 0.0, START) is False


def test_flame_just_ignited_does_not_enter_cooldown() -> None:
    # Right after (re)ignition flow and return are still close together.
    assert _guard().update(31.0, 27.0, 100.0, True, 0.3, START) is False


def test_steady_flame_with_low_delta_t_enters_cooldown() -> None:
    assert _guard().update(45.0, 42.0, 100.0, True, 6.0, START) is True


def test_cooldown_ends_after_max_duration_even_if_water_stays_warm() -> None:
    # 09:15: pump stopped, flow 34.6 / return 34.2 - delta-T can never recover.
    guard = _guard()
    assert guard.update(45.0, 42.0, 100.0, True, 6.0, START) is True
    still = START + timedelta(minutes=MAX_COOLDOWN_MINUTES - 1)
    assert guard.update(34.6, 34.2, 100.0, False, 0.0, still) is True
    ended = START + timedelta(minutes=MAX_COOLDOWN_MINUTES)
    assert guard.update(34.6, 34.2, 100.0, False, 0.0, ended) is False


def test_without_flame_sensor_delta_t_check_still_works_but_is_capped() -> None:
    guard = _guard()
    assert guard.update(38.8, 36.5, 100.0, True, None, START) is True
    ended = START + timedelta(minutes=MAX_COOLDOWN_MINUTES)
    assert guard.update(34.6, 34.2, 100.0, False, None, ended) is False


def test_flame_minutes_uses_last_change_so_short_gaps_are_not_missed() -> None:
    # Flame relit 20 s ago after a 20 s gap that fell between two updates.
    relit = State(FLAME, "on", last_changed=START - timedelta(seconds=20))
    assert flame_minutes(relit, START) == 20 / 60


def test_flame_minutes_is_zero_when_off_or_unavailable() -> None:
    assert flame_minutes(State(FLAME, "off"), START) == 0.0
    assert flame_minutes(State(FLAME, "unavailable"), START) == 0.0
    assert flame_minutes(None, START) == 0.0


async def test_heater_keeps_heating_when_flame_is_off(hass: HomeAssistant) -> None:
    async_mock_service(hass, "number", "set_value")
    controller = HeaterController(hass, "number.boiler_selflowtemp", 30.0, 45.0, 10.0)
    await controller.set_flow_temperature(45.0)

    target, cooldown = controller.calculate_target_flow_temp(
        100.0, 38.8, 36.5, False, None, START, flame_minutes=0.0
    )

    assert cooldown is False
    assert target == 45.0
