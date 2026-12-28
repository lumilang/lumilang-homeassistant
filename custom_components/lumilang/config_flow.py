"""Config flow: a panel announces itself, or HA makes a virtual one, or an account is linked (HA-42). Options: screen,
glass, look; the AI renderer."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import contextlib
import logging
import math
import re
import secrets
from typing import Any

from homeassistant.config_entries import (
    SOURCE_IGNORE,
    SOURCE_REAUTH,
    SOURCE_USER,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_CODE, CONF_HOST, CONF_NAME, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    discovery_flow,
    entity_registry as er,
    selector,
)
from homeassistant.helpers.discovery_flow import DiscoveryKey
from homeassistant.helpers.network import NoURLAvailableError
from homeassistant.helpers.service_info.mqtt import MqttServiceInfo
from homeassistant.setup import async_setup_component
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import (
    account,
    asking,
    catalog,
    discovery_lan,
    display as displays,
    fingerprint,
    messages,
    relay,
    seen,
    styles,
    templates,
    theme as looks,
    themes,
    wslink,
)
from .ai import SETTINGS, agents_with_api
from .camera_feed import HTTPS_DOCS, base_url
from .const import (
    ANNOUNCE_SUB,
    BOARD_AUTO,
    BOARD_CUSTOM,
    CONF_ANNOUNCE,
    CONF_AREA,
    CONF_ASK,
    CONF_ASK_SIZE,
    CONF_BOARD,
    CONF_BROKER,
    CONF_CLOUD,
    CONF_CONNECTION,
    CONF_DESIGN,
    CONF_DISPLAY,
    CONF_IDENTS,
    CONF_KIND,
    CONF_LOGIN,
    CONF_LOOK,
    CONF_LUMILANG_MCP,
    CONF_OPTIMISE,
    CONF_PANEL_ID,
    CONF_SEED,
    CONF_STORE,
    CONF_TEMPLATE,
    CONF_THEME,
    CONF_TLS,
    CONF_TRANSPORT,
    DEFAULT_CLOUD_URL,
    DOMAIN,
    INSTALLS_KEY,
    KIND_HUB,
    TOPIC_ROOT,
    TRANSPORT_FLEET,
    TRANSPORT_HA,
    TRANSPORT_VIRTUAL,
    TRANSPORT_WS,
    UP_ANNOUNCE,
)
from .lumilang import LumiLangError
from .spec import SpecError
from .studio import CONF_STUDIO_ALLOWED, CONF_STUDIO_DOMAINS, STUDIO
from .themes import THEMES
from .transport import (
    PANEL_ID,
    BrokerConfig,
    FleetTransport,
    HaMqttTransport,
    Transport,
    read_announce,
)

_LOGGER = logging.getLogger(__name__)
COLLECT_SECONDS = 2.0
PROPOSE_SECONDS = 0.5  # the Add dialog's look at Home Assistant's MQTT: retained announces arrive at once
PROPOSE_WAIT = 5.0  # s; an MQTT client that is not up yet must not hold the dialog
HTTPS, HTTP = "https", "http"
SCREEN_KEYS = (CONF_TEMPLATE, "entities", "entity", "title")
# HA's namespace for virtual panel ids: the relay lets a browser be no other.
VIRTUAL_ID = re.compile(r"v\d{8}")
# Ids a board announced this run: never a browser's.
BOARDS: HassKey[set[str]] = HassKey(f"{DOMAIN}_boards")
SIDEBAR = "/lumilang"  # a contract: the sidebar page (V3) serves this path and reads `?panel=`
PREDECESSOR = "display_fleet"
OTHER = "other"  # the pick list's way back to the menu: a virtual panel, an account


def parse_announce(topic: str, payload: Any) -> dict[str, Any] | None:
    """The announcement on disp/<id>/up/announce, or None if it is not one."""
    parts = topic.split("/")
    if len(parts) != 4 or parts[0] != TOPIC_ROOT or parts[2:] != ["up", "announce"]:
        return None
    msg = read_announce(payload)
    if msg is None or msg.get("v") != 1 or msg.get("id", parts[1]) != parts[1]:
        return None
    if PANEL_ID.fullmatch(parts[1]) is None:
        return None
    msg["id"] = parts[1]
    return msg


async def collect_announces(transport: Transport, seconds: float = COLLECT_SECONDS) -> dict[str, dict[str, Any]]:
    """Every panel whose announcement arrives within `seconds` (retained ones at once)."""
    found: dict[str, dict[str, Any]] = {}

    def on_message(topic: str, payload: str, _retain: bool) -> None:
        if (msg := parse_announce(topic, payload)) is not None:
            found[msg["id"]] = msg

    unsub = await transport.async_subscribe(ANNOUNCE_SUB, on_message)
    try:
        await asyncio.sleep(seconds)
    finally:
        unsub()
    return found


def moved_entry(entries: list[ConfigEntry], announce: dict[str, Any]) -> ConfigEntry | None:
    """The one entry a board announcing under its own ident id came from: the only board its namespace heard."""
    ident = announce.get("ident")
    if not isinstance(ident, str) or announce["id"] != ident:
        return None
    heard = [e for e in entries if e.data.get(CONF_IDENTS) == [ident] and e.data.get(CONF_PANEL_ID) != ident]
    return heard[0] if len(heard) == 1 else None


async def async_move_entry(hass: HomeAssistant, entry: ConfigEntry, announce: dict[str, Any]) -> None:
    """Re-key an entry, its device and its entities from its old id to the ident id, then reload it there."""
    old, new = entry.data[CONF_PANEL_ID], announce["id"]
    devices = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(devices, entry.entry_id):
        if (DOMAIN, old) in device.identifiers:
            devices.async_update_device(device.id, new_identifiers={(DOMAIN, new)})

    @callback
    def rekey(entity: er.RegistryEntry) -> dict[str, Any] | None:
        if entity.unique_id.startswith(f"{old}_"):
            return {"new_unique_id": new + entity.unique_id[len(old) :]}
        return None

    await er.async_migrate_entries(hass, entry.entry_id, rekey)
    data = {**entry.data, CONF_PANEL_ID: new, CONF_ANNOUNCE: announce}
    hass.config_entries.async_update_entry(entry, unique_id=new, data=data)
    _LOGGER.info("panel %s answers under its ident id %s now; its entry follows it", old, new)
    hass.config_entries.async_schedule_reload(entry.entry_id)


async def _async_camera_https(hass: HomeAssistant) -> str:
    """The confirm step's line recommending HTTPS, empty when HA already has it."""
    try:
        scheme = base_url(hass).partition(":")[0]
    except NoURLAvailableError:
        return ""
    if scheme == "https":
        return ""
    # hassfest forbids leading line breaks in a string, so they are added here.
    return "\n\n" + await messages.async_text(hass, "camera_https", docs=HTTPS_DOCS)


def _new_virtual_id(hass: HomeAssistant, taken: set[str | None]) -> str:
    """An unused id in HA's virtual namespace."""
    taken = taken | hass.data.get(BOARDS, set())
    while True:
        if (panel_id := f"v{secrets.randbelow(10**8):08d}") not in taken:
            return panel_id


def _link(hass: HomeAssistant, panel_id: str) -> str:
    """The sidebar page that makes a browser this panel; relative when HA knows no address of its own."""
    try:
        base = base_url(hass)
    except NoURLAvailableError:
        base = ""
    return f"{base}{SIDEBAR}?panel={panel_id}"


async def _async_label(hass: HomeAssistant, announce: dict[str, Any]) -> str:
    """What a person calls this panel: its name, else its board's catalogue name, else model and size; never its id."""
    if name := announce.get("name"):
        return str(name)
    board = announce.get("board")
    if isinstance(board, str) and (known := fingerprint.ha_board(board)):
        return displays.CATALOGUE[known].name
    model = announce.get("model")
    model = model.upper() if isinstance(model, str) and model else None
    glass = displays.from_dict(announce.get("display"))
    if model and glass:
        size = f"{math.hypot(*glass.mm) / 25.4:.1f}"
        return await messages.async_text(hass, "panel_sized", model=model, n=size)
    return model or await messages.async_text(hass, "panel_unnamed")


async def _async_entry_label(hass: HomeAssistant, announce: dict[str, Any]) -> str:
    """A pick list line: what the panel is called, its glass size when it says one, and the end of its id."""
    glass = displays.from_dict(announce.get("display"))
    size = f"{math.hypot(*glass.mm) / 25.4:.1f}" if glass else ""
    name = await _async_label(hass, announce)
    sized = bool(size) and not name.endswith(f'{size}"')  # a name made of model and size says it once
    return await messages.async_text(
        hass, "pick_entry_sized" if sized else "pick_entry", name=name, n=size, id=announce["id"][-6:]
    )


def _connections() -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[HTTPS, HTTP], translation_key=CONF_CONNECTION, mode=selector.SelectSelectorMode.LIST
        )
    )


def _held_by_predecessor(hass: HomeAssistant) -> set[str]:
    """The panels display-fleet, the integration LumiLang replaces, still drives: they announce on the same topic."""
    entries = hass.config_entries.async_entries(PREDECESSOR, include_ignore=False, include_disabled=False)
    return {entry.unique_id for entry in entries if entry.unique_id}


def _guess_area(hass: HomeAssistant, name: str) -> str | None:
    """The area whose name is a word of the panel's ("Kitchen panel" -> Kitchen); the longest wins."""
    words = f" {name.casefold()} "
    hits = [a for a in ar.async_get(hass).async_list_areas() if f" {a.name.casefold()} " in words]
    return max(hits, key=lambda a: len(a.name)).id if hits else None


class LumiLangConfigFlow(ConfigFlow, domain=DOMAIN):
    """One config entry per panel, and one for a linked account."""

    VERSION = 1
    MINOR_VERSION = 3  # what each step changed: async_migrate_entry

    def __init__(self) -> None:
        self._announce: dict[str, Any] = {}
        self._label = ""  # what the dialog calls the announced panel (_async_label)
        self._other = False  # the pick list offers the way back to the menu
        self._transport = TRANSPORT_WS
        self._broker: dict[str, Any] | None = None
        self._found: dict[str, dict[str, Any]] = {}
        self._on_mqtt: dict[str, dict[str, Any]] = {}  # those of them on Home Assistant's own MQTT server
        self._again: ConfigEntry | None = None  # the entry of a panel that pairs again
        self._extra: dict[str, Any] = {}  # an install link's design and broker login (install.py)
        self._client: account.Client | None = None
        self._device: dict[str, Any] = {}
        self._poll: asyncio.Task[dict[str, Any]] | None = None
        self._linked: dict[str, Any] = {}
        self._kept = False  # the grant went into an entry, or was revoked where it did not

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return PanelOptionsFlow()

    @classmethod
    @callback
    def async_supports_options_flow(cls, config_entry: ConfigEntry) -> bool:
        # The hub entry holds no panel, and every setting there is belongs to a panel or to the Displays page.
        return not account.is_account(config_entry) and config_entry.data.get(CONF_KIND) != KIND_HUB

    # --- discovery -----------------------------------------------------------

    async def async_step_mqtt(self, discovery_info: MqttServiceInfo) -> ConfigFlowResult:
        """A panel a person connected to Home Assistant's MQTT server by hand announced itself there (PROV-5)."""
        announce = parse_announce(discovery_info.topic, discovery_info.payload)
        if announce is None:
            return self.async_abort(reason="invalid_discovery_info")
        if seen.SEEN in self.hass.data:  # Home Assistant's MQTT may be set up long after this integration
            self.hass.async_create_background_task(
                seen.async_watch_ha(self.hass, HaMqttTransport(self.hass)), f"{DOMAIN} seen"
            )
        return await self._discovered(announce, TRANSPORT_HA, None)

    async def async_step_integration_discovery(self, discovery_info: dict[str, Any]) -> ConfigFlowResult:
        """A panel announced itself on a fleet broker another entry already uses, or claimed its install link."""
        if "adopt" in discovery_info:
            return await self._adopt(discovery_info)
        if "lan" in discovery_info:
            return await self._lan_found(discovery_info["lan"])
        transport = discovery_info.get("via", TRANSPORT_FLEET)  # "via": Displays → Panels' Add (seen.py)
        return await self._discovered(discovery_info[CONF_ANNOUNCE], transport, discovery_info.get(CONF_BROKER))

    async def _adopt(self, info: dict[str, Any]) -> ConfigFlowResult:
        """install.py matched the panel's claim: its link said the name, room and design; no card to confirm."""
        adopt = info["adopt"]
        announce = adopt["announce"]
        await self.async_set_unique_id(announce["id"], raise_on_progress=False)
        self._abort_if_unique_id_configured()
        await self._async_announced(announce, TRANSPORT_WS, None)
        login = info.get("login")
        self._extra = {CONF_DESIGN: adopt.get("design_id"), CONF_LOGIN: login if isinstance(login, str) else None}
        return self._create(adopt.get("area_id"))

    async def _lan_found(self, announce: dict[str, Any]) -> ConfigFlowResult:
        """A panel with no server signed in as a guest; a person confirms it with its code. One that is added already
        lost its login (a reset, a changed certificate): the code gives its entry a new one. Its card from another
        server has no field for the code and would keep this one out. One a person opened stays, and so does any beside
        it: it keeps this one out too, and asks for the code itself."""
        flows = self.hass.config_entries.flow
        cards = flows.async_progress_by_handler(DOMAIN, match_context={"unique_id": announce["id"]})
        if not any(c["context"]["source"] == SOURCE_USER or c["context"].get("dismiss_protected") for c in cards):
            for card in cards:
                if card["step_id"] == "confirm":
                    flows.async_abort(card["flow_id"])
        self._again = await self.async_set_unique_id(announce["id"])
        if self._again is not None and self._again.source == SOURCE_IGNORE:
            self._again = None
            self._abort_if_unique_id_configured()
        await self._async_announced(announce, TRANSPORT_WS, None)
        if self._again is not None:
            self._label = self._again.title
        self.context["title_placeholders"] = {"name": self._label}
        return await (self.async_step_join() if self._again is None else self.async_step_join_again())

    async def async_step_join_again(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The code of a panel that is added already: its entry, room and screen stay."""
        return await self.async_step_join(user_input)

    async def async_step_join(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The code on the panel's glass: only that panel can check it (SEC-36)."""
        again = self._again is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            code = re.sub(r"\s", "", user_input[CONF_CODE])
            if not discovery_lan.CODE.fullmatch(code):
                errors[CONF_CODE] = "code_wrong"
            elif isinstance(
                answer := await discovery_lan.async_join(
                    self.hass, self._announce["id"], code, user_input.get(CONF_CONNECTION)
                ),
                str,
            ):
                if self._again is not None:
                    return await self._renewed(self._again, answer)
                self._extra = {CONF_LOGIN: answer}
                return self._create(user_input.get(CONF_AREA), name=user_input.get(CONF_NAME))
            elif answer is discovery_lan.JoinEnd.WRONG:
                errors[CONF_CODE] = "code_wrong"
            elif answer in (
                discovery_lan.JoinEnd.BUSY,
                discovery_lan.JoinEnd.ADDRESS,
                discovery_lan.JoinEnd.EXPIRED,
            ):  # the card stays usable
                errors["base"] = f"join_{answer.value}"
            else:
                return self.async_abort(reason=f"join_{answer.value}")
        both = discovery_lan.reached_over_both(self.hass, self._announce["id"])
        fields: dict[vol.Marker, Any] = {vol.Required(CONF_CODE): str}
        if not again:
            fields |= {vol.Optional(CONF_AREA): selector.AreaSelector(), vol.Optional(CONF_NAME): str}
        if both:
            fields[vol.Required(CONF_CONNECTION, default=HTTPS)] = _connections()
        answers = user_input or {CONF_AREA: _guess_area(self.hass, self._label), CONF_NAME: self._label}
        return self.async_show_form(
            step_id="join_again" if again else "join",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(fields), {key: value for key, value in answers.items() if key != CONF_CODE}
            ),
            description_placeholders={"name": self._label},
            errors=errors,
        )

    async def _renewed(self, entry: ConfigEntry, login: str) -> ConfigFlowResult:
        """The entry of a panel that paired again, wherever it dialed before: its new login, and the old ones end."""
        await discovery_lan.async_give_login(self.hass, entry, login, self._announce)
        return self.async_abort(reason="join_renewed")

    async def _discovered(
        self, announce: dict[str, Any], transport: str, broker: dict[str, Any] | None
    ) -> ConfigFlowResult:
        self.hass.data.setdefault(BOARDS, set()).add(announce["id"])
        if moved := moved_entry(self._async_current_entries(include_ignore=False), announce):
            await async_move_entry(self.hass, moved, announce)  # display-fleet DEV-35
            return self.async_abort(reason="moved")
        await self.async_set_unique_id(announce["id"])
        self._abort_if_unique_id_configured()
        if announce["id"] in _held_by_predecessor(self.hass):  # two integrations would drive one screen
            return self.async_abort(reason="held_by_predecessor")
        await self._async_announced(announce, transport, broker)
        self.context["title_placeholders"] = {"name": self._label}
        installs = self.hass.data.get(INSTALLS_KEY)
        if installs and (installs.is_reserved(announce["id"]) or installs.is_reserved(announce.get("account"))):
            # From an install link: it adopts itself when its live, claimed announce comes (install.py).
            return self.async_abort(reason="awaiting_claim")
        return await self.async_step_confirm()

    async def _async_announced(self, announce: dict[str, Any], transport: str, broker: dict[str, Any] | None) -> None:
        self._announce, self._transport, self._broker = announce, transport, broker
        self._label = await _async_label(self.hass, announce)

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Which room, and a name: the room's devices are the panel's first screen. A panel that shows a code by now
        has left the server it was found on: its code adds it, and this step would add one that never answers."""
        if self.cur_step is not None:  # a person has opened it: Home Assistant marks that itself from 2026.3 on
            self.context["dismiss_protected"] = True
        if (announce := self._showing().get(self._announce["id"])) is not None:
            await self._async_announced(announce, TRANSPORT_WS, None)
            return await self.async_step_join()
        if user_input is not None:
            return self._create(user_input.get(CONF_AREA), name=user_input.get(CONF_NAME))
        guess = _guess_area(self.hass, self._label)
        return self.async_show_form(
            step_id="confirm",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Optional(CONF_AREA): selector.AreaSelector(), vol.Optional(CONF_NAME): str}),
                {CONF_AREA: guess, CONF_NAME: self._label},
            ),
            description_placeholders={
                "name": self._label,
                "id": self._announce["id"],
                "model": self._announce.get("model") or "?",
                "camera_https": await _async_camera_https(self.hass),
            },
        )

    def _create(self, area: str | None, name: str | None = None, **finish: Any) -> ConfigFlowResult:
        data = {
            CONF_PANEL_ID: self._announce["id"],
            CONF_TRANSPORT: self._transport,
            CONF_ANNOUNCE: self._announce,
            CONF_AREA: area,
        }
        if self._broker:
            data[CONF_BROKER] = self._broker
        if self._transport == TRANSPORT_HA:  # removing the entry makes Home Assistant offer the panel again
            self.context.setdefault(
                "discovery_key",
                DiscoveryKey(domain="mqtt", key=f"{TOPIC_ROOT}/{self._announce['id']}/{UP_ANNOUNCE}", version=1),
            )
        data |= {k: v for k, v in self._extra.items() if v}
        return self.async_create_entry(title=self._apart(name or self._default_name(area)), data=data, **finish)

    def _apart(self, title: str) -> str:
        """`title`, or with the first free number from 2 when another panel has it: X, X 2, X 3."""
        entries = self.hass.config_entries.async_entries(DOMAIN)
        others = {e.title for e in entries if e.unique_id != self._announce["id"]}
        number = 2
        while title in others and f"{title} {number}" in others:
            number += 1
        return f"{title} {number}" if title in others else title

    def _default_name(self, area_id: str | None) -> str:
        """The panel's own name; else its room's ("Kitchen panel"), not a raw id (display-fleet #1237)."""
        if self._announce.get("name") or not area_id or not (area := ar.async_get(self.hass).async_get_area(area_id)):
            return self._label
        return f"Panel {area.name}" if self.hass.config.language == "de" else f"{area.name} panel"

    # --- by hand -------------------------------------------------------------

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Panels waiting to be added first, picked with one click; the menu when there are none. The Displays page's
        sign-in button starts here too, and goes straight to the account's device grant at the hub's address."""
        if self.context.get(account.SIGN_IN):
            from .link import hub_address  # here: at load, link's imports reach this module

            return await self.async_step_link({account.CONF_URL: hub_address(self.hass)})
        await self._async_waiting()
        if self._choices():
            self._other = True
            return await self.async_step_pick()
        return self._menu()

    def _menu(self) -> ConfigFlowResult:
        # "fleet" is the only broker left to choose, and it is a place, not a setting: panels that dial a LumiLang
        # broker instead of this Home Assistant. Nothing else asks about a broker (HA-109).
        return self.async_show_menu(step_id="user", menu_options=["virtual", "esp", "fleet", "link"])

    async def _async_waiting(self) -> None:
        """The panels that show a code (SEC-36) and those a person connected to Home Assistant's MQTT server by hand."""
        await self._async_set_up()  # a first install has no broker yet, and a panel waiting on it is the point
        self._transport, self._on_mqtt = TRANSPORT_WS, await self._async_on_mqtt()
        self._found = {**self._on_mqtt, **self._showing()}  # one that shows a code is added by it, wherever else it was

    async def _async_on_mqtt(self) -> dict[str, dict[str, Any]]:
        """The announces on Home Assistant's own MQTT now; none when it is absent or too slow to hold the dialog."""
        if not self.hass.config_entries.async_entries("mqtt"):
            return {}
        try:
            async with asyncio.timeout(PROPOSE_WAIT):
                return await collect_announces(HaMqttTransport(self.hass), PROPOSE_SECONDS)
        except (HomeAssistantError, TimeoutError):
            return {}

    def _showing(self) -> dict[str, dict[str, Any]]:
        join = self.hass.data.get(discovery_lan.LAN)
        return {panel_id: waiting.announce for panel_id, waiting in join.showing().items()} if join else {}

    def _by_last_seen(self, choices: dict[str, dict[str, Any]]) -> list[str]:
        """The panel ids, the one heard from most recently first, then the rest by id."""
        sightings = self.hass.data.get(seen.SEEN)
        heard = {row["panel_id"]: row["last_seen"] or "" for row in sightings.rows()} if sightings else {}
        return sorted(sorted(choices), key=lambda panel_id: heard.get(panel_id, ""), reverse=True)

    def _choices(self) -> dict[str, dict[str, Any]]:
        """The announced panels that have no entry yet, here or in the integration before LumiLang."""
        taken = self._async_current_ids(include_ignore=False) | _held_by_predecessor(self.hass)
        return {panel_id: announce for panel_id, announce in self._found.items() if panel_id not in taken}

    # --- account (HA-42) -------------------------------------------------------

    async def async_step_link(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Optional: link one LumiLang account by a code approved in a browser or the signed-in app."""
        if any(account.is_account(e) for e in self._async_current_entries(include_ignore=False)):
            return self.async_abort(reason="already_linked")
        errors: dict[str, str] = {}
        if user_input is not None:
            if relay.address_problem(user_input[account.CONF_URL]) == "insecure":  # the tokens would go in cleartext
                errors[account.CONF_URL] = "cloud_insecure"
            elif await self._async_start(user_input[account.CONF_URL]):
                return await self.async_step_link_wait()
            else:
                errors["base"] = "cannot_connect"
        url = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.URL))
        return self.async_show_form(
            step_id="link",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(account.CONF_URL): url}),
                user_input or {account.CONF_URL: DEFAULT_CLOUD_URL},
            ),
            errors=errors,
        )

    async def _async_start(self, url: str) -> bool:
        self._client = account.Client(self.hass, url)
        try:
            self._device = await self._client.async_start(self.hass.config.location_name)
        except account.AccountError:
            return False
        return True

    async def async_step_link_wait(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The code and where to enter it, until a person approves, denies, or it expires."""
        if self._poll is None:
            self._poll = self.hass.async_create_task(self._async_link(), f"{DOMAIN} account link")
        if not self._poll.done():
            device = self._device
            return self.async_show_progress(
                step_id="link_wait",
                progress_action="link_wait",
                progress_task=self._poll,
                description_placeholders={
                    "code": device["user_code"],
                    "url": device["verification_uri"],
                    "link": device.get("verification_uri_complete") or device["verification_uri"],
                },
            )
        try:
            self._linked = self._poll.result()
        except account.AccountError as err:
            self._linked = {"failed": {"access_denied": "link_denied", "expired_token": "link_expired"}.get(err.code)}
        return self.async_show_progress_done(next_step_id="link_done")

    async def _async_link(self) -> dict[str, Any]:
        assert self._client is not None
        device = self._device
        tokens = await self._client.async_poll(
            device["device_code"], float(device.get("interval", 5)), float(device.get("expires_in", 600))
        )
        try:
            me = await self._client.async_me(tokens[account.ACCESS])
        except account.AccountError:
            await self._async_revoke(tokens[account.REFRESH])
            raise
        except asyncio.CancelledError:  # the flow went away just after the person approved
            self.hass.async_create_task(self._async_revoke(tokens[account.REFRESH]), f"{DOMAIN} revoke")
            raise
        data = {account.CONF_KIND: account.KIND_ACCOUNT, account.CONF_URL: self._client.base}
        return {"id": me["id"], "data": data | {account.CONF_NAME: me.get("name")} | account.token_data(tokens)}

    @callback
    def async_remove(self) -> None:
        """A sign-in cancelled after the person approved: the grant it fetched and will never store is revoked."""
        poll = self._poll
        if poll is None or self._kept:
            return
        if not poll.done():
            poll.cancel()
        elif not poll.cancelled() and poll.exception() is None:
            self._kept = True
            refresh = poll.result()["data"][account.REFRESH]
            self.hass.async_create_task(self._async_revoke(refresh), f"{DOMAIN} revoke")

    async def _async_revoke(self, refresh_token: str) -> None:
        """A grant this flow made and will not keep."""
        assert self._client is not None
        with contextlib.suppress(account.AccountError):
            await self._client.async_revoke(refresh_token)

    async def async_step_link_done(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if "failed" in self._linked:
            return self.async_abort(reason=self._linked["failed"] or "cannot_connect")
        data = self._linked["data"]
        self._kept = True
        await self.async_set_unique_id(self._linked["id"], raise_on_progress=False)
        try:
            if self.source == SOURCE_REAUTH:
                self._abort_if_unique_id_mismatch(reason="wrong_account")
                return self.async_update_reload_and_abort(self._get_reauth_entry(), data=data)
            self._abort_if_unique_id_configured()
        except AbortFlow:
            await self._async_revoke(data[account.REFRESH])
            raise
        return self.async_create_entry(title=data[account.CONF_NAME] or "LumiLang account", data=data)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The service refused the refresh token: link the same account again."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None or self.context.get(account.SIGN_IN):  # the button was the confirmation
            if await self._async_start(self._get_reauth_entry().data[account.CONF_URL]):
                return await self.async_step_link_wait()
            errors["base"] = "cannot_connect"
        return self.async_show_form(
            step_id="reauth_confirm",
            description_placeholders={"name": self._get_reauth_entry().title},
            errors=errors,
        )

    async def async_step_virtual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """A browser panel, set up at once: the link makes a browser it, and carries only its id."""
        panel_id = _new_virtual_id(self.hass, self._async_current_ids(include_ignore=True))
        await self.async_set_unique_id(panel_id)
        # Named as Home Assistant's menu calls it; a second one gets the end of its id (_apart), never the whole id.
        name = await messages.async_text(self.hass, "panel_virtual")
        announce = {"v": 1, "id": panel_id, "name": name, "virtual": True}
        await self._async_announced(announce, TRANSPORT_VIRTUAL, None)  # its label names the entry and the device
        self._extra = {CONF_ASK_SIZE: True}  # its first browser asks how big its screen is (HA-154)
        return self._create(None, description="virtual", description_placeholders={"link": _link(self.hass, panel_id)})

    async def async_step_esp(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """A board, wherever it dials in from: nobody is asked for a broker, because the panels all arrive here."""
        await self._async_waiting()
        state = self.hass.data.get(wslink.WSLINK)
        if (state is None or not state.on) and not self._found:
            return self.async_abort(reason="unavailable")
        return await self.async_step_pick()

    async def _async_set_up(self) -> None:
        """A first install has no entry yet: set the integration up, so Displays and its install links exist."""
        if DOMAIN not in self.hass.config.components:
            await async_setup_component(self.hass, DOMAIN, {})

    async def async_step_import(self, _import_data: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The hub entry, added by the integration itself: Home Assistant loads LumiLang from it at every start, so
        Displays and the panels' broker are there before the first panel is added (#54)."""
        await self.async_set_unique_id(KIND_HUB)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title="LumiLang", data={CONF_KIND: KIND_HUB})

    async def async_step_fleet(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            broker = {
                CONF_HOST: user_input[CONF_HOST],
                CONF_PORT: user_input[CONF_PORT],
                CONF_USERNAME: user_input.get(CONF_USERNAME, ""),
                CONF_PASSWORD: user_input.get(CONF_PASSWORD, ""),
                CONF_TLS: user_input[CONF_TLS],
            }
            client = FleetTransport(self.hass, BrokerConfig.from_dict(broker))
            try:
                await client.async_connect()
                self._found = await collect_announces(client)
            except ConnectionError:
                errors["base"] = "cannot_connect"
            else:
                self._transport, self._broker = TRANSPORT_FLEET, broker
                return await self.async_step_pick()
            finally:
                await client.async_close()
        return self.async_show_form(
            step_id="fleet",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_HOST): str,
                        vol.Required(CONF_PORT, default=1883): vol.Coerce(int),
                        vol.Optional(CONF_USERNAME): str,
                        vol.Optional(CONF_PASSWORD): selector.TextSelector(
                            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                        ),
                        vol.Required(CONF_TLS, default=False): bool,
                    }
                ),
                user_input,
            ),
            errors=errors,
        )

    async def async_step_pick(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if not (choices := self._choices()):
            return self.async_abort(reason="no_panels")
        if user_input is not None:
            if user_input[CONF_PANEL_ID] == OTHER:
                return self._menu()
            panel_id = user_input[CONF_PANEL_ID]
            ignored = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, panel_id)
            if ignored is not None and ignored.source == SOURCE_IGNORE:  # picking it by hand undoes the ignore
                await self.hass.config_entries.async_remove(ignored.entry_id)
            await self.async_set_unique_id(panel_id, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            by_hand = self._transport == TRANSPORT_WS and panel_id not in self._showing() and panel_id in self._on_mqtt
            transport = TRANSPORT_HA if by_hand else self._transport
            await self._async_announced(choices[panel_id], transport, self._broker)
            return await (self.async_step_join() if transport == TRANSPORT_WS else self.async_step_confirm())
        options = [
            selector.SelectOptionDict(value=panel_id, label=await _async_entry_label(self.hass, choices[panel_id]))
            for panel_id in self._by_last_seen(choices)
        ]
        if self._other:
            options.append(
                selector.SelectOptionDict(value=OTHER, label=await messages.async_text(self.hass, "pick_other"))
            )
        return self.async_show_form(
            step_id="pick",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PANEL_ID, default=options[0]["value"]): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=options)
                    )
                }
            ),
        )


class PanelOptionsFlow(OptionsFlow):
    """A screen for the panel, the glass and look it is compiled for; and, for every panel, where AI designs render."""

    def __init__(self) -> None:
        self._template = ""
        self._display: dict[str, Any] = {}
        self._deleted: dict[str, int] = {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        panel_id = self.config_entry.data[CONF_PANEL_ID]
        devices = dr.async_entries_for_config_entry(dr.async_get(self.hass), self.config_entry.entry_id)
        return self.async_show_menu(  # @req HA-153
            step_id="init",
            description_placeholders={
                "device": f"/config/devices/device/{devices[0].id}" if devices else "/config/devices/dashboard",
                "displays": f"{SIDEBAR}/panels/{panel_id}",
            },
            menu_options=["screen", "display", "ask", "ai", "store", "cloud", "studio", "identity", "setup_data"],
        )

    def _save(self, **changes: Any) -> ConfigFlowResult:
        return self.async_create_entry(data={**self.config_entry.options, **changes})

    # --- screen --------------------------------------------------------------

    async def async_step_screen(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._template = user_input[CONF_TEMPLATE]
            if self._template != "room":
                return await self.async_step_entities()
            if await self._show({}) is None:
                return self._save_screen({})
            errors["base"] = "not_shown"
        return self.async_show_form(
            step_id="screen",
            errors=errors,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_TEMPLATE): selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=list(templates.CHOICES), translation_key=CONF_TEMPLATE
                            )
                        ),
                    }
                ),
                {CONF_TEMPLATE: self.config_entry.options.get(CONF_TEMPLATE, "room")},
            ),
        )

    async def async_step_entities(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders = {"template": self._template, "error": ""}
        if user_input is not None:
            if (err := await self._show(user_input)) is None:
                return self._save_screen(user_input)
            errors["base"] = "not_shown"
            placeholders["error"] = err
        if self._template == "weather":
            config = selector.EntitySelectorConfig(domain="weather")
            key = "entity"
        elif self._template in ("entities", "lights"):
            config = selector.EntitySelectorConfig(multiple=True)
            if self._template == "lights":
                config = selector.EntitySelectorConfig(domain="light", multiple=True)
            key = "entities"
        else:
            config = selector.EntitySelectorConfig(domain="climate" if self._template == "climate" else "media_player")
            key = "entity"
        opts = self.config_entry.options
        previous = opts if opts.get(CONF_TEMPLATE) == self._template else {}
        return self.async_show_form(
            step_id="entities",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {vol.Required(key): selector.EntitySelector(config)}
                    | ({} if self._template == "weather" else {vol.Optional("title"): str})
                ),
                user_input or previous,
            ),
            description_placeholders=placeholders,
            errors=errors,
        )

    async def _show(self, answers: dict[str, Any]) -> str | None:
        """Put the chosen screen on the panel; why not, if it could not be."""
        try:
            panel = self.config_entry.runtime_data
            if self._template == "weather":
                await panel.async_show_weather(answers["entity"])
            else:
                await panel.async_show_spec(templates.build(self._template, answers, templates.dimmable_in(self.hass)))
        except (SpecError, LumiLangError, vol.Invalid, HomeAssistantError) as err:
            _LOGGER.warning("screen %s not shown: %s", self._template, err)
            return str(err)
        return None

    def _save_screen(self, answers: dict[str, Any]) -> ConfigFlowResult:
        keep = {k: v for k, v in self.config_entry.options.items() if k not in SCREEN_KEYS}
        return self.async_create_entry(data={**keep, CONF_TEMPLATE: self._template, **answers})

    # --- display -------------------------------------------------------------

    def _looks(self) -> list[selector.SelectOptionDict]:
        """The built-in looks (translated), then the custom themes, made in the editor or in YAML, by name."""
        custom = self.hass.data.get(THEMES)
        own = [] if custom is None else custom.list()
        return [selector.SelectOptionDict(value=x, label=x) for x in looks.THEMES] + [
            selector.SelectOptionDict(value=themes.look(t["id"]), label=t["name"]) for t in own
        ]

    async def async_step_display(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        opts = self.config_entry.options
        if user_input is not None:
            look = {
                CONF_THEME: user_input[CONF_THEME],
                CONF_LOOK: user_input.get(CONF_LOOK) or opts.get(CONF_LOOK, styles.STANDARD),
                CONF_OPTIMISE: user_input.get(CONF_OPTIMISE, True),
            }
            if rgb := user_input.get(CONF_SEED):
                look[CONF_SEED] = "#" + "".join(f"{int(c):02x}" for c in rgb)
            if user_input[CONF_BOARD] == BOARD_CUSTOM:
                self._display = look
                return await self.async_step_custom()
            glass = None if user_input[CONF_BOARD] == BOARD_AUTO else user_input[CONF_BOARD]
            return self._save(**look, **{CONF_DISPLAY: glass})
        current = opts.get(CONF_DISPLAY)
        board = BOARD_CUSTOM if isinstance(current, dict) else (current or BOARD_AUTO)
        now = self.config_entry.runtime_data.display
        seed = {CONF_SEED: [int(c[i : i + 2], 16) for i in (1, 3, 5)]} if (c := opts.get(CONF_SEED)) else {}
        return self.async_show_form(
            step_id="display",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_BOARD): selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=[BOARD_AUTO, *displays.BOARDS, BOARD_CUSTOM], translation_key=CONF_BOARD
                            )
                        ),
                        vol.Required(CONF_THEME): selector.SelectSelector(
                            selector.SelectSelectorConfig(options=self._looks(), translation_key=CONF_THEME)
                        ),
                        vol.Optional(CONF_LOOK): selector.SelectSelector(
                            selector.SelectSelectorConfig(options=list(styles.STYLES), translation_key=CONF_LOOK)
                        ),
                        vol.Optional(CONF_SEED): selector.ColorRGBSelector(),
                        vol.Optional(CONF_OPTIMISE): selector.BooleanSelector(),
                    }
                ),
                {
                    CONF_BOARD: board,
                    CONF_THEME: opts.get(CONF_THEME, looks.DEFAULT_THEME),
                    CONF_LOOK: opts.get(CONF_LOOK, styles.STANDARD),
                    CONF_OPTIMISE: opts.get(CONF_OPTIMISE, True),
                    **seed,
                },
            ),
            description_placeholders={"w": str(now.w), "h": str(now.h), "dpi": str(now.dpi), "shape": now.shape},
        )

    async def async_step_custom(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            glass = {k: int(user_input[k]) for k in ("w", "h", "dpi", "nodes")} | {"shape": user_input["shape"]}
            old = self.config_entry.options.get(CONF_DISPLAY)
            if isinstance(old, dict) and (old.get("w"), old.get("h")) == (glass["w"], glass["h"]):
                glass = {**old, **glass}  # a browser panel's "turns" and colour stay
            return self._save(**self._display, **{CONF_DISPLAY: glass})
        now = self.config_entry.runtime_data.display.as_dict()
        pixels = selector.NumberSelector(selector.NumberSelectorConfig(min=64, max=4096, mode="box"))
        return self.async_show_form(
            step_id="custom",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required("w"): pixels,
                        vol.Required("h"): pixels,
                        vol.Required("dpi"): selector.NumberSelector(
                            selector.NumberSelectorConfig(min=50, max=600, mode="box")
                        ),
                        vol.Required("shape"): selector.SelectSelector(
                            selector.SelectSelectorConfig(options=list(displays.SHAPES), translation_key="shape")
                        ),
                        vol.Required("nodes"): selector.NumberSelector(
                            selector.NumberSelectorConfig(min=20, max=1000, mode="box")
                        ),
                    }
                ),
                now,
            ),
        )

    async def async_step_setup_data(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The setup records this whole install sent when boards were identified; ticked and saved, deleted at once."""
        data = self.hass.data[fingerprint.SETUP_DATA]
        if user_input is not None:
            if not user_input.get("delete"):
                return self._save()
            self._deleted = await data.async_delete_all()
            return await self.async_step_setup_data_deleted()
        status = data.status()
        return self.async_show_form(
            step_id="setup_data",
            data_schema=vol.Schema({vol.Optional("delete", default=False): selector.BooleanSelector()}),
            description_placeholders={"sent": str(status["sent"]), "undeleted": str(status["undeleted"])},
        )

    async def async_step_setup_data_deleted(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self._save()
        done = self._deleted
        key = "fp_deleted_pending" if done["failed"] else "fp_deleted"
        return self.async_show_form(
            step_id="setup_data_deleted",
            description_placeholders={
                "result": await messages.async_text(self.hass, key, deleted=done["deleted"], failed=done["failed"])
            },
        )

    async def async_step_ask(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:  # @req HA-103
        """The devices a person marks "ask every time", for every panel: a mark only adds a question."""
        if user_input is not None:
            await self.hass.data[SETTINGS].async_set(
                **{CONF_ASK: asking.marks(self.hass, user_input.get(CONF_ASK, []))}
            )
            return self._save()
        pick = selector.EntitySelector(selector.EntitySelectorConfig(multiple=True))
        return self.async_show_form(
            step_id="ask",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Optional(CONF_ASK): pick}), {CONF_ASK: asking.marked(self.hass)}
            ),
        )

    async def async_step_ai(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            await self.hass.data[SETTINGS].async_set(**{CONF_LUMILANG_MCP: user_input.get(CONF_LUMILANG_MCP)})
            return self._save()
        url = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.URL))
        return self.async_show_form(
            step_id="ai",
            description_placeholders={
                "example_url": "https://lumilang.ai/mcp/anonymous",  # no URL in a string (hassfest)
                "agents": ", ".join(agents_with_api(self.hass)) or "-",
            },
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Optional(CONF_LUMILANG_MCP): url}), self.hass.data[SETTINGS].data
            ),
        )

    async def async_step_store(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            await self.hass.data[SETTINGS].async_set(**{CONF_STORE: user_input.get(CONF_STORE)})
            return self._save()
        url = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.URL))
        return self.async_show_form(
            step_id="store",
            description_placeholders={"example_url": "https://store.example.ts.net"},  # no URL in a string (hassfest)
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Optional(CONF_STORE): url}), self.hass.data[SETTINGS].data
            ),
        )

    async def async_step_cloud(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            address = (user_input.get(CONF_CLOUD) or "").strip()
            if address and relay.address_problem(address) == "insecure":
                errors[CONF_CLOUD] = "cloud_insecure"
            else:
                await self.hass.data[SETTINGS].async_set(**{CONF_CLOUD: address or None})
                self.hass.data[STUDIO].redial()  # a linked account's socket goes to the new address
                return self._save()
        url = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.URL))
        return self.async_show_form(
            step_id="cloud",
            description_placeholders={"example_url": "https://cloud.example.ts.net"},  # no URL in a string (hassfest)
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Optional(CONF_CLOUD): url}), user_input or self.hass.data[SETTINGS].data
            ),
            errors=errors,
        )

    async def async_step_studio(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Whether the linked account's LumiLang studio may show its screens on these panels, with which values."""
        studio = self.hass.data[STUDIO]
        domains = sorted(catalog.counts(self.hass)[0])
        if user_input is not None:
            consent = {"domains": user_input.get(CONF_STUDIO_DOMAINS, [])}
            await studio.async_allow(bool(user_input[CONF_STUDIO_ALLOWED]), consent)
            return self._save()
        kept = studio.data["consent"] or {}
        pick = selector.SelectSelector(selector.SelectSelectorConfig(options=domains, multiple=True))
        return self.async_show_form(
            step_id="studio",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_STUDIO_ALLOWED): selector.BooleanSelector(),
                        vol.Optional(CONF_STUDIO_DOMAINS): pick,
                    }
                ),
                {CONF_STUDIO_ALLOWED: studio.data["allowed"], CONF_STUDIO_DOMAINS: kept.get("domains", [])},
            ),
        )

    async def async_step_identity(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """INTERIM (SRV-24): what the assistant identity is, and Reset: every open link ends, a new id and secret."""
        from .link import ASSISTANTS  # here: link -> websocket -> ... -> frontend imports this module

        if user_input is not None:
            done = await self.hass.data[ASSISTANTS].reset_identity()
            return self.async_abort(
                reason="identity_reset", description_placeholders={"count": str(done["revoked"] + done["unreached"])}
            )
        return self.async_show_form(
            step_id="identity",
            description_placeholders={"count": str(len(self.hass.data[ASSISTANTS].grants))},
            data_schema=vol.Schema({}),
        )


async def async_watch_fleet(hass: HomeAssistant, transport: FleetTransport, broker: dict[str, Any]) -> None:
    """Offer every panel announcing on a fleet broker an entry already uses."""

    def on_message(topic: str, payload: str, _retain: bool) -> None:
        if (msg := parse_announce(topic, payload)) is None:
            return
        discovery_flow.async_create_flow(
            hass, DOMAIN, {"source": "integration_discovery"}, {CONF_ANNOUNCE: msg, CONF_BROKER: broker}
        )

    transport.watch_unsub = await transport.async_subscribe(ANNOUNCE_SUB, on_message)
    await seen.async_watch_fleet(hass, transport, broker)
