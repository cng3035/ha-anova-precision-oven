"""Climate platform for Anova Precision Oven."""
from __future__ import annotations

import logging
from typing import Any
import uuid

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CMD_APO_START,
    CMD_APO_STOP,
    DEFAULT_FAN_SPEED,
    DEFAULT_HUMIDITY,
    DEFAULT_TEMPERATURE_CELSIUS,
    OVEN_TYPE_V1,
    OVEN_TYPE_V2,
    TEMP_MAX_CELSIUS,
    TEMP_MIN_CELSIUS,
)
from .coordinator import AnovaOvenConfigEntry, AnovaOvenCoordinator
from .entity import AnovaOvenEntity

_LOGGER = logging.getLogger(__name__)

HVAC_MODE_MAPPING = {
    "idle": HVACMode.OFF,
    "cook": HVACMode.HEAT,
    "preheat": HVACMode.HEAT,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnovaOvenConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Anova Oven climate based on a config entry."""
    coordinator = entry.runtime_data.coordinator

    known_devices: set[str] = set()

    def create_entities_for_device(device_id: str) -> None:
        if device_id in known_devices:
            return

        known_devices.add(device_id)
        async_add_entities([AnovaOvenClimate(coordinator, device_id)])
        _LOGGER.debug("Created climate entity for device %s", device_id)

    for device_id in coordinator.devices:
        create_entities_for_device(device_id)

    @callback
    def handle_coordinator_update() -> None:
        for device_id in coordinator.devices:
            create_entities_for_device(device_id)

    entry.async_on_unload(coordinator.async_add_listener(handle_coordinator_update))


class AnovaOvenClimate(AnovaOvenEntity, ClimateEntity):
    """Anova Oven climate control."""

    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TARGET_HUMIDITY
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_fan_modes = ["off", "low", "mid", "high"]
    _attr_min_temp = TEMP_MIN_CELSIUS
    _attr_max_temp = TEMP_MAX_CELSIUS
    _attr_min_humidity = 0
    _attr_max_humidity = 100
    _attr_target_temperature_step = 1

    def __init__(
        self,
        coordinator: AnovaOvenCoordinator,
        device_id: str,
    ) -> None:
        """Initialize the climate entity."""
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"{device_id}_climate"
        self._attr_name = None

    @property
    def hvac_mode(self) -> HVACMode:
        """Return current HVAC mode."""
        state = self.coordinator.get_device_state(self._device_id)
        if not state:
            return HVACMode.OFF

        mode = state.get("state", {}).get("mode", "idle")
        return HVAC_MODE_MAPPING.get(mode, HVACMode.OFF)

    @property
    def hvac_action(self) -> HVACAction:
        """Return current HVAC action."""
        state = self.coordinator.get_device_state(self._device_id)
        if not state:
            return HVACAction.OFF

        mode = state.get("state", {}).get("mode", "idle")
        if mode == "preheat":
            return HVACAction.PREHEATING
        if mode == "cook":
            return HVACAction.HEATING
        return HVACAction.OFF

    @property
    def current_temperature(self) -> float | None:
        """Return the current temperature."""
        state = self.coordinator.get_device_state(self._device_id)
        if not state:
            return None

        return (
            state.get("nodes", {})
            .get("temperatureBulbs", {})
            .get("dry", {})
            .get("current", {})
            .get("celsius")
        )

    @property
    def target_temperature(self) -> float | None:
        """Return the target temperature."""
        state = self.coordinator.get_device_state(self._device_id)
        if not state:
            return None

        if (
            self.hvac_mode == HVACMode.OFF
            and self._device_id in self.coordinator._cook_settings
        ):
            staged = self.coordinator._cook_settings[self._device_id].get(
                "temperature_celsius"
            )
            if staged is not None:
                return staged

        return (
            state.get("nodes", {})
            .get("temperatureBulbs", {})
            .get("dry", {})
            .get("setpoint", {})
            .get("celsius")
        )

    @property
    def current_humidity(self) -> float | None:
        """Return the current humidity / steam percentage."""
        state = self.coordinator.get_device_state(self._device_id)
        if not state:
            return None
        steam = state.get("nodes", {}).get("steamGenerators", {})
        val = steam.get("relativeHumidity", {}).get("current")
        if val is None:
            val = steam.get("steamPercentage", {}).get("current")
        return val

    @property
    def target_humidity(self) -> float | None:
        """Return the target humidity / steam percentage."""
        state = self.coordinator.get_device_state(self._device_id)
        if not state:
            return None
        steam = state.get("nodes", {}).get("steamGenerators", {})
        val = steam.get("relativeHumidity", {}).get("setpoint")
        if val is None:
            val = steam.get("steamPercentage", {}).get("setpoint")
        if val is None:
            val = self.coordinator.get_cook_settings(self._device_id).get("humidity")
        return val

    @property
    def fan_mode(self) -> str | None:
        """Return the current fan mode."""
        state = self.coordinator.get_device_state(self._device_id)
        if not state:
            return None
        raw = state.get("nodes", {}).get("fan", {}).get("speed")
        if isinstance(raw, str) and raw.lower() in self._attr_fan_modes:
            return raw.lower()
        if isinstance(raw, (int, float)):
            if raw <= 0:
                return "off"
            if raw <= 33:
                return "low"
            if raw <= 66:
                return "mid"
            return "high"
        return self.coordinator.get_cook_settings(self._device_id).get("fan_mode")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional state attributes."""
        state = self.coordinator.get_device_state(self._device_id)
        if not state:
            return {}

        nodes = state.get("nodes", {})
        temp_bulbs = nodes.get("temperatureBulbs", {})
        timer = nodes.get("timer", {})
        steam = nodes.get("steamGenerators", {})

        humidity = steam.get("relativeHumidity", {}).get("current")
        if humidity is None:
            humidity = steam.get("steamPercentage", {}).get("current")

        attrs = {
            "temperature_mode": temp_bulbs.get("mode"),
            "steam_mode": steam.get("mode"),
            "timer_mode": timer.get("mode"),
            "timer_current": timer.get("current"),
            "timer_initial": timer.get("initial"),
            "humidity": humidity,
        }

        if temp_bulbs.get("mode") == "wet":
            wet = temp_bulbs.get("wet", {})
            attrs["wet_temperature_celsius"] = wet.get("current", {}).get("celsius")

        return attrs

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set new target HVAC mode."""
        if hvac_mode == HVACMode.OFF:
            await self._async_turn_off()
        elif hvac_mode == HVACMode.HEAT:
            await self._async_turn_on()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature."""
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is None:
            return

        if not isinstance(temperature, (int, float)):
            _LOGGER.error("Invalid temperature type: %s", type(temperature).__name__)
            return

        if temperature < TEMP_MIN_CELSIUS or temperature > TEMP_MAX_CELSIUS:
            _LOGGER.error(
                "Temperature %s°C out of range (%s-%s°C)",
                temperature,
                TEMP_MIN_CELSIUS,
                TEMP_MAX_CELSIUS,
            )
            return

        if self.hvac_mode == HVACMode.HEAT:
            await self._async_start_cook(temperature)
        else:
            await self.coordinator.async_update_cook_settings(
                self._device_id, start=False, temperature_celsius=temperature
            )

    async def async_set_humidity(self, humidity: int) -> None:
        """Set new target humidity / steam percentage."""
        await self.coordinator.async_update_cook_settings(
            self._device_id, start=False, humidity=int(humidity)
        )

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set new fan mode."""
        if fan_mode not in self._attr_fan_modes:
            _LOGGER.warning("Unsupported fan mode: %s", fan_mode)
            return
        await self.coordinator.async_update_cook_settings(
            self._device_id, start=False, fan_mode=fan_mode
        )

    async def async_turn_on(self) -> None:
        """Turn on the oven."""
        await self._async_turn_on()

    async def async_turn_off(self) -> None:
        """Turn off the oven."""
        await self._async_turn_off()

    async def _async_turn_on(self) -> None:
        """Start cooking with staged, current, or default temperature."""
        staged_temp = self.coordinator._cook_settings.get(self._device_id, {}).get(
            "temperature_celsius"
        )
        target_temp = (
            staged_temp
            if staged_temp is not None
            else (
                self.target_temperature
                if self.target_temperature is not None
                else DEFAULT_TEMPERATURE_CELSIUS
            )
        )

        await self._async_start_cook(target_temp)

    async def _async_turn_off(self) -> None:
        """Stop cooking."""
        try:
            await self.coordinator.send_command(self._device_id, CMD_APO_STOP)
            await self.coordinator.async_request_refresh()
        except Exception as err:
            _LOGGER.error("Failed to stop oven: %s", err)

    async def _async_start_cook(self, temperature: float) -> None:
        """Start cooking with specified temperature and current cook settings."""
        try:
            await self.coordinator.async_update_cook_settings(
                self._device_id, start=True, temperature_celsius=temperature
            )
        except Exception as err:
            _LOGGER.error("Failed to start oven: %s", err)

    def _create_cook_payload(
        self, temperature: float, device_type: str
    ) -> dict[str, Any]:
        """Create a cook command payload."""
        cook_id = str(uuid.uuid4())
        stage_id = str(uuid.uuid4())

        temperature = max(TEMP_MIN_CELSIUS, min(TEMP_MAX_CELSIUS, temperature))
        fahrenheit = round(temperature * 9 / 5 + 32)

        payload: dict[str, Any] = {
            "stages": [
                {
                    "id": stage_id,
                    "type": "cook",
                    "title": "Cook",
                    "description": "Home Assistant Cook",
                    "userActionRequired": False,
                    "temperatureBulbs": {
                        "mode": "dry",
                        "dry": {
                            "setpoint": {
                                "celsius": temperature,
                                "fahrenheit": fahrenheit,
                            }
                        },
                    },
                    "heatingElements": {
                        "top": {"on": True},
                        "bottom": {"on": False},
                        "rear": {"on": True},
                    },
                    "fan": {"speed": DEFAULT_FAN_SPEED},
                    "vent": {"open": False},
                    "steamGenerators": {
                        "mode": "relative-humidity",
                        "relativeHumidity": {"setpoint": DEFAULT_HUMIDITY},
                    },
                }
            ],
            "cookId": cook_id,
            "originSource": "api",
        }

        if device_type == OVEN_TYPE_V2:
            payload["type"] = "v2"
            payload["cookerId"] = self._device_id

        return payload
