"""Device triggers: "Kitchen panel: light.kitchen tile used", or any verb the screen emits."""

from __future__ import annotations

from typing import Any

from homeassistant.components.device_automation import DEVICE_TRIGGER_BASE_SCHEMA
from homeassistant.components.homeassistant.triggers import event as event_trigger
from homeassistant.const import CONF_DEVICE_ID, CONF_DOMAIN, CONF_PLATFORM, CONF_TYPE
from homeassistant.core import CALLBACK_TYPE, HomeAssistant
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.trigger import TriggerActionType, TriggerInfo
from homeassistant.helpers.typing import ConfigType
import voluptuous as vol

from .const import DOMAIN, EVENT_ALERT_ENDED, EVENT_EMIT
from .lumilang import emit_verbs
from .spec import PAGE_VERBS

TILE_USED = "tile_used"  # subtype: the entity; stays true when the spec's tiles move
EMIT = "emit"  # subtype: the verb, for documents and lumilang tiles
ALERT_ENDED = "alert_ended"  # subtype: why (alerts.py's reasons)
REASONS = ("ok", "button2", "timeout", "replaced")  # alerts.OK, BUTTON2, TIMEOUT, REPLACED
CONF_SUBTYPE = "subtype"

TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend(
    {vol.Required(CONF_TYPE): vol.In((TILE_USED, EMIT, ALERT_ENDED)), vol.Required(CONF_SUBTYPE): cv.string}
)


def _panel(hass: HomeAssistant, device_id: str) -> Any:
    device = dr.async_get(hass).async_get(device_id)
    loaded = hass.config_entries.async_loaded_entries(DOMAIN)
    found = (getattr(e, "runtime_data", None) for e in loaded if device and e.entry_id in device.config_entries)
    return next((panel for panel in found if panel is not None), None)


async def async_get_triggers(hass: HomeAssistant, device_id: str) -> list[dict[str, Any]]:
    """A trigger per entity tile of the screen shown now (every page's), per other verb it answers, and per way an
    alert on it ends."""
    panel = _panel(hass, device_id)
    if panel is None:
        return []
    base = {CONF_PLATFORM: "device", CONF_DOMAIN: DOMAIN, CONF_DEVICE_ID: device_id}
    ended = [{**base, CONF_TYPE: ALERT_ENDED, CONF_SUBTYPE: r} for r in REASONS]
    if not panel.screen or panel.screen.get("assistant") or "studio" in panel.screen:  # their taps send no emit
        return ended
    tiles: dict[str, str] = panel.screen.get("tiles") or {}
    out = [{**base, CONF_TYPE: TILE_USED, CONF_SUBTYPE: e} for e in sorted(set(tiles.values()))]
    verbs = (emit_verbs(panel.screen["document"]) | set(panel.screen.get("actions") or {})) - set(PAGE_VERBS)
    out += [{**base, CONF_TYPE: EMIT, CONF_SUBTYPE: v} for v in sorted(verbs) if v.split(".", 1)[0] not in tiles]
    return out + ended


async def async_attach_trigger(
    hass: HomeAssistant, config: ConfigType, action: TriggerActionType, trigger_info: TriggerInfo
) -> CALLBACK_TYPE:
    key = {TILE_USED: "entity_id", EMIT: "verb", ALERT_ENDED: "reason"}[config[CONF_TYPE]]
    event_config = event_trigger.TRIGGER_SCHEMA(
        {
            event_trigger.CONF_PLATFORM: "event",
            event_trigger.CONF_EVENT_TYPE: EVENT_ALERT_ENDED if config[CONF_TYPE] == ALERT_ENDED else EVENT_EMIT,
            event_trigger.CONF_EVENT_DATA: {CONF_DEVICE_ID: config[CONF_DEVICE_ID], key: config[CONF_SUBTYPE]},
        }
    )
    return await event_trigger.async_attach_trigger(hass, event_config, action, trigger_info, platform_type="device")
