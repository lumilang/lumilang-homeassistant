"""The settings pages of Displays: what every panel shares, and one panel's model, look and wake sensors
(HA-157, HA-158, HA-131).

Both were steps of each panel's Configure dialog; they keep the same stores (ai.Settings, the entry's options)."""

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

from . import asking, catalog, display as displays, fingerprint, messages, relay, styles, theme as looks, themes, wake
from .ai import SETTINGS, agents_with_api, assistants_with_api
from .const import (
    BOARD_AUTO,
    BOARD_CUSTOM,
    CONF_AI_ALL,
    CONF_ASK,
    CONF_CLOUD,
    CONF_DISPLAY,
    CONF_LOOK,
    CONF_LUMILANG_MCP,
    CONF_OPTIMISE,
    CONF_SEED,
    CONF_STORE,
    CONF_THEME,
    CONF_WAKE_DELAY,
    CONF_WAKE_SENSORS,
    DOMAIN,
)
from .designs import pages_of
from .link import ASSISTANTS
from .panel import DisplayPanel
from .spec import AREA_THIS, expand
from .studio import STUDIO
from .themes import THEMES

URL = vol.Any(None, vol.All(str, vol.Length(max=300)))


def _settings(hass: HomeAssistant) -> dict[str, Any]:
    data, studio = hass.data[SETTINGS].data, hass.data[STUDIO]
    return {
        "ask": asking.marked(hass),
        "ai_url": data.get(CONF_LUMILANG_MCP) or "",
        "ai_everything": data.get(CONF_AI_ALL) is True,
        "agents": agents_with_api(hass),
        "assistants": assistants_with_api(hass),
        "store_url": data.get(CONF_STORE) or "",
        "cloud_url": data.get(CONF_CLOUD) or "",
        "studio": {
            "allowed": studio.data["allowed"],
            "domains": (studio.data["consent"] or {}).get("domains", []),
            "choices": sorted(catalog.counts(hass)[0]),
        },
        "assistant_links": len(hass.data[ASSISTANTS].grants),
        "records": hass.data[fingerprint.SETUP_DATA].status(),
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/settings/get"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_get(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], _settings(hass))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/settings/set",
        vol.Optional("ask"): [str],
        vol.Optional("ai_url"): URL,
        vol.Optional("ai_everything"): bool,
        vol.Optional("store_url"): URL,
        vol.Optional("cloud_url"): URL,
        vol.Optional("studio"): {vol.Required("allowed"): bool, vol.Required("domains"): [str]},
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_set(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Keep the settings given; the others stay."""  # @req HA-157
    changes: dict[str, Any] = {}
    if "cloud_url" in msg:
        address = (msg["cloud_url"] or "").strip()
        if address and relay.address_problem(address) == "insecure":  # the tokens would go in cleartext
            messages.send_error(connection, msg["id"], "cloud_insecure", "cloud_insecure")
            return
        changes[CONF_CLOUD] = address or None
    for key, conf in (("ai_url", CONF_LUMILANG_MCP), ("store_url", CONF_STORE)):
        if key in msg:
            changes[conf] = (msg[key] or "").strip() or None
    if "ai_everything" in msg:
        changes[CONF_AI_ALL] = msg["ai_everything"]  # @req HA-294
    if "ask" in msg:
        changes[CONF_ASK] = asking.marks(hass, msg["ask"])
    if changes:
        await hass.data[SETTINGS].async_set(**changes)
    if CONF_CLOUD in changes:
        hass.data[STUDIO].redial()  # a linked account's socket goes to the new address
    if "studio" in msg:
        consent = {"domains": msg["studio"]["domains"]}
        await hass.data[STUDIO].async_allow(msg["studio"]["allowed"], consent)
    connection.send_result(msg["id"], _settings(hass))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/settings/reset_identity"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_reset_identity(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Every open assistant link ends and the installation gets a new id and secret (SRV-24)."""
    done = await hass.data[ASSISTANTS].reset_identity()
    connection.send_result(msg["id"], {"ended": done["revoked"] + done["unreached"]})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/settings/delete_records"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_delete_records(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Ask the identification service to delete every record this Home Assistant sent."""
    connection.send_result(msg["id"], await hass.data[fingerprint.SETUP_DATA].async_delete_all())


def _panel(hass: HomeAssistant, panel_id: str) -> tuple[ConfigEntry, DisplayPanel] | None:
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        panel = getattr(entry, "runtime_data", None)
        if isinstance(panel, DisplayPanel) and panel.panel_id == panel_id:
            return entry, panel
    return None


def _look(hass: HomeAssistant, entry: ConfigEntry, panel: DisplayPanel) -> dict[str, Any]:
    opts, custom = entry.options, hass.data.get(THEMES)
    current = opts.get(CONF_DISPLAY)
    return {
        "model": BOARD_CUSTOM if isinstance(current, dict) else (current or BOARD_AUTO),
        "models": [BOARD_AUTO, *displays.BOARDS, BOARD_CUSTOM],
        "glass": panel.display.as_dict(),
        "shapes": list(displays.SHAPES),
        "theme": opts.get(CONF_THEME, looks.DEFAULT_THEME),
        "themes": [{"value": x, "label": None} for x in looks.THEMES]
        + [{"value": themes.look(t["id"]), "label": t["name"]} for t in (custom.list() if custom else [])],
        "look": opts.get(CONF_LOOK, styles.STANDARD),
        "looks": list(styles.STYLES),
        "seed": opts.get(CONF_SEED),
        "optimise": opts.get(CONF_OPTIMISE, True),
        "shows": _shows(hass, panel),
    }


def _shows(hass: HomeAssistant, panel: DisplayPanel) -> dict[str, Any]:
    """The design that is on the panel, its room's devices written out as tiles, and the colours it is worn in: what a
    new design for it starts from. A document has no tiles, and those of a screen nobody confirmed are not the person's
    to build on before Keep has said what they operate (HA-147): the room's devices then, in the same colours."""
    screen = panel.screen or {}
    spec = screen.get("spec") or {"area": AREA_THIS}
    if screen.get("unconfirmed"):
        spec = {"area": AREA_THIS, **{k: spec[k] for k in ("theme", "look") if k in spec}}
    spec = expand(hass, spec, panel.device_id)
    look, style = spec.get("theme") or panel.look, spec.get("look") or panel.style
    if look == "ha" and panel.theme_message(look) == looks.message(None, mode := panel.theme_mode(look)):
        look = f"ha_{mode}"  # Home Assistant's own colours, said as the panel wears them, not as a browser would
    pages = [{**p, "tiles": [{"entity": t} if isinstance(t, str) else t for t in p["tiles"]]} for p in pages_of(spec)]
    kept = {k: spec[k] for k in ("layout", "header", "pictures") if k in spec}
    return {"pages": pages, "theme": look, "look": style, **kept}


PIXELS = vol.All(vol.Coerce(int), vol.Range(min=64, max=4096))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/panels/look", vol.Required("panel_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_look(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if (found := _panel(hass, msg["panel_id"])) is None:
        messages.send_error(connection, msg["id"], "no_panel_ids", "no_panel_ids", ids=msg["panel_id"])
        return
    connection.send_result(msg["id"], _look(hass, *found))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/panels/set_look",
        vol.Required("panel_id"): str,
        vol.Required("model"): vol.In((BOARD_AUTO, BOARD_CUSTOM, *displays.BOARDS)),
        vol.Required("theme"): str,
        vol.Required("look"): vol.In(list(styles.STYLES)),
        vol.Required("seed"): vol.Any(None, vol.Match(r"^#[0-9a-fA-F]{6}$")),
        vol.Required("optimise"): bool,
        vol.Optional("glass"): {
            vol.Required("w"): PIXELS,
            vol.Required("h"): PIXELS,
            vol.Required("dpi"): vol.All(vol.Coerce(int), vol.Range(min=50, max=600)),
            vol.Required("nodes"): vol.All(vol.Coerce(int), vol.Range(min=20, max=1000)),
            vol.Required("shape"): vol.In(list(displays.SHAPES)),
        },
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_set_look(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The glass and look a panel's screens are compiled for, kept in its entry's options."""  # @req HA-158
    if (found := _panel(hass, msg["panel_id"])) is None:
        messages.send_error(connection, msg["id"], "no_panel_ids", "no_panel_ids", ids=msg["panel_id"])
        return
    entry, panel = found
    options = {**entry.options, CONF_THEME: msg["theme"], CONF_LOOK: msg["look"], CONF_OPTIMISE: msg["optimise"]}
    if msg["seed"]:
        options[CONF_SEED] = msg["seed"]
    board, old = msg["model"], entry.options.get(CONF_DISPLAY)
    if board == BOARD_CUSTOM:
        glass = msg.get("glass") or panel.display.as_dict()
        if isinstance(old, dict) and (old.get("w"), old.get("h")) == (glass["w"], glass["h"]):
            glass = {**old, **glass}  # a browser panel's "turns" and colour stay
        options[CONF_DISPLAY] = glass
    else:
        options[CONF_DISPLAY] = None if board == BOARD_AUTO else board
    hass.config_entries.async_update_entry(entry, options=options)
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/panels/wake", vol.Required("panel_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_wake(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if (found := _panel(hass, msg["panel_id"])) is None:
        messages.send_error(connection, msg["id"], "no_panel_ids", "no_panel_ids", ids=msg["panel_id"])
        return
    entry, panel = found
    connection.send_result(
        msg["id"],
        {
            "supported": wake.supported(panel),
            "sensors": entry.options.get(CONF_WAKE_SENSORS, []),
            "delay": entry.options.get(CONF_WAKE_DELAY, wake.DELAY_DEFAULT),
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/panels/set_wake",
        vol.Required("panel_id"): str,
        vol.Required("sensors"): [cv.entity_domain("binary_sensor")],
        vol.Required("delay"): vol.All(vol.Coerce(float), vol.Range(min=0, max=60)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_set_wake(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The sensors that keep a panel's screen lit, and how long it stays lit after them."""  # @req HA-131
    if (found := _panel(hass, msg["panel_id"])) is None:
        messages.send_error(connection, msg["id"], "no_panel_ids", "no_panel_ids", ids=msg["panel_id"])
        return
    entry = found[0]
    changes = {CONF_WAKE_SENSORS: msg["sensors"], CONF_WAKE_DELAY: msg["delay"]}
    hass.config_entries.async_update_entry(entry, options={**entry.options, **changes})
    connection.send_result(msg["id"])


def async_setup(hass: HomeAssistant) -> None:
    for command in (ws_get, ws_set, ws_reset_identity, ws_delete_records, ws_look, ws_set_look, ws_wake, ws_set_wake):
        websocket_api.async_register_command(hass, command)
