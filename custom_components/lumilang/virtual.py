"""Virtual panels: a browser is a panel through HA's websocket API, relayed onto an in-process bus.

The bus is the third Transport: DisplayPanel talks to it as to a broker. A websocket connection that
`connect`s to a virtual id HA issued (`v` + 8 digits) that no board has announced holds it (the newest
connect wins), sees its `dn/` messages, retained ones first, and may `publish` only a panel's `up/` leaves
under that id; closing it publishes the retained `up/status` offline, as a broker publishes a last will.
`mirror` shows any configured panel's `dn/` and holds nothing.

Who may (#247): an admin may be any virtual panel and mirror any panel. A user who is not an admin (a wall tablet's
kiosk user) may be a virtual panel no other such user has been, and from then on that one is theirs; they may ask its
renderer (`virtual/bundle`) and mirror it, and nothing else. Which user a virtual panel belongs to is kept in
`.storage` and forgotten with the panel.
"""

from __future__ import annotations

from collections.abc import Callable
import contextlib
from dataclasses import dataclass
from datetime import timedelta
import json
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util.hass_dict import HassKey
from paho.mqtt.client import topic_matches_sub
import voluptuous as vol

from . import display as displays, messages, stamps, theme as looks
from .at_home import request_in_home
from .config_flow import BOARDS, VIRTUAL_ID, parse_announce
from .const import (
    CONF_ASK_SIZE,
    CONF_DISPLAY,
    CONF_TRANSPORT,
    DN_PATCH,
    DN_THEME,
    DOMAIN,
    TOPIC_ROOT,
    TRANSPORT_VIRTUAL,
    UP_ANNOUNCE,
    UP_BRIGHTNESS,
    UP_EMIT,
    UP_HEALTH,
    UP_REPORT,
    UP_STATUS,
    UP_THEME,
    WS_CONNECT,
    WS_MIRROR,
    WS_PUBLISH,
)
from .spec import PAGE_KEY, PAGE_VERBS
from .transport import MessageCallback

BUS: HassKey[VirtualBus] = HassKey(f"{DOMAIN}_virtual")
PANEL_ID = vol.All(str, vol.Match(r"^[A-Za-z0-9_-]{1,64}$"))
WS_RESEND = f"{DOMAIN}/panels/resend"
WS_SIZE = f"{DOMAIN}/virtual/size"
PIXELS = vol.All(vol.Coerce(int), vol.Range(min=64, max=4096))  # as Configure's custom size takes them
ERR_NOT_ADDED, ERR_NOT_LOADED = "not_added", "not_loaded"
THEME_ASK = 30.0  # s between the asks a live view makes of the panel's theme (a pick on the glass is never reported)
MIRROR_GRACE = 3.0  # s for the broker's retained dn/ to arrive before the view falls back to what HA sent
ERR_ADMIN_ONLY, ERR_NOT_YOURS = "virtual_admin_only", "virtual_not_yours"  # translation keys of the refusals
UP_LEAF = vol.In((UP_ANNOUNCE, UP_STATUS, UP_HEALTH, UP_BRIGHTNESS, UP_EMIT, UP_REPORT, UP_THEME))


@dataclass
class _Holder:
    connection: websocket_api.ActiveConnection
    msg_id: int
    in_home: bool = False  # the browser reached Home Assistant from the home (HA-103)


class VirtualBus:
    """An in-process broker with retained messages; the `dn/` ones outlive a restart, as the glass's do."""

    has_clock = False  # a browser renders in its own zone: no dn/config/time (HA-40)

    def __init__(self, hass: HomeAssistant) -> None:
        self._subs: list[tuple[str, MessageCallback]] = []
        self._retained: dict[str, str] = {}
        self._store: Store[dict[str, str]] = Store(hass, 1, f"{DOMAIN}.virtual")
        self._users_store: Store[dict[str, str]] = Store(hass, 1, f"{DOMAIN}.virtual_users", private=True)
        self.holders: dict[str, _Holder] = {}
        self.users: dict[str, str] = {}  # virtual panel id -> the id of the HA user (not an admin) it belongs to

    async def async_load(self) -> None:
        self._retained = await self._store.async_load() or {}
        self.users = await self._users_store.async_load() or {}

    def refusal(self, hass: HomeAssistant, connection: websocket_api.ActiveConnection, panel_id: str) -> str | None:
        """Why a user who is not an admin may not reach `panel_id` (a translation key), else None: only a virtual id HA
        issued, and only one no other such user has. An admin is never refused here."""
        user = connection.user
        if user is None or user.is_admin:
            return None
        if _refusal(hass, panel_id) is not None:
            return ERR_ADMIN_ONLY
        return None if self.users.get(panel_id, user.id) == user.id else ERR_NOT_YOURS

    @callback
    def claim(self, connection: websocket_api.ActiveConnection, panel_id: str) -> None:
        """The first user who is not an admin to be `panel_id` makes it theirs."""
        user = connection.user
        if user is not None and not user.is_admin and panel_id not in self.users:
            self.users[panel_id] = user.id
            self._users_store.async_delay_save(lambda: dict(self.users), 0)

    @callback
    def subscribe(self, topic: str, cb: MessageCallback) -> Callable[[], None]:
        """Subscribe; what is retained under `topic` is delivered at once."""
        sub = (topic, cb)
        self._subs.append(sub)
        for retained, payload in list(self._retained.items()):
            if topic_matches_sub(topic, retained):
                cb(retained, payload, True)

        @callback
        def unsubscribe() -> None:
            with contextlib.suppress(ValueError):
                self._subs.remove(sub)

        return unsubscribe

    @callback
    def publish(self, topic: str, payload: str, retain: bool = False) -> None:
        if retain:
            if payload:
                self._retained[topic] = payload
            else:
                self._retained.pop(topic, None)
            if topic.split("/")[2] == "dn":
                self._store.async_delay_save(self._persisted, 1)
        for sub, cb in list(self._subs):
            if topic_matches_sub(sub, topic):
                cb(topic, payload, False)

    @callback
    def forget(self, panel_id: str) -> None:
        """A removed panel: its retained state goes, the browser holding its id is told, a restart finds nothing, and
        it belongs to nobody."""
        if self.users.pop(panel_id, None) is not None:
            self._users_store.async_delay_save(lambda: dict(self.users), 0)
        prefix = f"{TOPIC_ROOT}/{panel_id}/"
        gone = [t for t in self._retained if t.startswith(prefix)]
        for topic in gone:
            del self._retained[topic]
        if any(t.split("/")[2] == "dn" for t in gone):
            self._store.async_delay_save(self._persisted, 1)
        if holder := self.holders.pop(panel_id, None):
            if release := holder.connection.subscriptions.pop(holder.msg_id, None):
                release()
            holder.connection.send_message(websocket_api.event_message(holder.msg_id, {"end": "removed"}))

    def _persisted(self) -> dict[str, str]:
        return {t: p for t, p in self._retained.items() if t.split("/")[2] == "dn"}

    async def async_subscribe(self, topic: str, cb: MessageCallback) -> Callable[[], None]:
        return self.subscribe(topic, cb)

    async def async_publish(self, topic: str, payload: str, retain: bool = False, qos: int = 1) -> None:
        self.publish(topic, payload, retain)

    async def async_in_home(self, panel_id: str) -> bool:
        return (holder := self.holders.get(panel_id)) is not None and holder.in_home


def _refusal(hass: HomeAssistant, panel_id: str) -> str | None:
    """Why a browser may not be `panel_id`: not a virtual id HA issued (a virtual entry holds it), or a board's."""
    if not VIRTUAL_ID.fullmatch(panel_id):
        return f"{panel_id} is not a virtual panel id"
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, panel_id)
    if panel_id in hass.data.get(BOARDS, ()) or (entry and entry.data.get(CONF_TRANSPORT) != TRANSPORT_VIRTUAL):
        return f"{panel_id} is a physical panel's id"
    if entry is None:
        return f"{panel_id} was not issued by Home Assistant: add one under Add a panel, Virtual panel"
    return None


def _topic(panel_id: str, leaf: str) -> str:
    return f"{TOPIC_ROOT}/{panel_id}/{leaf}"


class _Stream:
    """A subscription's events; those arriving before its result wait for it."""

    def __init__(self, connection: websocket_api.ActiveConnection, msg_id: int) -> None:
        self.connection, self.msg_id = connection, msg_id
        self._early: list[dict[str, Any]] | None = []

    @callback
    def send(self, event: dict[str, Any]) -> None:
        if self._early is None:
            self.connection.send_message(websocket_api.event_message(self.msg_id, event))
        else:
            self._early.append(event)

    @callback
    def forward(self, topic: str, payload: str, retain: bool) -> None:
        self.send({"leaf": topic.split("/", 2)[2], "payload": payload, "retain": retain})

    @callback
    def open(self) -> None:
        self.connection.send_result(self.msg_id)
        early, self._early = self._early or [], None
        for event in early:
            self.send(event)


@websocket_api.websocket_command({vol.Required("type"): WS_CONNECT, vol.Required("panel_id"): PANEL_ID})
@callback
def ws_connect(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Be panel `panel_id`: its `dn/` messages, retained first; an older connection holding it is ended."""
    panel_id = msg["panel_id"]
    if refusal := _refusal(hass, panel_id):
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, refusal)
        return
    bus = hass.data[BUS]
    if key := bus.refusal(hass, connection, panel_id):
        messages.send_error(connection, msg["id"], websocket_api.ERR_UNAUTHORIZED, key, panel_id=panel_id)
        return
    bus.claim(connection, panel_id)
    holder = _Holder(connection, msg["id"], request_in_home(hass))
    old, bus.holders[panel_id] = bus.holders.get(panel_id), holder
    if old is not None and (release_old := old.connection.subscriptions.pop(old.msg_id, None)):
        release_old()
        old.connection.send_message(websocket_api.event_message(old.msg_id, {"end": "replaced"}))
    stream = _Stream(connection, msg["id"])
    unsubscribe = bus.subscribe(_topic(panel_id, "dn/#"), stream.forward)

    @callback
    def release() -> None:
        unsubscribe()
        if bus.holders.get(panel_id) is holder:
            del bus.holders[panel_id]
            bus.publish(_topic(panel_id, UP_STATUS), "offline", retain=True)

    connection.subscriptions[msg["id"]] = release
    stream.open()


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_PUBLISH,
        vol.Required("panel_id"): PANEL_ID,
        vol.Required("leaf"): UP_LEAF,
        vol.Required("payload"): str,
        vol.Optional("retain", default=False): bool,
    }
)
@callback
def ws_publish(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Publish under the `up/` of a panel id this connection holds."""
    panel_id, leaf, payload = msg["panel_id"], msg["leaf"], msg["payload"]
    holder = hass.data[BUS].holders.get(panel_id)
    if holder is None or holder.connection is not connection:
        messages.send_error(connection, msg["id"], websocket_api.ERR_UNAUTHORIZED, "not_holder", panel_id=panel_id)
        return
    if refusal := _refusal(hass, panel_id):
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, refusal)
        return
    if leaf == UP_ANNOUNCE:
        announce = parse_announce(_topic(panel_id, leaf), payload)
        if announce is None or announce.get("virtual") is not True:
            messages.send_error(connection, msg["id"], websocket_api.ERR_INVALID_FORMAT, "not_virtual")
            return
    hass.data[BUS].publish(_topic(panel_id, leaf), payload, msg["retain"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SIZE,
        vol.Required("panel_id"): PANEL_ID,
        vol.Required("size"): vol.Any(
            None,  # follow the window
            {
                vol.Required("w"): PIXELS,
                vol.Required("h"): PIXELS,
                vol.Optional("dpi", default=96): vol.All(vol.Coerce(int), vol.Range(min=50, max=600)),
                vol.Optional("shape", default="rect"): vol.In(displays.SHAPES),
                vol.Optional("nodes"): vol.All(vol.Coerce(int), vol.Range(min=20, max=1000)),
                vol.Optional("color"): str,
                vol.Optional("turns"): bool,  # a device's own screen: held upright it is the same screen turned
            },
        ),
    }
)
@callback
# @req HA-155
def ws_size(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """How big a browser panel's screen is: the glass HA compiles for, or (None) the window it is in."""
    panel_id = msg["panel_id"]
    if refusal := _refusal(hass, panel_id):
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, refusal)
        return
    bus = hass.data[BUS]
    if key := bus.refusal(hass, connection, panel_id):
        messages.send_error(connection, msg["id"], websocket_api.ERR_UNAUTHORIZED, key, panel_id=panel_id)
        return
    bus.claim(connection, panel_id)
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, panel_id)
    options = {k: v for k, v in entry.options.items() if k != CONF_DISPLAY}
    if msg["size"] is not None:
        options[CONF_DISPLAY] = msg["size"]
    data = {k: v for k, v in entry.data.items() if k != CONF_ASK_SIZE}
    hass.config_entries.async_update_entry(entry, data=data, options=options)
    connection.send_result(msg["id"])


def mirror_status(panel: Any, source: str = "broker") -> dict[str, Any]:
    """What a live view says until, and besides, what the panel draws (docs/user-journeys.md §6)."""
    health = panel.data.health if isinstance(panel.data.health, dict) else {}
    report = panel.data.theme if isinstance(panel.data.theme, dict) else None
    return {
        "online": panel.data.online,
        "since": panel.online_since.isoformat() if panel.online_since else None,
        "screen": panel.screen is not None,
        "source": source,  # "integration": the broker didn't serve dn/, so this is what HA sent
        "app": health.get("fg"),  # the app in front, when the firmware says (else None)
        # The theme the panel says it wears (`hearth-light`); None: it has not said, so the view's colours are a guess.
        "theme": report.get("theme") if report and looks.worn_mode(report) else None,
    }


@websocket_api.websocket_command({vol.Required("type"): WS_MIRROR, vol.Required("panel_id"): PANEL_ID})
@websocket_api.async_response
# @req HA-173
async def ws_mirror(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Watch a configured panel's `dn/` messages, glass or virtual, with `{status}` events; publishes nothing.

    A broker that won't let HA read `dn/` (an ACL granting only write) sends nothing back: after MIRROR_GRACE the
    view gets what HA itself last sent, and the status says so. A user who is not an admin mirrors only their own
    virtual panel."""
    user = connection.user
    if user is not None and not user.is_admin and hass.data[BUS].users.get(msg["panel_id"]) != user.id:
        messages.send_error(
            connection, msg["id"], websocket_api.ERR_UNAUTHORIZED, ERR_ADMIN_ONLY, panel_id=msg["panel_id"]
        )
        return
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, msg["panel_id"])
    if entry is None:
        messages.send_error(connection, msg["id"], ERR_NOT_ADDED, "panel_not_added", panel_id=msg["panel_id"])
        return
    if entry.state is not ConfigEntryState.LOADED:
        reason = entry.reason or entry.state.value
        messages.send_error(
            connection, msg["id"], ERR_NOT_LOADED, "panel_not_loaded", panel_id=msg["panel_id"], reason=reason
        )
        return
    panel = entry.runtime_data
    stream = _Stream(connection, msg["id"])
    heard, source, unsubs = [False], ["broker"], []
    sent_theme: list[dict[str, Any] | None] = [None]  # what HA last sent the panel as its theme
    shown_theme: list[str | None] = [None]  # the theme text the view was last given

    @callback
    def theme_out() -> None:
        """The view wears the mode the panel says it wears, not only what HA sent: its own look sends no message, and a
        pick on the glass beats the server's. Until the panel has said, the view gets what HA sent, as it came."""
        text = json.dumps(looks.worn(sent_theme[0], panel.data.theme), separators=(",", ":"))
        if text != shown_theme[0]:
            shown_theme[0] = text
            stream.forward(panel.topic(DN_THEME), text, True)

    @callback
    def relay(topic: str, payload: str, retain: bool) -> None:
        if topic != panel.topic(DN_THEME):
            stream.forward(topic, payload, retain)
            return
        try:
            parsed = json.loads(payload) if payload else None
        except ValueError:
            parsed = None
        sent_theme[0] = parsed if isinstance(parsed, dict) else None
        if looks.worn_mode(panel.data.theme) is None:
            if payload != shown_theme[0]:  # asked again, not said anew
                shown_theme[0] = payload
                stream.forward(topic, payload, retain)
        else:
            theme_out()

    @callback
    def forward(topic: str, payload: str, retain: bool) -> None:
        heard[0] = heard[0] or topic != panel.topic(DN_THEME)  # the view's own ask for the theme is echoed back
        relay(topic, payload, retain)

    @callback
    def status() -> None:
        stream.send({"status": mirror_status(panel, source[0])})
        if looks.worn_mode(panel.data.theme) is not None:
            theme_out()  # the panel answered, or answered again: the view follows

    @callback
    def fall_back(_now: Any) -> None:
        if heard[0] or not panel.sent:
            return
        source[0] = "integration"
        status()
        for leaf, payload in panel.sent.items():
            relay(panel.topic(leaf), payload, True)
        unsubs.append(panel.async_add_sent_listener(lambda leaf, p, r: relay(panel.topic(leaf), p, r)))

    @callback
    def turned(_topic: str, payload: str, retain: bool) -> None:
        """The panel turned its own page (#125): HA sends nothing back, so the view is told the page here, with the
        panel's own stamp, as a patch it applies like any other."""
        try:
            emit = json.loads(payload) if not retain else None
        except ValueError:
            return
        if not isinstance(emit, dict) or emit.get("v") not in PAGE_VERBS or emit.get("from") != PAGE_KEY:
            return
        if not isinstance(value := emit.get("value"), int | float) or isinstance(value, bool):
            return
        stamp = stamps.read(emit)
        stream.forward(panel.topic(DN_PATCH), json.dumps({PAGE_KEY: value, **(stamp.wire() if stamp else {})}), False)

    try:
        unsubs.append(await panel.transport.async_subscribe(panel.topic("dn/#"), forward))
        unsubs.append(await panel.transport.async_subscribe(panel.topic(UP_EMIT), turned))
    except HomeAssistantError as err:
        connection.send_error(msg["id"], websocket_api.ERR_UNKNOWN_ERROR, str(err))
        return
    unsubs.append(panel.async_add_listener(status))
    unsubs.append(async_call_later(hass, MIRROR_GRACE, fall_back))

    @callback
    def ask_theme(_now: Any = None) -> None:
        """A pick of light or dark on the glass (UI-194) is not reported: the theme HA last sent is sent again, which
        the panel answers with what it wears now (`up/lumilang/theme`). Nothing on the glass changes with it."""
        if panel.data.online is not False:
            hass.async_create_task(send_theme(), eager_start=True)

    async def send_theme() -> None:
        with contextlib.suppress(HomeAssistantError):
            await panel.async_send(DN_THEME, panel.theme_sent or "", retain=True)

    ask_theme()
    unsubs.append(async_track_time_interval(hass, ask_theme, timedelta(seconds=THEME_ASK)))

    @callback
    def release() -> None:
        while unsubs:
            unsubs.pop()()

    connection.subscriptions[msg["id"]] = release
    status()
    stream.open()


@websocket_api.websocket_command({vol.Required("type"): WS_RESEND, vol.Required("panel_id"): PANEL_ID})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_resend(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Send a panel its screen again, or its room's when it has none; an error says why it couldn't be."""
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, msg["panel_id"])
    if entry is None or entry.state is not ConfigEntryState.LOADED:
        messages.send_error(connection, msg["id"], ERR_NOT_LOADED, "panel_not_set_up", panel_id=msg["panel_id"])
        return
    try:
        await entry.runtime_data.async_resend()
    except (HomeAssistantError, ValueError, vol.Invalid) as err:  # SpecError and LumiLangError are ValueErrors
        connection.send_error(msg["id"], "not_sent", str(err))
        return
    connection.send_result(msg["id"])


async def async_setup(hass: HomeAssistant) -> None:
    """The bus and its commands."""
    hass.data[BUS] = VirtualBus(hass)
    await hass.data[BUS].async_load()
    for command in (ws_connect, ws_publish, ws_mirror, ws_resend, ws_size):
        websocket_api.async_register_command(hass, command)
