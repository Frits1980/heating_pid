# Changelog

All notable changes to the EMS Zone Master integration will be documented in this file.

## [Unreleased]

### Added

- **Away mode**: Automatic temperature reduction when nobody is home based on presence entity
- **Zone away temperature**: Per-zone configuration for away mode target temperature
- **Presence entity**: Global setting for tracking home/away state
- **Away delay**: Configurable delay before activating away mode (default 30 minutes)
- **Flow test switch** (`switch.*_flow_test`): For hydraulic balancing. Opens all configured test valves, starts the boiler pump after a delay (default 15 min) using a low flow setpoint (default 30°C), and pauses all automatic boiler, valve and PID control while on. Switches itself off after a timeout (default 120 min) and restores valves that were closed before. Configure via Options → Flow test.
- Pytest test suite (`tests/`) using `pytest-homeassistant-custom-component`
- **Preheat before every rising schedule step**: adaptive start now also works for a warmer block inside an active schedule (e.g. 18°C → 19°C at 13:30), not only when the schedule turns on.
- **Early stop before falling steps**: before the schedule ends or steps to a cooler block, heating stops early so the room drops at most 0.5°C (`EARLY_STOP_ALLOWED_DROP`) by the step, capped at 60 min early. The lead time uses a learned passive cooldown factor (min/°C while the valve is closed and the window shut), persisted like the warmup factor. Climate entities expose `adaptive_stop` and `cooldown_factor`.

### Changed

- **Preheat timing per schedule step**: each rising step (e.g. "07:30 → 18°C") now remembers its last 7 measured heating times (stored in `.storage/heating_pid.json`). Preheat starts the average of those times before the step and stops once the room reaches the step's temperature; the time is measured until the target is reached, also when that is after the step began. This replaces the live minutes-per-°C recalculation, which switched preheat off mid-way, ignored the slow start of underfloor heating and learned too-short warmup times. Steps without measurements yet still use the warmup factor.
- Improved type safety with proper type annotations throughout codebase
- Added `types.py` for central type definitions
- Mypy configuration in `pyproject.toml` for strict type checking
- Made `dt` parameter explicit in PID controller for better time control
- Improved error handling in service calls with `_safe_service_call` helper
- Heater entities can now be configured via options flow

### Fixed

- **Cooldown no longer locks the heating out for hours**: the low delta-T cooldown started right after the boiler stopped or relit its own flame (when flow and return are always close), then closed the valves and stopped the pump so delta-T could never recover. It only ended once the boiler water cooled below the minimum flow temperature, often 1-2 hours later. Live data showed 197 such pauses in three weeks (about 100 hours), all false alarms. Cooldown now only judges delta-T after the flame has burned for 5 minutes (new optional **Burner Flame** entity, e.g. `binary_sensor.boiler_burngas`) and always ends after 15 minutes (`MAX_COOLDOWN_MINUTES`). Without a flame entity the old delta-T check still applies, but capped at 15 minutes.

- **Integration failed after HA restart**: when the boiler/sensor entities (EMS-ESP) were not loaded yet at startup, setup failed permanently and only re-submitting the Heater Entities form recovered it. Setup now raises `ConfigEntryNotReady`, so HA retries automatically until the entities exist. (Restores the fix from #3, lost when a Gitea mirror reset `main`.)
- **Manual setpoint blocked morning preheat**: a manual setpoint (e.g. set by a night-mode automation) only ended when the schedule switched on, so preheating could never start before it. It now also ends as soon as preheating for the next schedule step starts.
- **Adaptive start never preheated**: the next schedule block's temperature was only read while the schedule was already on, so preheating before a block (and synchronized starts) never triggered. The full schedule is now fetched via `schedule.get_schedule` each cycle, so zones start early using their learned warmup factor.
- Anti-windup logic now correctly includes D-term in potential output calculation
- Integral windup issue that caused demand to stick at 100%
- Integral values are now validated when restored from storage (max 300)

## [0.5.0] - 2025-01-15

### Added

- Quiet mode: Limits flow temperature during first heating block of the day
- Quiet mode ramp-up: Gradual temperature increase over configurable time
- Heater entities options step in configuration flow

### Fixed

- Manual setpoint now correctly persists across schedule transitions
- Schedule parser now handles `datetime.time` objects properly

## [0.4.0] - 2025-01-10

### Added

- Smart synchronization: Coordinates zone starts to improve efficiency
- Adaptive start preheating based on learned warmup factors
- Schedule state tracking for manual setpoint expiration

## [0.3.0] - 2025-01-05

### Added

- Live PID tuning via number entities (Kp, Ki, Kd, Ke per zone)
- Master status sensor with detailed system information
- Target flow temperature sensor
- Total demand sensor

## [0.2.0] - 2024-12-20

### Added

- Multi-zone temperature management
- PID-based demand calculation
- Schedule integration with Home Assistant schedule helpers
- Window detection and setpoint reduction
- Solar power limiting
- Efficiency cooldown mode
- Valve maintenance cycling
- Time-to-target estimation with warmup learning

## [0.1.0] - 2024-12-01

### Added

- Initial release
- Basic heater control via EMS-ESP
- Single zone support
- Flow temperature modulation
