"""Sensor platform for Anova Precision Oven."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
import logging
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    UnitOfElectricPotential,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import AnovaOvenConfigEntry, AnovaOvenCoordinator
from .entity import AnovaOvenEntity

_LOGGER = logging.getLogger(__name__)


def _get_nested(state: dict, *keys: str, default: Any = None) -> Any:
    """Safely traverse nested dicts."""
    current = state
    for key in keys:
        if not isinstance(current, dict):
            return default
        current = current.get(key)
        if current is None:
            return default
    return current


@dataclass(frozen=True, kw_only=True)
class AnovaOvenSensorDescription(SensorEntityDescription):
    """Describes an Anova Oven sensor."""

    value_fn: Callable[[dict[str, Any]], Any]
    extra_attrs_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    available_fn: Callable[[dict[str, Any]], bool] | None = None


SENSOR_DESCRIPTIONS: tuple[AnovaOvenSensorDescription, ...] = (
    AnovaOvenSensorDescription(
        key="temp_dry",
        name="Dry temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda s: _get_nested(
            s, "nodes", "temperatureBulbs", "dry", "current", "celsius"
        ),
        extra_attrs_fn=lambda s: {
            "setpoint_celsius": _get_nested(
                s, "nodes", "temperatureBulbs", "dry", "setpoint", "celsius"
            ),
            "setpoint_fahrenheit": _get_nested(
                s, "nodes", "temperatureBulbs", "dry", "setpoint", "fahrenheit"
            ),
            "fahrenheit": _get_nested(
                s, "nodes", "temperatureBulbs", "dry", "current", "fahrenheit"
            ),
        },
    ),
    AnovaOvenSensorDescription(
        key="temp_wet",
        name="Wet temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda s: _get_nested(
            s, "nodes", "temperatureBulbs", "wet", "current", "celsius"
        ),
        extra_attrs_fn=lambda s: {
            "setpoint_celsius": _get_nested(
                s, "nodes", "temperatureBulbs", "wet", "setpoint", "celsius"
            ),
            "setpoint_fahrenheit": _get_nested(
                s, "nodes", "temperatureBulbs", "wet", "setpoint", "fahrenheit"
            ),
            "fahrenheit": _get_nested(
                s, "nodes", "temperatureBulbs", "wet", "current", "fahrenheit"
            ),
        },
    ),
    AnovaOvenSensorDescription(
        key="probe_temp",
        name="Probe temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        available_fn=lambda s: bool(
            _get_nested(s, "nodes", "temperatureProbe", "connected")
        ),
        value_fn=lambda s: _get_nested(
            s, "nodes", "temperatureProbe", "current", "celsius"
        )
        if _get_nested(s, "nodes", "temperatureProbe", "connected")
        else None,
        extra_attrs_fn=lambda s: {
            "connected": _get_nested(
                s, "nodes", "temperatureProbe", "connected", default=False
            ),
            "setpoint_celsius": _get_nested(
                s, "nodes", "temperatureProbe", "setpoint", "celsius"
            ),
            "setpoint_fahrenheit": _get_nested(
                s, "nodes", "temperatureProbe", "setpoint", "fahrenheit"
            ),
            "fahrenheit": _get_nested(
                s, "nodes", "temperatureProbe", "current", "fahrenheit"
            ),
        },
    ),
    AnovaOvenSensorDescription(
        key="humidity",
        name="Humidity",
        device_class=SensorDeviceClass.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda s: _humidity_value(s, "current"),
        extra_attrs_fn=lambda s: {
            "steam_mode": _get_nested(s, "nodes", "steamGenerators", "mode"),
        },
    ),
    AnovaOvenSensorDescription(
        key="timer",
        name="Timer",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        value_fn=lambda s: _timer_value(s),
        extra_attrs_fn=lambda s: {
            "mode": _get_nested(s, "nodes", "timer", "mode"),
            "initial": _get_nested(s, "nodes", "timer", "initial"),
            "started_at": _get_nested(s, "nodes", "timer", "startedAtTimestamp"),
        },
    ),
    AnovaOvenSensorDescription(
        key="mode",
        name="Mode",
        icon="mdi:chef-hat",
        value_fn=lambda s: _get_nested(s, "state", "mode"),
        extra_attrs_fn=lambda s: {
            "temperature_mode": _get_nested(s, "nodes", "temperatureBulbs", "mode"),
            "temperature_unit": _get_nested(s, "state", "temperatureUnit"),
            "firmware_version": _get_nested(s, "systemInfo", "firmwareVersion"),
            "hardware_version": _get_nested(s, "systemInfo", "hardwareVersion"),
        },
    ),
    AnovaOvenSensorDescription(
        key="dry_setpoint",
        name="Dry temperature setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda s: _get_nested(
            s, "nodes", "temperatureBulbs", "dry", "setpoint", "celsius"
        ),
    ),
    AnovaOvenSensorDescription(
        key="wet_setpoint",
        name="Wet temperature setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        available_fn=lambda s: _get_nested(
            s, "nodes", "temperatureBulbs", "mode"
        )
        == "wet",
        value_fn=lambda s: _get_nested(
            s, "nodes", "temperatureBulbs", "wet", "setpoint", "celsius"
        ),
    ),
    AnovaOvenSensorDescription(
        key="probe_setpoint",
        name="Probe temperature setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        available_fn=lambda s: bool(
            _get_nested(s, "nodes", "temperatureProbe", "connected")
        ),
        value_fn=lambda s: _get_nested(
            s, "nodes", "temperatureProbe", "setpoint", "celsius"
        ),
    ),
    AnovaOvenSensorDescription(
        key="humidity_setpoint",
        name="Humidity setpoint",
        device_class=SensorDeviceClass.HUMIDITY,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda s: _humidity_value(s, "setpoint"),
    ),
    AnovaOvenSensorDescription(
        key="fan_speed",
        name="Fan speed",
        icon="mdi:fan",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: _fan_speed_value(s),
        extra_attrs_fn=lambda s: {
            "raw_speed": _get_nested(s, "nodes", "fan", "speed"),
        },
    ),
    AnovaOvenSensorDescription(
        key="rack_position",
        name="Rack position",
        icon="mdi:grid",
        value_fn=lambda s: _rack_position_value(s),
    ),
    AnovaOvenSensorDescription(
        key="timer_start_type",
        name="Timer start type",
        icon="mdi:timer-cog",
        value_fn=lambda s: _timer_start_type_value(s),
    ),
    AnovaOvenSensorDescription(
        key="heating_elements",
        name="Heating elements",
        icon="mdi:heating-coil",
        value_fn=lambda s: _heating_elements_value(s),
        extra_attrs_fn=lambda s: {
            "top": _get_nested(
                s, "nodes", "heatingElements", "top", "on", default=False
            ),
            "bottom": _get_nested(
                s, "nodes", "heatingElements", "bottom", "on", default=False
            ),
            "rear": _get_nested(
                s, "nodes", "heatingElements", "rear", "on", default=False
            ),
        },
    ),
    AnovaOvenSensorDescription(
        key="firmware",
        name="Firmware version",
        icon="mdi:chip",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(s, "systemInfo", "firmwareVersion"),
    ),
    AnovaOvenSensorDescription(
        key="hardware",
        name="Hardware version",
        icon="mdi:chip",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(s, "systemInfo", "hardwareVersion"),
    ),
    AnovaOvenSensorDescription(
        key="cook_session",
        name="Cook session",
        icon="mdi:chef-hat",
        value_fn=lambda s: (
            s.get("cookId") or _get_nested(s, "cook", "cookId") or "idle"
        ),
        extra_attrs_fn=lambda s: _cook_session_attrs(s),
    ),
    # --- Additional Precision Oven 2 sensors ---
    AnovaOvenSensorDescription(
        key="temp_dry_top",
        name="Dry top temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda s: _get_nested(
            s, "nodes", "temperatureBulbs", "dryTop", "current", "celsius"
        ),
    ),
    AnovaOvenSensorDescription(
        key="temp_dry_bottom",
        name="Dry bottom temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda s: _get_nested(
            s, "nodes", "temperatureBulbs", "dryBottom", "current", "celsius"
        ),
    ),
    AnovaOvenSensorDescription(
        key="boiler_temp",
        name="Boiler temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(
            s, "nodes", "steamGenerators", "boiler", "celsius"
        ),
    ),
    AnovaOvenSensorDescription(
        key="evaporator_temp",
        name="Evaporator temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(
            s, "nodes", "steamGenerators", "evaporator", "celsius"
        ),
    ),
    AnovaOvenSensorDescription(
        key="display_board_temp",
        name="Display board temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(s, "nodes", "displayBoard", "celsius"),
    ),
    AnovaOvenSensorDescription(
        key="total_heating_power",
        name="Total heating power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        value_fn=lambda s: _total_heating_power(s),
        extra_attrs_fn=lambda s: {
            k: v
            for k, v in {
                "top_watts": _get_nested(s, "nodes", "heatingElements", "top", "watts"),
                "bottom_watts": _get_nested(
                    s, "nodes", "heatingElements", "bottom", "watts"
                ),
                "rear_watts": _get_nested(
                    s, "nodes", "heatingElements", "rear", "watts"
                ),
                "boiler_watts": _get_nested(
                    s, "nodes", "steamGenerators", "boiler", "watts"
                ),
                "evaporator_watts": _get_nested(
                    s, "nodes", "steamGenerators", "evaporator", "watts"
                ),
            }.items()
            if v is not None
        },
    ),
    AnovaOvenSensorDescription(
        key="top_element_power",
        name="Top element power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(s, "nodes", "heatingElements", "top", "watts"),
    ),
    AnovaOvenSensorDescription(
        key="bottom_element_power",
        name="Bottom element power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(
            s, "nodes", "heatingElements", "bottom", "watts"
        ),
    ),
    AnovaOvenSensorDescription(
        key="rear_element_power",
        name="Rear element power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(s, "nodes", "heatingElements", "rear", "watts"),
    ),
    AnovaOvenSensorDescription(
        key="boiler_power",
        name="Boiler power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(
            s, "nodes", "steamGenerators", "boiler", "watts"
        ),
    ),
    AnovaOvenSensorDescription(
        key="evaporator_power",
        name="Evaporator power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(
            s, "nodes", "steamGenerators", "evaporator", "watts"
        ),
    ),
    AnovaOvenSensorDescription(
        key="top_element_hours",
        name="Top element usage",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfTime.HOURS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(
            s, "nodes", "heatingElements", "top", "usageHours"
        ),
    ),
    AnovaOvenSensorDescription(
        key="bottom_element_hours",
        name="Bottom element usage",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfTime.HOURS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(
            s, "nodes", "heatingElements", "bottom", "usageHours"
        ),
    ),
    AnovaOvenSensorDescription(
        key="rear_element_hours",
        name="Rear element usage",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfTime.HOURS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(
            s, "nodes", "heatingElements", "rear", "usageHours"
        ),
    ),
    AnovaOvenSensorDescription(
        key="boiler_hours",
        name="Boiler usage",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfTime.HOURS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(
            s, "nodes", "steamGenerators", "boiler", "usageHours"
        ),
    ),
    AnovaOvenSensorDescription(
        key="evaporator_hours",
        name="Evaporator usage",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfTime.HOURS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(
            s, "nodes", "steamGenerators", "evaporator", "usageHours"
        ),
    ),
    AnovaOvenSensorDescription(
        key="exhaust_fan_speed",
        name="Exhaust fan speed",
        icon="mdi:fan",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(s, "nodes", "exhaustFan", "speed"),
    ),
    AnovaOvenSensorDescription(
        key="display_fan_speed",
        name="Display fan speed",
        icon="mdi:fan",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(s, "nodes", "displayFan", "speed"),
    ),
    AnovaOvenSensorDescription(
        key="led_fan_speed",
        name="LED fan speed",
        icon="mdi:fan",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(s, "nodes", "ledFan", "speed"),
    ),
    AnovaOvenSensorDescription(
        key="power_mains",
        name="Mains voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(s, "systemInfo", "powerMains"),
    ),
    AnovaOvenSensorDescription(
        key="power_hertz",
        name="Mains frequency",
        device_class=SensorDeviceClass.FREQUENCY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(s, "systemInfo", "powerHertz"),
    ),
    AnovaOvenSensorDescription(
        key="flash_free",
        name="Flash free",
        icon="mdi:memory",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(s, "systemInfo", "flashFree"),
    ),
    AnovaOvenSensorDescription(
        key="ram_free",
        name="RAM free",
        icon="mdi:memory",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(s, "systemInfo", "ramFree"),
    ),
    AnovaOvenSensorDescription(
        key="release_track",
        name="Release track",
        icon="mdi:tag",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: _get_nested(s, "systemInfo", "releaseTrack"),
    ),
)


def _humidity_value(state: dict[str, Any], field: str) -> Any:
    """Return humidity or steam percentage value for v1 and v2 ovens."""
    val = _get_nested(state, "nodes", "steamGenerators", "relativeHumidity", field)
    if val is not None:
        return val
    return _get_nested(state, "nodes", "steamGenerators", "steamPercentage", field)


def _fan_speed_value(state: dict[str, Any]) -> int | float | None:
    """Return numeric fan speed percentage for both v1 numeric and v2 string speeds."""
    speed = _get_nested(state, "nodes", "fan", "speed")
    if isinstance(speed, (int, float)):
        return speed
    if isinstance(speed, str):
        mapping = {
            "off": 0,
            "low": 25,
            "mid": 50,
            "medium": 50,
            "high": 100,
        }
        mapped = mapping.get(speed.lower())
        if mapped is not None:
            return mapped
        try:
            return float(speed)
        except ValueError:
            return None
    return None


def _timer_value(state: dict[str, Any]) -> int | None:
    """Return remaining timer seconds for v1 (current) and v2 (initial + startedAtTimestamp)."""
    current = _get_nested(state, "nodes", "timer", "current")
    if current is not None:
        return current

    timer = _get_nested(state, "nodes", "timer")
    if not isinstance(timer, dict):
        return None

    mode = timer.get("mode")
    initial = timer.get("initial")
    started_at_str = timer.get("startedAtTimestamp")

    if mode == "running" and started_at_str and isinstance(initial, (int, float)):
        started_at = dt_util.parse_datetime(started_at_str)
        if started_at is not None:
            elapsed = (dt_util.utcnow() - started_at).total_seconds()
            return max(0, round(initial - elapsed))

    if mode == "completed":
        return 0

    if isinstance(initial, (int, float)):
        return int(initial)

    if mode == "idle":
        return 0

    return None


def _get_stages(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return cook stages list from v1 or v2 state."""
    stages = state.get("stages")
    if isinstance(stages, list) and stages:
        return stages
    stages = _get_nested(state, "cook", "stages")
    if isinstance(stages, list) and stages:
        return stages
    return []


def _rack_position_value(state: dict[str, Any]) -> Any:
    """Return rack position from v1 or v2 state, or 'Not set' when absent."""
    if state.get("rackPosition") is not None:
        return state.get("rackPosition")
    stages = _get_stages(state)
    if stages:
        pos = stages[0].get("rackPosition")
        if pos is not None:
            return pos
    return "Not set"


def _timer_start_type_value(state: dict[str, Any]) -> str:
    """Return timer start type for v1 (startType) and v2 (cook stage entry conditions)."""
    start_type = _get_nested(state, "nodes", "timer", "startType")
    if start_type:
        return {
            "when-preheated": "When preheated",
            "immediately": "Immediately",
            "manual": "Manual",
            "on-detection": "On detection",
        }.get(start_type, str(start_type))

    stages = _get_stages(state)
    if stages:
        idx = _get_nested(state, "cook", "activeStageIndex", default=0)
        if not isinstance(idx, int) or idx < 0 or idx >= len(stages):
            idx = 0
        conds = _get_nested(stages[idx], "entry", "conditions", "and")
        if isinstance(conds, dict):
            keys_str = " ".join(conds.keys()).lower()
            if "temperaturebulb" in keys_str:
                return "When preheated"
            if "probe" in keys_str:
                return "On detection"
            if not conds:
                return "Immediately"
            return "Manual"

    return "None"


def _total_heating_power(state: dict[str, Any]) -> int | float | None:
    """Return total active heating wattage across elements and steam generators."""
    values = [
        _get_nested(state, "nodes", "heatingElements", "top", "watts"),
        _get_nested(state, "nodes", "heatingElements", "bottom", "watts"),
        _get_nested(state, "nodes", "heatingElements", "rear", "watts"),
        _get_nested(state, "nodes", "steamGenerators", "boiler", "watts"),
        _get_nested(state, "nodes", "steamGenerators", "evaporator", "watts"),
    ]
    numeric = [v for v in values if isinstance(v, (int, float))]
    return sum(numeric) if numeric else None


def _cook_session_attrs(state: dict[str, Any]) -> dict[str, Any]:
    """Return cook session attributes for v1 and v2."""
    cook = state.get("cook") if isinstance(state.get("cook"), dict) else {}
    stages = _get_stages(state)
    raw = {
        "origin_source": state.get("originSource") or cook.get("originSource"),
        "cook_type": state.get("type") or cook.get("cookableType"),
        "stage_count": len(stages) if stages else None,
        "active_stage_index": cook.get("activeStageIndex"),
        "active_stage_mode": cook.get("activeStageMode"),
    }
    return {k: v for k, v in raw.items() if v is not None}


def _heating_elements_value(state: dict[str, Any]) -> str | None:
    """Compute combined heating elements display value."""
    elements = _get_nested(state, "nodes", "heatingElements")
    if not isinstance(elements, dict):
        return None

    active = []
    if _get_nested(elements, "top", "on", default=False):
        active.append("Top")
    if _get_nested(elements, "bottom", "on", default=False):
        active.append("Bottom")
    if _get_nested(elements, "rear", "on", default=False):
        active.append("Rear")

    if not active:
        return "Off"
    if len(active) == 3:
        return "All"
    return " + ".join(active)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnovaOvenConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Anova Oven sensors based on a config entry."""
    coordinator = entry.runtime_data.coordinator

    known_devices: set[str] = set()

    def create_entities_for_device(device_id: str) -> None:
        if device_id in known_devices:
            return

        known_devices.add(device_id)

        entities: list[AnovaOvenSensor] = []
        for description in SENSOR_DESCRIPTIONS:
            try:
                entities.append(
                    AnovaOvenSensor(coordinator, device_id, description)
                )
            except Exception:
                _LOGGER.error(
                    "Failed to create %s sensor", description.key, exc_info=True
                )

        async_add_entities(entities)
        _LOGGER.debug(
            "Created %d sensor entities for device %s", len(entities), device_id
        )

    for device_id in coordinator.devices:
        create_entities_for_device(device_id)

    @callback
    def handle_coordinator_update() -> None:
        for device_id in coordinator.devices:
            create_entities_for_device(device_id)

    entry.async_on_unload(coordinator.async_add_listener(handle_coordinator_update))


class AnovaOvenSensor(AnovaOvenEntity, SensorEntity):
    """Sensor entity for Anova Precision Oven."""

    entity_description: AnovaOvenSensorDescription

    def __init__(
        self,
        coordinator: AnovaOvenCoordinator,
        device_id: str,
        description: AnovaOvenSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_id)
        self.entity_description = description
        self._attr_unique_id = f"{device_id}_{description.key}"

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        if not super().available:
            return False
        if self.entity_description.available_fn is not None:
            state = self.coordinator.get_device_state(self._device_id)
            if not state:
                return False
            return self.entity_description.available_fn(state)
        return True

    @property
    def native_value(self) -> Any:
        """Return the state of the sensor."""
        state = self.coordinator.get_device_state(self._device_id)
        if not state:
            return None
        return self.entity_description.value_fn(state)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional state attributes."""
        if self.entity_description.extra_attrs_fn is None:
            return {}
        state = self.coordinator.get_device_state(self._device_id)
        if not state:
            return {}
        return self.entity_description.extra_attrs_fn(state)
