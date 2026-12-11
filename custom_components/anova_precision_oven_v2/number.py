"""Number platform for Anova Precision Oven."""
from __future__ import annotations

import logging

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberMode,
)
from homeassistant.const import UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import AnovaOvenConfigEntry, AnovaOvenCoordinator
from .entity import AnovaOvenEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnovaOvenConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Anova Oven number entities based on a config entry."""
    coordinator = entry.runtime_data.coordinator

    known_devices: set[str] = set()

    def create_entities_for_device(device_id: str) -> None:
        if device_id in known_devices:
            return

        known_devices.add(device_id)
        async_add_entities(
            [
                AnovaOvenTimerNumber(coordinator, device_id),
                AnovaOvenProbeTempNumber(coordinator, device_id),
            ]
        )

    for device_id in coordinator.devices:
        create_entities_for_device(device_id)

    @callback
    def handle_coordinator_update() -> None:
        for device_id in coordinator.devices:
            create_entities_for_device(device_id)

    entry.async_on_unload(coordinator.async_add_listener(handle_coordinator_update))


class AnovaOvenTimerNumber(AnovaOvenEntity, NumberEntity):
    """Number entity for setting cook timer duration (minutes)."""

    _attr_native_min_value = 0
    _attr_native_max_value = 1440
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.BOX
    _attr_icon = "mdi:timer-outline"

    def __init__(
        self,
        coordinator: AnovaOvenCoordinator,
        device_id: str,
    ) -> None:
        """Initialize timer number entity."""
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"{device_id}_timer_minutes"
        self._attr_name = "Timer duration"

    @property
    def native_value(self) -> float | None:
        """Return configured timer duration in minutes."""
        state = self.coordinator.get_device_state(self._device_id)
        if state:
            initial = state.get("nodes", {}).get("timer", {}).get("initial")
            if isinstance(initial, (int, float)):
                return round(initial / 60)
        return float(
            self.coordinator.get_cook_settings(self._device_id).get("timer_minutes", 0)
        )

    async def async_set_native_value(self, value: float) -> None:
        """Set timer duration in minutes."""
        await self.coordinator.async_update_cook_settings(
            self._device_id, start=False, timer_minutes=int(value)
        )


class AnovaOvenProbeTempNumber(AnovaOvenEntity, NumberEntity):
    """Number entity for setting probe target temperature (°C)."""

    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_native_min_value = 25
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_mode = NumberMode.BOX
    _attr_icon = "mdi:thermometer-probe"

    def __init__(
        self,
        coordinator: AnovaOvenCoordinator,
        device_id: str,
    ) -> None:
        """Initialize probe target number entity."""
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"{device_id}_probe_target_temp"
        self._attr_name = "Probe target temperature"

    @property
    def available(self) -> bool:
        """Return if probe target is available (requires probe connected)."""
        if not super().available:
            return False
        state = self.coordinator.get_device_state(self._device_id) or {}
        return bool(
            state.get("nodes", {}).get("temperatureProbe", {}).get("connected", False)
        )

    @property
    def native_value(self) -> float | None:
        """Return probe target temperature in Celsius."""
        state = self.coordinator.get_device_state(self._device_id)
        if state:
            val = (
                state.get("nodes", {})
                .get("temperatureProbe", {})
                .get("setpoint", {})
                .get("celsius")
            )
            if val is not None:
                return float(val)
        return self.coordinator.get_cook_settings(self._device_id).get("probe_celsius")

    async def async_set_native_value(self, value: float) -> None:
        """Set probe target temperature in Celsius."""
        await self.coordinator.async_update_cook_settings(
            self._device_id, start=False, probe_celsius=float(value)
        )
