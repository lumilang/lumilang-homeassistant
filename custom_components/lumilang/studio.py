"""The LumiLang studio's way to this home's panels, over the relay socket the linked account signs in. @req HA-100

Refused until an admin allows it here, with the entities it may read (the same consent as an assistant link). Then the
cloud may list the panels and name a screen of the account for one; HA fetches that screen itself (`screen.get`, the
hub answers only the account's own), checks every value against the consent, and shows it with its values bound
here. The panel follows the screen: a save in the studio (`screen.saved`) is fetched and shown again. Withdrawing
ends all of it at once: every call is refused, followed panels keep what they show and follow nothing.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import catalog, relay_protocol as proto
from .account import ACCOUNT, SIGNAL_LINKED, SIGNAL_UNLINKED, linked
from .const import DOMAIN
from .lumilang import LumiLangError
from .relay import RelayError

_LOGGER = logging.getLogger(__name__)
STUDIO: HassKey[Studio] = HassKey(f"{DOMAIN}_studio")
CONF_STUDIO_ALLOWED, CONF_STUDIO_DOMAINS = "studio_allowed", "studio_domains"  # the options step's fields
SHOWN, FOLLOW = "studio", "studio_follow"  # with the panel's screen: the studio screen it shows, and if it follows
MAPPING = "studio_mapping"  # with it: the devices the studio bound it to, and the buttons it proposes (R77)
VALUE_FIELDS = frozenset({"entity_id", "attribute", "scale", "step", "unit"})


class Studio:
    def __init__(self, hass: HomeAssistant, assistants: Any) -> None:
        self.hass, self.assistants = hass, assistants
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.studio", private=True)
        self.data: dict[str, Any] = {"allowed": False, "consent": None, "account": None}

    async def async_load(self) -> None:
        self.data = {**self.data, **(await self._store.async_load() or {})}
        async_dispatcher_connect(self.hass, SIGNAL_LINKED, self.redial)
        async_dispatcher_connect(self.hass, SIGNAL_UNLINKED, self._unlinked)

    def start(self) -> None:
        """Once HA runs (the cloud address loads after this module): dial for a linked account."""
        async_at_started(self.hass, callback(lambda _hass: self.assistants.relay.keep()))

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
        kept = catalog.normalise(consent or {"domains": []}, domains) if allowed else None  # no consent: no entity
        self.data = {"allowed": allowed, "consent": kept, "account": self._account() if allowed else None}
        await self._store.async_save(self.data)
        self.assistants.audit("Studio allowed to show screens" if allowed else "Studio access withdrawn")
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
            return await self._show(
                panel, args["screen"], wait=True, version=args.get("version"), follow_after=follow, mapping=mapping
            )
        if op == proto.PANEL_CLEAR:
            panel = self._panel(args.get("panel"))
            if _forget(panel):
                await panel._async_save()
            return {"following": None}
        raise RelayError("unsupported")

    def _view(self, panel: Any) -> dict[str, Any]:
        display = panel.display
        return {
            "id": panel.panel_id,
            "name": panel.config_entry.title,
            "board": {"size": f"{display.w}x{display.h}", "dpi": display.dpi, "round": display.shape == "round"},
            "online": panel.data.online is True,
            "screen": (panel.screen or {}).get(SHOWN),
            "following": bool((panel.screen or {}).get(FOLLOW)),
        }

    async def _show(
        self,
        panel: Any,
        screen_id: str,
        wait: bool,
        version: Any,
        follow: bool = False,
        follow_after: bool = True,
        mapping: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Show one version; `follow` marks a follow's own fetch, `follow_after` whether later saves reach the panel."""
        # Exactly the version the studio named; a follow is refused by the hub unless the person made it (no AI step)
        asked: dict[str, Any] = (
            {"screen": screen_id, "version": version} if isinstance(version, int) else {"screen": screen_id}
        )
        if follow:
            asked["follow"] = True
        got = await self.assistants.relay.request(proto.SCREEN_GET, asked)
        if not isinstance(got, dict) or not isinstance(got.get("document"), str):
            raise RelayError("bad_answer")
        if not self._allowed():  # withdrawn while the screen was on its way
            raise RelayError("consent_missing")
        if mapping is None and follow:  # a followed screen keeps the devices it was shown with
            mapping = (panel.screen or {}).get(MAPPING)
        shared = catalog.shared(self.hass, self.data["consent"])
        values = got.get("values") or {}
        if not isinstance(values, dict):
            raise RelayError("value_not_shared")
        bindings = {**values, **((mapping or {}).get("values") or {})}  # the mapping HA was sent wins
        bindings = {key: shared_value(spec, shared) for key, spec in bindings.items()}
        proposed = (mapping or {}).get("controls")
        if proposed is not None and not (
            isinstance(proposed, dict) and all(isinstance(c, (str, dict)) for c in proposed.values())
        ):
            raise RelayError("bad_args")
        try:
            document = json.loads(got["document"])
        except ValueError as err:
            raise RelayError("bad_answer") from err
        extra = {SHOWN: screen_id, FOLLOW: follow_after, "studio_version": got.get("version"), "unconfirmed": True}
        extra["pictures"] = []  # nobody was asked about any address of it (HA-287)
        if mapping or (
            isinstance(document, dict) and "_needs" in document
        ):  # kept only here; buttons run nothing until allowed in Home Assistant
            values_sent = {**values, **((mapping or {}).get("values") or {})}  # the studio's own bindings too
            needs = document.get("_needs") if isinstance(document, dict) else None
            extra[MAPPING] = {"values": values_sent, "controls": proposed or {}, "needs": needs}
        # wait: the panel's render report, within REPORT_TIMEOUT (10 s), inside the hub's 20 s answer time
        try:
            report = await panel.async_show(document, bindings, got.get("state") or {}, wait=wait, extra=extra)
        except (LumiLangError, vol.Invalid) as err:
            raise RelayError("bad_document") from err
        if not self._allowed() and _forget(panel):  # withdrawn meanwhile
            await panel._async_save()
        self.assistants.audit(f"Studio showed a screen on {panel.config_entry.title}")
        return {
            "shown_at": dt_util.utcnow().isoformat(),
            "version": got.get("version"),
            "report": _report(report),
            "buttons_waiting": len(proposed or {}),  # for the person to allow in Home Assistant
        }

    @callback
    def on_saved(self, args: dict[str, Any]) -> None:
        """A screen was saved in the studio: every panel following it shows that version, if the person made it."""
        if not self._allowed():
            return
        for panel in self._panels():
            screen = panel.screen or {}
            if screen.get(FOLLOW) and screen.get(SHOWN) == args.get("screen") and isinstance(args.get("version"), int):
                follow = self._follow(panel, args["screen"], args["version"])
                self.hass.async_create_background_task(follow, "lumilang studio follow")

    async def _follow(self, panel: Any, screen_id: str, version: int) -> None:
        try:
            await self._show(panel, screen_id, wait=False, version=version, follow=True)
        except RelayError as err:
            _LOGGER.warning("%s: the studio's new version could not be shown: %s", panel.panel_id, err.code)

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


async def async_setup(hass: HomeAssistant, assistants: Any) -> Studio:
    studio = hass.data[STUDIO] = Studio(hass, assistants)
    await studio.async_load()
    for command in (ws_studio, ws_allow):
        websocket_api.async_register_command(hass, command)
    return studio


def _forget(panel: Any) -> bool:
    """The panel keeps what it shows and follows no studio screen any more; whether it showed one."""
    screen = panel.screen or {}
    was = screen.pop(SHOWN, None) is not None
    screen.pop(FOLLOW, None)
    return was
