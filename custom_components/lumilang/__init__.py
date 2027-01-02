"""LumiLang: panels that render a LumiLang document HA sends them."""

from __future__ import annotations

from collections.abc import Awaitable
from functools import partial
import logging
from typing import Any

from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError, ServiceValidationError
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
    llm,
)
from homeassistant.helpers.reload import async_integration_yaml_config
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
import voluptuous as vol

from . import (
    account,
    alerts,
    calls,
    card,
    checks,
    claim,
    cycle,
    discovery_lan,
    draft,
    fingerprint,
    frontend,
    health,
    home_settings,
    install,
    library,
    link,
    messages,
    preview,
    repairs,
    screen_connect,
    screen_edit,
    seen,
    share_photos,
    showings,
    store,
    store_browse,
    store_install,
    store_publish,
    store_shares,
    talks,
    trying,
    virtual,
    wake,
    websocket,
    works_with,
    wslink,
)
from .ai import SETTINGS, ScreenAPI, Settings
from .bindings import BINDINGS_SCHEMA
from .config_flow import async_watch_fleet
from .const import (
    ATTR_ACTIONS,
    ATTR_BINDINGS,
    ATTR_DEVICE_ID,
    ATTR_DOCUMENT,
    ATTR_PAGE,
    ATTR_SPEC,
    ATTR_STATE,
    ATTR_WAIT,
    CONF_AREA,
    CONF_BROKER,
    CONF_DESIGN,
    CONF_KIND,
    CONF_LOGIN,
    CONF_LUMILANG_MCP,
    CONF_PANEL_ID,
    CONF_THEME,
    CONF_TRANSPORT,
    DN_DOC,
    DN_REV,
    DN_STATE,
    DN_THEME,
    DN_UPDATE,
    DOMAIN,
    KIND_HUB,
    SERVICE_CLEAR,
    SERVICE_PAGE,
    SERVICE_PATCH,
    SERVICE_SHOW,
    SERVICE_SHOW_WEATHER,
    TOPIC_ROOT,
    TRANSPORT_FLEET,
    TRANSPORT_HA,
    TRANSPORT_VIRTUAL,
    TRANSPORT_WS,
)
from .designs import DESIGNS, DesignStore
from .files import FILES, ScreenFiles
from .install import INSTALLS
from .lumilang import LumiLangError, parse_document
from .outlines import async_outlines
from .panel import DisplayPanel
from .spec import AREA_THIS, SIZED_ICONS, SPEC_SCHEMA, SpecError, device_entry_ids
from .studio import STUDIO
from .themes import CONFIG_THEMES, THEMES, ThemeStore
from .transport import BrokerConfig, HaMqttTransport, WsTransport, async_fleet_transport, async_release_fleet

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.LIGHT,
    Platform.NOTIFY,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
]
# Panels are config entries; YAML holds only themes, as HA's `frontend: themes:` (themes.py).
CONFIG_SCHEMA = vol.Schema(
    {
        vol.Optional(DOMAIN): vol.Any(
            None,
            vol.Schema(
                # identify_url: where board identification is relayed to (a local lumilang-fleet-api, e.g. in tests);
                # install_page: the page install links open (install.py), by default lumilang.ai's
                {
                    vol.Optional("themes"): CONFIG_THEMES,
                    vol.Optional("identify_url"): cv.url,
                    vol.Optional("install_page"): cv.url,
                },
                extra=vol.ALLOW_EXTRA,
            ),
        )
    },
    extra=vol.ALLOW_EXTRA,
)
SERVICE_RELOAD_THEMES = "reload_themes"

type LumiLangConfigEntry = ConfigEntry[DisplayPanel]

SHOW_SCHEMA = vol.All(
    vol.Schema(
        {
            vol.Required(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string]),
            vol.Exclusive(ATTR_DOCUMENT, "screen"): vol.Any(dict, cv.string),
            vol.Exclusive(ATTR_SPEC, "screen"): SPEC_SCHEMA,
            vol.Optional(ATTR_PAGE, default=0): vol.All(vol.Coerce(int), vol.Range(min=0)),
            vol.Optional(ATTR_BINDINGS, default={}): BINDINGS_SCHEMA,
            vol.Optional(ATTR_STATE, default={}): dict,
            vol.Optional(ATTR_ACTIONS, default={}): vol.All(dict, calls.checked),
            vol.Optional(ATTR_WAIT, default=False): cv.boolean,
        }
    ),
    cv.has_at_least_one_key(ATTR_DOCUMENT, ATTR_SPEC),
)
CLEAR_SCHEMA = vol.Schema({vol.Required(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string])})
SHOW_WEATHER_SCHEMA = CLEAR_SCHEMA.extend({vol.Required(ATTR_ENTITY_ID): cv.entity_domain("weather")})
PAGE_SCHEMA = CLEAR_SCHEMA.extend(
    {vol.Required(ATTR_PAGE): vol.Any(vol.In(("next", "prev")), vol.All(vol.Coerce(int), vol.Range(min=0)))}
)
PATCH_SCHEMA = CLEAR_SCHEMA.extend({vol.Required(ATTR_STATE): vol.All(dict, vol.Length(min=1))})


async def _checked(job: Awaitable[None]) -> None:
    try:
        await job
    except (SpecError, LumiLangError) as err:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_possible", translation_placeholders={"error": str(err)}
        ) from err


def _panels(hass: HomeAssistant, device_ids: list[str]) -> list[DisplayPanel]:
    reg = dr.async_get(hass)
    panels = []
    for device_id in device_ids:
        device = reg.async_get(device_id)
        entry = next(
            (
                e
                for e in hass.config_entries.async_loaded_entries(DOMAIN)
                if device and e.entry_id in device_entry_ids(device)
            ),
            None,
        )
        if entry is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_panel",
                translation_placeholders={"device_id": device_id},
            )
        panels.append(entry.runtime_data)
    return panels


async def _call_problems(hass: HomeAssistant, data: Any) -> list[str]:
    """What a shown document's call mappings name that HA lacks, and its keys lumilang refuses (HA-25)."""
    try:
        document = parse_document(data.get(ATTR_DOCUMENT))
    except ValueError:  # LumiLangError, bad JSON or XML
        document = None  # async_show says what is wrong with it
    return await calls.async_problems(hass, data.get(ATTR_ACTIONS) or {}, document)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the services and the LLM API, and watch the screen files."""
    hass.data[FILES] = ScreenFiles(hass)
    await hass.data[FILES].async_start()
    hass.data[DESIGNS] = DesignStore(hass)
    await hass.data[DESIGNS].async_load()
    await talks.async_setup(hass)
    hass.data[THEMES] = ThemeStore(
        hass,
        lambda look: (
            [d["name"] for d in hass.data[DESIGNS].list() if d["spec"].get("theme") == look]
            + [e.title for e in hass.config_entries.async_entries(DOMAIN) if e.options.get(CONF_THEME) == look]
        ),
    )
    await hass.data[THEMES].async_load()
    hass.data[THEMES].async_set_yaml((config.get(DOMAIN) or {}).get("themes") or {})

    async def reload_themes(_call: ServiceCall) -> None:
        """Read `lumilang: themes:` again, as `frontend.reload_themes` does HA's."""
        conf = await async_integration_yaml_config(hass, DOMAIN)
        if conf is None:  # configuration.yaml does not load: the themes stand as they are
            raise messages.error("themes_yaml_errors")
        hass.data[THEMES].async_set_yaml((conf.get(DOMAIN) or {}).get("themes") or {})

    hass.services.async_register(DOMAIN, SERVICE_RELOAD_THEMES, reload_themes)
    await async_outlines(hass, SIZED_ICONS)  # every screen asks for these: held before the first one
    health.async_setup(hass)
    websocket.async_setup(hass)
    home_settings.async_setup(hass)
    card.async_setup(hass)
    trying.async_setup(hass)
    draft.async_setup(hass)
    account.async_setup(hass)
    await fingerprint.async_setup(hass, (config.get(DOMAIN) or {}).get("identify_url"))
    checks.async_setup(hass)
    store.async_setup(hass)
    store_install.async_setup(hass)
    screen_connect.async_setup(hass)
    screen_edit.async_setup(hass)
    store_browse.async_setup(hass)
    store_publish.async_setup(hass)
    store_shares.async_setup(hass)
    share_photos.async_setup(hass)
    works_with.async_setup(hass)
    showings.async_setup(hass)
    await link.async_setup(hass)
    await claim.async_setup(hass)
    preview.async_setup(hass)
    hass.data[SETTINGS] = Settings(hass)
    await hass.data[SETTINGS].async_load()
    hass.data[STUDIO].start()
    hass.async_create_background_task(library.async_start(hass), f"{DOMAIN} ha library")
    await seen.async_setup(hass)
    if hass.config_entries.async_entries("mqtt"):
        hass.async_create_background_task(seen.async_watch_ha(hass, HaMqttTransport(hass)), f"{DOMAIN} seen")

    async def show(call: ServiceCall) -> ServiceResponse:
        results: dict[str, Any] = {}
        if ATTR_SPEC not in call.data and (found := await _call_problems(hass, call.data)):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="bad_document",
                translation_placeholders={"error": "; ".join(found)},
            )
        for panel in _panels(hass, call.data[ATTR_DEVICE_ID]):
            wait = call.data[ATTR_WAIT] or call.return_response
            try:
                if ATTR_SPEC in call.data:
                    spec, page = call.data[ATTR_SPEC], call.data[ATTR_PAGE]  # the spec's page, from its first screen
                    report = await panel.async_show_spec(spec, 0, wait=wait, design_page=page)
                else:
                    report = await panel.async_show(
                        call.data[ATTR_DOCUMENT],
                        call.data[ATTR_BINDINGS],
                        call.data[ATTR_STATE],
                        call.data[ATTR_ACTIONS],
                        wait=wait,
                    )
            except (LumiLangError, SpecError, vol.Invalid) as err:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="bad_document",
                    translation_placeholders={"error": str(err)},
                ) from err
            results[panel.panel_id] = report
        if call.data[ATTR_WAIT]:
            refused = {
                k: v for k, v in results.items() if v and v.get("t") != "built" and v.get("delivery") != "pending"
            }
            if refused and not call.return_response:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="refused",
                    translation_placeholders={"reports": str(refused)},
                )
        return {"reports": results} if call.return_response else None

    async def show_weather(call: ServiceCall) -> None:
        for panel in _panels(hass, call.data[ATTR_DEVICE_ID]):
            await _checked(panel.async_show_weather(call.data[ATTR_ENTITY_ID]))

    async def cycle_screens(call: ServiceCall) -> None:
        for panel in _panels(hass, call.data[ATTR_DEVICE_ID]):
            await _checked(panel.cycle.async_set(call.data[cycle.FIELD_SCREENS], call.data[cycle.FIELD_MINUTES]))

    async def clear(call: ServiceCall) -> None:
        for panel in _panels(hass, call.data[ATTR_DEVICE_ID]):
            await panel.async_clear()

    hass.services.async_register(DOMAIN, SERVICE_SHOW, show, SHOW_SCHEMA, supports_response=SupportsResponse.OPTIONAL)

    async def page(call: ServiceCall) -> None:
        for panel in _panels(hass, call.data[ATTR_DEVICE_ID]):
            await _checked(panel.async_page(call.data[ATTR_PAGE]))

    async def patch(call: ServiceCall) -> None:
        for panel in _panels(hass, call.data[ATTR_DEVICE_ID]):
            await _checked(panel.async_patch(call.data[ATTR_STATE]))

    hass.services.async_register(DOMAIN, SERVICE_CLEAR, clear, CLEAR_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_SHOW_WEATHER, show_weather, SHOW_WEATHER_SCHEMA)
    hass.services.async_register(DOMAIN, cycle.SERVICE, cycle_screens, cycle.CYCLE_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_PAGE, page, PAGE_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_PATCH, patch, PATCH_SCHEMA)

    async def alert(call: ServiceCall) -> None:
        """Every panel of the target gets the alert; one that cannot take it does not stop the others."""
        failed: list[str] = []
        for panel in alerts.targets(hass, dict(call.data)):
            try:
                await alerts.async_alert(hass, panel, dict(call.data))
            except (SpecError, LumiLangError) as err:
                failed.append(f"{panel.config_entry.title}: {err}")
        if failed:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="not_possible",
                translation_placeholders={"error": "; ".join(failed)},
            )

    hass.services.async_register(DOMAIN, alerts.SERVICE, alert, alerts.ALERT_SCHEMA)
    llm.async_register_api(hass, ScreenAPI(hass))
    await virtual.async_setup(hass)
    await wslink.async_setup(hass)  # before install, which listens and revokes on it at once when HA already runs
    if (state := hass.data[wslink.WSLINK]).on:
        await seen.async_watch_link(hass, WsTransport(state.link))
    await install.async_setup(hass, (config.get(DOMAIN) or {}).get("install_page"))
    await discovery_lan.async_setup(hass)
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, partial(wslink.async_stop, hass))
    await frontend.async_setup(hass)
    _async_hub(hass)
    return True


def is_hub(entry: ConfigEntry) -> bool:
    """The entry Home Assistant loads the integration from; it holds no panel. @req HA-107"""
    return entry.data.get(CONF_KIND) == KIND_HUB


@callback
def _async_hub(hass: HomeAssistant) -> None:
    """Add the hub entry where there is none: without one, a restart before the first panel leaves Home Assistant
    nothing to load, so Displays and the panels' broker are gone (#54). An installation that already has panels gets
    it at its next start, and keeps every panel."""
    if any(is_hub(entry) for entry in hass.config_entries.async_entries(DOMAIN)):
        return
    hass.async_create_task(
        hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_IMPORT}), f"{DOMAIN} hub entry"
    )


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """1.1 → 1.2: `ha_dark` was only the default look before UI-61; such a panel now follows HA's theme.

    1.2 → 1.3 (HA-96): every panel with a sensor got a temperature and a humidity, unknown for good on one that measures
    only light. Both go; the panel's next up/env brings back what it sends, and Home Assistant restores its entity id,
    name, area and history."""
    if entry.version > 1:
        return False
    if entry.minor_version < 2:
        options = dict(entry.options)
        if options.get(CONF_THEME) == "ha_dark":
            options[CONF_THEME] = "ha"
        hass.config_entries.async_update_entry(entry, options=options, minor_version=2)
    if entry.minor_version < 3:
        registry = er.async_get(hass)
        climate = {f"{entry.data.get(CONF_PANEL_ID)}_{key}" for key in ("temperature", "humidity")}
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if entity.unique_id in climate:
                registry.async_remove(entity.entity_id)
        hass.config_entries.async_update_entry(entry, minor_version=3)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: LumiLangConfigEntry) -> bool:
    """Connect one panel, or keep the linked account's grant alive."""
    if is_hub(entry):
        return True  # the page and the panels' broker are this component's own setup, which ran before this
    if account.is_account(entry):
        return await account.async_setup_entry(hass, entry)
    if CONF_LUMILANG_MCP in entry.options:
        # 0.1's per-panel LumiLang MCP server is now one setting for every panel.
        options = dict(entry.options)
        if (url := options.pop(CONF_LUMILANG_MCP)) and not hass.data[SETTINGS].data.get(CONF_LUMILANG_MCP):
            await hass.data[SETTINGS].async_set(**{CONF_LUMILANG_MCP: url})
        hass.config_entries.async_update_entry(entry, options=options)
    transport: Any
    kind = entry.data.get(CONF_TRANSPORT, TRANSPORT_HA)
    if kind == TRANSPORT_VIRTUAL:
        transport = hass.data[virtual.BUS]
    elif kind == TRANSPORT_FLEET:
        try:
            transport = await async_fleet_transport(hass, BrokerConfig.from_dict(entry.data[CONF_BROKER]))
        except ConnectionError as err:
            raise ConfigEntryNotReady(str(err)) from err
        if transport.watch_unsub is None:
            await async_watch_fleet(hass, transport, entry.data[CONF_BROKER])
    elif kind == TRANSPORT_HA:
        # A panel a person connected to that server by hand (PROV-5): a connection of its own.
        if not hass.config_entries.async_entries("mqtt"):
            repairs.async_mqtt_missing(hass)
            raise ConfigEntryNotReady("Home Assistant's MQTT integration is not set up")
        ir.async_delete_issue(hass, DOMAIN, repairs.MQTT_MISSING)
        transport = HaMqttTransport(hass)
    else:
        if not (state := hass.data[wslink.WSLINK]).on:
            raise ConfigEntryNotReady(f"The WebSocket link is unavailable: {state.reason}")
        transport = WsTransport(state.link)
    panel = DisplayPanel(hass, entry, transport)
    announce = panel.data.announce
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.data[CONF_PANEL_ID])},
        manufacturer=announce.get("manufacturer", "LumiLang"),
        model=announce.get("model"),
        name=entry.title,  # the Add step's name, else the announce's
        sw_version=announce.get("fw"),
        # The device page's "Visit" leads to this panel in Displays (HA-153).
        configuration_url=f"homeassistant://lumilang/panels/{entry.data[CONF_PANEL_ID]}",
    )
    panel.device_id = device.id
    try:
        await panel.async_start()
    except HomeAssistantError as err:
        await _release(hass, entry, transport)
        raise ConfigEntryNotReady(str(err)) from err
    entry.runtime_data = panel
    panel.presence = wake.PresenceWake(hass, panel)  # @req HA-131
    await alerts.async_resume(hass, panel)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if CONF_AREA in entry.data:
        # After the platforms: an area set first would prefix the new entity ids with it.
        await _first_screen(hass, entry, device)
    entry.async_on_unload(entry.add_update_listener(_options_updated))
    panel.presence.async_start()
    entry.async_on_unload(panel.presence.async_stop)
    websocket.async_panels_changed(hass)
    return True


async def _first_screen(hass: HomeAssistant, entry: LumiLangConfigEntry, device: dr.DeviceEntry) -> None:
    """A new panel: the flow's room goes on the device, and the install link's design, else that room, on the glass."""
    data = dict(entry.data)
    design_id = data.pop(CONF_DESIGN, None)
    if (area := data.pop(CONF_AREA)) and device.area_id is None:
        dr.async_get(hass).async_update_device(device.id, area_id=area)
    hass.config_entries.async_update_entry(entry, data=data)
    panel = entry.runtime_data
    design = hass.data[DESIGNS].get(design_id) if design_id else None
    if design is not None:
        await panel._logged(panel.async_show_design(design["id"]))
    else:
        await panel.async_try_show_spec({"area": AREA_THIS}, 0)


async def _options_updated(hass: HomeAssistant, entry: LumiLangConfigEntry) -> None:
    await entry.runtime_data.async_options_updated()
    entry.runtime_data.presence.async_start()  # the sensors or the delay may have changed


async def _release(hass: HomeAssistant, entry: ConfigEntry, transport: Any) -> None:
    if entry.data.get(CONF_TRANSPORT) == TRANSPORT_FLEET:
        await async_release_fleet(hass, transport)


async def async_remove_config_entry_device(hass: HomeAssistant, entry: ConfigEntry, device: dr.DeviceEntry) -> bool:
    """Delete on a panel's device page: a browser's panel always goes; a physical one only when it is not online.

    A panel is its entry's one device, so the entry goes too (after this call returns and HA has let go of the
    device); its removal does the rest (async_remove_entry): the login, the claim, a browser's retained state."""
    if is_hub(entry) or account.is_account(entry):
        return False
    if key := seen.removal_refusal(entry):
        _LOGGER.warning(
            "%s not removed: %s", entry.title, messages.english(key, panel_id=entry.data.get(CONF_PANEL_ID))
        )
        return False
    seen.async_remove_panel(hass, entry)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """What the entry could reach is revoked first. With the last entry LumiLang is gone, and so is what was said to
    the AI (HA-321); neither of the two keeps the other from happening."""
    try:
        await _async_revoke_entry(hass, entry)
    finally:
        others = hass.config_entries.async_entries(DOMAIN, include_ignore=False)
        if all(other.entry_id == entry.entry_id for other in others):
            await talks.async_wipe(hass)


async def _async_revoke_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """A removed panel's broker login goes with it, at once, its adoption claim and stored screen are forgotten;
    unlinking revokes."""
    if is_hub(entry):
        return
    if account.is_account(entry):
        await account.async_remove_entry(hass, entry)
        return
    await hass.data[INSTALLS].async_revoke(entry.data[CONF_PANEL_ID], entry.data.get(CONF_LOGIN))
    kind = entry.data.get(CONF_TRANSPORT, TRANSPORT_HA)
    state = hass.data.get(wslink.WSLINK)
    cleared: Any = None
    if kind == TRANSPORT_WS and state is not None and state.on:
        cleared = WsTransport(state.link)
    elif kind == TRANSPORT_HA and "mqtt" in hass.config.components:
        cleared = HaMqttTransport(hass)
    if cleared is not None:
        # HA's screen off the broker, so the panel shows its own "add me" screen again, not one whose taps go nowhere
        for leaf in (DN_DOC, DN_STATE, DN_REV, DN_THEME, DN_UPDATE):  # DN_UPDATE: its firmware follows the store again
            try:
                await cleared.async_publish(f"{TOPIC_ROOT}/{entry.data[CONF_PANEL_ID]}/{leaf}", "", retain=True)
            except HomeAssistantError as err:
                _LOGGER.warning("%s: %s not cleared: %s", entry.title, leaf, err)
    await wslink.async_revoke(hass, entry.data[CONF_PANEL_ID])
    if (bus := hass.data.get(virtual.BUS)) is not None:
        bus.forget(entry.data[CONF_PANEL_ID])
    for key in (f"{DOMAIN}.{entry.entry_id}", f"{DOMAIN}.{entry.entry_id}.cycle"):  # panel.py's and cycle.py's
        await Store(hass, 1, key).async_remove()


async def async_unload_entry(hass: HomeAssistant, entry: LumiLangConfigEntry) -> bool:
    """Disconnect one panel; what it shows stays retained on the broker."""
    if is_hub(entry):
        return True
    if account.is_account(entry):
        return await account.async_unload_entry(hass, entry)
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.async_stop()
        await _release(hass, entry, entry.runtime_data.transport)
        websocket.async_panels_changed(hass)
    return ok
