"""Data update coordinator for Anova Precision Oven."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import logging
import ssl
import uuid
from typing import Any
from urllib.parse import urlencode

import websockets
from websockets.exceptions import WebSocketException

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    ACCESSORIES_APO,
    CMD_APO_START,
    DEFAULT_FAN_SPEED,
    DEFAULT_HUMIDITY,
    DEFAULT_TEMPERATURE_CELSIUS,
    DOMAIN,
    EVENT_APO_STATE,
    EVENT_APO_WIFI_LIST,
    OVEN_TYPE_V1,
    OVEN_TYPE_V2,
    TEMP_MAX_CELSIUS,
    TEMP_MIN_CELSIUS,
    WS_ENDPOINT,
    WS_MAX_MESSAGE_SIZE,
    WS_RECONNECT_DELAY,
)

_LOGGER = logging.getLogger(__name__)

_REDACTED = "[REDACTED]"

_INTEGRATION_LOGGER_NAMES = (
    f"custom_components.{DOMAIN}",
    f"custom_components.{DOMAIN}.coordinator",
    f"custom_components.{DOMAIN}.config_flow",
    f"custom_components.{DOMAIN}.sensor",
    f"custom_components.{DOMAIN}.binary_sensor",
    f"custom_components.{DOMAIN}.climate",
    f"custom_components.{DOMAIN}.switch",
    f"custom_components.{DOMAIN}.entity",
    f"custom_components.{DOMAIN}.diagnostics",
)


class _TokenRedactFilter(logging.Filter):
    """Redact the Anova token from log records.

    Defense-in-depth against transport-layer exceptions whose repr may
    include the token-bearing WebSocket URL. Installed on each
    integration logger because logging filters do not propagate to
    child loggers.
    """

    def __init__(self, token: str) -> None:
        super().__init__()
        self._token = token

    def filter(self, record: logging.LogRecord) -> bool:
        token = self._token
        if not token:
            return True
        try:
            if isinstance(record.msg, str) and token in record.msg:
                record.msg = record.msg.replace(token, _REDACTED)
            if record.args:
                record.args = tuple(
                    arg.replace(token, _REDACTED) if isinstance(arg, str) else arg
                    for arg in record.args
                )
        except Exception:
            pass
        return True


class AnovaOvenCoordinator(DataUpdateCoordinator):
    """Coordinator to manage Anova Oven WebSocket connection and data updates."""

    def __init__(
        self,
        hass: HomeAssistant,
        token: str,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
        )
        self.token = token
        self.websocket = None
        self.devices: dict[str, dict[str, Any]] = {}
        self._cook_settings: dict[str, dict[str, Any]] = {}
        self._running = False
        self._listen_task = None
        self._ssl_context: ssl.SSLContext | None = None

        self._log_filter = _TokenRedactFilter(token)
        for name in _INTEGRATION_LOGGER_NAMES:
            logging.getLogger(name).addFilter(self._log_filter)

    def _build_connection_url(self) -> str:
        """Build the WebSocket connection URL."""
        params = {
            "token": self.token,
            "supportedAccessories": ACCESSORIES_APO,
        }
        return f"{WS_ENDPOINT}?{urlencode(params)}"

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from WebSocket connection."""
        if not self._running:
            await self.start_websocket()
        return self.devices

    async def _create_ssl_context(self) -> ssl.SSLContext:
        """Create SSL context in executor to avoid blocking."""
        def _create_context():
            return ssl.create_default_context()

        return await self.hass.async_add_executor_job(_create_context)

    async def start_websocket(self) -> None:
        """Start the WebSocket connection and listener."""
        if self._running:
            return

        try:
            if self._ssl_context is None:
                self._ssl_context = await self._create_ssl_context()

            self._running = True
            self._listen_task = self.hass.async_create_task(self._listen_websocket())
        except Exception:
            _LOGGER.error("Failed to start WebSocket", exc_info=True)

    async def stop_websocket(self) -> None:
        """Stop the WebSocket connection."""
        self._running = False
        if self._listen_task:
            self._listen_task.cancel()
            try:
                await self._listen_task
            except asyncio.CancelledError:
                pass
        if self.websocket:
            await self.websocket.close()
            self.websocket = None

        for name in _INTEGRATION_LOGGER_NAMES:
            logging.getLogger(name).removeFilter(self._log_filter)

    async def _listen_websocket(self) -> None:
        """Listen to WebSocket messages with automatic reconnection."""
        while self._running:
            try:
                url = self._build_connection_url()
                _LOGGER.debug("Connecting to Anova WebSocket API")

                try:
                    websocket = await asyncio.wait_for(
                        websockets.connect(
                            url,
                            ssl=self._ssl_context,
                            open_timeout=10,
                            close_timeout=5,
                            max_size=WS_MAX_MESSAGE_SIZE,
                        ),
                        timeout=15,
                    )
                except asyncio.TimeoutError:
                    _LOGGER.error("WebSocket connection timed out after 15 seconds")
                    await asyncio.sleep(WS_RECONNECT_DELAY)
                    continue
                except websockets.exceptions.InvalidStatusCode as err:
                    _LOGGER.error(
                        "WebSocket connection rejected with status %s",
                        err.status_code,
                    )
                    if err.status_code in (401, 403):
                        _LOGGER.error(
                            "Authentication failed (%s) -- check your token",
                            err.status_code,
                        )
                    await asyncio.sleep(WS_RECONNECT_DELAY)
                    continue
                except Exception as err:
                    _LOGGER.error(
                        "Failed to establish WebSocket connection: %s",
                        type(err).__name__,
                    )
                    await asyncio.sleep(WS_RECONNECT_DELAY)
                    continue

                async with websocket:
                    self.websocket = websocket
                    _LOGGER.debug("Connected to Anova WebSocket API")

                    async for message in websocket:
                        if not self._running:
                            break
                        await self._handle_message(message)

            except WebSocketException as err:
                _LOGGER.error(
                    "WebSocket connection error: %s", type(err).__name__
                )
                if self._running:
                    await asyncio.sleep(WS_RECONNECT_DELAY)
            except asyncio.CancelledError:
                break
            except Exception as err:
                _LOGGER.error(
                    "Unexpected error in WebSocket listener: %s", type(err).__name__
                )
                if self._running:
                    await asyncio.sleep(WS_RECONNECT_DELAY)

    async def _handle_message(self, message: str) -> None:
        """Handle incoming WebSocket messages."""
        try:
            if len(message) > WS_MAX_MESSAGE_SIZE:
                _LOGGER.warning(
                    "Received oversized message (%d bytes), ignoring", len(message)
                )
                return

            data = json.loads(message)

            if not isinstance(data, dict):
                _LOGGER.warning("Received invalid message format (not a dict)")
                return

            command = data.get("command")
            if not command:
                _LOGGER.debug("Received message without command field")
                return

            if command == EVENT_APO_WIFI_LIST:
                devices = data.get("payload", [])
                if not isinstance(devices, list):
                    _LOGGER.warning("Invalid payload format for WIFI_LIST event")
                    return

                for device in devices:
                    if not isinstance(device, dict):
                        continue

                    device_id = device.get("cookerId")
                    if not device_id:
                        continue

                    is_new = device_id not in self.devices
                    if is_new:
                        self.devices[device_id] = {"state": {}}
                    self.devices[device_id]["info"] = device

                    if is_new:
                        _LOGGER.info(
                            "Discovered device: %s (%s)",
                            device.get("name", "Unknown"),
                            device_id,
                        )

                if devices:
                    self.async_set_updated_data(self.devices)

            elif command == EVENT_APO_STATE:
                payload = data.get("payload", {})
                if not isinstance(payload, dict):
                    _LOGGER.warning("Invalid payload format for STATE event")
                    return

                device_id = payload.get("cookerId")

                if not device_id:
                    _LOGGER.warning(
                        "Received state update without cookerId, cannot identify device"
                    )
                    return

                if device_id not in self.devices:
                    _LOGGER.debug(
                        "Received state for unknown device %s, initializing", device_id
                    )
                    self.devices[device_id] = {}

                actual_state = payload.get("state", {})
                if not isinstance(actual_state, dict):
                    _LOGGER.warning("Invalid state format for device %s", device_id)
                    return

                self.devices[device_id]["state"] = actual_state
                self.async_set_updated_data(self.devices)

            elif command == "RESPONSE":
                payload = data.get("payload", {})
                if isinstance(payload, dict) and payload.get("status") != "ok":
                    _LOGGER.warning("Anova command response error: %s", json.dumps(data))
                else:
                    _LOGGER.debug("Anova command response: %s", json.dumps(data))

            else:
                _LOGGER.debug("Unhandled Anova WebSocket message %s: %s", command, json.dumps(data))

        except json.JSONDecodeError as err:
            _LOGGER.warning("Failed to decode WebSocket message: %s", err)
        except Exception as err:
            _LOGGER.error(
                "Error handling WebSocket message: %s", type(err).__name__
            )
            _LOGGER.debug("Message handling error details", exc_info=True)

    async def send_command(
        self, device_id: str, command: str, payload: dict[str, Any] | None = None
    ) -> None:
        """Send a command to a device."""
        if not self.websocket:
            raise UpdateFailed("WebSocket not connected")

        if not device_id or not isinstance(device_id, str):
            raise UpdateFailed("Invalid device_id")

        if not command or not isinstance(command, str):
            raise UpdateFailed("Invalid command")

        if payload is not None and not isinstance(payload, dict):
            raise UpdateFailed("Invalid payload format")

        message = {
            "command": command,
            "requestId": str(uuid.uuid4()),
            "payload": {
                "id": device_id,
                "type": command,
            },
        }

        if payload:
            message["payload"]["payload"] = payload

        try:
            await self.websocket.send(json.dumps(message))
            _LOGGER.debug("Sent command %s: %s", command, json.dumps(message))
        except WebSocketException as err:
            _LOGGER.error(
                "Failed to send command %s: %s", command, type(err).__name__
            )
            raise UpdateFailed(
                f"Failed to send command: {type(err).__name__}"
            ) from err
        except Exception as err:
            _LOGGER.error(
                "Unexpected error sending command %s: %s",
                command,
                type(err).__name__,
            )
            raise UpdateFailed(
                f"Unexpected error: {type(err).__name__}"
            ) from err

    def get_device_state(self, device_id: str) -> dict[str, Any] | None:
        """Get device state by ID."""
        device = self.devices.get(device_id)
        if device:
            return device.get("state")
        return None

    def get_device_info(self, device_id: str) -> dict[str, Any] | None:
        """Get device info by ID."""
        device = self.devices.get(device_id)
        if device:
            return device.get("info")
        return None

    def get_cook_settings(self, device_id: str) -> dict[str, Any]:
        """Return current or pending cook settings for a device."""
        if device_id in self._cook_settings:
            return self._cook_settings[device_id]

        state = self.get_device_state(device_id) or {}
        nodes = state.get("nodes", {})
        bulbs = nodes.get("temperatureBulbs", {})
        steam = nodes.get("steamGenerators", {})
        fan = nodes.get("fan", {})
        elements = nodes.get("heatingElements", {})
        timer = nodes.get("timer", {})
        probe = nodes.get("temperatureProbe", {})

        temp = (
            bulbs.get("dry", {}).get("setpoint", {}).get("celsius")
            or DEFAULT_TEMPERATURE_CELSIUS
        )
        humidity = steam.get("relativeHumidity", {}).get("setpoint")
        if humidity is None:
            humidity = steam.get("steamPercentage", {}).get("setpoint")
        if humidity is None:
            humidity = DEFAULT_HUMIDITY

        raw_fan = fan.get("speed", DEFAULT_FAN_SPEED)
        is_idle = state.get("state", {}).get("mode", "idle") == "idle"
        if is_idle:
            fan_mode = "high"
        elif isinstance(raw_fan, (int, float)):
            if raw_fan <= 0:
                fan_mode = "off"
            elif raw_fan <= 33:
                fan_mode = "low"
            elif raw_fan <= 66:
                fan_mode = "mid"
            else:
                fan_mode = "high"
        elif isinstance(raw_fan, str) and raw_fan.lower() in (
            "off",
            "low",
            "mid",
            "high",
        ):
            fan_mode = raw_fan.lower()
        else:
            fan_mode = "high"

        active_els = []
        if elements.get("top", {}).get("on"):
            active_els.append("Top")
        if elements.get("bottom", {}).get("on"):
            active_els.append("Bottom")
        if elements.get("rear", {}).get("on"):
            active_els.append("Rear")
        if len(active_els) == 3:
            el_preset = "All"
        elif active_els:
            el_preset = " + ".join(active_els)
        else:
            el_preset = "Top + Rear"

        exhaust_vent = nodes.get("exhaustVent", {})
        vent_open = (
            exhaust_vent.get("state") == "open"
            if "state" in exhaust_vent
            else bool(nodes.get("vent", {}).get("open", False))
        )

        timer_initial = timer.get("initial")
        timer_minutes = int(timer_initial // 60) if isinstance(timer_initial, (int, float)) else 0
        probe_setpoint = probe.get("setpoint", {}).get("celsius")

        settings = {
            "temperature_celsius": float(temp),
            "humidity": int(humidity),
            "fan_mode": fan_mode,
            "heating_elements": el_preset,
            "vent_open": vent_open,
            "timer_minutes": timer_minutes,
            "probe_celsius": float(probe_setpoint) if probe_setpoint is not None else None,
        }
        self._cook_settings[device_id] = settings
        return settings

    async def async_update_cook_settings(
        self, device_id: str, start: bool = False, **updates: Any
    ) -> None:
        """Update cook settings and send CMD_APO_START if cooking or start=True."""
        settings = self.get_cook_settings(device_id)
        settings.update(updates)
        self.async_set_updated_data(self.devices)

        state = self.get_device_state(device_id) or {}
        mode = state.get("state", {}).get("mode", "idle")
        if not start and mode not in ("cook", "preheat"):
            return

        payload = self._build_cook_payload(device_id, settings)
        await self.send_command(device_id, CMD_APO_START, payload)
        await self.async_request_refresh()

    def _build_cook_payload(
        self, device_id: str, settings: dict[str, Any]
    ) -> dict[str, Any]:
        """Build a CMD_APO_START payload from cook settings."""
        device_info = self.get_device_info(device_id)
        device_type = (
            device_info.get("type", OVEN_TYPE_V1) if device_info else OVEN_TYPE_V1
        )

        temperature = max(
            TEMP_MIN_CELSIUS,
            min(TEMP_MAX_CELSIUS, float(settings.get("temperature_celsius", DEFAULT_TEMPERATURE_CELSIUS))),
        )
        fahrenheit = round(temperature * 9 / 5 + 32)
        humidity = max(0, min(100, int(settings.get("humidity", DEFAULT_HUMIDITY))))

        fan_map = {"off": 0, "low": 25, "mid": 50, "high": 100}
        fan_speed = fan_map.get(str(settings.get("fan_mode", "high")).lower(), DEFAULT_FAN_SPEED)

        el_preset = settings.get("heating_elements", "Top + Rear")
        el_map = {
            "Top": {"top": {"on": True}, "bottom": {"on": False}, "rear": {"on": False}},
            "Bottom": {"top": {"on": False}, "bottom": {"on": True}, "rear": {"on": False}},
            "Rear": {"top": {"on": False}, "bottom": {"on": False}, "rear": {"on": True}},
            "Top + Bottom": {"top": {"on": True}, "bottom": {"on": True}, "rear": {"on": False}},
            "Top + Rear": {"top": {"on": True}, "bottom": {"on": False}, "rear": {"on": True}},
            "Bottom + Rear": {"top": {"on": False}, "bottom": {"on": True}, "rear": {"on": True}},
            "All": {"top": {"on": True}, "bottom": {"on": True}, "rear": {"on": True}},
        }
        heating_elements = el_map.get(el_preset, el_map["Top + Rear"])
        if fan_speed == 0 and heating_elements.get("rear", {}).get("on"):
            fan_speed = 100
        timer_minutes = int(settings.get("timer_minutes", 0) or 0)
        probe_celsius = settings.get("probe_celsius")
        state = self.get_device_state(device_id) or {}
        probe_connected = bool(
            state.get("nodes", {}).get("temperatureProbe", {}).get("connected", False)
        )

        if device_type == OVEN_TYPE_V2:
            do_block: dict[str, Any] = {
                "type": "cook",
                "fan": {"speed": fan_speed},
                "heatingElements": heating_elements,
                "exhaustVent": {
                    "state": "open" if settings.get("vent_open", False) else "closed"
                },
                "temperatureBulbs": {
                    "mode": "dry",
                    "dry": {
                        "setpoint": {
                            "celsius": round(temperature, 2),
                        }
                    },
                },
            }
            if humidity > 0:
                do_block["steamGenerators"] = {
                    "mode": "steam-percentage",
                    "steamPercentage": {"setpoint": humidity},
                }
            if timer_minutes > 0:
                do_block["timer"] = {"initial": timer_minutes * 60}

            if probe_celsius is not None and probe_connected:
                do_block["temperatureProbe"] = {"setpoint": {"celsius": float(probe_celsius)}}

            stage: dict[str, Any] = {
                "id": str(uuid.uuid4()),
                "entry": {"conditions": {"and": {}}},
                "do": do_block,
                "exit": {
                    "conditions": {
                        "and": (
                            {"nodes.timer.mode": {"=": "completed"}}
                            if timer_minutes > 0
                            else {}
                        )
                    }
                },
                "title": "",
                "description": "",
                "rackPosition": 3,
            }
        else:
            stage = {
                "id": str(uuid.uuid4()),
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
                "heatingElements": heating_elements,
                "fan": {"speed": fan_speed},
                "vent": {"open": bool(settings.get("vent_open", False))},
                "steamGenerators": {
                    "mode": "relative-humidity",
                    "relativeHumidity": {"setpoint": humidity},
                },
            }
            if timer_minutes > 0:
                stage["timer"] = {
                    "initial": timer_minutes * 60,
                    "startType": "immediately",
                }

            if probe_celsius is not None and probe_connected:
                stage["temperatureProbe"] = {"setpoint": {"celsius": float(probe_celsius)}}

        payload: dict[str, Any] = {
            "stages": [stage],
            "cookId": str(uuid.uuid4()),
            "originSource": "api",
        }

        if device_type == OVEN_TYPE_V2:
            payload["type"] = OVEN_TYPE_V2
            payload["cookerId"] = device_id
            payload["cookableId"] = ""
            payload["cookableType"] = "manual"
            payload["title"] = ""

        return payload


@dataclass
class AnovaOvenRuntimeData:
    """Runtime data stored on the config entry."""

    coordinator: AnovaOvenCoordinator


AnovaOvenConfigEntry = ConfigEntry[AnovaOvenRuntimeData]
