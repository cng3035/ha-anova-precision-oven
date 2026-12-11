"""Binary sensor platform for Anova Precision Oven."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import AnovaOvenConfigEntry, AnovaOvenCoordinator
from .entity import AnovaOvenEntity

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class AnovaOvenBinarySensorDescription(BinarySensorEntityDescription):
    """Describes an Anova Oven binary sensor."""

    is_on_fn: Callable[[dict[str, Any]], bool | None]
    extra_attrs_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None


BINARY_SENSOR_DESCRIPTIONS: tuple[AnovaOvenBinarySensorDescription, ...] = (
    AnovaOvenBinarySensorDescription(
        key="connectivity",
        name="Connectivity",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        is_on_fn=lambda s: s.get("systemInfo", {}).get("online", False),
        extra_attrs_fn=lambda s: {
            "last_connected": s.get("systemInfo", {}).get(
                "lastConnectedTimestamp"
            ),
            "last_disconnected": s.get("systemInfo", {}).get(
                "lastDisconnectedTimestamp"
            ),
            "firmware_version": s.get("systemInfo", {}).get("firmwareVersion"),
            "hardware_version": s.get("systemInfo", {}).get("hardwareVersion"),
        },
    ),
    AnovaOvenBinarySensorDescription(
        key="door",
        name="Door",
        device_class=BinarySensorDeviceClass.DOOR,
        is_on_fn=lambda s: not s.get("nodes", {})
        .get("door", {})
        .get("closed", True),
    ),
    AnovaOvenBinarySensorDescription(
        key="water_tank",
        name="Water tank",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda s: s.get("nodes", {})
        .get("waterTank", {})
        .get("empty", False),
        extra_attrs_fn=lambda s: {
            "descale_required": s.get("nodes", {})
            .get("steamGenerators", {})
            .get("boiler", {})
            .get("descaleRequired", False),
        },
    ),
    AnovaOvenBinarySensorDescription(
        key="vent",
        name="Vent",
        device_class=BinarySensorDeviceClass.OPENING,
        is_on_fn=lambda s: _vent_is_open(s),
    ),
    # --- Additional Precision Oven 2 binary sensors ---
    AnovaOvenBinarySensorDescription(
        key="water_tank_low",
        name="Water tank low",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda s: bool(
            s.get("nodes", {}).get("waterTank", {}).get("low", False)
        ),
    ),
    AnovaOvenBinarySensorDescription(
        key="water_tank_removed",
        name="Water tank removed",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda s: bool(
            s.get("nodes", {}).get("waterTank", {}).get("removed", False)
        ),
    ),
    AnovaOvenBinarySensorDescription(
        key="waste_water_tank_full",
        name="Waste water tank full",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda s: bool(
            s.get("nodes", {}).get("wasteWaterTank", {}).get("full", False)
        ),
    ),
    AnovaOvenBinarySensorDescription(
        key="waste_water_tank_removed",
        name="Waste water tank removed",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda s: bool(
            s.get("nodes", {}).get("wasteWaterTank", {}).get("removed", False)
        ),
    ),
    AnovaOvenBinarySensorDescription(
        key="descale_required",
        name="Descale required",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda s: bool(
            s.get("nodes", {})
            .get("steamGenerators", {})
            .get("boiler", {})
            .get("descaleRequired", False)
        ),
    ),
    AnovaOvenBinarySensorDescription(
        key="cavity_occupied",
        name="Cavity occupied",
        device_class=BinarySensorDeviceClass.OCCUPANCY,
        is_on_fn=lambda s: (
            not s.get("nodes", {}).get("cavityCamera", {}).get("isEmpty", True)
            if "cavityCamera" in s.get("nodes", {})
            else None
        ),
        extra_attrs_fn=lambda s: {
            "detection": s.get("nodes", {}).get("cavityCamera", {}).get("detection"),
            "last_detection_millis": s.get("nodes", {})
            .get("cavityCamera", {})
            .get("lastDetectionMillis"),
        },
    ),
    AnovaOvenBinarySensorDescription(
        key="cavity_camera_enabled",
        name="Cavity camera",
        icon="mdi:camera",
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda s: bool(
            s.get("nodes", {}).get("cavityCamera", {}).get("enabled", False)
        ),
        extra_attrs_fn=lambda s: {
            "streaming": s.get("nodes", {})
            .get("cavityCamera", {})
            .get("streaming", False),
        },
    ),
    AnovaOvenBinarySensorDescription(
        key="cavity_overheated",
        name="Cavity overheated",
        device_class=BinarySensorDeviceClass.HEAT,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda s: bool(s.get("state", {}).get("cavityOverheated", False)),
    ),
    AnovaOvenBinarySensorDescription(
        key="power_board_fan",
        name="Power board fan",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda s: bool(
            s.get("nodes", {}).get("powerBoardFan", {}).get("on", False)
        ),
    ),
    AnovaOvenBinarySensorDescription(
        key="triacs_failed",
        name="Triacs failed",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda s: bool(s.get("systemInfo", {}).get("triacsFailed", False)),
    ),
    AnovaOvenBinarySensorDescription(
        key="door_lamp",
        name="Door lamp",
        device_class=BinarySensorDeviceClass.LIGHT,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda s: bool(
            s.get("nodes", {}).get("doorLamp", {}).get("on", False)
        ),
    ),
)


def _vent_is_open(state: dict[str, Any]) -> bool:
    """Return whether the oven vent is open for v1 (vent.open) and v2 (exhaustVent.state)."""
    nodes = state.get("nodes", {})
    exhaust_vent = nodes.get("exhaustVent")
    if isinstance(exhaust_vent, dict) and "state" in exhaust_vent:
        return exhaust_vent.get("state") == "open"
    return bool(nodes.get("vent", {}).get("open", False))


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnovaOvenConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Anova Oven binary sensors based on a config entry."""
    coordinator = entry.runtime_data.coordinator

    known_devices: set[str] = set()

    def create_entities_for_device(device_id: str) -> None:
        if device_id in known_devices:
            return

        known_devices.add(device_id)
        entities = [
            AnovaOvenBinarySensor(coordinator, device_id, description)
            for description in BINARY_SENSOR_DESCRIPTIONS
        ]
        async_add_entities(entities)
        _LOGGER.debug(
            "Created %d binary sensor entities for device %s",
            len(entities),
            device_id,
        )

    for device_id in coordinator.devices:
        create_entities_for_device(device_id)

    @callback
    def handle_coordinator_update() -> None:
        for device_id in coordinator.devices:
            create_entities_for_device(device_id)

    entry.async_on_unload(coordinator.async_add_listener(handle_coordinator_update))


class AnovaOvenBinarySensor(AnovaOvenEntity, BinarySensorEntity):
    """Binary sensor entity for Anova Precision Oven."""

    entity_description: AnovaOvenBinarySensorDescription

    def __init__(
        self,
        coordinator: AnovaOvenCoordinator,
        device_id: str,
        description: AnovaOvenBinarySensorDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, device_id)
        self.entity_description = description
        self._attr_unique_id = f"{device_id}_{description.key}"

    @property
    def is_on(self) -> bool | None:
        """Return the state of the binary sensor."""
        state = self.coordinator.get_device_state(self._device_id)
        if not state:
            return None
        return self.entity_description.is_on_fn(state)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional state attributes."""
        if self.entity_description.extra_attrs_fn is None:
            return {}
        state = self.coordinator.get_device_state(self._device_id)
        if not state:
            return {}
        return self.entity_description.extra_attrs_fn(state)
