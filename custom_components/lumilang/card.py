"""LumiLang screens as dashboard cards (HA-118): any signed-in user looks at one and presses on it, as themselves.

A card is a session, not a panel: `lumilang/card/open` compiles a screen for the card's own size and sends it as a
panel's `dn/` messages; `lumilang/card/press` brings a tap back. Everything runs as the person looking: a value they
may not read is never sent, an action runs in their context, and Home Assistant's own permission checks apply. What
opens the home (`asks_first`) asks at every use; the question and its answer live here, in memory, once.
"""  # @req HA-118

from __future__ import annotations

import asyncio
from collections.abc import Iterator
import logging
import re
import secrets
import time
from typing import Any

from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback, split_entity_id
from homeassistant.exceptions import HomeAssistantError, TemplateError, Unauthorized
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.target import TargetSelection, async_extract_referenced_entity_ids
from homeassistant.helpers.template import Template
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import messages, theme as looks
from .bindings import parse_bindings
from .catalog import safety_of
from .const import DOMAIN
from .designs import DESIGNS
from .draft import DRAFTS, Faults
from .frontend import BUNDLES, VIRTUAL_FW, BundleError
from .lumilang import LumiLangError
from .spec import AREA_THIS, SPEC_SCHEMA, SpecError
from .websocket import TrySession, async_compile

_LOGGER = logging.getLogger(__name__)

# A card's scale is Home Assistant's: at 119 to the inch a grid row (12 mm) is its 56 px row, a key (9 mm) its 42 px
# feature and an icon (7.5 mm) its 36 px one. A CSS pixel is 1/160 inch on a phone, so that key is 6.7 mm to a finger.
DPI = 119
ASK_S = 15.0  # a question not answered by then is gone
SETTLE_S = 0.5  # an entity that came back is drawn anew once its attributes have settled
HEX = re.compile(r"^#[0-9a-f]{6}$")
VARS = frozenset({"primary-color", *(v for names in looks.MAPPING.values() for v in names)})
# What a ready screen shows: its domain, most devices, and each tile's size.
READY: dict[str, tuple[str, int]] = {
    "lights": ("light", 3),
    "blinds": ("cover", 3),
    "heating": ("climate", 1),
    "music": ("media_player", 1),
}
ROOM = "room"
ROOM_DOMAINS = ("light", "cover", "climate", "media_player")
ROOM_MOST = 6
OPENS = frozenset({"door", "garage", "gate", "window"})
HALTS = frozenset({"stop", "stop_cover", "stop_cover_tilt", "stop_valve"})  # stopping never asks
QUESTIONS = frozenset({"open_cover", "close_cover", "open_valve", "close_valve", "unlock", "lock", "open"})
# A change in one of these is a screen to compile anew: the compiler reads them (tiles.py).
SHAPE = (
    "supported_features",
    "supported_color_modes",
    "hvac_modes",
    "min_temp",
    "max_temp",
    "target_temp_step",
    "friendly_name",
    "device_class",
    "icon",
)

GLASS = vol.Schema(
    {
        vol.Required("w"): vol.All(int, vol.Range(min=120, max=2400)),
        vol.Required("h"): vol.All(int, vol.Range(min=48, max=2400)),
    }
)
THEME = vol.Schema(
    {vol.Required("mode"): vol.In(("light", "dark")), vol.Required("vars"): {vol.In(VARS): vol.Match(HEX)}}
)
SESSION = vol.All(str, vol.Length(min=8, max=64))
CARDS: HassKey[dict[tuple[int, str], CardSession]] = HassKey(f"{DOMAIN}_cards")


def asks_first(entity_id: str, device_class: Any) -> bool:  # @req HA-103
    """Whether acting on this entity opens the home, and so is asked at every use."""
    return safety_of(entity_id, device_class) is not None or (
        split_entity_id(entity_id)[0] == "cover" and device_class in OPENS
    )


def ready_spec(ready: str, entities: list[str]) -> dict[str, Any]:
    """The ready screen `ready` for these entities: plain controls, one tile each."""
    if ready == ROOM:
        tiles = [{"entity": e, "size": "1x1" if split_entity_id(e)[0] == "light" else "2x1"} for e in entities]
        return {"header": "none", "theme": "ha", "pages": [{"fill": True, "tiles": tiles[:ROOM_MOST]}]}
    domain, most = READY[ready]
    mine = [e for e in entities if split_entity_id(e)[0] == domain][:most]
    size = "2x1" if ready == "lights" else "2x2"
    return {
        "header": "none",
        "theme": "ha",
        "pages": [{"fill": True, "tiles": [{"entity": e, "size": size} for e in mine]}],
    }


def _named(entity_id: str) -> str:
    """A name for an entity Home Assistant no longer has: its id, readable."""
    return split_entity_id(entity_id)[1].replace("_", " ").capitalize()


def _steps(node: Any) -> Iterator[dict[str, Any]]:
    """Every action step in a script, those inside its conditions and loops included."""
    if isinstance(node, dict):
        if "action" in node or "service" in node:
            yield node
        for v in node.values():
            yield from _steps(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from _steps(v)


class CardSession(TrySession):
    """One card on one person's page."""

    def __init__(
        self,
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
        spec: dict[str, Any],
    ) -> None:
        self.connection, self.msg_id = connection, msg["id"]
        self.user = connection.user
        ref = {**msg["glass"], "dpi": DPI}
        super().__init__(
            hass, spec, ref, None, self._leaf, connection.context(msg), lambda m: self._event({"error": m})
        )
        self.caps = frozenset(msg["caps"])
        self.colours = msg.get("theme")
        self.own_colours = bool(msg.get("own_colours"))
        self._asked: tuple[str, float, str, Any, dict[str, Any], list[Any]] | None = None
        self._watch: list[Any] = []
        self._again: Any = None
        self._running: set[asyncio.Task[None]] = set()

    # --- out ---------------------------------------------------------------------------

    @callback
    def _event(self, event: dict[str, Any]) -> None:
        if not self.closed:
            self.connection.send_message(websocket_api.event_message(self.msg_id, event))

    @callback
    def _leaf(self, leaf: str, payload: str) -> None:
        self._event({"leaf": leaf, "payload": payload})

    @callback
    def _say(self, key: str, **placeholders: Any) -> None:
        """A sentence for the person, in their own language: the card holds the texts."""
        self._event({"say": key, "with": placeholders})

    # --- what this person may see ------------------------------------------------------

    def may_read(self, entity_id: str) -> bool:
        return self.user.permissions.check_entity(entity_id, POLICY_READ)

    def may_control(self, entity_id: str) -> bool:
        return self.user.permissions.check_entity(entity_id, POLICY_CONTROL)

    @property
    def _reads_all(self) -> bool:
        return self.user.permissions.access_all_entities(POLICY_READ)

    def _look(self) -> dict[str, Any] | None:
        if self.own_colours or self.colours is None:
            return super()._look()
        msg = looks.message(self.colours["vars"], self.colours["mode"])
        # The card is the surface: a screen's own ground is the card's, so no second panel shows inside it.
        msg["colors"]["bg"] = msg["colors"]["surface-1"]
        return looks.keyed(msg)

    async def _compiled(self, page: int, design_page: int | None, theme: dict[str, Any] | None) -> dict[str, Any]:
        spec = self.spec
        if theme is not None and not self.own_colours:
            spec = {**{k: v for k, v in spec.items() if k != "look"}, "theme": "ha"}
        for card in ("one", "pages"):  # the dots' band only where there is a page to turn to
            screen = await async_compile(
                self.hass, spec, self.ref, page, None, design_page, theme, self.caps, card=card
            )
            if screen["pages"] == 1:
                break
        if not self.own_colours:
            screen["document"] = _flat(screen["document"])
        return self._visible(screen, "" if self._reads_all else await messages.async_text(self.hass, "card_hidden"))

    def _visible(self, screen: dict[str, Any], hidden_text: str) -> dict[str, Any]:
        """`screen` without what the person may not read: the value is never bound, and its tile says so."""
        self._follow(screen)
        if self._reads_all:
            return screen
        hidden = {tid for tid, e in screen["tiles"].items() if not self.may_read(e)}
        bindings = {k: b for k, b in screen["bindings"].items() if k.split(".")[0] not in hidden}
        parsed = {b.key: b for b in parse_bindings(self.hass, bindings)}
        kept = {k: b for k, b in bindings.items() if self._readable(parsed[k])}
        if any(k.split(".")[0] not in screen["tiles"] for k in bindings if k not in kept):
            # A drawing with a value missing would say something false: "0 °C" for a reading not shown.
            root = {
                **HIDDEN_TILE,
                "height": "fill",
                "children": [{"type": "label", "class": "state", "text": hidden_text}],
            }
            return {
                **screen,
                "bindings": {},
                "actions": {},
                "state": {},
                "document": {**screen["document"], "root": root},
            }
        document = _without(screen["document"], hidden, hidden_text) if hidden else screen["document"]
        actions = {v: a for v, a in screen["actions"].items() if v.split(".")[0] not in hidden}
        state = {k: v for k, v in screen["state"].items() if k.split(".")[0] not in hidden}
        return {**screen, "bindings": kept, "document": document, "actions": actions, "state": state}

    def _drawn(self, screen: dict[str, Any]) -> set[str]:
        """What a free drawing reads (HA-119): its keys belong to no tile of an entity."""
        found: set[str] = set()
        free = {k: b for k, b in screen["bindings"].items() if k.split(".")[0] not in screen["tiles"]}
        for b in parse_bindings(self.hass, free):
            if b.entity:
                found.add(b.entity)
            elif b.template is not None:
                found |= b.template.async_render_to_info().entities
        return found

    def _readable(self, binding: Any) -> bool:
        if binding.entity:
            others = [v for k, v in binding.args.items() if k.endswith("_entity") and isinstance(v, str)]
            return all(self.may_read(e) for e in (binding.entity, *others))
        return binding.template is None or self._template_readable(binding.template)

    def _template_readable(self, template: Template) -> bool:
        """Whether everything a template looks at is the person's to read; one that looks across the home is not."""
        info = template.async_render_to_info()
        if info.all_states or info.all_states_lifecycle or info.domains or info.domains_lifecycle:
            return False
        return info.exception is None and all(self.may_read(e) for e in info.entities)

    @callback
    def _bound_changed(self, diff: dict[str, Any]) -> None:
        """A template may look at another entity than it did: it is checked again before its value leaves."""
        if not self._reads_all and self._bindings is not None:
            bad = {b.key for b in self._bindings.bindings if b.key in diff and not self._readable(b)}
            diff = {k: v for k, v in diff.items() if k not in bad}
        if diff:
            super()._bound_changed(diff)

    # --- the entities the screen is made for ---------------------------------------------

    def _follow(self, screen: dict[str, Any]) -> None:
        """Say which devices are gone, and compile anew when one comes back or can do something else."""
        self._unfollow()
        ids = sorted(set(screen["tiles"].values()) | self._drawn(screen))
        shapes = {e: _shape(self.hass.states.get(e)) for e in ids}
        gone = [e for e in ids if shapes[e] is None]
        self._event(
            {"gone": [_named(e) for e in gone if self.may_read(e)], "all": bool(gone) and len(gone) == len(ids)}
        )
        if not ids:
            return

        @callback
        def changed(event: Event[EventStateChangedData]) -> None:
            e = event.data["entity_id"]
            if _shape(event.data["new_state"]) != shapes[e] and self._again is None:
                self._again = async_call_later(self.hass, SETTLE_S, again)

        @callback
        def again(_now: Any) -> None:
            self._again = None
            self.show_again()

        self._watch = [async_track_state_change_event(self.hass, ids, changed)]

    @callback
    def show_again(self) -> None:
        if not self.closed:
            self.hass.async_create_task(self.async_show_safely(self.page))

    async def async_show_safely(self, page: int) -> None:
        try:
            await self.async_show(page)
        except (SpecError, LumiLangError, vol.Invalid, HomeAssistantError) as err:
            self._event({"error": str(err)})

    @callback
    def _unfollow(self) -> None:
        for unsub in self._watch:
            unsub()
        self._watch = []
        if self._again is not None:
            self._again()
            self._again = None

    @callback
    def async_close(self) -> None:
        self._unfollow()
        self._asked = None
        super().async_close()

    # --- a press -------------------------------------------------------------------------

    def _act(self, verb: str, script: Any, variables: dict[str, Any]) -> None:
        variables |= {"panel_id": "card"}
        try:
            aims = self._aims(script.sequence, variables)
        except (TemplateError, vol.Invalid) as err:
            _LOGGER.debug("card: %s cannot be read: %s", verb, err)
            self._say("press_failed")
            return
        for _service, entities in aims:
            for e in entities:
                if not self.may_control(e):
                    self._say("not_allowed", name=self._name(e))
                    return
        if ask := next(((s, e) for s, es in aims for e in es if self._must_ask(s, e)), None):
            service, entity_id = ask
            token = secrets.token_urlsafe(12)
            self._asked = (token, time.monotonic() + ASK_S, verb, script, variables, aims)
            does = service.partition(".")[2]
            self._event(
                {
                    "confirm": {
                        "id": token,
                        "does": does if does in QUESTIONS else "other",
                        "name": self._name(entity_id),
                        "seconds": int(ASK_S),
                    }
                }
            )
            return
        self._start(script, variables)

    def _must_ask(self, service: str, entity_id: str) -> bool:
        st = self.hass.states.get(entity_id)
        return service.partition(".")[2] not in HALTS and asks_first(
            entity_id, st.attributes.get("device_class") if st else None
        )

    def _name(self, entity_id: str) -> str:
        st = self.hass.states.get(entity_id)
        return st.name if st and self.may_read(entity_id) else _named(entity_id)

    def _aims(self, steps: Any, variables: dict[str, Any]) -> list[tuple[str, list[str]]]:
        """Each action a press would run, and the entities it would act on, as they are now."""
        out = []
        for step in _steps(steps):
            service = str(self._text(step.get("action") or step.get("service"), variables))
            target = {k: self._text(v, variables) for k, v in (step.get("target") or {}).items()}
            if not target:
                data = step.get("data") or {}
                target = {"entity_id": self._text(data["entity_id"], variables)} if "entity_id" in data else {}
            if target.get("entity_id") == "all":
                domain = service.partition(".")[0]
                out.append((service, [s.entity_id for s in self.hass.states.async_all(domain)]))
                continue
            found = async_extract_referenced_entity_ids(self.hass, TargetSelection(target))
            out.append((service, sorted(found.referenced | found.indirectly_referenced)))
        return out

    def _text(self, value: Any, variables: dict[str, Any]) -> Any:
        if isinstance(value, (list, tuple)):
            return [self._text(v, variables) for v in value]
        if isinstance(value, str) and ("{{" in value or "{%" in value):
            value = Template(value, self.hass)
        return value.async_render(variables) if isinstance(value, Template) else value

    @callback
    def confirm(self, token: str) -> None:
        """The person said yes: once, in time, and only to what was asked."""
        asked, self._asked = self._asked, None
        if asked is None or not secrets.compare_digest(asked[0], token) or time.monotonic() > asked[1]:
            self._say("too_late")
            return
        _token, _until, _verb, script, variables, aims = asked
        try:
            same = self._aims(script.sequence, variables) == aims
        except (TemplateError, vol.Invalid):
            same = False
        if not same:  # it moved or was closed meanwhile: the yes was to something else
            self._say("changed_meanwhile", name=self._name(next(e for _s, es in aims for e in es)))
            return
        self._start(script, variables)

    @callback
    def _start(self, script: Any, variables: dict[str, Any]) -> None:
        task = self.hass.async_create_task(self._run(script, variables))
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    async def _run(self, script: Any, variables: dict[str, Any]) -> None:
        try:
            await script.async_run(variables, self.context)
        except Unauthorized:
            self._say("not_allowed_here")
        except (HomeAssistantError, vol.Invalid) as err:
            _LOGGER.debug("card: a press failed: %s", err)
            self._say("press_failed")


def _shape(state: State | None) -> Any:
    """What of an entity the compiler reads; None once it is gone."""
    if state is None:
        return None
    a = state.attributes
    return (
        state.state == "unavailable",
        *(str(a.get(k)) for k in SHAPE),
        a.get("current_position") is None,
        a.get("current_tilt_position") is None,
    )


FRAME = ("border-width", "border-color")
CORNER = "2.5mm"  # Home Assistant's 12 px
# How a card differs from a panel's glass: the card has the frame, and its controls have Home Assistant's corners.
CARD_CLASSES = {
    "feature": {"border-radius": CORNER},
    "key": {"border-radius": CORNER, "height": "9mm"},
    **{name: {"border-radius": CORNER} for name in ("rail", "fill", "fill_light", "fill_shade")},
}


def _flat(document: dict[str, Any]) -> dict[str, Any]:
    """The document as a part of its card: no frames of its own, Home Assistant's corners."""
    classes = {
        n: {k: v for k, v in c.items() if k not in FRAME}
        if n in ("tile", "ha_tile")
        else {**c, **CARD_CLASSES.get(n, {})}
        for n, c in (document.get("classes") or {}).items()
    }
    if "key" in classes:
        classes["key"] = _solid(classes["key"])
    return {**document, **({"classes": classes} if classes else {})}


def _solid(key: dict[str, Any]) -> dict[str, Any]:
    """The chosen one of several keys in the whole accent colour, as Home Assistant's: a tint is lost in many themes."""

    def whole(look: dict[str, Any]) -> dict[str, Any]:
        if "background-opacity" not in look:
            return look
        ground = str(look.get("background-color"))
        colour = looks.on(ground) if HEX.fullmatch(ground) else "on-accent"
        return {**{k: v for k, v in look.items() if k != "background-opacity"}, "color": colour}

    out = dict(key)
    if isinstance(out.get("while"), list):
        out["while"] = [whole(w) for w in out["while"]]
    if isinstance(out.get("states"), dict):
        out["states"] = {n: whole(w) for n, w in out["states"].items()}
    return out


HIDDEN_TILE = {"type": "col", "class": "tile", "width": "fill", "justify": "center", "align": "center"}


def _without(node: Any, hidden: set[str], said: str) -> Any:
    """`node` with each hidden tile replaced by one that only says it is hidden; its sheet goes with it."""
    if isinstance(node, list):
        return [_without(v, hidden, said) for v in node if not (isinstance(v, dict) and _sheet_of(v, hidden))]
    if not isinstance(node, dict):
        return node
    if node.get("id") in hidden:
        kept = {k: node[k] for k in ("id", "span", "height", "rows") if k in node}
        text = {"type": "label", "class": "state", "text": said}
        return {**HIDDEN_TILE, **kept, "children": [text]}
    return {k: _without(v, hidden, said) for k, v in node.items()}


def _sheet_of(node: dict[str, Any], hidden: set[str]) -> bool:
    return "anchor" in node and str(node.get("id", "")).removesuffix("s") in hidden


# --- the commands ------------------------------------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/card/renderer"})
@websocket_api.async_response
async def ws_renderer(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Where the page finds the engine its cards are drawn with."""
    try:
        url = await hass.data[BUNDLES].async_url()
    except BundleError as err:
        messages.send_translated(connection, msg["id"], websocket_api.ERR_HOME_ASSISTANT_ERROR, err)
        return
    connection.send_result(msg["id"], {"url": url, "fw": VIRTUAL_FW})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/card/open",
        vol.Required("session"): SESSION,
        vol.Required("glass"): GLASS,
        vol.Exclusive("screen", "what"): vol.All(str, vol.Length(min=1, max=64)),
        vol.Exclusive("ready", "what"): vol.In((*READY, ROOM)),
        vol.Optional("entities", default=list): vol.All([str], vol.Length(max=ROOM_MOST)),
        vol.Optional("theme"): THEME,
        vol.Optional("own_colours", default=False): bool,
        vol.Optional("caps", default=list): vol.All([str], vol.Length(max=64)),
    }
)
@websocket_api.async_response
async def ws_open(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Show a screen on a card: events `{leaf, payload}` as a panel's `dn/` messages, until unsubscribed."""
    design_id = msg.get("screen")
    try:
        spec = await _async_spec(hass, connection, msg)
    except vol.Invalid:
        connection.send_result(msg["id"])
        connection.send_message(websocket_api.event_message(msg["id"], {"deleted": True}))
        return
    cards = hass.data[CARDS]
    key = (id(connection), msg["session"])
    if (old := cards.pop(key, None)) is not None:  # the card asks again at another size: the old picture ends here
        connection.subscriptions.pop(old.msg_id, None)
        old.async_close()
    session = CardSession(hass, connection, msg, spec)
    cards[key] = session
    unsubs = []

    @callback
    def saved(ids: set[str] | None = None) -> None:
        if ids is not None and design_id not in ids:
            return
        try:
            session.spec = _spec(hass, msg)
        except vol.Invalid:
            session._event({"deleted": True})
            return
        session.show_again()

    if design_id is not None:
        unsubs.append(hass.data[DESIGNS].async_listen(saved))

    @callback
    def release() -> None:
        for unsub in unsubs:
            unsub()
        session.async_close()
        if cards.get(key) is session:
            del cards[key]

    connection.subscriptions[msg["id"]] = release
    connection.send_result(msg["id"])
    await session.async_show_safely(0)


async def _async_spec(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> dict[str, Any]:
    """What the card shows; a draft (HA-119) only for an administrator, who makes them."""
    if "screen" in msg and msg["screen"] not in hass.data[DESIGNS] and connection.user.is_admin:
        drafts = hass.data[DRAFTS]
        if (found := await drafts.async_get(msg["screen"])) is not None:
            try:
                return drafts.spec(found)
            except Faults as err:
                raise vol.Invalid(str(err)) from err
    return _spec(hass, msg)


def _spec(hass: HomeAssistant, msg: dict[str, Any]) -> dict[str, Any]:
    if "screen" in msg:
        design = hass.data[DESIGNS].get(msg["screen"])
        if design is None:
            raise vol.Invalid("the screen was deleted")
        spec = design["spec"]
        return {**spec, "area": design["area_id"]} if spec.get("area") == AREA_THIS and design.get("area_id") else spec
    if "ready" not in msg:
        raise vol.Invalid("a card shows a screen or a ready screen")
    return SPEC_SCHEMA(ready_spec(msg["ready"], msg["entities"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/card/press",
        vol.Required("session"): SESSION,
        vol.Exclusive("payload", "what"): vol.All(str, vol.Length(max=4096)),
        vol.Exclusive("confirm", "what"): vol.All(str, vol.Length(max=64)),
    }
)
@websocket_api.async_response
async def ws_press(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A tap on this connection's card, or the yes to its question."""
    session = hass.data[CARDS].get((id(connection), msg["session"]))
    if session is None:
        messages.send_error(
            connection, msg["id"], websocket_api.ERR_NOT_FOUND, "no_try_session", session=msg["session"]
        )
        return
    if "confirm" in msg:
        session.confirm(msg["confirm"])
    elif "payload" in msg:
        await session.async_emit(msg["payload"])
    connection.send_result(msg["id"])


COMMANDS = (ws_renderer, ws_open, ws_press)


@callback
def async_setup(hass: HomeAssistant) -> None:
    hass.data[CARDS] = {}
    for command in COMMANDS:
        websocket_api.async_register_command(hass, command)
