"""The LumiLang studio's way to this home's panels, over the relay socket the linked account signs in. @req HA-100

Refused until an admin allows it here, with the entities it may read (the same consent as an assistant link). Then the
cloud may list the panels and name a screen of the account for one; HA fetches that screen itself (`screen.get`, the
hub answers only the account's own) and checks every value against the consent. Nothing of it is shown by that: it
waits beside the assistants' versions (assist_history.py), and only an administrator's yes in Home Assistant
(`answer`) puts exactly that version on the panel, with its values bound here. A panel that follows a screen asks the
same way for each version saved in the studio (`screen.saved`) and keeps what it shows meanwhile. Withdrawing ends all
of it at once: every call is refused, nothing waits any more, followed panels keep what they show and follow nothing.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import json
import logging
from typing import Any
import uuid

from homeassistant.components import persistent_notification, websocket_api
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import catalog, legacy, messages, picture_sources, relay_protocol as proto
from .account import ACCOUNT, SIGNAL_LINKED, SIGNAL_UNLINKED, linked
from .assist_history import HISTORY
from .const import DOMAIN
from .lumilang import LumiLangError, parse_document
from .relay import RelayError
from .write_out import async_readable

_LOGGER = logging.getLogger(__name__)
STUDIO: HassKey[Studio] = HassKey(f"{DOMAIN}_studio")
CONF_STUDIO_ALLOWED, CONF_STUDIO_DOMAINS = "studio_allowed", "studio_domains"  # the options step's fields
SHOWN, FOLLOW = "studio", "studio_follow"  # with the panel's screen: the studio screen it shows, and if it follows
MAPPING = "studio_mapping"  # with it: the devices the studio bound it to, and the buttons it proposes (R77)
VERSION = "studio_version"  # with it: which version of that screen
VALUE_FIELDS = frozenset({"entity_id", "attribute", "scale", "step", "unit"})
WAITS = timedelta(days=7)  # a design nobody answered is forgotten then; the studio still has it, to be sent again


class Studio:
    def __init__(self, hass: HomeAssistant, assistants: Any) -> None:
        self.hass, self.assistants = hass, assistants
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.studio", private=True)
        self.data: dict[str, Any] = {"allowed": False, "consent": None, "account": None}
        self._over: CALLBACK_TYPE | None = None  # the timer of the next design that has waited too long

    async def async_load(self) -> None:
        self.data = {**self.data, **(await self._store.async_load() or {})}
        async_dispatcher_connect(self.hass, SIGNAL_LINKED, self.redial)
        async_dispatcher_connect(self.hass, SIGNAL_UNLINKED, self._unlinked)

    def start(self) -> None:
        """Once HA runs (the cloud address loads after this module): dial for a linked account, and say again what
        still waits, for a notification does not outlast a restart."""

        async def started(_hass: HomeAssistant) -> None:
            self.assistants.relay.keep()
            await self._keep_waiting(self.hass.data[HISTORY].waiting)
            for entry in self.hass.data[HISTORY].waiting:
                await self._notify(entry)

        async_at_started(self.hass, started)

    @callback
    def redial(self) -> None:
        """Sign the socket again as it should be now: an account linked, or the cloud address changed."""

        async def again() -> None:
            await self.assistants.relay.async_close()
            self.assistants.relay.keep()

        self.hass.async_create_background_task(again(), "lumilang studio redial")

    @callback
    def _unlinked(self) -> None:
        """The account was unlinked: its allowance goes with it, and the socket it signed closes."""

        async def withdraw() -> None:
            await self.async_allow(False, None)
            await self.assistants.relay.async_close()
            self.assistants.relay.keep()  # connected assistants, if any, dial again as the installation

        self.hass.async_create_background_task(withdraw(), "lumilang studio unlinked")

    def _account(self) -> str | None:
        account = self.hass.data.get(ACCOUNT)
        return account.entry.entry_id if account is not None else None

    def _allowed(self) -> bool:
        """Allowed here, for the account linked now (an allowance never passes to another account)."""
        return (
            bool(self.data["allowed"])
            and self.data["consent"] is not None
            and self.data.get("account") == self._account()
        )

    def wanted(self) -> bool:
        """The socket stays open while an account is signed in (its bearer signs it), so the studio can say "not allowed
        yet" instead of "not connected"; every op is refused until an admin allows it."""
        return linked(self.hass) is not None

    async def async_allow(self, allowed: bool, consent: dict[str, Any] | None) -> None:
        domains, _ = catalog.counts(self.hass)
        before = self.data["account"]
        kept = catalog.normalise(consent or {"domains": []}, domains) if allowed else None  # no consent: no entity
        self.data = {"allowed": allowed, "consent": kept, "account": self._account() if allowed else None}
        await self._store.async_save(self.data)
        self.assistants.audit("Studio allowed to send designs" if allowed else "Studio access withdrawn")
        if self.data["account"] != before:  # withdrawn, or another account's now: what that one sent waits no more
            await self._keep_waiting([])
        if allowed:
            self.assistants.relay.keep()
            return
        for panel in self._panels():
            if _forget(panel):
                await panel._async_save()

    def _panels(self) -> list[Any]:
        from .websocket import _loaded  # here: at load, websocket's imports reach config_flow, which imports this

        return _loaded(self.hass)

    def _panel(self, panel_id: Any) -> Any:
        found = next((p for p in self._panels() if p.panel_id == panel_id), None)
        if found is None:
            raise RelayError("unknown_panel")
        return found

    async def handle(self, op: str, args: dict[str, Any]) -> Any:
        """What the studio asks; refused as consent_missing unless allowed here."""
        if not self._allowed():
            raise RelayError("consent_missing")
        if op == proto.PANELS_LIST:
            return {"panels": [self._view(p) for p in self._panels()]}
        if op == proto.DEVICES_LIST:  # the same consented list an assistant link gets (R77)
            return await catalog.build(self.hass, self.data["consent"])
        if op == proto.PANEL_SHOW:
            if not isinstance(args.get("screen"), str):
                raise RelayError("bad_args")
            mapping = args.get("mapping")
            if mapping is not None and not isinstance(mapping, dict):
                raise RelayError("bad_args")
            panel, follow = self._panel(args.get("panel")), args.get("follow") is True  # only when the person asks
            return await self._asked_for(panel, args["screen"], args.get("version"), follow, mapping)
        if op == proto.PANEL_CLEAR:
            panel = self._panel(args.get("panel"))
            if _forget(panel):
                await panel._async_save()
            await self._drop(panel.panel_id)
            return {"following": None}
        raise RelayError("unsupported")

    def _view(self, panel: Any) -> dict[str, Any]:
        display, waiting = panel.display, self._waiting_for(panel.panel_id)
        return {
            "id": panel.panel_id,
            "name": panel.config_entry.title,
            "board": {"size": f"{display.w}x{display.h}", "dpi": display.dpi, "round": display.shape == "round"},
            "online": panel.data.online is True,
            "screen": (panel.screen or {}).get(SHOWN),
            "following": bool((panel.screen or {}).get(FOLLOW)),
            "waiting": {"screen": waiting["screen"], "version": waiting["version"]} if waiting else None,
        }

    async def _asked_for(
        self, panel: Any, screen_id: str, version: Any, follow: bool, mapping: dict[str, Any] | None
    ) -> dict[str, Any]:
        """The studio asks for a screen on a panel: it waits for a person's yes, and the answer says so and claims no
        picture. Of the screen the panel shows already, following is set at once: that alone changes no picture."""
        shown = panel.screen or {}
        if shown.get(SHOWN) == screen_id:
            if bool(shown.get(FOLLOW)) != follow:
                shown[FOLLOW] = follow
                await panel._async_save()
            kept = {k: (shown.get(MAPPING) or {}).get(k) or {} for k in ("values", "controls")}
            asked = {k: (mapping or {}).get(k) or {} for k in kept}  # values: `kept` has the screen's own beside them
            same = mapping is None or (
                asked["controls"] == kept["controls"] and {**kept["values"], **asked["values"]} == kept["values"]
            )
            if isinstance(version, int) and version == shown.get(VERSION) and same:
                await self._drop(panel.panel_id)  # back to what is up: a newer one is not wanted any more
                return {"waiting": False, "version": version, "report": None, "buttons_waiting": len(kept["controls"])}
        entry = await self._fetched(panel, screen_id, version, follow, mapping)
        await self._ask(entry)
        return {
            "waiting": True,
            "version": entry["version"],
            "expires_at": entry["until"],
            "report": None,  # nothing was sent to the panel
            "buttons_waiting": len(entry["buttons"]),
        }

    async def _fetched(
        self,
        panel: Any,
        screen_id: str,
        version: Any,
        follow: bool,
        mapping: dict[str, Any] | None,
        saved: bool = False,
    ) -> dict[str, Any]:
        """One version as it will wait, fetched and checked; `saved`: a followed screen's, not one the person sent."""
        # Exactly the version the studio named; a follow is refused by the hub unless the person made it (no AI step)
        asked: dict[str, Any] = (
            {"screen": screen_id, "version": version} if isinstance(version, int) else {"screen": screen_id}
        )
        if saved:
            asked["follow"] = True
        got = await self.assistants.relay.request(proto.SCREEN_GET, asked)
        if not isinstance(got, dict) or not isinstance(got.get("document"), str):
            raise RelayError("bad_answer")
        if not self._allowed():  # withdrawn while the screen was on its way
            raise RelayError("consent_missing")
        values, state = got.get("values") or {}, got.get("state") or {}
        if not isinstance(values, dict):
            raise RelayError("value_not_shared")
        if not isinstance(state, dict):
            raise RelayError("bad_answer")
        values = {**values, **((mapping or {}).get("values") or {})}  # the mapping HA was sent wins
        shared = catalog.shared(self.hass, self.data["consent"])
        bindings = {key: shared_value(spec, shared) for key, spec in values.items()}
        buttons = (mapping or {}).get("controls") or {}
        if not isinstance(buttons, dict) or not all(isinstance(c, (str, dict)) for c in buttons.values()):
            raise RelayError("bad_args")
        try:
            document = json.loads(got["document"])
            source = parse_document(document)
            if legacy.old_forms(source):
                raise RelayError("bad_document")
        except LumiLangError as err:
            raise RelayError("bad_document") from err
        except ValueError as err:
            raise RelayError("bad_answer") from err
        side, readable = {"bindings": bindings, "state": state}, await async_readable(self.hass, source)
        links = await self.hass.async_add_executor_job(picture_sources.addresses, readable, side)
        now = dt_util.utcnow()
        return {
            "id": uuid.uuid4().hex,
            "panel_id": panel.panel_id,
            "screen": screen_id,
            "version": got.get("version"),
            "follow": follow,
            "saved": saved,  # asked about only because the panel follows the screen
            "at": now.isoformat(),
            "until": (now + WAITS).isoformat(),
            "document": document,
            "state": state,
            "bindings": bindings,
            "buttons": buttons,
            # kept only here; buttons run nothing until allowed in Home Assistant. The studio's own bindings too.
            "mapping": {"values": values, "controls": buttons, "needs": document.get("_needs")}
            if mapping or "_needs" in document
            else None,
            "links": links,
        }

    # --- what waits for a person's yes ---

    def asked(self, entry_id: str) -> dict[str, Any] | None:
        """The design `entry_id` that still waits; None once it was answered, replaced, withdrawn or has run out."""
        return next((e for e in self._standing() if e["id"] == entry_id), None)

    def _standing(self) -> list[dict[str, Any]]:
        if not self._allowed():
            return []
        now, panels = dt_util.utcnow(), {p.panel_id: p for p in self._panels()}
        return [
            e
            for e in self.hass.data[HISTORY].waiting
            if dt_util.parse_datetime(e["until"]) > now and not _left(e, panels.get(e["panel_id"]))
        ]

    @callback
    def shown(self, panel: Any) -> None:
        """Another screen is on the panel: a version that waited only because it followed the last one waits no more."""
        if any(e["panel_id"] == panel.panel_id and _left(e, panel) for e in self.hass.data[HISTORY].waiting):
            self.hass.async_create_task(self._drop(panel.panel_id), "lumilang studio followed no more")

    def _waiting_for(self, panel_id: str) -> dict[str, Any] | None:
        return next((e for e in self._standing() if e["panel_id"] == panel_id), None)

    def waiting(self) -> list[dict[str, Any]]:
        """What the page asks the person about: each design that waits, its panel, and what it asks for."""
        panels = {p.panel_id: p for p in self._panels()}
        return [self._question(e, panels[e["panel_id"]]) for e in self._standing() if e["panel_id"] in panels]

    def _question(self, entry: dict[str, Any], panel: Any) -> dict[str, Any]:
        def name(entity_id: str) -> str:
            return st.name if (st := self.hass.states.get(entity_id)) else entity_id

        buttons = []
        for verb, spec in entry["buttons"].items():
            control = str(spec.get("control") if isinstance(spec, dict) else spec)
            entity_id, does = ".".join(control.split(".", 2)[:2]), control.split(".", 2)[2:]
            buttons.append({"verb": verb, "name": name(entity_id), "control": "".join(does)})
        return {
            **{k: entry[k] for k in ("id", "panel_id", "version", "follow", "at", "until", "links")},
            "panel": panel.config_entry.title,
            "online": panel.data.online is True,
            "display": panel.display.as_dict(),
            "newer": (panel.screen or {}).get(SHOWN) == entry["screen"],  # of the design the panel shows
            "reads": sorted({name(b["entity_id"]) for b in entry["bindings"].values()}),
            "buttons": buttons,
        }

    async def _ask(self, entry: dict[str, Any]) -> None:
        """Let a design wait, in place of what waited for that panel, and tell the person."""
        others = [e for e in self.hass.data[HISTORY].waiting if e["panel_id"] != entry["panel_id"]]
        await self._keep_waiting([*others, entry])
        await self._notify(entry)
        self.assistants.audit("The studio asks to show a design")

    async def _drop(self, panel_id: str) -> None:
        waiting = self.hass.data[HISTORY].waiting
        if any(e["panel_id"] == panel_id for e in waiting):
            await self._keep_waiting([e for e in waiting if e["panel_id"] != panel_id])

    async def _keep_waiting(self, waiting: list[dict[str, Any]]) -> None:
        """Only these wait from now on, less what has run out; the notification of a panel with none goes."""
        history, now = self.hass.data[HISTORY], dt_util.utcnow()
        before = history.waiting
        waiting = [e for e in waiting if dt_util.parse_datetime(e["until"]) > now]
        for panel_id in {e["panel_id"] for e in before} - {e["panel_id"] for e in waiting}:
            persistent_notification.async_dismiss(self.hass, _notice(panel_id))
        self.async_stop()
        if waiting:
            first = min(dt_util.parse_datetime(e["until"]) for e in waiting)
            self._over = async_call_later(self.hass, first - now, self._ran_out)
        if waiting != before:
            await history.async_waiting(waiting)

    async def _ran_out(self, _now: datetime) -> None:
        self._over = None
        await self._keep_waiting(self.hass.data[HISTORY].waiting)

    @callback
    def async_stop(self, _event: Any = None) -> None:
        if self._over is not None:
            self._over()
            self._over = None

    async def _notify(self, entry: dict[str, Any]) -> None:
        panel = next((p for p in self._panels() if p.panel_id == entry["panel_id"]), None)
        if panel is None or not self._allowed():
            return
        text = await messages.async_text(self.hass, "show_asked", panel=panel.config_entry.title)
        title = await messages.async_text(self.hass, "show_asked_title")
        if self.asked(entry["id"]):  # not answered or replaced meanwhile
            persistent_notification.async_create(self.hass, text, title, _notice(entry["panel_id"]))

    async def answer(self, entry_id: str, yes: bool) -> dict[str, Any] | None:
        """The person's answer to the design they saw: a yes puts exactly it on its panel, and answers the panel's
        render report. Only the administrator's websocket command comes here: no relay call does."""
        if (entry := self.asked(entry_id)) is None:
            raise RelayError("not_waiting")
        report = await self._show(entry) if yes else None
        left = [e for e in self.hass.data[HISTORY].waiting if e["id"] != entry_id]
        await self._keep_waiting(left)
        return report

    async def _show(self, entry: dict[str, Any]) -> dict[str, Any] | None:
        panel = self._panel(entry["panel_id"])
        shared = catalog.shared(self.hass, self.data["consent"])  # what is shared now, not when it was sent
        bindings = {key: shared_value(spec, shared) for key, spec in entry["bindings"].items()}
        extra = {SHOWN: entry["screen"], FOLLOW: entry["follow"], VERSION: entry["version"], "unconfirmed": True}
        extra["pictures"] = []  # nobody was asked about any address of it (HA-287)
        if entry["mapping"]:
            extra[MAPPING] = entry["mapping"]
        # wait: the panel's render report, within REPORT_TIMEOUT (10 s)
        try:
            report = await panel.async_show(entry["document"], bindings, entry["state"], wait=True, extra=extra)
        except (LumiLangError, vol.Invalid) as err:
            raise RelayError("bad_document") from err
        if not self._allowed() and _forget(panel):  # withdrawn meanwhile
            await panel._async_save()
        self.assistants.audit(f"A person put a design of the studio on {panel.config_entry.title}")
        return _report(report)

    # --- following ---

    def _follows(self, panel: Any, screen_id: Any) -> dict[str, Any] | None:
        """Where a later version of `screen_id` is asked about on this panel: what holds the devices it was sent with.
        The design that waits counts before the one that is up: a person sent it last."""
        if (waiting := self._waiting_for(panel.panel_id)) is not None:
            return {MAPPING: waiting["mapping"]} if waiting["follow"] and waiting["screen"] == screen_id else None
        screen = panel.screen or {}
        return screen if screen.get(FOLLOW) and screen.get(SHOWN) == screen_id else None

    @callback
    def on_saved(self, args: dict[str, Any]) -> None:
        """A screen was saved in the studio: every panel following it asks about that version, if the person made it."""
        if not self._allowed() or not isinstance(args.get("version"), int):
            return
        for panel in self._panels():
            if self._follows(panel, args.get("screen")) is not None:
                follow = self._follow(panel, args["screen"], args["version"])
                self.hass.async_create_background_task(follow, "lumilang studio follow")

    async def _follow(self, panel: Any, screen_id: str, version: int) -> None:
        try:
            mapping = (self._follows(panel, screen_id) or {}).get(MAPPING)  # it keeps the devices it was sent with
            entry = await self._fetched(panel, screen_id, version, True, mapping, saved=True)
        except RelayError as err:
            _LOGGER.warning("%s: the studio's new version was not taken: %s", panel.panel_id, err.code)
            return
        # Stopped, or a newer one came first, while this one was fetched: the person is asked about the newest only.
        known = self._waiting_for(panel.panel_id) or {"version": (panel.screen or {}).get(VERSION)}
        if self._follows(panel, screen_id) is not None and (known["version"] or 0) < version:
            await self._ask(entry)

    def status(self) -> dict[str, Any]:
        account = linked(self.hass) is not None
        return {
            "allowed": self.data["allowed"],
            "consent": self.data["consent"],
            "account": account,
            "state": self.assistants.relay.state,
        }


def shared_value(spec: Any, shared: dict[str, Any]) -> dict[str, Any]:
    """A value the studio binds, as a binding: an entity the consent shares, its state or one attribute, with a scale,
    step or unit at most (R77). Never a template or a map; RelayError(value_not_shared) for anything else."""
    if isinstance(spec, str):
        entity, _, attribute = spec.partition(".")[2].partition(".")
        spec = {"entity_id": f"{spec.partition('.')[0]}.{entity}", **({"attribute": attribute} if attribute else {})}
    if not isinstance(spec, dict) or set(spec) - VALUE_FIELDS or spec.get("entity_id") not in shared:
        raise RelayError("value_not_shared")
    if not isinstance(spec.get("attribute", ""), str) or spec.get("attribute") in catalog.HIDDEN_ATTRS:
        raise RelayError("value_not_shared")
    return spec


def _report(report: dict[str, Any] | None) -> dict[str, Any] | None:
    """The panel's render report, its kind and reason only."""
    return {k: report[k] for k in ("t", "why", "delivery") if k in report} if report else None


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/studio"})
@websocket_api.require_admin
@callback
def ws_studio(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], hass.data[STUDIO].status())


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/studio/allow", vol.Required("allowed"): bool, vol.Optional("consent"): dict}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_allow(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    await hass.data[STUDIO].async_allow(msg["allowed"], msg.get("consent"))
    connection.send_result(msg["id"], hass.data[STUDIO].status())


_CODES = {
    "not_waiting": "studio_not_waiting",
    "value_not_shared": "studio_value_not_shared",
    "unknown_panel": "studio_panel_gone",
}


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/studio/answer", vol.Required("entry_id"): str, vol.Required("show"): bool}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_answer(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The person's yes or no to the design `entry_id` that waits (HA-100): {report}, the panel's own after a yes."""
    try:
        report = await hass.data[STUDIO].answer(msg["entry_id"], msg["show"])
    except RelayError as err:
        messages.send_error(connection, msg["id"], err.code, _CODES.get(err.code, "studio_design_refused"))
        return
    except HomeAssistantError as err:  # the panel's broker is away: it still waits
        messages.send_translated(connection, msg["id"], websocket_api.ERR_HOME_ASSISTANT_ERROR, err)
        return
    connection.send_result(msg["id"], {"report": report})


async def async_setup(hass: HomeAssistant, assistants: Any) -> Studio:
    studio = hass.data[STUDIO] = Studio(hass, assistants)
    await studio.async_load()
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, studio.async_stop)
    for command in (ws_studio, ws_allow, ws_answer):
        websocket_api.async_register_command(hass, command)
    return studio


def _notice(panel_id: str) -> str:
    return f"{DOMAIN}_show_{panel_id}"


def _left(entry: dict[str, Any], panel: Any) -> bool:
    """Whether this design waits only because its panel followed the screen, and the panel follows it no longer: it was
    connected (a screen file of this home then, HA-145), or shows something else."""
    screen = (panel.screen if panel is not None else None) or {}
    follows = screen.get(FOLLOW) and screen.get(SHOWN) == entry["screen"]
    return panel is not None and bool(entry.get("saved")) and not follows


def _forget(panel: Any) -> bool:
    """The panel keeps what it shows and follows no studio screen any more; whether it showed one."""
    screen = panel.screen or {}
    was = screen.pop(SHOWN, None) is not None
    screen.pop(FOLLOW, None)
    return was
