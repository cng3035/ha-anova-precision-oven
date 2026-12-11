"""Select platform for Anova Precision Oven."""
from __future__ import annotations

import logging

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import AnovaOvenConfigEntry, AnovaOvenCoordinator
from .entity import AnovaOvenEntity

_LOGGER = logging.getLogger(__name__)

HEATING_ELEMENT_OPTIONS = [
    "Top + Bottom",
    "Top + Rear",
    "Rear",
    "Top",
    "Bottom",
    "Bottom + Rear",
    "All",
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnovaOvenConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Anova Oven select entities based on a config entry."""
    coordinator = entry.runtime_data.coordinator

    known_devices: set[str] = set()

    def create_entities_for_device(device_id: str) -> None:
        if device_id in known_devices:
            return

        known_devices.add(device_id)
        async_add_entities([AnovaOvenHeatingElementsSelect(coordinator, device_id)])

    for device_id in coordinator.devices:
        create_entities_for_device(device_id)

    @callback
    def handle_coordinator_update() -> None:
        for device_id in coordinator.devices:
            create_entities_for_device(device_id)

    entry.async_on_unload(coordinator.async_add_listener(handle_coordinator_update))


class AnovaOvenHeatingElementsSelect(AnovaOvenEntity, SelectEntity):
    """Select entity for choosing active heating elements."""

    _attr_options = HEATING_ELEMENT_OPTIONS
    _attr_icon = "mdi:heating-coil"

    def __init__(
        self,
        coordinator: AnovaOvenCoordinator,
        device_id: str,
    ) -> None:
        """Initialize heating elements select entity."""
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"{device_id}_heating_elements_select"
        self._attr_name = "Heating elements mode"

    @property
    def current_option(self) -> str | None:
        """Return currently active or configured heating elements."""
        state = self.coordinator.get_device_state(self._device_id)
        if state:
            elements = state.get("nodes", {}).get("heatingElements", {})
            active = []
            if elements.get("top", {}).get("on"):
                active.append("Top")
            if elements.get("bottom", {}).get("on"):
                active.append("Bottom")
            if elements.get("rear", {}).get("on"):
                active.append("Rear")
            if len(active) == 3:
                return "All"
            if active:
                joined = " + ".join(active)
                if joined in HEATING_ELEMENT_OPTIONS:
                    return joined
        return self.coordinator.get_cook_settings(self._device_id).get(
            "heating_elements", "Top + Rear"
        )

    async def async_select_option(self, option: str) -> None:
        """Select heating elements preset."""
        if option not in HEATING_ELEMENT_OPTIONS:
            _LOGGER.warning("Unsupported heating elements option: %s", option)
            return
        await self.coordinator.async_update_cook_settings(
            self._device_id, start=False, heating_elements=option
        )
