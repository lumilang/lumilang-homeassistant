"""A screen in an ESPHome program is a panel too: ESPHome's own connection carries the panel's messages, so it needs no
broker and no sign-in of ours. Each goes through the broker inside Home Assistant, as those of every other panel do; the
device's half is `esphome/home-assistant.yaml` in lumilang-engine."""

from __future__ import annotations

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr

from .const import TOPIC_ROOT, UP_ANNOUNCE, UP_STATUS
from .transport import PANEL_ID, WsTransport

EVENT = "esphome.lumilang"
MAX_BYTES = 30_000  # of one message: ESPHome's connection takes 32 KB
HEARD = {UP_ANNOUNCE, UP_STATUS, "up/lumilang/report", "up/lumilang/emit"}


async def async_setup(hass: HomeAssistant, link: WsTransport) -> None:
    devices: dict[str, str] = {}  # panel id -> the ESPHome device that speaks for it, the first that did

    async def heard(event: Event) -> None:
        panel, topic, message = (str(event.data.get(key, "")) for key in ("panel", "topic", "message"))
        device = dr.async_get(hass).async_get(str(event.data.get("device_id")))
        if device is None or PANEL_ID.fullmatch(panel) is None or topic not in HEARD:
            return
        if devices.setdefault(panel, device.id) != device.id:
            return  # another device under this name
        if topic == UP_ANNOUNCE and panel not in listening:
            listening.add(panel)
            await link.async_subscribe(f"{TOPIC_ROOT}/{panel}/dn/#", send)
        await link.async_publish(f"{TOPIC_ROOT}/{panel}/{topic}", message, retain=topic in (UP_ANNOUNCE, UP_STATUS))

    @callback
    def send(topic: str, message: str, _retained: bool) -> None:
        _root, panel, leaf = topic.split("/", 2)
        hass.async_create_task(async_send(panel, leaf, message))

    async def async_send(panel: str, leaf: str, message: str) -> None:
        if len(message.encode()) > MAX_BYTES:
            await link.async_publish(
                f"{TOPIC_ROOT}/{panel}/up/lumilang/report", '{"t":"refused","what":"screen","why":"too_large"}'
            )
            return
        try:
            await hass.services.async_call(
                "esphome", f"{panel.replace('-', '_')}_lumilang", {"topic": leaf, "message": message}, blocking=True
            )
        except HomeAssistantError:
            await link.async_publish(f"{TOPIC_ROOT}/{panel}/{UP_STATUS}", "offline", retain=True)

    listening: set[str] = set()
    hass.bus.async_listen(EVENT, heard)
