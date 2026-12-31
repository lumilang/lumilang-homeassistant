"""LumiLang screens as dashboard cards (HA-110): any signed-in user looks at one and presses on it, as themselves.

A card is a session, not a panel: `lumilang/card/open` compiles a screen for the card's own size and sends it as a
panel's `dn/` messages; `lumilang/card/press` brings a tap back. Everything runs as the person looking: a value they
may not read is never sent, an action runs in their context, and Home Assistant's own permission checks apply. What
opens the home asks at every use by the rules a panel's tap follows (asking.py), in Home Assistant's own dialog.
"""  # @req HA-110

from __future__ import annotations

import asyncio
from collections import Counter
import json
import logging
import re
import secrets
from typing import Any

from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.core import Context, Event, EventStateChangedData, HomeAssistant, State, callback, split_entity_id
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.template import Template
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import asking, energy_day, messages, printer, setpoints, theme as looks
from .bindings import parse_bindings
from .const import DOMAIN
from .designs import DESIGNS
from .draft import DRAFTS, Faults
from .frontend import BUNDLES, VIRTUAL_FW, BundleError
from .lumilang import LumiLangError
from .spec import AREA_THIS, SPEC_SCHEMA, SpecError, async_texts
from .transport import read_message
from .websocket import TrySession, async_compile

_LOGGER = logging.getLogger(__name__)

# A card's scale is Home Assistant's: at 119 to the inch a grid row (12 mm) is its 56 px row, a key (9 mm) its 42 px
# feature and an icon (7.5 mm) its 36 px one. A CSS pixel is 1/160 inch on a phone, so that key is 6.7 mm to a finger.
DPI = 119
FULL_CAPS = frozenset({"mdi", "while"})  # what every card's engine can do that changes a layout
TRUE_AGAIN_S = 3.0  # after a press the card shows what its devices say, whatever a finger left on it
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
PRINTER = "printer"  # its one entity names the printer: printer.py  @req HA-303
ROOM_DOMAINS = ("light", "cover", "climate", "media_player")
ROOM_MOST = 6
AIMS = (
    "entity_id",
    "device_id",
    "area_id",
    "floor_id",
    "label_id",
)  # where a call names what it acts on; the rest is what it says
HALTS = frozenset({"stop_cover", "stop_cover_tilt", "stop_valve"})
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


class Gone(HomeAssistantError):
    """What the card was made for is no longer in Home Assistant."""


def _named(entity_id: str) -> str:
    """A name for an entity Home Assistant no longer has: its id, readable."""
    return split_entity_id(entity_id)[1].replace("_", " ").capitalize()


class _Bus:
    """Home Assistant's events to a press: only an administrator's may fire one, as over its own connection."""

    def __init__(self, bus: Any, allowed: Any) -> None:
        self._bus, self._allowed = bus, allowed

    def __getattr__(self, name: str) -> Any:
        return getattr(self._bus, name)

    def async_fire(self, event_type: Any, *args: Any, **kwargs: Any) -> None:
        if self._allowed(f"event {event_type}", kwargs.get("context")):
            self._bus.async_fire(event_type, *args, **kwargs)

    def async_fire_internal(self, event_type: Any, *args: Any, **kwargs: Any) -> None:
        if self._allowed(f"event {event_type}", kwargs.get("context")):
            self._bus.async_fire_internal(event_type, *args, **kwargs)


NAME_FOR = 5.0  # seconds a service's name may take to look up before the question names the service itself


class CardAsks(asking.Asks):  # @req HA-103
    """A panel's rules for a card: each call a press makes is checked as it is made, against the person's rights and
    for what opens the home. The question is Home Assistant's own dialog on the page that pressed."""

    def __init__(self, hass: HomeAssistant, card: ActingSession) -> None:
        super().__init__(hass, card)  # type: ignore[arg-type]
        self._card = card
        self.hass.bus = _Bus(hass.bus, self._may_fire)
        self._said_yes: dict[str, set[str]] = {}  # tap -> the devices it was allowed to move
        self._naming = False  # a question is being put together: a press now is dropped as while one stands

    @property
    def up(self) -> bool:
        return self._open is not None or self._naming

    def _may_fire(self, what: str, context: Context | None) -> bool:
        self._administrators(what)
        return True

    def _over(self, tap: str) -> bool:
        """Whether this press may do nothing more and ask nothing more."""
        return tap in self._refused or self._card.closed or self._card.stopped

    def _administrators(self, what: str) -> None:
        if not self._card.user.is_admin:
            self._card.say("not_allowed_here")
            raise asking.Unconfirmed("not_confirmed", service=what)

    async def async_check(
        self, service: str, data: dict[str, Any], target: dict[str, Any], context: Context | None
    ) -> None:
        card, tap, service = self._card, context.id if context else "", service.lower()
        ids = asking.aimed(self._real, service, target, data)
        if denied := next((e for e in ids if not card.may_control(e)), None):
            card.say("not_allowed", name=card.name_of(denied))
            raise self._no(tap, service)
        domain, _, name = service.partition(".")
        own = asking.aimed(self._real, service, target, {k: v for k, v in data.items() if k in AIMS})
        if not any(asking.serves(self._real, domain, e) for e in own):  # it names no device of its own to be judged by
            self._administrators(service)
        asked = asking.reach(self._real, service, target, data)
        before = asked[0]
        moved = set().union(*before.values())
        if name in HALTS and moved and moved <= self._said_yes.get(tap, set()):
            return  # the end of the movement this very press was allowed: it stops, whether or not the page is there
        if tap in self._refused:
            raise self._no(tap, service)
        named: set[str] = set()  # what this call's questions named: a group and its members are one question
        for entity_id, reached in before.items():
            if tap in self._refused or not (
                reached <= named or await self._async_ask(entity_id, service, data, reached, tap)
            ):
                raise self._no(tap, service)
            named |= reached
        if asking.reach(self._real, service, target, data) != asked:  # the yes was to something else
            card.say("changed_meanwhile", name=card.name_of(next(iter(before), "")))
            raise self._no(tap, service)
        self._said_yes.setdefault(tap, set()).update(moved)

    def _no(self, tap: str, service: str) -> asking.Unconfirmed:
        """The press ends here, its other calls with it; a call without a context is a press of its own."""
        if tap:
            self._refused.add(tap)
        return asking.Unconfirmed("not_confirmed", service=service)

    async def _async_ask(
        self,
        entity_id: str,
        service: str,
        data: dict[str, Any],
        reached: set[str],
        tap: str,
        more: dict[str, Any] | None = None,
    ) -> bool:
        """`more`: what the question says beside, or instead of, what is known of the entity."""
        card, loop = self._card, self._real.loop
        async with self._turn:
            if self._over(tap):  # nobody is there to be asked
                return False
            word, position = asking.word_of(service), data.get("position")
            if word is None and isinstance(position, int | float):
                word = "position"
            what = None
            if not word:  # looked up before the question's time starts, and never long: the presses behind it wait
                self._naming = True
                try:
                    async with asyncio.timeout(NAME_FOR):
                        what = await asking.async_service_name(self._real, service)
                except TimeoutError:
                    what = service
                finally:
                    self._naming = False
            if self._over(tap):  # it ended while the name was looked up
                return False
            question = self._open = asking.Question(secrets.token_urlsafe(12), loop.time(), loop.create_future())
            cancel = async_call_later(self._real, asking.ASK_FOR, callback(lambda _now: self.end()))
            try:
                card.ask(
                    {
                        "id": question.token,
                        "does": word or "other",
                        "what": what,
                        "service": service,
                        "name": card.name_of(entity_id),
                        "also": sorted(card.name_of(e) for e in reached - {entity_id}),
                        "n": round(position) if word == "position" else None,
                        "seconds": int(asking.ASK_FOR),
                        # Said only while the card is edited: what the press does to the real home.
                        "opens": asking.opening(self._real, entity_id, service, data),
                        **(more or {}),
                    }
                )
                return await question.answer
            finally:
                cancel()
                if self._open is question:
                    self._open = None

    @callback
    def answered(self, token: str, yes: bool = True) -> bool:
        """An answer from the page: to the question that stands, once. A yes to any other ends it."""
        right = self._open is not None and secrets.compare_digest(self._open.token.encode(), token.encode())
        if right or yes:
            self.end(right and yes)
        return right

    @callback
    def forget(self, context: Context) -> None:
        super().forget(context)
        self._said_yes.pop(context.id, None)


class ActingSession(TrySession):
    """A screen whose presses act, as the person looking: every call passes `CardAsks` first. A card (HA-110), and a
    design tried in the editor (trying.py, HA-34)."""

    asks_as: type[CardAsks] = CardAsks
    who = "card"  # what a press's own actions read as `panel_id`

    def _acts_for(self, user: Any) -> None:
        self.user = user
        self.asks = self.asks_as(self.hass, self)
        self._running: set[asyncio.Task[None]] = set()
        self._runs: Counter[Any] = Counter()  # script -> its presses not over yet
        self.setpoints = setpoints.Setpoints(self.hass)  # a run of setpoint taps goes to the device once

    @callback
    def _event(self, event: dict[str, Any]) -> None:
        raise NotImplementedError

    @callback
    def say(self, key: str, **placeholders: Any) -> None:
        """A sentence for the person, in their own language: the card holds the texts."""
        self._event({"say": key, "with": placeholders})

    @callback
    def ask(self, question: dict[str, Any]) -> None:
        self._event({"confirm": {k: v for k, v in question.items() if k != "service"}})

    def may_read(self, entity_id: str) -> bool:
        return self.user.permissions.check_entity(entity_id, POLICY_READ)

    def may_control(self, entity_id: str) -> bool:
        return self.user.permissions.check_entity(entity_id, POLICY_CONTROL)

    @callback
    def _halt(self) -> None:
        """Nothing more is asked, and no held press goes out."""
        self.setpoints.stop()
        self.asks.end()

    @callback
    def async_close(self) -> None:
        self._halt()
        super().async_close()

    @callback
    def _stop_screen(self) -> None:
        """What a press started goes on to its end, though the page goes or draws anew: "open, wait, stop" stops."""
        done, self._actions = self._actions, {}
        for script in done.values():
            self._let_go(script)
        super()._stop_screen()

    @callback
    def _let_go(self, script: Any) -> None:
        """Home Assistant keeps every script until it is unloaded, and this card with it."""
        if script in self._actions.values() or self._runs[script]:
            return
        if unload := getattr(script, "async_unload", None):
            self.hass.async_create_task(unload())
            return
        # Home Assistant 2026.2 keeps a list and no way out of it. Its last one stays: each time it finds the list
        # empty it adds one more listener for its own end.
        kept = self.hass.data.get("helpers.script")
        if isinstance(kept, list) and len(kept) > 1:
            kept[:] = [one for one in kept if one["instance"] is not script]

    @property
    def _acts_on(self) -> HomeAssistant:
        return self.asks.hass  # type: ignore[no-any-return]

    def _act(self, verb: str, script: Any, variables: dict[str, Any]) -> None:
        if self.asks.up:  # a question stands: the press before this one is not over
            return
        if setpoints.is_setpoint(
            verb, variables.get("value")
        ):  # a run of + and - taps: the first at once, then the last
            self.setpoints.hold(verb, lambda: self._launch(script, variables))
        else:
            self._launch(script, variables)

    def _launch(self, script: Any, variables: dict[str, Any]) -> asyncio.Task[None]:
        task = self.hass.async_create_task(self._run(script, variables | {"panel_id": self.who}))
        self._running.add(task)
        task.add_done_callback(self._running.discard)
        return task

    def name_of(self, entity_id: str) -> str:
        st = self.hass.states.get(entity_id)
        return st.name if st and self.may_read(entity_id) else _named(entity_id) if entity_id else ""

    @callback
    def confirm(self, token: str) -> None:
        """The person said yes: once, in time, and only to what was asked."""
        if not self.asks.answered(token):
            self.say("too_late")

    async def _run(self, script: Any, variables: dict[str, Any]) -> None:
        context, after = Context(user_id=self.user.id), 0.0
        self._runs[script] += 1
        self.begun(context)
        try:
            await script.async_run(variables, context)
            after = TRUE_AGAIN_S
            self.done(context)
        except asking.Unconfirmed as err:  # said already, or the person said no
            _LOGGER.debug("card: %s", err)
        except Unauthorized:
            self.say("not_allowed_here")
        except Exception as err:  # a script's own failure, whatever it is, is the press's
            _LOGGER.debug("card: a press failed: %s", err)
            self.failed(err, context)
        finally:
            self.asks.forget(context)
            self._runs[script] -= 1
            self._let_go(script)
        async_call_later(self.hass, after, self._true_again)

    @callback
    def begun(self, context: Context) -> None:
        """A press starts: its calls carry this context."""

    @callback
    def done(self, context: Context) -> None:
        """A press ran to its end; what it moved shows by itself."""

    @callback
    def failed(self, err: Exception, context: Context) -> None:
        self.say("press_failed")

    @callback
    def _true_again(self, _now: Any) -> None:
        """What the devices say, over what a finger left on the card: a refused press must not look done."""
        if self.closed or self._bindings is None:
            return
        read = {b.key for b in self._bindings.bindings if b.entity or (b.template and _reads(b.template))}
        if values := {k: v for k, v in self.state.items() if k in read}:
            self._event({"true": json.dumps(values)})


class CardSession(ActingSession):
    """One card on one person's page."""

    def __init__(
        self,
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
        spec: dict[str, Any],
    ) -> None:
        self.connection, self.msg_id = connection, msg["id"]
        self._energy: Any = None  # Home Assistant's Energy preferences, once a screen shows today's energy
        ref = {**msg["glass"], "dpi": DPI}
        super().__init__(
            hass, spec, ref, None, self._leaf, connection.context(msg), lambda m: self._event({"error": m})
        )
        self.caps = frozenset(msg["caps"])
        self.colours = msg.get("theme")
        self.own_colours = bool(msg.get("own_colours"))
        self._acts_for(connection.user)
        self._tiles: dict[str, str] = {}
        self._watch: list[Any] = []
        self._again: Any = None

    # --- out ---------------------------------------------------------------------------

    @callback
    def _event(self, event: dict[str, Any]) -> None:
        if not self.closed:
            self.connection.send_message(websocket_api.event_message(self.msg_id, event))

    @callback
    def _leaf(self, leaf: str, payload: str) -> None:
        self._event({"leaf": leaf, "payload": payload})

    # --- what this person may see ------------------------------------------------------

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
        screen["document"] = _dialogs(screen["document"])
        self._tiles = screen["tiles"]
        if not self._reads_all and any("energy" in b for b in screen["bindings"].values() if isinstance(b, dict)):
            from homeassistant.components.energy.data import async_get_manager

            self._energy = await async_get_manager(self.hass)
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
        """What a free drawing reads (HA-117): its keys belong to no tile of an entity."""
        found: set[str] = set()
        free = {k: b for k, b in screen["bindings"].items() if k.split(".")[0] not in screen["tiles"]}
        for b in parse_bindings(self.hass, free):
            if b.entity:
                found.add(b.entity)
            elif b.template is not None:
                found |= b.template.async_render_to_info().entities
        return found

    def _readable(self, binding: Any) -> bool:
        if binding.source == "energy":  # the zone only names the house: the sums are those of its meters
            meters = energy_day.meters(self._energy.data) if self._energy else {}
            return all(self.may_read(m) for ids in meters.values() for m in ids)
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
        if self.closed or self.stopped:  # the page or the screen went meanwhile: nothing would ever end the listener
            return
        ids = sorted(set(screen["tiles"].values()) | self._drawn(screen))
        shapes = {e: _shape(self.hass.states.get(e)) for e in ids}
        gone = [e for e in ids if shapes[e] is None]
        names = [_named(e) for e in gone if self.may_read(e)]
        order = [*dict.fromkeys(screen["tiles"].values()), *ids]
        shows = [e for e in dict.fromkeys(order) if shapes[e] is not None and self.may_read(e)]
        self._event({"gone": names, "all": bool(gone) and len(gone) == len(ids), "shows": shows})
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
    def stop(self) -> None:
        """Nothing of the screen is sent, asked or pressed until it is shown again, nor of one still being compiled."""
        self.stopped = True
        self._unfollow()
        self._halt()
        self._stop_screen()

    @callback
    def async_close(self) -> None:
        self._unfollow()
        super().async_close()

    # --- a press -------------------------------------------------------------------------

    async def _async_emit(self, payload: str) -> None:
        emit = read_message(payload) or {}
        tile, _, verb = str(emit.get("v", "")).rpartition(".")
        if verb == "more" and tile in self._tiles:
            if self.may_read(self._tiles[tile]):
                self._event({"more": self._tiles[tile]})
            return
        await super()._async_emit(payload)


def _reads(template: Template) -> bool:
    """Whether a template looks at the home; one that does not is the card's own memory, such as an open tab."""
    info = template.async_render_to_info()
    return bool(info.entities or info.domains or info.all_states)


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
    **{name: {"border-radius": CORNER, "height": "9mm"} for name in ("key", "key_off")},
    **{
        name: {"border-radius": CORNER}
        for name in ("rail", "rail_light", "rail_shade", "fill", "fill_light", "fill_shade")
    },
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


def _dialogs(node: Any) -> Any:
    """Where a panel opens a sheet of its own, a card opens Home Assistant's dialog for the device."""
    if isinstance(node, list):
        return [_dialogs(v) for v in node]
    if not isinstance(node, dict):
        return node
    sets = node.get("set")
    if isinstance(sets, dict) and len(sets) == 1 and (key := next(iter(sets))).rpartition(".")[2] == "sheet":
        return {"emit": key.removesuffix("sheet") + "more"}
    return {k: _dialogs(v) for k, v in node.items()}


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
        vol.Exclusive("ready", "what"): vol.In((*READY, ROOM, PRINTER)),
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
    gone: list[bool] = []
    connection.subscriptions[msg["id"]] = lambda: gone.append(True)  # the page may go while a draft is read
    try:
        spec = await _async_spec(hass, connection, msg)
    except vol.Invalid:
        connection.send_result(msg["id"])
        connection.send_message(websocket_api.event_message(msg["id"], {"deleted": True}))
        return
    except Gone as err:
        connection.send_result(msg["id"])
        said = {"gone": [str(err)], "all": True, "shows": []}
        connection.send_message(websocket_api.event_message(msg["id"], said))
        return
    if gone:
        return
    cards = hass.data[CARDS]
    key = (id(connection), msg["session"])
    old = cards.pop(key, None)  # the card asks again at another size: the old picture ends here
    if old is not None and (over := connection.subscriptions.pop(old.msg_id, None)) is not None:
        over()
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
            if hass.data[DRAFTS].replaced(design_id):  # this page's dashboard still names it: it goes on as it is
                return
            session._event({"deleted": True})
            session.stop()  # an undo brings the screen back: the card stays open for it
            return
        session.stopped = False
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
    """What the card shows; a draft (HA-117) only for an administrator, who makes them, or where it was a screen."""
    if "screen" in msg and msg["screen"] not in hass.data[DESIGNS]:
        drafts = hass.data[DRAFTS]
        found = await drafts.async_get(msg["screen"])
        if found is not None and (connection.user.is_admin or drafts.replaced(msg["screen"])):
            try:
                return drafts.spec(found)
            except Faults as err:
                raise vol.Invalid(str(err)) from err
    if msg.get("ready") == PRINTER:
        first = msg["entities"][0] if msg["entities"] else ""
        found = printer.spec(hass, first, await async_texts(hass), msg["glass"])
        if found is None:
            raise Gone(_named(first) if first else "")
        return SPEC_SCHEMA(found)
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
        vol.Exclusive("decline", "what"): vol.All(str, vol.Length(max=64)),
        vol.Exclusive("again", "what"): True,
    }
)
@websocket_api.async_response
async def ws_press(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A tap on this connection's card, or the yes or no to its question; `again`: what the devices say, for a touch the
    browser took away from the card."""
    session = hass.data[CARDS].get((id(connection), msg["session"]))
    if session is None:
        messages.send_error(
            connection, msg["id"], websocket_api.ERR_NOT_FOUND, "no_try_session", session=msg["session"]
        )
        return
    if "confirm" in msg:
        session.confirm(msg["confirm"])
    elif "decline" in msg:
        session.asks.answered(msg["decline"], False)
    elif "payload" in msg:
        await session.async_emit(msg["payload"])
    elif "again" in msg:
        session._true_again(None)
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/card/printers"})
@callback
def ws_printers(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The home's 3D printers, for the card's choice."""
    readable = lambda e: connection.user.permissions.check_entity(e, POLICY_READ)  # noqa: E731
    connection.send_result(msg["id"], {"printers": printer.printers(hass, readable)})


COMMANDS = (ws_renderer, ws_open, ws_press, ws_printers)


@callback
def async_setup(hass: HomeAssistant) -> None:
    hass.data[CARDS] = {}
    for command in COMMANDS:
        websocket_api.async_register_command(hass, command)
