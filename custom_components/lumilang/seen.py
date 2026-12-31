"""Every panel a broker has shown HA, added or not: Displays → Panels' list, Add, Forget, and the waiting repair."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import partial
import logging
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    SOURCE_IGNORE,
    SOURCE_INTEGRATION_DISCOVERY,
    ConfigEntry,
    ConfigEntryState,
)
from homeassistant.const import CONF_CODE, CONF_NAME, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import discovery_flow, issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import discovery_lan, messages
from .const import (
    CONF_ANNOUNCE,
    CONF_AREA,
    CONF_BROKER,
    CONF_CONNECTION,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    HEALTH_STALE,
    INSTALLS_KEY,
    TOPIC_ROOT,
    TRANSPORT_FLEET,
    TRANSPORT_HA,
    TRANSPORT_VIRTUAL,
    TRANSPORT_WS,
    UP_ANNOUNCE,
    UP_FINGERPRINT,
    UP_HEALTH,
    UP_STATUS,
)
from .messages import send_translated
from .transport import PANEL_ID, BrokerConfig, Transport, read_announce

_LOGGER = logging.getLogger(__name__)
SEEN: HassKey[Sightings] = HassKey(f"{DOMAIN}_seen")
WAITING = "panels_waiting"  # the repair while a live panel waits to be added
PANELS_PAGE = "/lumilang/panels"
CONF_VIA = "via"
LEAVES = (UP_ANNOUNCE, UP_STATUS, UP_HEALTH, UP_FINGERPRINT)
ANNOUNCE_GRACE = 30  # seconds a heard panel's announce may trail its status or health before the row says it has none


@dataclass
class Sighting:
    panel_id: str
    via: str  # TRANSPORT_WS, TRANSPORT_HA or TRANSPORT_FLEET
    broker: dict[str, Any] | None = None
    announce: dict[str, Any] | None = None
    unreadable: str | None = None  # why its announce can't be used: "unreadable" or "version"
    status: str | None = None
    live_at: datetime | None = None  # its last message that was not retained: it was there then
    first_live_at: datetime | None = None
    grace_timer: Callable[[], None] | None = None  # cancels the call that ends its connecting state

    def cancel_grace(self) -> None:
        if self.grace_timer is not None:
            self.grace_timer()
            self.grace_timer = None


# how the join step ends without a panel, as the Panels page says them
PAIRING_ERRORS = {
    "code_wrong": "pairing_code_wrong",
    "join_busy": "pairing_busy",
    "join_gone": "pairing_gone",
    "join_tries": "pairing_tries",
    "join_address": "pairing_address",
}


def _connecting(s: Sighting) -> bool:
    """Heard live, its announce not here yet, and still inside the grace: on its way, not missing."""
    if s.announce is not None or s.unreadable or s.first_live_at is None:
        return False
    return (dt_util.utcnow() - s.first_live_at).total_seconds() < ANNOUNCE_GRACE


def _blocked(s: Sighting) -> str | None:
    """Why this panel can't be added by hand, or None."""
    if s.unreadable:
        return s.unreadable
    if s.announce is None:
        return "no_announce"
    if s.announce.get("remote") is not True:
        return "no_remote"
    return None


class Sightings:
    """Announce, status and health of every panel on the broker inside Home Assistant, on Home Assistant's own MQTT and
    on the fleet brokers in use, and the panels that wait for their code (discovery_lan)."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.since = dt_util.utcnow()  # retained messages say nothing about now: "not heard from since" this
        self._seen: dict[str, Sighting] = {}
        self._listeners: list[Callable[[], None]] = []
        self._transports: dict[str, Transport] = {}  # via or broker key -> the transport that saw it
        self._waiting: int | None = None

    async def async_watch(self, transport: Transport, via: str, broker: dict[str, Any] | None = None) -> None:
        key = BrokerConfig.from_dict(broker).key if broker else via
        if key in self._transports:
            return
        self._transports[key] = transport
        heard: list[Callable[[], None]] = []
        try:
            for leaf in LEAVES:
                heard.append(
                    await transport.async_subscribe(
                        f"{TOPIC_ROOT}/+/{leaf}", lambda t, p, r: self._on_message(t, p, r, via, broker)
                    )
                )
        except HomeAssistantError:  # not watched: the next call tries again
            del self._transports[key]
            for unsubscribe in heard:
                unsubscribe()
            raise

    @callback
    def async_listen(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def _on_message(self, topic: str, payload: str, retained: bool, via: str, broker: dict[str, Any] | None) -> None:
        parts = topic.split("/")
        if len(parts) != 4 or not payload:  # an empty retained payload is a forgotten panel's
            return
        if PANEL_ID.fullmatch(parts[1]) is None:  # Home Assistant subscribes and publishes under it
            return
        s = self._seen.get(parts[1])
        if s is not None and not retained and (s.via, s.broker) != (via, broker):  # it speaks on another server now
            s.cancel_grace()
            s = None
        if s is None:
            s = self._seen[parts[1]] = Sighting(parts[1], via, broker)
        if not retained:
            s.live_at = dt_util.utcnow()
            if s.first_live_at is None:
                s.first_live_at = s.live_at
                if s.announce is None:  # the row turns from connecting to no_announce without another message
                    s.grace_timer = async_call_later(self.hass, ANNOUNCE_GRACE + 1, partial(self._grace_over, s))
        leaf = "/".join(parts[2:])
        if leaf == UP_ANNOUNCE:
            msg = read_announce(payload)
            ok = msg is not None and msg.get("id", parts[1]) == parts[1]
            s.unreadable = None if ok and msg.get("v") == 1 else ("version" if ok else "unreadable")
            s.announce = {**msg, "id": parts[1]} if ok else None
            s.cancel_grace()
            if not retained:
                self._offer_again(s)
        elif leaf == UP_STATUS:
            s.status = payload.strip().lower()
        elif leaf == UP_FINGERPRINT:
            return  # in LEAVES to be cleared on forget; nothing a row shows
        self._changed()

    @callback
    def _code_over(self, panel_id: str) -> None:
        """The card for its code is gone. It took the place of the one from Home Assistant's MQTT, where the panel may
        be back already, or may have been all along."""
        if (s := self._seen.get(panel_id)) is not None and s.status != "offline":
            self._offer_again(s)

    @callback
    def _offer_again(self, s: Sighting) -> None:
        """Its card from Home Assistant's MQTT, where it has none: that opens none for an announce it has read before,
        and the panel may have shown a code elsewhere or been removed since then."""
        if s.via != TRANSPORT_HA or s.announce is None or s.unreadable:
            return
        flows, entries = self.hass.config_entries.flow, self.hass.config_entries
        context = {"unique_id": s.panel_id}
        if entries.async_entry_for_domain_unique_id(DOMAIN, s.panel_id) is None and not (
            flows.async_progress_by_handler(DOMAIN, include_uninitialized=True, match_context=context)
        ):
            data = {CONF_ANNOUNCE: s.announce, CONF_BROKER: s.broker, CONF_VIA: s.via}
            discovery_flow.async_create_flow(self.hass, DOMAIN, {"source": SOURCE_INTEGRATION_DISCOVERY}, data)

    @callback
    def _grace_over(self, s: Sighting, _now: datetime) -> None:
        s.grace_timer = None
        self._changed()

    @callback
    def async_stop(self, *_: Any) -> None:
        """Cancel every pending grace timer: nothing of this runs after HA stops."""
        for s in self._seen.values():
            s.cancel_grace()

    @callback
    def _changed(self) -> None:
        waiting = sum(1 for r in self.rows() if r["state"] == "waiting" and r["heard"] and not r["ignored"])
        if waiting != self._waiting:
            self._waiting = waiting
            if waiting:
                ir.async_create_issue(
                    self.hass,
                    DOMAIN,
                    WAITING,
                    is_fixable=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key=WAITING,
                    translation_placeholders={"count": str(waiting)},
                    learn_more_url=PANELS_PAGE,
                )
            else:
                ir.async_delete_issue(self.hass, DOMAIN, WAITING)
        for listener in list(self._listeners):
            listener()

    def _coded(self) -> dict[str, Sighting]:
        """The panels that show a code now, newer than anything another broker keeps of them."""
        join = self.hass.data.get(discovery_lan.LAN)
        return {
            panel_id: Sighting(panel_id, TRANSPORT_WS, announce=one.announce, live_at=dt_util.utcnow())
            for panel_id, one in (join.showing() if join else {}).items()
        }

    def rows(self) -> list[dict[str, Any]]:
        """Each panel seen that is not added: waiting, connecting (announce on the way) or blocked, with why; and each
        added one that lost its login and shows a code (`again`)."""
        entries = {e.unique_id: e for e in self.hass.config_entries.async_entries(DOMAIN, include_ignore=True)}
        installs = self.hass.data.get(INSTALLS_KEY)
        out = []
        coded = self._coded()
        for s in (self._seen | coded).values():
            entry = entries.get(s.panel_id)
            again = entry is not None and entry.source != SOURCE_IGNORE
            if again and s.panel_id not in coded:
                continue
            connecting = _connecting(s)
            free = connecting or s.panel_id in coded  # its code alone admits it, as on its card
            reason = None if free else _blocked(s)
            if reason is None and not free and installs and installs.is_reserved(s.panel_id):
                reason = "install_link"
            announce = s.announce or {}
            out.append(
                {
                    "panel_id": s.panel_id,
                    "name": entry.title if again else announce.get("name"),
                    "board": announce.get("board") or announce.get("model"),
                    "fw": announce.get("fw"),
                    "via": s.via,
                    "broker": s.broker["host"] if s.broker else None,
                    "state": "connecting" if connecting else "blocked" if reason else "waiting",
                    "reason": reason,
                    "ignored": entry is not None and not again,
                    "again": again,
                    "disabled": again and entry.disabled_by is not None,
                    "code": s.panel_id in coded,
                    "both": discovery_lan.reached_over_both(self.hass, s.panel_id),
                    "heard": s.live_at is not None,
                    "last_seen": s.live_at.isoformat() if s.live_at else None,
                    "status": s.status,
                }
            )
        return sorted(out, key=lambda r: (not r["heard"], str(r["name"] or r["panel_id"]).casefold()))

    async def async_add(
        self,
        panel_id: str,
        name: str | None,
        area_id: str | None,
        code: str | None = None,
        connection: str | None = None,
    ) -> str:
        """Add a waiting panel as its card would: the entry id, or HomeAssistantError with the reason. One that shows
        a code is added only by that code (SEC-36), over the connection picked where there are two (SEC-37). One that is
        added already gets a new login by its code; its name and room stay."""
        coded = self._coded().get(panel_id)
        s = coded or self._seen.get(panel_id)
        if code and coded is None:
            raise messages.error("pairing_gone")
        if s is None or (reason := None if coded else _blocked(s)):
            raise (
                messages.error("cannot_add", panel_id=panel_id, reason=reason)
                if s
                else messages.error("panel_not_seen", panel_id=panel_id)
            )
        hass, flows = self.hass, self.hass.config_entries.flow
        entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, panel_id)
        if entry is not None and entry.source == SOURCE_IGNORE:
            await hass.config_entries.async_remove(entry.entry_id)
            entry = None
        step = "join" if entry is None else "join_again"
        progress = flows.async_progress_by_handler(DOMAIN, match_context={"unique_id": panel_id})
        if coded:  # a card another broker opened for this id has no field for the code and would keep this one out
            for flow in progress:
                if flow["step_id"] != step:
                    flows.async_abort(flow["flow_id"])
            progress = [flow for flow in progress if flow["step_id"] == step]
        if progress:
            flow_id = progress[0]["flow_id"]
        else:
            seen = {CONF_ANNOUNCE: s.announce, CONF_BROKER: s.broker, CONF_VIA: s.via}
            data = {"lan": s.announce} if coded else seen
            result = await flows.async_init(DOMAIN, context={"source": SOURCE_INTEGRATION_DISCOVERY}, data=data)
            if result["type"] is not FlowResultType.FORM:
                raise messages.error("cannot_add", panel_id=panel_id, reason=result.get("reason"))
            flow_id = result["flow_id"]
        answer = {k: v for k, v in ((CONF_NAME, name), (CONF_AREA, area_id)) if v and entry is None}
        if coded:
            answer[CONF_CODE] = code or ""
            if connection and discovery_lan.reached_over_both(hass, panel_id):
                answer[CONF_CONNECTION] = connection
        result = await flows.async_configure(flow_id, answer)
        if result["type"] is FlowResultType.CREATE_ENTRY:
            return result["result"].entry_id
        reason = result.get("reason")
        if entry is not None and reason == "join_renewed":
            return entry.entry_id
        errors = result.get("errors") or {}
        for error in (reason, *errors.values()):
            if error in PAIRING_ERRORS:
                raise messages.error(PAIRING_ERRORS[error])
        raise messages.error("cannot_add", panel_id=panel_id, reason=reason or errors)

    async def async_forget(self, panel_ids: list[str]) -> list[str]:
        """Drop panels not heard lately: their discovered cards, and what they left retained on the broker."""
        now, forgotten = dt_util.utcnow(), []
        added = {e.unique_id for e in self.hass.config_entries.async_entries(DOMAIN) if e.source != SOURCE_IGNORE}
        for panel_id in panel_ids:
            s = self._seen.get(panel_id)
            if s is None or panel_id in added:
                continue
            if s.live_at and (now - s.live_at).total_seconds() < HEALTH_STALE:
                raise messages.error("still_sending", panel_id=panel_id)
            for flow in self.hass.config_entries.flow.async_progress_by_handler(
                DOMAIN, match_context={"unique_id": panel_id}
            ):
                self.hass.config_entries.flow.async_abort(flow["flow_id"])
            key = BrokerConfig.from_dict(s.broker).key if s.broker else s.via
            if transport := self._transports.get(key):
                for leaf in LEAVES:
                    try:
                        await transport.async_publish(f"{TOPIC_ROOT}/{panel_id}/{leaf}", "", retain=True)
                    except HomeAssistantError as err:
                        _LOGGER.warning("%s: %s not cleared: %s", panel_id, leaf, err)
            self._seen.pop(panel_id).cancel_grace()
            forgotten.append(panel_id)
        self._changed()
        return forgotten


def removal_refusal(entry: ConfigEntry) -> str | None:
    """Why an added panel may not be removed now, else None. One on the built-in server always may: its login ends
    with it. One on another server would only announce itself again, so it is switched off first."""
    ours = entry.data.get(CONF_TRANSPORT) in (TRANSPORT_VIRTUAL, TRANSPORT_WS)
    if ours or entry.state is not ConfigEntryState.LOADED:
        return None
    return "still_online" if entry.runtime_data.data.online else None


@callback
def async_remove_panel(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove the entry (and with it the device, its entities and, for a virtual one, its bus state), after the
    call that asked, which may be the device page's own removal of the device."""
    hass.async_create_task(hass.config_entries.async_remove(entry.entry_id), f"remove {entry.title}")


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/panels/remove", vol.Required("panel_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_remove(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Remove an added panel, as the device page's Delete does."""
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, msg["panel_id"])
    if entry is None or entry.source == SOURCE_IGNORE or entry.data.get(CONF_PANEL_ID) != msg["panel_id"]:
        messages.send_error(connection, msg["id"], "not_removed", "panel_not_added", panel_id=msg["panel_id"])
        return
    if key := removal_refusal(entry):
        messages.send_error(connection, msg["id"], "not_removed", key, panel_id=msg["panel_id"])
        return
    await hass.config_entries.async_remove(entry.entry_id)
    connection.send_result(msg["id"], {"removed": msg["panel_id"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/panels/add",
        vol.Required("panel_id"): str,
        vol.Optional(CONF_NAME): vol.Any(None, str),
        vol.Optional("area_id"): vol.Any(None, str),
        vol.Optional(CONF_CODE): vol.Any(None, str),
        vol.Optional(CONF_CONNECTION): vol.In(("https", "http")),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_add(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        entry_id = await hass.data[SEEN].async_add(
            msg["panel_id"], msg.get(CONF_NAME), msg.get("area_id"), msg.get(CONF_CODE), msg.get(CONF_CONNECTION)
        )
    except HomeAssistantError as err:
        send_translated(connection, msg["id"], "not_added", err)
        return
    connection.send_result(msg["id"], {"entry_id": entry_id})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/panels/reach", vol.Optional("opened", default=""): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_reach(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], await discovery_lan.async_reach(hass, msg["opened"]))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/panels/forget", vol.Required("panel_ids"): [str]})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_forget(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        forgotten = await hass.data[SEEN].async_forget(msg["panel_ids"])
    except HomeAssistantError as err:
        send_translated(connection, msg["id"], "not_forgotten", err)
        return
    connection.send_result(msg["id"], {"forgotten": forgotten})


async def async_setup(hass: HomeAssistant) -> Sightings:
    for command in (ws_add, ws_forget, ws_reach, ws_remove):
        websocket_api.async_register_command(hass, command)
    hass.data[SEEN] = sightings = Sightings(hass)
    async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, callback(lambda *_: sightings._changed()))
    async_dispatcher_connect(hass, discovery_lan.SIGNAL_WAITING, sightings._changed)
    async_dispatcher_connect(hass, discovery_lan.SIGNAL_CARD_ENDED, sightings._code_over)
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, sightings.async_stop)
    return sightings


async def async_watch_link(hass: HomeAssistant, transport: Transport) -> None:
    """The broker inside Home Assistant, which every panel added here signs in to (wslink.py)."""
    try:
        await hass.data[SEEN].async_watch(transport, TRANSPORT_WS)
    except HomeAssistantError as err:
        _LOGGER.debug("not watching the panels' broker: %s", err)


async def async_watch_ha(hass: HomeAssistant, transport: Transport) -> None:
    """Home Assistant's own MQTT, once it is up: the panels a person connected to that server by hand (PROV-5)."""
    try:
        await hass.data[SEEN].async_watch(transport, TRANSPORT_HA)
    except HomeAssistantError as err:
        _LOGGER.debug("not watching Home Assistant's MQTT: %s", err)


async def async_watch_fleet(hass: HomeAssistant, transport: Transport, broker: dict[str, Any]) -> None:
    if sightings := hass.data.get(SEEN):
        await sightings.async_watch(transport, TRANSPORT_FLEET, broker)
