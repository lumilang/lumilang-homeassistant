"""One panel: its topics, what it reports, and the screen HA drives on it."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import contextlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import functools
import hashlib
import json
import logging
import re
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE, EVENT_THEMES_UPDATED, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Context, CoreState, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import (
    async_call_later,
    async_track_device_registry_updated_event,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.script import SCRIPT_MODE_PARALLEL, Script
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
import voluptuous as vol

from . import (
    asking,
    assistant_document,
    connect_hints,
    control,
    controls,
    display as displays,
    drawn_for,
    firmware,
    legacy,
    lumilangopt,
    messages,
    picture_sources,
    pictures,
    repairs,
    setpoints,
    stamps,
    styles,
    templates,
    theme as looks,
    timezone,
    wake as screen_wake,
    weather_screen,
)
from .bindings import Binding, BindingSet, parse_bindings, shape_of
from .calls import as_sequences
from .const import (
    ALERT_LAYER,
    AWAY_AFTER,
    CONF_ANNOUNCE,
    CONF_DISPLAY,
    CONF_IDENTS,
    CONF_LOOK,
    CONF_OPTIMISE,
    CONF_PANEL_ID,
    CONF_SEED,
    CONF_TEMPLATE,
    CONF_THEME,
    CONF_TRANSPORT,
    DN_BRIGHTNESS,
    DN_CTRL,
    DN_DOC,
    DN_OUT,
    DN_PATCH,
    DN_POWER,
    DN_REV,
    DN_STATE,
    DN_THEME,
    DN_TIME,
    DN_UPDATE,
    DOC_SETTLE_S,
    DOMAIN,
    EVENT_ASSISTANT_EMIT,
    EVENT_EMIT,
    HEALTH_STALE,
    IDENT_ID,
    IDENTS_KEPT,
    LEAD_FOR,
    PATCH_DEBOUNCE,
    REPORT_TIMEOUT,
    SEEN_SAVE_EVERY,
    SLEEP_GRACE,
    SLEEP_GRACE_FACTOR,
    SLEEP_INTERVAL_MAX,
    SLEEPER_QUIET,
    SLEEPING,
    TOPIC_ROOT,
    TRANSPORT_FLEET,
    TRANSPORT_VIRTUAL,
    UP_ANNOUNCE,
    UP_BRIGHTNESS,
    UP_CTRL,
    UP_DEVICE,
    UP_EMIT,
    UP_ENV,
    UP_HEALTH,
    UP_OUT,
    UP_POWER,
    UP_REPORT,
    UP_SETUP,
    UP_STATUS,
    UP_THEME,
    UP_UPDATE,
    WAKE_ID,
)
from .cycle import Cycle
from .designs import DESIGNS, pages_of, renamed
from .files import FILES, templated
from .health import kept
from .lumilang import LumiLangError, check_document, declared_verbs, emit_verbs, parse_document, state_keys
from .rotation import Rotation
from .spec import (
    AREA_THIS,
    PAGE_KEY,
    PAGE_VERBS,
    ROTATE_S,
    SPEC_SCHEMA,
    SYSTEM_PREFIX,
    SpecError,
    async_context,
    async_texts,
    compile_spec,
    entity_ids,
    expand,
    pushed,
)
from .store_ports import missing_inputs, unmapped_state
from .themes import STYLED, SUN, THEMES, styled as styled_colours
from .tiles import TEXTS, WHILE_CAP, Entity, states_as_while
from .transport import LEVEL, Transport, read_announce, read_message
from .waits import WAITED, Waits, asks_change, key as busy_key
from .write_out import Order, WriteOutError, async_write_out, needs_writing

_LOGGER = logging.getLogger(__name__)
# The frontend's hass.data keys, by value: importing it would make it a dependency.
DATA_THEMES, DATA_DEFAULT_THEME, DATA_DEFAULT_DARK_THEME = (
    "frontend_themes",
    "frontend_default_theme",
    "frontend_default_dark_theme",
)


@functools.lru_cache(maxsize=4)  # a patch re-digests a document that did not change
def digest(text: str) -> str:
    """FNV-1a 64 of the payload's bytes, as 16 hex digits: what `dn/lumilang/rev` says of a document or state."""
    value = 0xCBF29CE484222325
    for byte in text.encode():
        value = ((value ^ byte) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return f"{value:016x}"


NO_PSRAM = 512 * 1024  # bytes: a chip with less free than this has only its own memory
LITTLE_HEAP = 24_000  # bytes: below 23,384 the firmware refuses its plugins more
RESTART_SLACK = 5.0  # s: how late a health message may arrive and still not look like a restart (HA-302)
CLOCK_EVERY = timedelta(hours=1)  # the time goes out this often while a panel is online; never per minute (HA-40)

OPTIMISE_INLINE = 32_000  # bytes: a smaller document is optimised on the loop (~20 ms), a larger one in the executor

# A call mapping (calls.py, HA-25) is written out as the action sequence it stands for.
ACTIONS_SCHEMA = vol.All(dict, as_sequences, vol.Schema({cv.string: cv.SCRIPT_SCHEMA}))


def action_scripts(hass: HomeAssistant, actions: dict[str, Any], owner: str) -> dict[str, Script]:
    """A screen's actions by verb (validated by ACTIONS_SCHEMA), as scripts a panel's emits run."""
    return {
        # Parallel: a second tap while the first action still runs is a new request, not an error.
        verb: Script(
            hass,
            seq,
            f"{owner} {verb}",
            DOMAIN,
            running_description=verb,
            script_mode=SCRIPT_MODE_PARALLEL,
            max_runs=10,
            log_exceptions=False,  # _run logs a failure, without a picture's link its text may quote
        )
        for verb, seq in actions.items()
    }


_GLASS = (DN_DOC, DN_PATCH, DN_STATE, DN_THEME)  # what a question on the glass holds back (HA-103)
FILE_SUFFIX = " (file)"  # a screen file named like a design, in the select


_CODE_FIELDS = ("code", "password", "pin", "usercode")
_CODE_IN_TEMPLATE = re.compile(r"""['"](?:code|password|pin|usercode)['"]\s*:""")


def sends_code(steps: Any) -> bool:  # @req HA-74
    """Whether an action hands over a code (an alarm system's, a lock's): what the tap carried is then a secret."""
    if isinstance(steps, dict):
        return any(k in _CODE_FIELDS or sends_code(v) for k, v in steps.items())
    if isinstance(steps, list):
        return any(sends_code(step) for step in steps)
    return _CODE_IN_TEMPLATE.search(getattr(steps, "template", None) or str(steps)) is not None


def _interval(power: dict[str, Any] | None) -> float | None:
    value = (power or {}).get("interval_s")
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    return min(value, SLEEP_INTERVAL_MAX)


@dataclass
class PanelData:
    """What the entities show."""

    announce: dict[str, Any] = field(default_factory=dict)
    online: bool | None = None  # None: not known, or it said online but has not been heard for HEALTH_STALE
    last_seen: datetime | None = None  # its last live (not retained) message
    report: dict[str, Any] | None = None
    screen: str | None = None
    brightness: int | None = None
    health: dict[str, Any] | None = None
    env: dict[str, Any] | None = None  # the panel's up/env; None: it has never published one (no sensor)
    outputs: dict[str, dict[str, Any]] | None = None  # up/out by output name; None: never published (no entities)
    power: dict[str, Any] | None = None  # the panel's up/power; None: it has never published one
    battery: dict[str, Any] | None = None  # up/power's `batt` as last sent (readings.py); None: none
    wake_off: list[str] = field(default_factory=list)  # the wake sources HA switched off, as it last sent them
    theme: dict[str, Any] | None = None  # the panel's up/lumilang/theme; None: never answered (before UI-61)


# Who made a screen and what was agreed for it: kept with it wherever it is shown again.
_KEPT_MARKS = ("unconfirmed", "assistant", "stopped", "controls", "runs", "pictures", "colours")


class DisplayPanel(DataUpdateCoordinator[PanelData]):
    """A panel on the broker; pushed, never polled."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, transport: Transport) -> None:
        panel_id = entry.data[CONF_PANEL_ID]
        super().__init__(hass, _LOGGER, name=f"{DOMAIN} {panel_id}", config_entry=entry)
        self.panel_id = panel_id
        self.transport = transport
        self.data = PanelData(announce=dict(entry.data.get(CONF_ANNOUNCE) or {}))
        self.device_id: str | None = None
        self.online_since: datetime | None = None  # when `online` last changed
        self.design_push: asyncio.Task[str | None] | None = None  # the last save of its design going out
        self._unsubs: list[Callable[[], None]] = []
        self.rotation = Rotation(self)
        self.setpoints = setpoints.Setpoints(hass)  # a run of setpoint taps goes to the device once
        self.replies = control.Replies()  # control commands waiting for the panel's `@@` line
        self.update_steps: Callable[[str], None] | None = None  # a firmware install's ear for up/update
        self.firmware_refused: str | None = None  # the shipped version it called older than what it ran; kept
        self._managed_for: tuple[Any, Any, bool] | None = None  # the image_of the last dn/update word was for
        self.cycle = Cycle(self)
        self._status: str | None = None  # up/status as last said
        self._has_health = False  # it publishes up/health, so a silence longer than HEALTH_STALE means it is gone
        self._listening_since = dt_util.utcnow()
        self._heard_at: float | None = None  # loop time of the last live message of this run; timers run on it
        self._seen_kept = False  # the last live message is not in the store yet, and a save of it is waiting
        self._listening_at = 0.0
        self._stale_unsub: Callable[[], None] | None = None
        self._away_unsub: Callable[[], None] | None = None
        self._emit_listeners: list[Callable[[dict[str, Any]], None]] = []
        self.sent: dict[str, str] = {}  # each retained dn/ leaf as HA last published it
        self._unsent: dict[str, str] = {}  # retained leaf → payload whose send failed: sent once the broker is back
        self._broker_doc: tuple[Any, str] | None = None  # (id, digest) of the broker's dn/lumilang/doc
        self._sent_doc: str | None = None  # digest of the last document HA got to the broker, kept over a restart
        self._theme_stale = False  # the theme answer the broker holds is from the firmware before an update
        self._doc_heard = asyncio.Event()  # the broker has answered the dn/lumilang/doc subscription (a doc or a clear)
        self.optimised: dict[str, Any] | None = None  # what lumilangopt made of the last document sent (diagnostics)
        self._optimise = entry.options.get(CONF_OPTIMISE, True)
        self._opt_last: tuple[str, frozenset[str] | None, str] | None = None  # (asked, classes, sent): reused
        self._screen_sent: str | None = None  # the screen's document as last published, optimised
        self.asks = asking.Asks(hass, self)  # what a tap that opens the home asks first (HA-103)
        self._question_left = False  # a question Home Assistant forgot at its restart is still on the glass
        self.preview: Any = None  # an editor's live preview (preview.py) while it holds the glass
        self.last_tap: float | None = None  # time.monotonic() of the panel's last emit
        self.system_verbs_dropped = 0  # `sys.` emits, which Home Assistant implements none of
        self._sent_listeners: list[Callable[[str, str, bool], None]] = []
        # Waited shows in the order their documents went out, each with its document's id (#129).
        self._short_of: tuple[str, float] | None = None  # what was refused for memory last, and when
        self._slow_since: float | None = None  # short of memory: its cameras' pictures come seldom until it restarts
        self._document_report: dict[str, Any] | None = None  # the last report on something Home Assistant sent
        self._report_waiters: list[tuple[str | None, asyncio.Future[dict[str, Any]]]] = []
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.screen: dict[str, Any] | None = None  # document, bindings, state, actions[, spec, page, pages]
        self.before_ai: dict[str, Any] | None = None  # the screen the last AI change replaced; {}: none
        # An alert up over every screen shown (alerts.Alert): `glass(doc)` puts its layer on each document sent,
        # `state` its keys; and the alert the store kept over a restart, until alerts.async_resume takes it.
        self.overlay: Any = None
        self.alert_kept: dict[str, Any] | None = None
        self._back = False  # a live "online" not yet told to the alert
        self._layered = False  # the document last sent carries an alert's layer (shown or hidden)
        self._bindings: BindingSet | None = None
        self._actions: dict[str, Script] = {}
        self._controls: dict[str, str] = {}  # a kept screen's verbs that name a control the person agreed to
        self._agreed: dict[str, dict[str, str]] = {}  # those controls' devices, by name (controls.judged)
        self._shapes: dict[str, Any] = {}  # a connected button's scale and unit, by verb (R77)
        self.idle: set[str] = set()  # the verbs of the controls shown dimmed: a tap on one says why (HA-144)
        # The devices its design's own actions name, by verb (controls.judged_actions); None: no kept screen's.
        self._runs: dict[str, list[dict[str, str]]] | None = None
        self._operated: set[str] = set()  # the entities they named when it was shown: a short name dies with its entity
        self._verbs: set[str] | None = set()  # what the document on the glass may emit; None: not known before it does
        self._state: dict[str, Any] = {}
        self._pending: dict[str, Any] = {}
        self._flush_unsub: Callable[[], None] | None = None
        self.clock = stamps.Clock(stamps.HA)  # PRO-7: HA's Lamport clock, resumed from the store
        self.table = stamps.Table(stamps.HA)  # the newest stamp applied per shared key
        self._revision = 0  # `~r` of the last patch; a change sent no other way skips one, so the panel reads whole
        self._lead_until = 0.0  # loop time until which patches leave at once: a tap's answer may be among them
        self._order = Order()  # one still being written out when another is asked for is dropped
        self._waits = Waits(hass, lambda diff: self._queue(diff, True), self._tile_state)
        self._rotate_unsub: Callable[[], None] | None = None
        self._missing: dict[str, bool] = {}  # entity id: whether it is disabled rather than gone
        self._time_sent: str | None = None  # the retained dn/config/time
        self._theme_sent: str | None = None  # the retained dn/lumilang/theme; None: not yet sent
        self._drawn_mode: str | None = (
            None  # the mode the screen up was compiled for (a Glass page's cards are a mode's)
        )
        self._gone_unsub: Callable[[], None] | None = None
        self._gone_drawn: dict[str, str] = {}  # the gone devices the document on the glass names
        self._loaded = False  # the store is read: a save before it would lose the screen
        self.presence: Any = None  # wake.PresenceWake, set at setup (HA-131)
        self._sleeper = False  # it has published up/power or said `sleeping`: it reads dn/lumilang/rev when it wakes
        self._held: dict[str, str] = {}  # retained doc and state not yet published because the panel sleeps
        self._release_unsub: Callable[[], None] | None = None
        self._rev = 0  # dn/lumilang/rev's `r`, as of the last save
        self._rev_sent: tuple[str, str] | None = None  # the (doc, state) digests the last rev named
        # Registry events come in bursts (a device's entities at once): one recompile per burst.
        self._recompiler = Debouncer(hass, _LOGGER, cooldown=1.0, immediate=False, function=self._recompile_now)
        self._language = hass.config.language  # the screen's words are this language's: a change recompiles it

    def topic(self, leaf: str) -> str:
        return f"{TOPIC_ROOT}/{self.panel_id}/{leaf}"

    @property
    def stamped(self) -> bool:
        """The panel keeps the stamp rule (PRO-7): its shared keys carry an origin and a counter, and nothing echoes."""
        return stamps.STATE_STAMP_CAP in self.display.caps

    def _state_json(self, head: dict[str, Any] | None = None) -> str:
        """The retained state; for a stamped panel it carries HA's clock, so a restarted panel's counter passes it.
        `head`: the `~r` of the patch it follows, first, so a panel that took that patch need not read the rest."""
        if not self.stamped:
            return json.dumps(self._state)
        # `~s`: the stamp of each shared key's last change, so a copy that arrives late cannot undo a newer one.
        last = self.table.seen.get(PAGE_KEY)
        shared = {stamps.WIRE_S: {PAGE_KEY: last.compact()}} if last and PAGE_KEY in self._state else {}
        return json.dumps(
            {**(head or {}), **self._state, stamps.WIRE_O: stamps.HA, stamps.WIRE_N: self.clock.tick().n, **shared}
        )

    @property
    def display(self) -> displays.Display:
        """The glass screens are compiled for: the options' choice, the announce, the board table."""
        return displays.resolve(self.data.announce, self.config_entry.options.get(CONF_DISPLAY))

    # --- lifecycle -----------------------------------------------------------

    async def async_start(self) -> None:
        stored = await self._store.async_load() or {}
        # Read before subscribing: the broker replays what it holds at once, and a theme answer it kept from the
        # firmware before an update is not this firmware's (#128).
        if isinstance(stored.get("theme"), dict) and stored.get("theme_fw") != self.data.announce.get("fw"):
            self._theme_stale = True
        handlers = {
            UP_ANNOUNCE: self._on_announce,
            UP_STATUS: self._on_status,
            UP_HEALTH: self._on_health,
            UP_POWER: self._on_power,
            UP_ENV: self._on_env,
            UP_OUT: self._on_outputs,
            UP_REPORT: self._on_report,
            UP_EMIT: self._on_emit,
            UP_BRIGHTNESS: self._on_brightness,
            UP_THEME: self._on_theme,
            UP_DEVICE: self.rotation.on_device,
            UP_SETUP: self.rotation.on_setup,
            UP_CTRL: self._on_control,
            UP_UPDATE: self._on_update_step,
        }
        self._listening_since, self._listening_at = dt_util.utcnow(), self.hass.loop.time()
        for leaf, handler in handlers.items():
            self._unsubs.append(
                await self.transport.async_subscribe(self.topic(leaf), lambda _t, p, r, h=handler: self._heard(h, p, r))
            )
        self._unsubs.append(await self.transport.async_subscribe(self.topic(DN_DOC), self._on_broker_doc))
        # Its control lines too, whoever writes them: a touch sent from afar answers no question (HA-103).
        self._unsubs.append(
            await self.transport.async_subscribe(self.topic(DN_CTRL), lambda _t, p, r: self.asks.control_line(p, r))
        )
        if listen := getattr(self.transport, "async_listen_connected", None):  # a virtual panel's bus has none
            self._unsubs.append(listen(self._reconnected))
        if self.device_id:
            self._unsubs.append(
                async_track_device_registry_updated_event(self.hass, self.device_id, self._on_device_updated)
            )
        self._unsubs.append(self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._on_entity_registry))
        self._unsubs.append(self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self._on_any_device))
        self._unsubs.append(self.hass.data[FILES].async_listen(self._on_files))
        self._unsubs.append(self.hass.data[DESIGNS].async_listen(self._on_designs))
        self._unsubs.append(self.hass.bus.async_listen(EVENT_THEMES_UPDATED, self._on_themes_updated))
        if (custom := self.hass.data.get(THEMES)) is not None:
            self._unsubs.append(custom.async_listen(self._on_custom_themes))
            self._unsubs.append(async_track_state_change_event(self.hass, [SUN], self._on_sun))
        self._unsubs.append(self.hass.bus.async_listen(EVENT_CORE_CONFIG_UPDATE, self._on_core_config))
        self.before_ai = stored.pop("before_ai", None)
        self.alert_kept = stored.pop("alert", None)
        self._layered = bool(stored.pop("layered", False))
        self.clock.resume(stored.pop("clock", 0))
        self._rev = stored.pop("rev", 0)
        battery = stored.pop("battery", None)  # a sleeper's: the retained up/power may be one without it
        if self.data.battery is None and (self.data.power is None or self.interval) and isinstance(battery, dict):
            self.data.battery = battery
        self._sent_doc = stored.pop("sent_doc", None)
        if self.data.last_seen is None and isinstance(kept_seen := stored.pop("last_seen", None), str):
            self.data.last_seen = dt_util.parse_datetime(kept_seen)  # when it was last heard, before this start
        self.firmware_refused = stored.pop("firmware_refused", None)
        kept = stored.pop("wake_off", [])
        self.data.wake_off = [name for name in kept if isinstance(name, str) and WAKE_ID.fullmatch(name)]
        answer, answered_fw = stored.pop("theme", None), stored.pop("theme_fw", None)
        if self.data.theme is None and isinstance(answer, dict) and answered_fw == self.data.announce.get("fw"):
            # Its theme answer from before the restart (#128): the first compile uses tokens, as the panel takes them,
            # so the retained answer arriving after it recompiles nothing. Other firmware since: it answers again.
            self.data.theme = answer
        if stored.get("document") or stored.get("spec"):
            with contextlib.suppress(TimeoutError):  # no answer: the topic holds nothing
                await asyncio.wait_for(self._doc_heard.wait(), DOC_SETTLE_S)
            await self._logged(self._async_restore(stored, previous=stored.get("document"), automatic=True))
        self._loaded = True
        await self._async_send_theme()
        if self._question_left:
            await self._logged(self.async_restore_glass())
        await self._async_send_time()
        await self._async_send_clock()
        self._unsubs.append(async_track_time_interval(self.hass, self._async_send_clock, CLOCK_EVERY))
        await self._async_send_managed()
        await self.cycle.async_start()
        self._watch_away()  # one never heard from at all is away too

    async def async_stop(self) -> None:
        self._order.clear()
        self._recompiler.async_cancel()
        self.rotation.stop()
        self.cycle.stop()
        self.setpoints.flush()  # a tap held for its run goes before the panel is let go
        if self.asks.up:
            self.asks.end()
            await self._logged(self.async_restore_glass())
        if self.preview is not None:
            self.preview.async_end("unloaded")
        issues = ir.async_get(self.hass).issues
        for domain, issue_id in list(issues):
            if domain == DOMAIN and self.config_entry.entry_id in issue_id:
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        self._stop_screen()
        if self._stale_unsub:
            self._stale_unsub()
        if self._away_unsub:
            self._away_unsub()
        if self._release_unsub:
            self._release_unsub()
        while self._unsubs:
            self._unsubs.pop()()

    # --- what the panel says -------------------------------------------------

    @property
    def status_since(self) -> datetime | None:
        """When the panel last went online or offline. Kept in memory only, so after a restart of Home Assistant a panel
        that is not there since has the time it was last heard (kept over the restart), as its page says."""
        return self.online_since or (self.data.last_seen if self.data.online is not True else None)

    def _update(self, **changes: Any) -> None:
        if "online" in changes and changes["online"] != self.data.online:
            self.online_since = dt_util.utcnow()
        for k, v in changes.items():
            setattr(self.data, k, v)
        self.async_set_updated_data(self.data)

    @callback
    def _heard_ident(self, ident: Any) -> None:
        """Keep the ident ids announcing here (a few): the one board an entry can follow when it moves."""
        idents = list(self.config_entry.data.get(CONF_IDENTS) or [])
        if isinstance(ident, str) and IDENT_ID.fullmatch(ident) and ident not in idents and len(idents) < IDENTS_KEPT:
            data = {**self.config_entry.data, CONF_IDENTS: [*idents, ident]}
            self.hass.config_entries.async_update_entry(self.config_entry, data=data)

    @callback
    def _on_announce(self, payload: str, _retained: bool) -> None:
        msg = read_announce(payload) if payload else {}
        if msg is not None and msg.get("id", self.panel_id) == self.panel_id:
            before, classes = self.display, self.size_classes
            self._update(announce=msg)
            self._heard_ident(msg.get("ident"))
            if self.display != before:
                self._recompile()
                if (WHILE_CAP in before.caps) != (WHILE_CAP in self.display.caps):
                    self._reshow_document()
            if self.size_classes != classes:  # other `when` patches apply: the board pass sends it again
                self.hass.async_create_task(self._logged(self._async_send_screen_again()), eager_start=True)

    @callback
    def _on_broker_doc(self, _topic: str, payload: str, _retained: bool) -> None:
        """The retained document as the broker has it: whoever wrote it (HA's echo, a service, the owner)."""
        try:
            parsed = json.loads(payload) if payload else None
        except ValueError:
            parsed = None
        held_id = parsed.get("id") if isinstance(parsed, dict) else None
        if held_id == asking.DOC_ID:  # a question goes by; the broker keeps the screen
            return
        self._broker_doc = (held_id, digest(payload)) if payload else None
        self._doc_heard.set()

    def _foreign_to(self, doc_id: Any) -> bool:
        """The broker holds a document HA did not write and `doc_id`'s is not it: a recompile leaves it."""
        if self._broker_doc is None:
            return False
        held_id, held_digest = self._broker_doc
        own = (digest(self.sent.get(DN_DOC, "")), self._sent_doc)  # what it sent this run, or before a restart
        return held_digest not in own and (held_id is None or held_id != doc_id)

    @callback
    def _on_device_updated(self, event: Event[dr.EventDeviceRegistryUpdatedData]) -> None:
        """The panel's own device: its room's screen follows a move, and its entry the name the user gave it, so
        repairs, errors and dialogs call it that."""
        changes = event.data.get("changes", {})
        if "area_id" in changes and self._room_screen:
            self._recompile()
        device = dr.async_get(self.hass).async_get(self.device_id) if self.device_id else None
        given = device.name_by_user if device and "name_by_user" in changes else None
        if given and given != self.config_entry.title:
            self.hass.config_entries.async_update_entry(self.config_entry, title=given)

    @callback
    def _on_any_device(self, event: Event[dr.EventDeviceRegistryUpdatedData]) -> None:
        """Another device moved or renamed: a room screen takes its devices from rooms, and a tile shows its device's
        name, so either rebuilds the screen that shows it."""
        d = event.data
        if d["action"] != "update" or d["device_id"] == self.device_id or not self.screen:
            return
        changes = d.get("changes", {})
        moved = "area_id" in changes and self._room_screen
        renamed = {"name", "name_by_user"} & set(changes) and any(
            e.device_id == d["device_id"]
            for e in (er.async_get(self.hass).async_get(eid) for eid in self.referenced())
            if e is not None
        )
        if moved or renamed:
            self.hass.async_create_task(self._recompiler.async_call(), eager_start=True)

    @callback
    def _on_entity_registry(self, event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        """Follow renames, notice removals, and keep a room screen in step with its room."""
        if not self.screen:
            return
        d = event.data
        refs = self.referenced()
        if d["action"] == "update" and d.get("old_entity_id") in refs:
            self.hass.async_create_task(self.async_replace_entity(d["old_entity_id"], d["entity_id"]), eager_start=True)
        elif self._room_screen or d["entity_id"] in refs:
            self.hass.async_create_task(self._recompiler.async_call(), eager_start=True)

    @property
    def _room_screen(self) -> bool:
        return bool(self.screen and "area" in (self.screen.get("spec") or {}))

    def referenced(self) -> set[str]:
        """The entities the screen names: a spec's tiles, or a document's bindings."""
        if not self.screen:
            return set()
        if spec := self.screen.get("spec"):
            return entity_ids(SPEC_SCHEMA(spec))
        return (
            {
                e
                for b in (self._bindings.bindings if self._bindings else [])
                if (e := b.entity_id or b.forecast or b.history or b.subject)
            }
            | self._operated
            | controls.entities(self.hass, self._controls)
        )

    @callback
    def _check_missing(self) -> None:
        """A repair per named entity that neither the registry nor the state machine knows, or that is disabled."""
        if not self.hass.is_running:
            async_at_started(self.hass, callback(lambda _hass: self._check_missing()))  # on the loop: issue registry
            return
        registry = er.async_get(self.hass)
        # A design's: its own repair says so, and its fix edits the design (health.py, display-fleet HA-11).
        named = set() if self.design else self.referenced()
        missing: dict[str, bool] = {}
        for entity_id in named:
            entry = registry.async_get(entity_id)
            if entry is not None and entry.disabled_by is not None:
                missing[entity_id] = True
            elif entry is None and self.hass.states.get(entity_id) is None:
                missing[entity_id] = False
        entry_id = self.config_entry.entry_id
        for entity_id, disabled in missing.items():
            if self._missing.get(entity_id) != disabled:
                repairs.async_entity_missing(self.hass, entry_id, self.config_entry.title, entity_id, disabled)
        for entity_id in self._missing.keys() - missing.keys():
            ir.async_delete_issue(self.hass, DOMAIN, repairs.missing_id(entry_id, entity_id))
        self._missing = missing

    async def async_replace_entity(self, old: str, new: str, picked: bool = False) -> None:
        """Put `new` wherever the screen (and the options' picks) name `old`, and show it again. `picked`: a person
        chose it for a device that is gone; else it is the same one under a new id."""
        if self.screen is None:
            return
        options = renamed(dict(self.config_entry.options), old, new)
        if options != self.config_entry.options:
            self.hass.config_entries.async_update_entry(self.config_entry, options=options)
        if isinstance(self.screen.get("controls"), dict):
            screen = controls.replaced(self.hass, self.screen, old, new, picked)
        else:
            screen = renamed(self.screen, old, new)
        if spec := screen.get("spec"):
            state = self.hass.states.get(new)
            if state and new.split(".", 1)[0] != old.split(".", 1)[0]:  # its tile becomes what the other kind offers
                for page in pages_of(spec):
                    page["tiles"][:] = [
                        kept(t, Entity.of(state)) if isinstance(t, dict) and t.get("entity") == new else t
                        for t in page["tiles"]
                    ]
            await self.async_show_spec(
                spec,
                screen.get("page", 0),
                previous=self.screen["document"],
                file=self.file,
                unconfirmed=self._unconfirmed,
                refresh=True,
            )
        else:
            await self.async_show(
                screen.get("source") or screen["document"],
                screen["bindings"],
                screen["state"],
                screen["actions"],
                extra={k: screen[k] for k in _KEPT_MARKS if k in screen},
                file=self.file,
                refresh=True,
            )

    @callback
    def _heard(self, handler: Callable[[str, bool], None], payload: str, retained: bool) -> None:
        """Any message from the panel; a live one is the panel there now."""
        handler(payload, retained)
        if not retained:
            self.data.last_seen, self._heard_at = dt_util.utcnow(), self.hass.loop.time()
            if not self._seen_kept:  # one write for any number of messages: the store takes the latest at its time
                self._seen_kept = True
                self._store.async_delay_save(self._save_data, SEEN_SAVE_EVERY)
        self._settle()
        back, self._back = self._back, False
        if self.overlay is not None:
            self.overlay.heard(back)  # after _settle: a DISPLAY ON goes to an online panel only

    @callback
    def _settle(self, now: Any = None) -> None:
        """Online from up/status and how recently the panel was heard; the timer (`now`) fires when it went quiet."""
        if self._stale_unsub:
            self._stale_unsub()
            self._stale_unsub = None
        heard = self._heard_at if self._heard_at is not None else self._listening_at
        asleep = self.sleeping and self.interval is not None
        window = self._quiet_limit() if asleep else HEALTH_STALE
        quiet_in = 0.0 if now is not None else window - (self.hass.loop.time() - heard)
        if self._status == "offline":
            online: bool | None = False
        elif asleep:
            online = quiet_in > 0  # between wakes it is there until its next wake is overdue
        elif not self._has_health:
            online = True if self._status == "online" else None  # nothing to time it by
        elif quiet_in <= 0:
            online = None if self._status == "online" else False  # an "online" the broker kept for a gone panel
        else:
            online = True if self._status == "online" or self._heard_at is not None else None
        if (self._has_health or asleep) and self._status != "offline" and quiet_in > 0:
            self._stale_unsub = async_call_later(self.hass, quiet_in, self._settle)
        if online != self.data.online:
            self._update(online=online)
            self._watch_away()

    @callback
    def _watch_away(self) -> None:
        """A panel not online for AWAY_AFTER gets a repair (display-fleet-ha #22); back online, it goes."""
        if self.data.online is True:
            if self.preview is not None:  # it reconnected and took its retained, saved screen
                self.preview.async_end("reconnected")
            if self._away_unsub:
                self._away_unsub()
                self._away_unsub = None
            repairs.async_panel_back(self.hass, self.config_entry.entry_id)
        elif self._away_unsub is None:
            if (delay := self._away_delay()) > 0:
                self._away_unsub = async_call_later(self.hass, delay, self._away)
            else:
                self._away(None)

    @property
    def interval(self) -> float | None:
        """Seconds between a sleeper's wakes as it reports them (up/power), or None when it reports none."""
        return _interval(self.data.power)

    @property
    def next_wake(self) -> datetime | None:
        """When the sleeper wakes next on HA's clock (the panel's own drifts), from its last live message."""
        if self.interval is None:
            return None
        live = self.data.last_seen if self._heard_at is not None else None  # not the one kept from before the start
        return (live or self._listening_since) + timedelta(seconds=self.interval)

    def _quiet_limit(self) -> float:
        """How long a sleeper may be silent before its wake is missed: 1.5 intervals and a minute."""
        return (self.interval or 0) * SLEEP_GRACE_FACTOR + SLEEP_GRACE

    def _away_delay(self) -> float:
        """When a panel not online gets its repair: after a missed wake for a sleeper, else after AWAY_AFTER."""
        if self.interval is None:
            return AWAY_AFTER
        heard = self._heard_at if self._heard_at is not None else self._listening_at
        return max(0.0, self._quiet_limit() - (self.hass.loop.time() - heard))

    @callback
    def _away(self, _now: Any) -> None:
        self._away_unsub = None
        seen = self.data.last_seen
        since = dt_util.as_local(seen).strftime("%Y-%m-%d %H:%M") if seen else None
        repairs.async_panel_away(self.hass, self.config_entry.entry_id, self.config_entry.title, since)

    @callback
    def _reconnected(self) -> None:
        """HA's client is on the broker again: a broker that kept nothing (no persistence) replays no document."""
        self._doc_heard.clear()
        self.hass.async_create_task(self._logged(self._async_check_broker()), eager_start=True)

    async def _async_check_broker(self) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._doc_heard.wait(), DOC_SETTLE_S)
        if not self._doc_heard.is_set() and DN_DOC in self.sent:
            self._unsent = {**self.sent, **self._unsent}  # it lost every retained message HA gave it
        self._catch_up()

    @callback
    def _catch_up(self) -> None:
        """Connected again (HA's client, or the panel's live "online"): what the broker missed goes out now, so the
        panel's retained copy is HA's again with no one re-saving (C2)."""
        if self._unsent:
            missed = sorted(self._unsent)
            _LOGGER.info("%s: the broker is back; sending again what it missed: %s", self.panel_id, missed)
        self.hass.async_create_task(self._logged(self._async_send_unsent()), eager_start=True)

    async def _async_send_unsent(self) -> None:
        """State first, as the panel builds a document with its state already there; the state as it is now."""
        missed = dict(self._unsent)
        for leaf in sorted(missed, key=lambda name: name != DN_STATE):
            await self.async_send(leaf, self._state_json() if leaf == DN_STATE else missed[leaf], retain=True)
        if DN_DOC in missed:
            await self._async_save()  # its digest: the document stays HA's own over a restart
        await self._async_send_rev()  # also one whose own send failed: it compares with what it last sent

    @callback
    def _on_status(self, payload: str, _retained: bool) -> None:
        status = payload.strip().lower()
        if status == "online" and not _retained:
            self._back = True
            self.asks.end()  # it reads its retained screen: a question is off its glass
            self._catch_up()  # a panel back on the broker reads its retained copy: it must be the current one
            self.hass.async_create_task(self._async_send_clock(), eager_start=True)  # it has subscribed: told now
        if status == "online" and self._status != "online":
            self.table.clear()  # a restarted panel counts from HA's clock again: its old stamps mean nothing
        was_asleep = self.sleeping
        self._status = status
        self._sleeper = self._sleeper or status == SLEEPING
        if was_asleep and not self.sleeping:
            self._wake()

    @callback
    def _on_power(self, payload: str, retained: bool) -> None:
        """A live up/power is a wake (the retained copy a subscribe replays is not); the panel reads rev first."""
        self._sleeper = True
        power = read_message(payload)
        before = self.data.battery
        if power is not None or not payload:  # an unreadable one leaves what it said last
            self._update(power=power, battery=self._battery_of(power))
        if self._loaded and self.interval is not None and self.data.battery != before:
            self.hass.async_create_task(self._logged(self._async_save()), eager_start=True)
        if not retained:
            self._wake()
        elif self._rev_sent is None:
            self.hass.async_create_task(self._logged(self._async_send_rev()), eager_start=True)

    def _battery_of(self, power: dict[str, Any] | None) -> dict[str, Any] | None:  # @req HA-97
        """What `power` says of the battery. A sleeper sends it only every few wakes, so one without it keeps the last;
        a panel that stays awake leaves it out once it can no longer read it."""
        battery = (power or {}).get("batt")
        if isinstance(battery, dict):
            return battery
        return self.data.battery if _interval(power) is not None else None

    @property
    def wake_sources(self) -> list[str]:
        """The ids of the sources that may wake it: those its last up/power armed, then those HA switched off."""
        allowed = (self.data.power or {}).get("wake_allowed")
        if not isinstance(allowed, list):
            return []
        named = [name for name in allowed if isinstance(name, str) and WAKE_ID.fullmatch(name)]
        return [*named, *(name for name in self.data.wake_off if name not in named)]

    async def async_set_wake(self, source: str, allowed: bool) -> None:  # @req HA-89
        """Switch one wake source on or off: the retained, stamped wake_off list, applied at the panel's next wake."""
        off = [name for name in self.data.wake_off if name != source] + ([] if allowed else [source])
        payload = {"wake_off": off, **self.clock.tick().wire()}
        await self.async_send(DN_POWER, json.dumps(payload), retain=True)
        self._update(wake_off=off)
        await self._async_save()

    @property
    def sleeping(self) -> bool:
        return self._status == SLEEPING

    @callback
    def _wake(self, _now: Any = None) -> None:
        """The panel is awake, or its quiet period ended: what was held for it goes out, its rev last."""
        if self._release_unsub:
            self._release_unsub()
            self._release_unsub = None
        self.hass.async_create_task(self._logged(self._async_release()), eager_start=True)

    async def _async_release(self) -> None:  # @req HA-88
        held, self._held = self._held, {}
        try:
            for leaf, payload in held.items():
                await self.transport.async_publish(self.topic(leaf), payload, retain=True, qos=1)
            await self._async_send_rev()
        except HomeAssistantError:
            self._held = {**held, **self._held}  # the next quiet period or wake tries again
            raise

    async def _async_send_rev(self) -> None:  # @req HA-88
        """Publish dn/lumilang/rev after the doc and state it names, once a sleeper could read it and the pair
        changed."""
        if not self._sleeper or self.lent:
            return
        digests = (digest(self.sent.get(DN_DOC, "")), digest(self.sent.get(DN_STATE, "")))
        if self._held or digests == self._rev_sent:
            return
        self._rev += 1
        payload = json.dumps({"r": self._rev, "doc": digests[0], "state": digests[1]}, separators=(",", ":"))
        await self.transport.async_publish(self.topic(DN_REV), payload, retain=True, qos=1)
        self._rev_sent = digests

    @callback
    def _on_health(self, payload: str, _retained: bool) -> None:
        if (health := read_message(payload)) is None and payload:
            return
        self._has_health = self._has_health or isinstance(health, dict)
        changes: dict[str, Any] = {"health": health}
        if isinstance(health, dict) and isinstance(health.get("brightness"), int | float):
            changes["brightness"] = int(health["brightness"])
        self._update(**changes)
        up_ms = health.get("up_ms") if isinstance(health, dict) else None
        if not _retained and isinstance(up_ms, int | float):  # a retained one is as old as the panel left it
            started = time.monotonic() - up_ms / 1000
            if self._short_of and started > self._short_of[1] + RESTART_SLACK:
                self._refusal_over()
            if self._slow_since is not None and started > self._slow_since + RESTART_SLACK:
                self._slow(None)
            # What is free now, not the least since the start: a secure connection takes that much for a moment.
            if self._small() and health["heap"] < LITTLE_HEAP:
                self._slow("little memory free")
        if self._loaded and firmware.image_of(self.data) != self._managed_for:
            self.hass.async_create_task(self._async_send_managed(), eager_start=True)

    def _small(self) -> bool:
        """Whether the panel's chip has only its own memory, by what it says is free; False before it said so."""
        heap = (self.data.health or {}).get("heap")
        return isinstance(heap, int) and heap < NO_PSRAM

    @callback
    def _slow(self, why: str | None) -> None:  # @req HA-303
        """The cameras' pictures come seldom, for `why`, until the panel starts again (None)."""
        if why and self._slow_since is not None:
            return
        if why:
            _LOGGER.info("%s: its camera pictures come every few seconds until it restarts: %s", self.panel_id, why)
        self._slow_since = time.monotonic() if why else None
        if self._bindings:
            self._bindings.async_slow(self.slow_pictures)
        if self.preview is not None:
            self.preview.pace()

    @property
    def slow_pictures(self) -> bool:
        """Whether the glass bears a camera's picture only every few seconds: e-paper, or short of memory (HA-303)."""
        return self.display.paper or self._slow_since is not None

    async def _async_send_managed(self) -> None:
        """The retained word that HA manages this panel's firmware, so it asks no store (firmware.py, OTA-24).

        Only where Home Assistant's own broker holds it, so removing the panel clears it, and only while the bundle
        carries an image for the panel's chip signed with the panel's key: its health names the key, so nothing is
        said before the first one."""
        if self.data.health is None or self.preview is not None:  # a preview holds what is sent: the next health asks
            return
        self._managed_for = firmware.image_of(self.data)
        if self.config_entry.data.get(CONF_TRANSPORT) in (TRANSPORT_FLEET, TRANSPORT_VIRTUAL):
            return
        bundle = await firmware.async_bundle(self.hass)
        word = firmware.MANAGED if bundle.version_for(self.data) else ""
        try:
            await self.async_send(DN_UPDATE, word, retain=True)  # sent again when the broker missed or lost it
        except HomeAssistantError as err:
            _LOGGER.warning("%s: firmware word not sent: %s", self.panel_id, err)

    @callback
    def _on_control(self, payload: str, retained: bool) -> None:
        self.asks.control_line(payload, retained)
        self.replies.heard(payload, retained)

    @callback
    def _on_update_step(self, payload: str, retained: bool) -> None:
        if self.update_steps is not None and not retained:
            self.update_steps(payload)

    @callback
    def _on_env(self, payload: str, _retained: bool) -> None:
        if (env := read_message(payload)) is not None:
            self._update(env=env)

    @callback
    def _on_outputs(self, payload: str, _retained: bool) -> None:
        outputs = (read_message(payload) or {}).get("out")
        if isinstance(outputs, dict):
            # the name becomes a topic Home Assistant publishes to
            named = {n: o for n, o in outputs.items() if isinstance(o, dict) and LEVEL.fullmatch(n)}
            self._update(outputs=named)

    async def async_command_output(self, name: str, command: dict[str, Any]) -> None:
        """Ask one output for a state; the panel's next up/out says what it did, and the command is not retained."""
        await self.async_send(f"{DN_OUT}/{name}", json.dumps(command), retain=False)

    @callback
    def _on_brightness(self, payload: str, _retained: bool) -> None:
        with contextlib.suppress(ValueError):
            self._update(brightness=max(0, min(100, int(float(payload)))))

    @callback
    def _on_theme(self, payload: str, retained: bool) -> None:
        """The panel's answer to the theme: what it walked for contrast (a repair), and what it refused."""
        if self._theme_stale:
            self._theme_stale = False
            if retained:
                return  # other firmware since it answered: this is the old answer the broker kept
        if (answer := read_message(payload) if payload else {}) is None:
            return
        first = self.data.theme is None
        tokens = self.theme_tokens
        kept = self.data.theme
        self._update(theme=answer)
        if answer != kept and self.screen is not None:
            self.hass.async_create_task(self._async_save())  # kept for the next start (#128)
        if self.theme_tokens != tokens:  # it named its own contract: what it is sent keeps to it
            self.hass.async_create_task(self._async_send_theme(), eager_start=True)
        walked = answer.get("walked") if isinstance(answer.get("walked"), dict) else {}
        walked = {token: pair for token, pair in walked.items() if repairs.noticeable(pair)}
        if walked and self._colours_chosen():
            repairs.async_theme_walked(self.hass, self.config_entry.entry_id, self.config_entry.title, walked)
        else:
            ir.async_delete_issue(self.hass, DOMAIN, f"{repairs.THEME_WALKED}.{self.config_entry.entry_id}")
        if answer.get("refused") or answer.get("error"):
            _LOGGER.warning("%s did not take the theme: %s", self.panel_id, answer.get("refused") or answer["error"])
        if first and looks.baked(self.look):
            self._recompile()  # it takes the message: tokens instead of hex from now on

    def _colours_chosen(self) -> bool:
        """Whether someone picked the colours a panel walked: a seed, a custom theme, or a Home Assistant theme set as
        its default; Home Assistant's built-in colours are nobody's choice, so their walk is no repair (A6)."""
        look = self.look
        if look == "ha":
            chosen = (self.hass.data.get(key) for key in (DATA_DEFAULT_THEME, DATA_DEFAULT_DARK_THEME))
            return any(name not in (None, "default") for name in chosen)
        return look not in looks.HA_LOOKS

    @property
    def look(self) -> str:
        """The look on the glass."""
        return self._look_of((self.screen or {}).get("spec"))

    def _look_of(self, spec: dict[str, Any] | None) -> str:
        """A spec's look: its own, else the options'."""
        return (spec or {}).get("theme") or self.config_entry.options.get(CONF_THEME) or looks.DEFAULT_THEME

    @property
    def style(self) -> str:
        """How the glass draws its tiles: Standard, Material or Glass (styles.py)."""
        return self._style_of((self.screen or {}).get("spec"))

    def _style_of(self, spec: dict[str, Any] | None) -> str:
        """A spec's style: its own, else the options'."""
        return (spec or {}).get("look") or self.config_entry.options.get(CONF_LOOK) or styles.STANDARD

    def theme_message(self, look: str, style: str = styles.STANDARD) -> dict[str, Any] | None:
        """What `dn/lumilang/theme` carries for `look`; worn in `style`, the look's colours derived in its direction
        once
        the editor has (themes.py `styled`), the look's own until then."""
        styled = self._styled(look, style)
        msg = styled["message"] if styled else self._own_message(look)
        return looks.for_panel(msg, self.theme_tokens)

    def _own_message(self, look: str) -> dict[str, Any] | None:
        data = self.hass.data
        ha = looks.frontend(
            data.get(DATA_THEMES) or {}, data.get(DATA_DEFAULT_THEME), data.get(DATA_DEFAULT_DARK_THEME)
        )
        custom = self.hass.data.get(THEMES)
        return looks.look_message(look, self.config_entry.options.get(CONF_SEED), ha, custom and custom.message)

    def _styled(self, look: str, style: str) -> dict[str, Any] | None:
        """`look`'s colours in `style`'s direction (themes.styled), once the editor has derived them."""
        store = self.hass.data.get(THEMES)
        if store is None or style == styles.STANDARD:
            return None
        own = None if looks.custom_id(look) is not None or look == "panel" else self._own_message(look)
        return styled_colours(store, look, style, own, panel_mode=self._panel_mode())

    def _panel_mode(self) -> str:
        """The panel's own theme's mode, as it answered (`hearth-dark`), else dark."""
        name = str((self.data.theme or {}).get("theme") or "")
        return next((m for m in looks.MODES if name.endswith(f"-{m}")), "dark")

    def theme_mode(self, look: str, style: str = styles.STANDARD) -> str:
        """Light or dark (or night) as `look` is worn in `style`: what a Glass page's cards are drawn for."""
        msg = self.theme_message(look, style)
        return (msg or {}).get("mode") or self._panel_mode()

    @property
    def theme_sent(self) -> str | None:
        """The retained `dn/lumilang/theme` payload last sent; None: none yet."""
        return self._theme_sent

    def theme_payload(self, look: str, style: str = styles.STANDARD) -> str:
        """The `dn/lumilang/theme` payload for `look` in `style`: "" for the panel's own theme."""
        msg = self.theme_message(look, style)
        return json.dumps(msg, separators=(",", ":")) if msg else ""

    @property
    def theme_tokens(self) -> tuple[str, ...]:
        """The colour tokens this panel defines: its own contract when it names one, else lumilang-theme's."""
        return looks.panel_tokens(self.data.announce, self.data.theme)

    def _theme_colours(self, look: str, style: str = styles.STANDARD) -> dict[str, Any] | None:
        """What a document carries as hex for a panel that takes no theme message: a custom theme's colours as the
        panel shows them (at night its own night colours), a look's derived ones, else the look's message."""
        if styled := self._styled(look, style):
            return {**styled["message"], "colors": styled["shown"]}
        custom = self.hass.data.get(THEMES)
        if custom is not None and (theme_id := looks.custom_id(look)) is not None:
            return custom.shown(theme_id)
        return self.theme_message(look)

    def colours_payload(self, screen: dict[str, Any]) -> str:
        """The `dn/lumilang/theme` payload `screen` is shown in: the colours a document was drawn in, where that is
        known, else its look's or the panel's own setting. An e-paper glass wears no colours it was drawn in."""
        if (worn := screen.get("colours")) and not self.display.paper:
            return json.dumps(looks.for_panel(worn, self.theme_tokens), separators=(",", ":"))
        spec = screen.get("spec")
        return self.theme_payload(self._look_of(spec), self._style_of(spec))

    async def _async_send_theme(self, screen: dict[str, Any] | None = None) -> None:
        """Publish the look's theme, retained, when it changed; an empty retain gives the panel its own. A Glass page
        whose mode changed with it is drawn again: its cards are a mode's (styles.py)."""
        shown = screen is None  # one on its way was compiled for its colours, and the one still up must not come back
        screen = (self.screen or {}) if screen is None else screen
        look, style = self._look_of(screen.get("spec")), self._style_of(screen.get("spec"))
        payload = self.colours_payload(screen)
        glass = shown and self._drawn_mode is not None and style == styles.GLASS
        if glass and self.theme_mode(look, style) != self._drawn_mode:
            self._recompile()
        if payload == self._theme_sent:
            return
        try:
            await self.async_send(DN_THEME, payload, retain=True)
        except HomeAssistantError as err:
            _LOGGER.warning("%s: theme not sent: %s", self.panel_id, err)
            return
        self._theme_sent = payload

    async def _zone(self) -> dict[str, str] | None:
        """HA's time zone as the panel takes it, `{"tz", "posix"}`; None: a transport with no clock, or no rule."""
        if not getattr(self.transport, "has_clock", True):
            return None
        tz = self.hass.config.time_zone
        posix = await self.hass.async_add_executor_job(timezone.posix_rule, tz)
        if posix is None:
            _LOGGER.warning("%s: time zone %s has no POSIX rule; the panel keeps its own", self.panel_id, tz)
            return None
        return {"tz": tz, "posix": posix}

    async def _async_send_time(self) -> None:
        """Publish HA's time zone, retained, when it changed: the panel's own clock converts in it (HA-40)."""
        if (zone := await self._zone()) is None:
            return
        payload = json.dumps(zone, separators=(",", ":"))
        if payload == self._time_sent:
            return
        try:
            # the glass's clock, not the screen: past the live-view mirror
            await self.transport.async_publish(self.topic(DN_TIME), payload, retain=True)
        except HomeAssistantError as err:
            _LOGGER.warning("%s: time zone not sent: %s", self.panel_id, err)
            return
        self._time_sent = payload

    async def _async_send_clock(self, *_args: Any) -> None:
        """Publish the zone with the time, not retained: a panel no time server answers sets its clock from it. Only on
        the panel coming online, HA starting it and hourly; a retained time is stale on the next connect (HA-40)."""
        if self.data.online is False or (zone := await self._zone()) is None:
            return
        payload = json.dumps({**zone, "utc": round(time.time(), 3)}, separators=(",", ":"))
        try:
            await self.transport.async_publish(self.topic(DN_TIME), payload, retain=False, qos=0)
        except HomeAssistantError as err:
            _LOGGER.debug("%s: time not sent: %s", self.panel_id, err)

    @callback
    def _on_core_config(self, _event: Event) -> None:
        self.hass.async_create_task(self._async_send_time(), eager_start=True)
        if self.hass.config.language != self._language:  # the glass speaks HA's language at once, not on a page turn
            self._language = self.hass.config.language
            self.hass.async_create_task(self._recompiler.async_call(), eager_start=True)

    @callback
    def _on_custom_themes(self, ids: set[str]) -> None:
        """A custom theme was saved, derived, reloaded or deleted: a panel wearing it gets it (a gone one, its own)."""
        if looks.custom_id(self.look) in ids or (
            self.style != styles.STANDARD and any(i.startswith(STYLED) for i in ids)
        ):
            self._custom_changed()

    @callback
    def _on_sun(self, event: Event[EventStateChangedData]) -> None:
        """Day or night: a panel wearing a light and dark theme follows HA's mode (themes.ha_mode), at sunrise and
        sunset only (the sun's elevation changes every few minutes)."""
        old, new = event.data["old_state"], event.data["new_state"]
        if old is not None and new is not None and old.state == new.state:
            return
        custom = self.hass.data.get(THEMES)
        if custom is not None and (theme_id := looks.custom_id(self.look)) and custom.paired(theme_id):
            self._custom_changed()

    @callback
    def _custom_changed(self) -> None:
        if self.data.theme is None:
            self._recompile()  # the colours are in the document
        self.hass.async_create_task(self._async_send_theme(), eager_start=True)

    @callback
    def _on_themes_updated(self, _event: Event) -> None:
        if self.data.theme is None and self.look in looks.HA_LOOKS:
            self._recompile()  # the colours are in the document
        self.hass.async_create_task(self._async_send_theme(), eager_start=True)

    @callback
    def _on_report(self, payload: str, _retained: bool) -> None:
        if (report := read_message(payload)) is None:
            return
        if report.get("id") == asking.DOC_ID:  # a question's, which no entity shows
            if _retained and not self.asks.up:  # Home Assistant restarted meanwhile and knows it no more
                self._question_left = True
                if self._loaded:
                    self.hass.async_create_task(self._logged(self.async_restore_glass()), eager_start=True)
            return
        # It may quote a picture's link; an entity, a repair and the log show it (HA-82).
        report = {k: v if k == "id" else pictures.blanked(v) for k, v in report.items()}
        if report.get("t") == "opened":  # a screen of the panel's own it had refused before
            if self._short_of and self._short_of[0] == report.get("what"):
                self._refusal_over()
            return
        if not repairs.own_screen(report):
            self._document_report = report
        changes: dict[str, Any] = {"report": report}
        if report.get("t") == "built":
            changes["screen"] = report.get("id")
            self._short_of = None
            ir.async_delete_issue(self.hass, DOMAIN, f"{repairs.SCREEN_REFUSED}.{self.config_entry.entry_id}")
        elif report.get("t") == "refused":
            _LOGGER.warning("%s refused a %s: %s", self.panel_id, report.get("what"), report.get("why"))
            short = report.get("why") == "no_memory"
            self._short_of = (str(report.get("what")), time.monotonic()) if short else None
            if (short or report.get("why") == "no_room") and not _retained and self._small():
                self._slow("no room for a picture" if report.get("what") == "image" else "no memory")
            repairs.async_screen_refused(self.hass, self.config_entry.entry_id, self.config_entry.title, report)
        self._update(**changes)
        self._answer_waiters(report)

    @callback
    def _refusal_over(self) -> None:  # @req HA-302
        """What the panel had no memory for opened, or the panel restarted: the repair goes, and the last render is
        again that of what Home Assistant sent."""
        self._short_of = None
        ir.async_delete_issue(self.hass, DOMAIN, f"{repairs.SCREEN_REFUSED}.{self.config_entry.entry_id}")
        if self.data.report and repairs.own_screen(self.data.report):
            self._update(report=self._document_report)

    @callback
    def _answer_waiters(self, report: dict[str, Any]) -> None:
        """A report answers only the waited show of its own document (#129): a built one by its id, a refused one by
        its id or, as the firmware's names none, the oldest document still waiting (the panel takes them in order).
        Waiters sent before the answered one were replaced on the glass before they were built: they are told so."""
        kind = report.get("t")
        if kind not in ("built", "refused") or (kind == "refused" and report.get("what", "doc") != "doc"):
            return
        waiters, doc_id = self._report_waiters, report.get("id")
        if doc_id is None:
            if kind == "built" or not waiters:
                return
            hit, doc_id = 0, waiters[0][0]
        else:
            hit = max((n for n, (i, _) in enumerate(waiters) if i == doc_id), default=None)
            if hit is None:
                return  # not a document HA waits for (another server's, or one long answered)
        done, self._report_waiters = waiters[: hit + 1], waiters[hit + 1 :]
        for i, fut in done:
            if not fut.done():
                replaced = {"t": "replaced", "id": i, "why": f"{doc_id} went to the panel before {i} was built"}
                fut.set_result(report if i == doc_id else replaced)

    @callback
    def declare(self, doc: dict[str, Any]) -> None:
        """`doc` went on the glass besides `async_show` (an alert's layer over the screen): its verbs are answered."""
        self._verbs = declared_verbs(doc)

    def _on_emit(self, payload: str, retained: bool) -> None:
        if retained:  # one the broker kept is no tap of a person now
            return
        self.last_tap = time.monotonic()
        if self.preview is not None:  # the glass shows the editor's preview: its taps run nothing here
            self.preview.tapped(payload)
            return
        emit = read_message(payload)
        if emit is None or not isinstance(emit.get("v"), str):
            return
        if self.asks.up:  # a question is on the glass: its own keys are heard, and nothing else runs (HA-103)
            self.asks.heard(emit)
            return
        if emit.get("doc") == asking.DOC_ID:  # one that is over, or that a restart forgot: it runs nothing and goes
            self.hass.async_create_task(self._logged(self.async_restore_glass()), eager_start=True)
            return
        if emit["v"] in self.idle and self.screen and emit.get("doc") == self.screen["document"].get("id"):
            self.config_entry.async_create_background_task(
                self.hass, self._logged(self.asks.async_notice("not_connected")), "lumilang notice"
            )
        if emit["v"].startswith(SYSTEM_PREFIX):
            self.system_verbs_dropped += 1
            _LOGGER.warning(
                "%s emitted %s, a panel system verb Home Assistant does not implement: nothing runs (%d dropped)",
                self.panel_id,
                emit["v"],
                self.system_verbs_dropped,
            )
            return
        known = (*PAGE_VERBS, *self._controls)
        if self._verbs is not None and emit["v"] not in self._verbs and emit["v"] not in known:
            # HA-26: a panel acts only through its screen's verbs, so a spoofed or rooted one reaches nothing else.
            _LOGGER.warning("%s emitted %s, a verb its screen does not declare: nothing runs", self.panel_id, emit["v"])
            return
        # It would go to the event bus, an entity and any action (HA-82).
        if pictures.is_link(json.dumps(emit.get("value"))):
            emit["value"] = ""
        stamp = stamps.read(emit)
        self.clock.see(stamp)
        data = {"device_id": self.device_id, "panel_id": self.panel_id, "verb": emit["v"], "doc": emit.get("doc")}
        tiles = (self.screen or {}).get("tiles") or {}
        if entity_id := tiles.get(emit["v"].split(".", 1)[0]):
            data["entity_id"] = entity_id
        script = self._actions.get(emit["v"])
        for k in ("value", "from", "dropped"):
            if k in emit:
                data[k] = emit[k]
        if script is not None and sends_code(script.sequence):  # the event and the entity's state reach the database
            data.pop("value", None)
        if self._unconfirmed_tap(emit["v"]):
            self.hass.bus.async_fire(EVENT_ASSISTANT_EMIT, data)
        else:
            self.hass.bus.async_fire(EVENT_EMIT, data)
            for listener in list(self._emit_listeners):
                listener(data)
        if emit["v"] in PAGE_VERBS and self.screen and self.screen.get("spec"):
            step = 1 if emit["v"] == "page.next" else -1
            page = (self.screen["page"] + step) % self.screen["pages"]
            if emit.get("from") == PAGE_KEY and isinstance(emit.get("value"), int | float):
                if self.table.admit(PAGE_KEY, stamp):  # an older stamp is a late echo or a reorder: dropped
                    self._turned(int(emit["value"]))  # the panel turned it itself: noted, nothing is sent back
            elif not self.screen.get("local") and emit["v"] != "page.show":  # a page a document: HA sends the next
                self.hass.async_create_task(self.async_try_show_spec(self.screen["spec"], page), eager_start=True)
            # Else the panel turned its page itself and did not say to which: nothing HA does may turn it again.
            return
        if script is not None:
            if setpoints.is_setpoint(
                emit["v"], emit.get("value")
            ):  # a run of + and - taps: the first at once, then the last
                self.setpoints.hold(emit["v"], functools.partial(self._start_emit, emit, script, data))
            else:
                self._start_emit(emit, script, data)
        elif name := self._controls.get(emit["v"]):
            control = controls.Control(self.asks.hass, name, self._agreed[name], self._shapes.get(emit["v"]))
            variables = {"verb": emit["v"], "value": emit.get("value")}
            self.hass.async_create_task(self._run(control, variables, Context(), None), eager_start=True)

    def _start_emit(self, emit: dict[str, Any], script: Script, data: dict[str, Any]) -> asyncio.Task[None] | None:
        """Run the script a tap names, once it is allowed to; the task, or None when nothing runs."""
        agreed = self._runs[emit["v"]] if self._runs is not None else []
        if any(controls.identity(self.hass, it["entity_id"]) != it for it in agreed):
            _LOGGER.warning("%s: %s: not the device this screen was kept with", self.panel_id, emit["v"])
            return
        variables = {
            "verb": emit["v"],
            "value": emit.get("value"),
            "from": emit.get("from"),
            "doc": emit.get("doc"),
            "panel_id": self.panel_id,
            "device_id": self.device_id,
            "state": dict(self._state),
        }
        context = Context()
        tid, _, leaf = emit["v"].partition(".")
        values = self._bindings.values if self._bindings else {}
        # A release or a setpoint (#126): a value other than the entity's is a request, and may fail.
        value = leaf not in WAITED and asks_change(emit.get("value"), values.get(emit.get("from") or emit["v"]))
        waits = (
            (leaf in WAITED or value or data.get("entity_id", "").startswith("script."))  # a script's control runs it
            and "entity_id" in data
            and emit.get("from") != f"{tid}.sheet"  # the tap only opened its sheet (a lock's confirm): no call
            and busy_key(tid) in self._state
            and WHILE_CAP in self.display.caps
        )
        if waits and data["entity_id"].startswith("lock.") and self._waits.pending(tid):
            self._queue(self._tile_state(tid), True)  # a lock still moving takes no second tap, as in HA's own
            return
        if waits:
            self._waits.start(tid, data["entity_id"], context, value)
            self._lead_until = self.hass.loop.time() + LEAD_FOR
        return self.hass.async_create_task(
            self._run(script, variables, context, tid if waits else None), eager_start=True
        )

    async def _run(
        self, script: Script | controls.Control, variables: dict[str, Any], context: Context, waiting: str | None
    ) -> None:
        shown = self.screen  # a script's run may outlast it
        try:
            await script.async_run(variables, context)
        except asking.Unconfirmed:  # Home Assistant asked, and nobody said yes
            _LOGGER.info("%s: %s runs nothing: it was not confirmed on the panel", self.panel_id, variables["verb"])
        except Exception as err:  # a script's own failure, whatever it is, is the tap's
            _LOGGER.warning("%s: %s failed: %s", self.panel_id, variables["verb"], pictures.blanked(str(err)))
            if waiting and self.screen is shown:
                self._waits.fail(waiting)
        else:
            if waiting and self.screen is shown:
                self._waits.settled(waiting)
        finally:
            self.asks.forget(context)

    @callback
    def async_pause_wait(self, context_id: str) -> Callable[[], None]:
        """A tap waits for its question now, not for its entity; the result starts the entity's wait again."""
        return self._waits.pause(context_id)

    def _tile_state(self, tid: str) -> dict[str, Any]:
        """`tid`'s bound keys as their entities have them now: what a tap flipped ahead of the answer goes back."""
        values = self._bindings.values if self._bindings else {}
        return {k: v for k, v in values.items() if k.startswith(f"{tid}.")}

    @callback
    def async_add_emit_listener(self, listener: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        self._emit_listeners.append(listener)
        return lambda: self._emit_listeners.remove(listener)

    # --- what HA sends -------------------------------------------------------

    @callback
    def design_too_large(self, payload: str) -> bool:  # @req HA-190
        """The design is more than this panel's link carries at once: said in a repair, with its size and the limit, and
        not sent. Only a transport with a limit (the local broker's queue) refuses; others carry what is sent."""
        limit = getattr(self.transport, "max_message", None)
        size = len(payload.encode())
        if limit is None or size <= limit:
            return False
        _LOGGER.warning(
            "%s: a design of %s B is over the %s B this panel's link carries: not sent", self.panel_id, size, limit
        )
        repairs.async_design_too_large(self.hass, self.config_entry.entry_id, self.config_entry.title, size, limit)
        return True

    async def async_send(self, leaf: str, payload: str, retain: bool = False, qos: int = 1) -> None:
        """Publish under the panel's topic, kept for a live view the broker won't serve (virtual.py's mirror)."""
        if retain:
            self._unsent.pop(leaf, None)  # a newer payload: what failed before is not sent again
        if leaf == DN_DOC:
            if self.design_too_large(payload):  # HA-190: no queue holds it, and a retained copy would repeat
                return
            repairs.async_design_fits(self.hass, self.config_entry.entry_id)  # one that goes out ends the repair
        # An editor's preview or a question holds the glass: what is saved meanwhile goes out when it ends.
        if self.preview is None and not (self.asks.up and leaf in _GLASS):
            if self.sleeping and retain and leaf in (DN_DOC, DN_STATE):
                self._held[leaf] = payload  # a sleeper reads the broker's copy when it wakes: keep only the newest
                if self._release_unsub:
                    self._release_unsub()
                self._release_unsub = async_call_later(self.hass, SLEEPER_QUIET, self._wake)
            else:
                try:
                    await self.transport.async_publish(self.topic(leaf), payload, retain=retain, qos=qos)
                except HomeAssistantError:
                    if retain:
                        self._unsent[leaf] = payload
                    raise
        if leaf == DN_DOC and retain:
            self._broker_doc = None  # ours until the broker's echo says otherwise
        if retain and payload:
            self.sent[leaf] = payload
        elif retain:
            self.sent.pop(leaf, None)
        for listener in list(self._sent_listeners):
            listener(leaf, payload, retain)

    @callback
    def async_add_sent_listener(self, listener: Callable[[str, str, bool], None]) -> Callable[[], None]:
        self._sent_listeners.append(listener)
        return lambda: self._sent_listeners.remove(listener)

    @property
    def holds_own(self) -> bool:
        """Whether the broker holds, as far as heard, the document Home Assistant sent and nobody else's."""
        if DN_DOC not in self.sent and self._sent_doc is None:
            return False
        if self._broker_doc is None:
            return True
        return self._broker_doc[1] in (digest(self.sent.get(DN_DOC, "")), self._sent_doc)

    @property
    def lent(self) -> bool:
        """The glass shows something besides the panel's own screen: an editor's preview, or a question (HA-103)."""
        return self.preview is not None or self.asks.up

    async def async_restore_glass(self) -> None:
        """The saved screen again, exactly: its theme, state and document, or nothing when it has none."""
        if self._theme_sent is not None:
            await self.async_send(DN_THEME, self._theme_sent, retain=True)
        if self.screen is None and self.overlay is None:
            await self.async_send(DN_DOC, "", retain=True)
            await self._async_send_rev()
            return
        await self.async_reglass()

    async def async_resend(self) -> None:
        """Send the panel its screen again; one that has none gets its room's (Displays' "Send its screen now")."""
        if self.screen is None:
            await self.async_show_spec({"area": AREA_THIS}, 0)
            return
        await self.async_reglass()
        screen_wake.async_shown(self.hass, self)  # sent by somebody (HA-283)

    async def async_reglass(self) -> None:
        """The glass as HA has it now, state first (the panel builds the document with the alert already up): the
        screen, with the alert's layer while one is up; with no screen, the alert on a bare document, or nothing."""
        if self.screen is None:
            if self.overlay is None:
                self._layered = False
                await self.async_send(DN_DOC, "", retain=True)
                await self.async_send(DN_STATE, "", retain=True)
                await self._async_send_rev()
                await self._async_save()
                return
            doc = self.overlay.glass(None)
            self._state = dict(self.overlay.state)
        else:
            doc = self._glass(self.screen["document"])
            self._state.update(self._overlay_state())
        self._verbs = declared_verbs(doc)
        await self.async_send(DN_STATE, self._state_json(), retain=True)
        self._screen_sent = await self.async_doc_payload(doc)
        await self.async_send(DN_DOC, self._screen_sent, retain=True)
        await self._async_send_rev()
        self._layered = doc is not (self.screen or {}).get("document")
        await self._async_save()

    def _glass(self, doc: dict[str, Any]) -> dict[str, Any]:
        """`doc` as the glass gets it: with the alert's layer while one is up. A screen with no room for it ends the
        alert (it says so), and goes up as it is."""
        if self.overlay is None:
            return doc
        try:
            return self.overlay.glass(doc)
        except (SpecError, LumiLangError):
            overlay, self.overlay = self.overlay, None
            overlay.dropped()
            return doc

    def _overlay_state(self, resent: bool = False) -> dict[str, Any]:
        """The alert's keys while one is up; a layer left on the glass from one gone (and not `resent` over) stays
        hidden."""
        if self.overlay is not None:
            return dict(self.overlay.state)
        return {ALERT_LAYER: 0} if self._layered and not resent else {}

    async def async_set_glass_state(self, patch: dict[str, Any]) -> None:
        """Keys of the glass's own (an alert's), with or without a screen of HA's under them."""
        await self._publish_patch(patch)

    async def async_keep_alert(self, kept: dict[str, Any] | None) -> None:
        """The alert up, kept in the store for a restart (alerts.async_resume); None: none is up."""
        self.alert_kept = kept
        await self._async_save()

    async def async_refused_firmware(self, version: str) -> None:
        """The panel ran a newer build than `version`: it is not offered again, over a restart too."""
        self.firmware_refused = version
        await self._async_save()

    async def _async_send_screen_again(self) -> None:
        """The screen's document again, as the optimiser makes it now (its switch or the panel's classes changed),
        when that differs and the glass shows it rather than an alert's or a preview's."""
        if not self.screen or self.lent or self.sent.get(DN_DOC) != self._screen_sent:
            return
        if self._foreign_to(self.screen["document"].get("id")):
            return
        payload = await self.async_doc_payload(self._glass(self.screen["document"]))
        if payload != self._screen_sent:
            self._screen_sent = payload
            await self.async_send(DN_DOC, payload, retain=True)
            await self._async_send_rev()

    @property
    def size_classes(self) -> frozenset[str] | None:
        """The size classes the panel says it lays documents out in (its announce's display, display-fleet DEV-25),
        never the options' glass: the board pass applies exactly the `when` patches the panel would. None: unsaid."""
        shown = self.data.announce.get("display")
        return lumilangopt.size_classes(shown.get("classes")) if isinstance(shown, dict) else None

    async def async_doc_payload(self, doc: dict[str, Any]) -> str:
        """`doc` as it goes to the panel: through the document optimiser unless the options turn it off, and through
        its board pass when the panel says its size classes. HA keeps `doc` itself (the editor's, the mirror's, the
        diagnostics'); the panel draws this one identically."""
        text = json.dumps(doc, separators=(",", ":"))
        if not self._optimise:
            self.optimised = {"enabled": False, "bytes": len(text)}
            return text
        classes = self.size_classes
        if self._opt_last and self._opt_last[:2] == (text, classes):
            return self._opt_last[2]
        try:
            if len(text) < OPTIMISE_INLINE:
                out, report = lumilangopt.optimise(doc, lumilangopt.PASSES, classes)
            else:
                out, report = await self.hass.async_add_executor_job(
                    lumilangopt.optimise, doc, lumilangopt.PASSES, classes
                )
        except Exception:
            _LOGGER.exception("%s: the document optimiser failed; the document goes as written", self.panel_id)
            return text
        sent = lumilangopt.compact(out)
        self._opt_last = (text, classes, sent)
        self.optimised = {
            "enabled": True,
            "classes": sorted(classes) if classes is not None else None,
            "bytes_in": len(text),
            "bytes_out": len(sent),
            "bytes_saved": len(text) - len(sent),
            "passes": {k: v for k, v in report["passes"].items() if v},
        }
        return sent

    async def async_show_spec(
        self,
        spec: dict[str, Any],
        page: int = 0,
        wait: bool = False,
        previous: dict[str, Any] | None = None,
        file: str | None = None,
        design: str | None = None,
        design_page: int | None = None,
        automatic: bool = False,
        refresh: bool = False,
        unconfirmed: bool = False,
    ) -> dict[str, Any] | None:
        """Compile a screen spec for this panel's glass and show one of its pages (`file`/`design`: what it is).

        `page` is a compiled screen, a swipe's step; `design_page`, a page of the spec, shown from its first."""
        screen = await self.async_compile_spec(spec, page, design_page)
        now = self.screen or {}
        again = (now.get("source") or now.get("document")) == screen["document"] and screen["page"] == now.get("page")
        if again and screen.get("local") and PAGE_KEY in self._state:
            # The same pages again (a recompile): the page key as HA last sent it, so the panel keeps its own.
            screen["state"] = {**screen["state"], PAGE_KEY: self._state[PAGE_KEY]}
        extra = {"spec": spec, "page": screen["page"], "pages": screen["pages"], "tiles": screen["tiles"]}
        extra["starts"] = screen["starts"]
        extra["page_names"] = screen["page_names"]
        if unconfirmed:
            extra["unconfirmed"] = True  # an assistant's: every re-show of it passes this on (HA-147)
        if "local" in screen:
            extra["local"] = screen["local"]
        if why := screen.get("why"):
            extra["why"] = why  # in the diagnostics: the pages are sent one at a time, and why
            _LOGGER.info("%s: HA sends each of %d pages as it is turned to: %s", self.panel_id, screen["pages"], why)
        report = await self.async_show(
            screen["document"],
            screen["bindings"],
            screen["state"],
            screen["actions"],
            wait=wait,
            previous=previous,
            extra={**extra, "design": design} if design else extra,
            file=file,
            automatic=automatic,
            refresh=refresh,
        )
        if screen.get("rotate") and (self.screen or {}).get("spec") is spec:
            self._rotate_unsub = async_call_later(self.hass, screen["rotate"], self._rotate)
        return report

    @callback
    def _rotate(self, _now: Any) -> None:
        self._rotate_unsub = None
        if self.screen and self.screen.get("spec"):
            page = (self.screen["page"] + 1) % self.screen["pages"]
            if self.screen.get("local"):
                self.hass.async_create_task(self._async_turn(page), eager_start=True)
                self._rotate_unsub = async_call_later(self.hass, ROTATE_S, self._rotate)
                return
            self.hass.async_create_task(self.async_try_show_spec(self.screen["spec"], page), eager_start=True)

    @callback
    def _turned(self, page: int) -> None:
        """The panel shows `page` of a document holding every page."""
        if self.screen is None or not 0 <= page < self.screen["pages"]:
            return
        self.screen["page"] = page
        if self.stamped:
            self._state[PAGE_KEY] = page  # silently: a panel that reconnects asks the retained state for it
            self._revision += 1  # so the next patch's state is read whole, and carries it
        self.hass.async_create_task(self._async_save())
        self.async_update_listeners()

    async def _async_turn(self, page: int) -> None:
        """HA turns a document of every page to `page`: the page key with a fraction no earlier push had, so the
        panel takes it over whatever a tap wrote locally (SHOWN floors it). The document stays."""
        self._turned(page)
        if self.stamped:
            stamp = self.clock.tick()
            self.table.note(PAGE_KEY, stamp)
            await self._publish_patch({PAGE_KEY: page}, stamp)
        else:
            await self._publish_patch({PAGE_KEY: pushed(page, self._state.get(PAGE_KEY))})

    async def async_compile_spec(
        self, spec: dict[str, Any], page: int = 0, design_page: int | None = None
    ) -> dict[str, Any]:
        """One page of a spec as compile_spec makes it for this panel's glass, room and look."""
        texts = await async_texts(self.hass)
        full = expand(self.hass, spec, self.device_id, texts)
        ctx = await async_context(self.hass, full, texts)
        look, style = self._look_of(spec), self._style_of(spec)
        colours = self._theme_colours(look, style) if self.data.theme is None else None
        mode = self.theme_mode(look, style)
        screen = compile_spec(full, self.display, ctx, look, page, colours, design_page, style, mode)
        self._drawn_mode = mode
        return await picture_sources.async_held_screen(self.hass, spec, screen)

    async def _async_restore(
        self, screen: dict[str, Any], previous: Any = None, wait: bool = False, automatic: bool = False
    ) -> dict[str, Any] | None:
        """Show a stored screen again: its file as it is now, else (gone or broken) its spec or document; {} clears.
        One that can't be written out now goes as it was written out then; an assistant's that is refused clears."""
        shown = self.screen
        try:
            try:
                return await self._async_show_stored(screen, previous, wait, automatic)
            except WriteOutError as err:
                if not screen.get("document") or needs_writing(screen["document"]):
                    raise
                _LOGGER.warning("%s: the screen is shown as it was last written out: %s", self.panel_id, err)
            rest = {k: v for k, v in screen.items() if k not in ("document", "bindings", "state", "actions", "file")}
            return await self._async_show_copy(screen, screen["document"], rest, previous, wait, automatic)
        except assistant_document.Refused:
            if self.screen is not shown:
                return None  # another screen came meanwhile
            await self.async_clear()
            file = screen.get("file")
            repairs.async_copy_stopped(self.hass, self.config_entry.entry_id, self.config_entry.title, file)
            return None

    async def _async_show_stored(
        self, screen: dict[str, Any], previous: Any, wait: bool, automatic: bool
    ) -> dict[str, Any] | None:
        file = screen.get("file")
        if file in self.hass.data[FILES].screens:
            return await self.async_show_file(file, wait=wait, previous=previous, automatic=automatic)
        if file in self.hass.data[FILES].outside:  # the panel itself still holds it: it goes there too
            await self.async_clear()
            return None
        if self.hass.data[DESIGNS].get(screen.get("design") or ""):
            return await self.async_show_design(screen["design"], screen.get("page", 0), wait, previous, automatic)
        if screen.get("spec"):
            return await self.async_show_spec(
                screen["spec"],
                screen.get("page", 0),
                wait=wait,
                previous=previous,
                file=file,
                automatic=automatic,
                unconfirmed=bool(screen.get("unconfirmed")),
            )
        if not screen.get("document"):
            await self.async_clear()
            return None
        return await self._async_show_copy(
            screen, screen.get("source") or screen["document"], {}, previous, wait, automatic
        )

    async def _async_show_copy(
        self,
        screen: dict[str, Any],
        document: dict[str, Any],
        extra: dict[str, Any],
        previous: Any,
        wait: bool,
        automatic: bool,
    ) -> dict[str, Any] | None:
        """Show `document`, a stored screen's own or the written-out one, with what is known of who made it."""
        file, bindings, actions = screen.get("file"), screen.get("bindings") or {}, screen.get("actions") or {}
        marks = {k: screen[k] for k in (*_KEPT_MARKS, "store") if k in screen}
        if "studio_version" in screen:  # a studio screen stored before its addresses were asked
            marks.setdefault("pictures", [])
        state = screen.get("state") or {}
        if file and "assistant" not in marks:  # stored before its origin was: an assistant's as likely as the person's
            own = {k: b for k, b in bindings.items() if not templated(b)}
            marks = {"assistant": True, "stopped": bool(actions) or len(own) < len(bindings)}
            bindings, actions = own, {}
        if file and "store" not in marks:  # stored by 0.3.0, a store design's samples among its values: not told apart
            state = {**state, **missing_inputs(screen["document"], state_keys(screen["document"]), bindings)}
        try:
            return await self.async_show(
                document,
                bindings,
                state,
                actions,
                wait=wait,
                previous=previous,
                extra={**extra, **marks},
                file=file,
                automatic=automatic,
            )
        except WriteOutError as err:
            if marks.get("assistant") and needs_writing(screen["document"]):  # the panel may hold it: not judged, off
                raise assistant_document.Refused(str(err)) from err
            raise

    async def async_mark_ai(self, before: dict[str, Any] | None) -> None:
        """An AI just replaced `before` (None: nothing was shown); it is what a revert puts back."""
        self.before_ai = dict(before or {})
        await self._async_save()
        self.async_update_listeners()

    async def async_revert_ai(self, wait: bool = False) -> dict[str, Any] | None:
        """Put back the screen the last AI change replaced."""
        if self.before_ai is None:
            raise messages.error("no_ai_change")
        report = await self._async_restore(self.before_ai, self.screen and self.screen["document"], wait)
        self.before_ai = None  # only now: a screen that no longer shows stays revertable
        await self._async_save()
        self.async_update_listeners()
        return report

    async def _async_save(self) -> None:
        data = self._save_data()
        await (self._store.async_save(data) if data else self._store.async_remove())

    @callback
    def _save_data(self) -> dict[str, Any]:  # @req HA-200
        """What the store holds for this panel; also what the delayed save takes when its time comes."""
        self._seen_kept = False
        data = {**(self.screen or {}), **({"before_ai": self.before_ai} if self.before_ai is not None else {})}
        if self.alert_kept is not None:
            data["alert"] = self.alert_kept
        if self.firmware_refused is not None:
            data["firmware_refused"] = self.firmware_refused
        if self._layered:
            data["layered"] = True
        if self.data.wake_off:
            data["wake_off"] = self.data.wake_off
        if self.data.battery and self.interval is not None:
            data["battery"] = self.data.battery
        if data:
            data["clock"] = self.clock.n
            if DN_DOC in self.sent:
                self._sent_doc = digest(self.sent[DN_DOC])
            if self._sent_doc:
                data["sent_doc"] = self._sent_doc
            if self.data.theme is not None:  # it takes the theme message: a restart compiles for tokens at once
                data["theme"], data["theme_fw"] = self.data.theme, self.data.announce.get("fw")
        if self.data.last_seen:
            data["last_seen"] = self.data.last_seen.isoformat()
        return data

    async def async_show_file(
        self, name: str, wait: bool = False, previous: Any = None, automatic: bool = False, refresh: bool = False
    ) -> dict[str, Any] | None:
        """Show a screen file (its last good version); it follows the file's saves from then on."""
        screen = self.hass.data[FILES].screens.get(name)
        if screen is None:
            raise SpecError(f"no valid screen file {name}; see Settings → Repairs")
        if screen.spec is not None:
            return await self.async_show_spec(
                screen.spec, wait=wait, previous=previous, file=name, automatic=automatic, refresh=refresh
            )
        side = screen.sidecar or {}
        inputs = (side.get("connect") or {}).get("inputs") or []
        return await self.async_show(
            screen.document,
            side.get("bindings"),
            {**(side.get("state") or {}), **unmapped_state(side, screen.document)},
            side.get("actions"),
            wait=wait,
            previous=previous,
            extra={
                "assistant": "claim" in side,
                **({"pictures": side.get("pictures", [])} if "store" in side or "connect" in side else {}),
                "store": "store" in side,
                "controls": (side.get("claim") or {}).get("controls"),
                "runs": (side.get("claim") or {}).get("runs"),
                "connect": (side.get("connect") or {}).get("controls"),
                "unbound": sorted(set(inputs) - set(side.get("bindings") or {})),
                **({"colours": worn} if (worn := drawn_for.colours(self.hass, screen)) else {}),
            },
            file=name,
            automatic=automatic,
            refresh=refresh,
        )

    @property
    def unconfirmed(self) -> str | None:
        """What a person confirms (HA-147): a digest of the unconfirmed screen that is up, so that a Keep meant for
        another one does nothing; None: nothing to confirm."""
        if not (screen := self.screen) or not screen.get("unconfirmed"):
            return None
        what = screen.get("spec") or [
            screen.get("source") or screen["document"],
            screen.get("actions"),
            screen.get("state"),
            screen.get("bindings"),
        ]
        return digest(json.dumps(what, sort_keys=True))

    async def async_confirm(self, seen: str) -> None:
        """The person keeps the screen they saw as their own. Only the admin's websocket command comes here: no
        service, entity, assistant tool or relay call does."""
        if seen != self.unconfirmed:
            raise messages.error("screen_changed")
        self.screen.pop("unconfirmed")
        await self._async_save()
        self.async_update_listeners()

    @property
    def _unconfirmed(self) -> bool:
        return bool(self.screen and self.screen.get("unconfirmed"))

    def _unconfirmed_tap(self, verb: str) -> bool:
        """Whether a tap comes from a screen an assistant or the website drew and the person has not confirmed
        (`unconfirmed`, HA-147): none of their automations hears it. The buttons of an alert or an identify that is up
        are Home Assistant's, unless that screen could be the one tapped: it names the verb or takes one from state."""
        from .identify import IDENTIFIES, VERB as IDENTIFY_VERB  # here: identify imports this module

        screen = self.screen or {}
        if not screen.get("unconfirmed"):
            return False
        identify = self.hass.data.get(IDENTIFIES, {}).get(self.panel_id)
        layered = self.overlay.verbs() if self.overlay is not None else set()
        if identify is not None and identify.up:
            layered.add(IDENTIFY_VERB)
        drawn = declared_verbs(screen["document"]) if verb in layered else None
        return drawn is None or verb in drawn

    @staticmethod
    def _connected(screen: dict[str, Any]) -> bool:
        """A screen connected to this home's devices, or a studio's whose buttons still wait."""
        return isinstance(screen.get("connect"), dict) or "studio_mapping" in screen

    def _starting(self) -> bool:
        return self.hass.state in (CoreState.not_running, CoreState.starting)

    def _gone(self, extra: dict[str, Any], bindings: list[Binding], texts: dict[str, str]) -> dict[str, str]:
        """For each key of a connected screen whose device has nothing to show: the line that names it (HA-11)."""
        if not self._connected(extra) or self._starting():
            return {}  # while HA starts, other integrations have not brought their entities yet
        out = {}
        for b in bindings:
            if not b.entity_id or b.as_type == "state":
                continue
            st = self.hass.states.get(b.entity_id)
            if st is None:
                out[b.key] = texts["not_found"]
                continue
            gone = (STATE_UNAVAILABLE,) if b.attribute else (STATE_UNAVAILABLE, STATE_UNKNOWN)
            if st.state in gone and st.state not in (b.mapping or {}):
                name = st.name.replace("{", "").replace("}", "")  # braces would read as a value of the screen
                out[b.key] = f"{name}: {texts[st.state]}"
        return out

    def _marked(
        self, doc: dict[str, Any], extra: dict[str, Any], acting: set[str], gone: dict[str, str]
    ) -> tuple[dict[str, Any], set[str]]:
        """A connected screen, or a studio's whose buttons still wait, with what does nothing dimmed, so that it shows
        (HA-144, HA-145); and the verbs of those controls. Any other screen as it is."""
        allowed = extra.get("connect")
        if not self._connected(extra):
            return doc, set()
        live = {*PAGE_VERBS, *acting}
        for verb, it in (allowed or {}).items():
            entity = ".".join(it["control"].split(".", 2)[:2])
            if self.hass.states.get(entity) is not None and controls.identity(self.hass, entity) == it["device"]:
                live.add(verb)
        return connect_hints.mark(doc, live, set(extra.get("unbound") or ()), gone)

    def _connect(self, allowed: Any, file: str | None) -> dict[str, Any]:
        """A connected screen's buttons the person allowed (R77): each verb runs its control, on the device it was
        allowed with; one whose device changed or went away runs nothing and is raised as a repair. Their shapes."""
        if not isinstance(allowed, dict):  # a screen never connected: an earlier one's stopped buttons are gone
            repairs.async_buttons_stopped(self.hass, self.config_entry.entry_id, self.config_entry.title, file, [])
            return {}
        shapes, stopped = {}, []
        for verb, it in allowed.items():
            name, device = it["control"], it["device"]
            entity = ".".join(name.split(".", 2)[:2])
            if self.hass.states.get(entity) is None or controls.identity(self.hass, entity) != device:
                stopped.append(verb)
                continue
            self._controls[verb], self._agreed = name, {**self._agreed, name: device}
            shapes[verb] = shape_of(it)
        repairs.async_buttons_stopped(self.hass, self.config_entry.entry_id, self.config_entry.title, file, stopped)
        return shapes

    async def async_show_weather(self, entity_id: str) -> None:
        """Show the e-paper weather screen (HA-67) bound to a weather entity."""
        document, bindings, state = weather_screen.build(self.hass, entity_id)
        try:
            await self.async_show(document, bindings, state, {})
        except (LumiLangError, vol.Invalid) as err:
            raise SpecError(str(err)) from err

    @property
    def file(self) -> str | None:
        """The screen file on the glass, if a file put it there."""
        return (self.screen or {}).get("file")

    @property
    def design(self) -> str | None:
        """The design on the glass, if the editor put it there."""
        return (self.screen or {}).get("design")

    async def async_show_design(
        self,
        design_id: str,
        page: int = 0,
        wait: bool = False,
        previous: Any = None,
        automatic: bool = False,
        refresh: bool = False,
    ) -> dict[str, Any] | None:
        """Show a design; it follows the design's saves from then on."""
        design = self.hass.data[DESIGNS].get(design_id)
        if design is None:
            raise SpecError(f"no design {design_id}")
        return await self.async_show_spec(
            design["spec"], page, wait=wait, previous=previous, design=design_id, automatic=automatic, refresh=refresh
        )

    @callback
    def _on_designs(self, ids: set[str]) -> None:
        # Any save may add, rename or remove a name the Active screen select offers.
        if self.design in ids and self.screen is not None:
            if self.hass.data[DESIGNS].get(self.design):
                self.design_push = self.hass.async_create_task(self._async_follow_design(self.screen["document"]))
            else:
                # Deleted: what it showed stays on the glass, no longer linked to anything.
                self.screen.pop("design")
                self.hass.async_create_task(self._async_save())
        self.async_update_listeners()

    async def _async_follow_design(self, previous: Any) -> str | None:
        """Show the design's new version; why it could not be shown (the last one stays), else None."""
        try:
            page = (self.screen or {}).get("page", 0)
            await self.async_show_design(self.design or "", page, previous=previous, refresh=True)
            if self.screen and self.screen["document"] != previous:  # the person changed what the panel shows
                screen_wake.async_shown(self.hass, self)  # @req HA-283
        except (SpecError, LumiLangError, vol.Invalid, HomeAssistantError) as err:
            _LOGGER.warning("%s: the design could not be shown: %s", self.panel_id, err)
            return str(err)
        return None

    @callback
    def _on_files(self, names: set[str]) -> None:
        if self.file in names and self.file in self.hass.data[FILES].outside:
            self.hass.async_create_task(self._logged(self.async_clear()))
        if self.file in names and self.file in self.hass.data[FILES].screens:
            previous = self.screen and self.screen["document"]
            self.hass.async_create_task(self._logged(self.async_show_file(self.file, previous=previous, refresh=True)))
        self.async_update_listeners()

    @callback
    def _recompile(self) -> None:
        if self.screen and self.screen.get("spec"):
            screen = self.screen
            self.hass.async_create_task(self.async_try_show_spec(screen["spec"], screen["page"]), eager_start=True)

    @callback
    def _reshow_document(self, spec: bool = False) -> None:
        """Firmware that gained or lost `while` needs a document that isn't a spec sent again, looks rewritten."""
        if (screen := self.screen) and (spec or not screen.get("spec")):
            extra = {
                k: v
                for k, v in screen.items()
                if k not in ("document", "source", "bindings", "state", "actions", "file")
            }
            job = self.async_show(
                screen.get("source") or screen["document"],
                screen["bindings"],
                screen["state"],
                screen["actions"],
                extra=extra,
                file=screen.get("file"),
                automatic=True,
            )
            self.hass.async_create_task(self._logged(job), eager_start=True)

    async def _async_after_start(self, _hass: HomeAssistant) -> None:
        await self._recompiler.async_call()

    async def _recompile_now(self) -> None:
        if self.screen and self.screen.get("spec"):
            await self.async_try_show_spec(self.screen["spec"], self.screen["page"])
        # A connected screen names a device that is gone in its document: sent again when that changes.
        elif (
            self.screen
            and self._connected(self.screen)
            and self._bindings
            and self._gone(self.screen, self._bindings.bindings, await async_texts(self.hass)) != self._gone_drawn
        ):
            self._reshow_document()

    async def async_try_show_spec(self, spec: dict[str, Any], page: int) -> None:
        """Show `spec` again (a new page, glass or state of HA), keeping its file link; failures are logged. HA's own
        doing, so a foreign retained document stays on the glass."""
        await self._logged(
            self.async_show_spec(
                spec,
                page,
                previous=self.screen and self.screen["document"],
                file=self.file,
                design=self.design,
                automatic=True,
                unconfirmed=self._unconfirmed,
            )
        )

    async def _logged(self, job: Awaitable[Any]) -> None:
        """For callers with no one to tell: a screen that cannot be shown is logged."""
        try:
            await job
        except (SpecError, LumiLangError, vol.Invalid, HomeAssistantError) as err:
            _LOGGER.warning("%s: the screen could not be shown: %s", self.panel_id, err)

    async def async_page(self, target: int | str) -> None:
        """Show the spec's page `target` (0-based), from its first screen; `next`/`prev` step screens, wrapping."""
        if not (self.screen and self.screen.get("spec")):
            raise SpecError("the panel shows a document, not a spec with pages")
        spec, previous = self.screen["spec"], self.screen["document"]
        starts = self.screen.get("starts") or [0]
        if str(target) in ("next", "prev"):
            pages, now = self.screen["pages"], self.screen["page"]
            page = (now + (1 if target == "next" else -1)) % pages
            if self.screen.get("local"):
                await self._async_turn(page)
                screen_wake.async_shown(self.hass, self)
                return
            await self.async_show_spec(
                spec, page, previous=previous, file=self.file, design=self.design, unconfirmed=self._unconfirmed
            )
            return
        if self.screen.get("local"):
            await self._async_turn(starts[int(target) % len(starts)])
            screen_wake.async_shown(self.hass, self)
            return
        await self.async_show_spec(
            spec,
            0,
            previous=previous,
            file=self.file,
            design=self.design,
            design_page=int(target) % len(starts),
            unconfirmed=self._unconfirmed,
        )

    @property
    def page_names(self) -> list[str]:
        """The spec's pages by name, as the Page select offers them; [] when the glass shows no spec."""
        screen = self.screen or {}
        if not screen.get("spec"):
            return []
        starts = screen.get("starts") or [0]
        names = list(screen.get("page_names") or [])[: len(starts)]  # a screen saved before names: numbered
        return names + [TEXTS["page"].replace("{n}", str(n)) for n in range(len(names) + 1, len(starts) + 1)]

    @property
    def current_page(self) -> int | None:
        """The spec page the glass is on (0-based): the last whose first compiled page is at or before the shown one."""
        screen = self.screen or {}
        if not screen.get("spec"):
            return None
        page, starts = screen.get("page", 0), screen.get("starts") or [0]
        return max((n for n, first in enumerate(starts) if first <= page), default=0)

    async def async_patch(self, state: dict[str, Any]) -> None:
        """Set state keys on the glass; a key an entity is bound to takes the entity's next change."""
        if self.screen is None:
            raise SpecError("the panel shows no screen of HA's")
        await self._publish_patch(state)

    def _builtin(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {"room": {"area": AREA_THIS}}
        opts = self.config_entry.options
        if opts.get(CONF_TEMPLATE) not in (None, "room"):
            with contextlib.suppress(KeyError, ValueError):
                out["configured"] = templates.build(opts[CONF_TEMPLATE], dict(opts), templates.dimmable_in(self.hass))
        return out

    def screens(self) -> list[str]:
        """The screens the panel's select offers: its room, its options' one, each design, each screen file."""
        designs = [d["name"] for d in self.hass.data[DESIGNS].list()]
        return [*self._builtin(), *designs, *(self._file_entry(f) for f in sorted(self.hass.data[FILES].screens))]

    def _file_entry(self, name: str) -> str:
        """A screen file's name in the select; suffixed when a design (added before the file) has that name."""
        return name + FILE_SUFFIX if self.hass.data[DESIGNS].by_name(name) else name

    @property
    def current_screen(self) -> str | None:
        if self.file:
            return self._file_entry(self.file) if self.file in self.hass.data[FILES].screens else None
        if self.design:
            return (self.hass.data[DESIGNS].get(self.design) or {}).get("name")
        spec = (self.screen or {}).get("spec")
        return next((name for name, s in self._builtin().items() if s == spec), None)

    async def async_show_screen(self, name: str) -> None:
        """Show one of `screens()` by name."""
        if (spec := self._builtin().get(name)) is not None:
            await self.async_show_spec(spec)
        elif name.endswith(FILE_SUFFIX) and name.removesuffix(FILE_SUFFIX) in self.hass.data[FILES].screens:
            await self.async_show_file(name.removesuffix(FILE_SUFFIX))
        elif design := self.hass.data[DESIGNS].by_name(name):
            await self.async_show_design(design["id"])
        else:
            await self.async_show_file(name)

    async def async_options_updated(self) -> None:
        """The look, the glass or the configured screen may have changed: recompile, and refresh the select."""
        self._recompile()
        await self._async_send_theme()
        optimise = self.config_entry.options.get(CONF_OPTIMISE, True)
        if optimise != self._optimise:
            self._optimise = optimise
            await self._async_send_screen_again()
        self.async_update_listeners()

    async def async_show(
        self,
        document: Any,
        bindings: dict[str, Any] | None = None,
        state: dict[str, Any] | None = None,
        actions: dict[str, Any] | None = None,
        wait: bool = False,
        republish: bool = True,
        previous: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
        file: str | None = None,
        automatic: bool = False,
        refresh: bool = False,
    ) -> dict[str, Any] | None:
        """Put a document on the panel with its bindings; the render report if waited for. `automatic`: HA's own
        doing (a recompile), which sends nothing over a document the broker holds that HA did not write. `refresh`:
        the screen shown brought up to date, which never replaces one asked for meanwhile.
        `previous`: the document the panel has; the same one is not sent again.

        `screen["document"]` is what the panel got; `screen["source"]` what was asked, when it was written out or its
        looks were rewritten. One marked `assistant` in `extra` is judged as the panel would get it."""
        source = parse_document(document)
        if source["id"] == asking.DOC_ID:
            raise LumiLangError(f"the id {asking.DOC_ID} is the one of Home Assistant's own question: use another")
        if not (extra or {}).get("spec") and (left := legacy.old_forms(source)):  # drawn as text: said, not shown
            more = f" and {len(left) - 1} more" if len(left) > 1 else ""
            raise LumiLangError(
                f"the document holds old value forms at {left[0]}{more}: "
                "write them as value strings (LumiLang's valuemigrate tool does)"
            )
        if not (refresh or automatic):
            self.asks.end_notice()
        shown, stands = self.screen, self._order.start(refresh or automatic)
        doc = await async_write_out(self.hass, source)
        if doc is not source:
            check_document(doc)
        why = None
        if (extra or {}).get("assistant"):
            side = {"bindings": bindings, "state": state}
            why = await self.hass.async_add_executor_job(assistant_document.refusal, doc, side)
        if not stands():
            return None  # another screen was asked for, or this one taken off, while it was written out
        if why:
            raise assistant_document.Refused(why)
        allowed = (extra or {}).get("pictures", [] if (extra or {}).get("store") else None)
        if allowed is not None:  # somebody else's design: the panel loads what the person said yes to (HA-287)
            side = {"bindings": bindings, "state": state}
            doc = await self.hass.async_add_executor_job(picture_sources.held, doc, side, allowed)
            if not stands():
                return None
        if WHILE_CAP in self.display.caps:
            doc = states_as_while(doc)
        parsed = parse_bindings(self.hass, bindings or {})
        texts = await async_texts(self.hass)
        gone = self._gone(extra or {}, parsed, texts)
        if not stands():
            return None
        doc, idle = self._marked(doc, extra or {}, set(actions or {}), gone)
        republish = republish and (previous != doc or self.screen is not shown)
        # Its colours go with it, once it is known to go: never those of the screen before it.  @req HA-298
        await self._async_send_theme(extra or {})
        acts = ACTIONS_SCHEMA(actions or {})
        verbs = declared_verbs(doc)
        glass = self._glass(doc)  # with an alert up, its layer goes on the new screen too (#32)
        unknown = set(acts) - (emit_verbs(doc) if verbs is None else verbs)
        if unknown:
            _LOGGER.info("%s: actions for verbs the document does not emit: %s", self.panel_id, sorted(unknown))
        held_back = automatic and not wait and self._foreign_to(doc.get("id"))
        if held_back:
            _LOGGER.info("%s: a document HA did not write is on the glass: its screen stays", self.panel_id)
        self._stop_screen()
        self._verbs = declared_verbs(glass) if glass is not doc else verbs
        # A verb the document cannot emit gets no script: a panel that sends it anyway is not answered (HA-26).
        runs = acts if verbs is None else {v: a for v, a in acts.items() if v not in unknown}
        agreed = (extra or {}).get("controls")  # no dict: not a screen kept with its controls
        self._runs = ((extra or {}).get("runs") or {}) if isinstance(agreed, dict) else None
        if self._runs is not None:  # an action nobody was shown gets none either
            runs = {v: a for v, a in runs.items() if v in self._runs}
        self._actions = action_scripts(self.asks.hass, runs, self.panel_id)  # what opens the home asks first (HA-103)
        self._agreed, named = (agreed, controls.names_in(doc, state)) if isinstance(agreed, dict) else ({}, {})
        self._controls = {verb: name for verb, name in named.items() if name in self._agreed}
        if refused := sorted(set(named.values()) - self._agreed.keys()):
            _LOGGER.warning("%s: controls nobody agreed to when the screen was kept: %s", self.panel_id, refused)
        self._shapes = self._connect((extra or {}).get("connect"), file)
        self.idle = idle - set(self._controls) - set(self._actions)
        self._operated = controls.entities(self.hass, self._controls)
        self._operated |= {it["entity_id"] for v in runs if self._runs for it in self._runs[v]}
        size = (self.display.w, self.display.h)
        self._bindings = BindingSet(self.hass, parsed, self._bound_changed, size, document=doc, slow=self.slow_pictures)
        sends = not held_back and (republish or wait or (glass is not doc and not self._layered))
        self._state = {**(state or {}), **self._bindings.async_start(), **self._overlay_state(sends)}
        self._gone_drawn = gone
        self.screen = {
            "document": doc,
            **({"source": source} if doc is not source else {}),
            "bindings": bindings or {},
            "state": state or {},
            "actions": actions or {},
            **(extra or {}),
            **({"file": file} if file else {}),
        }
        stopped = file if self.screen.get("stopped") else None
        repairs.async_copy_stopped(self.hass, self.config_entry.entry_id, self.config_entry.title, stopped)
        if republish and self.stamped and (extra or {}).get("local"):
            # A new document starts the panel's records over: this stamp is first, past any tap still in flight.
            self.clock.jump(stamps.NEW_DOCUMENT)
            self.table.note(PAGE_KEY, self.clock.tick())
        await self._async_save()
        self.async_update_listeners()
        self._gone_unsub = async_track_state_change_event(self.hass, list(self.referenced()), self._on_state)
        self._check_missing()
        if gone != self._gone(self.screen, parsed, texts):  # changed before the devices were listened to
            self.hass.async_create_task(self._recompiler.async_call(), eager_start=True)
        if self._starting() and self._connected(self.screen):  # what is gone is told once HA has started
            async_at_started(self.hass, self._async_after_start)
        fut: asyncio.Future[dict[str, Any]] | None = None
        if wait and not self.sleeping:  # a sleeper answers when it wakes, not now
            fut = self.hass.loop.create_future()
            self._report_waiters.append((doc.get("id"), fut))
        if not held_back:
            await self.async_send(DN_STATE, self._state_json(), retain=True)
        if sends:
            self._screen_sent = await self.async_doc_payload(glass)
            await self.async_send(DN_DOC, self._screen_sent, retain=True)
            self._layered = glass is not doc
            await self._async_save()  # the document the broker now holds is HA's, after a restart too
        await self._async_send_rev()
        if not (refresh or automatic or held_back):  # asked for by a person or an automation
            screen_wake.async_shown(self.hass, self)  # @req HA-283
        if wait and self.sleeping:
            wake = self.next_wake
            return {"delivery": "pending", **({"next_wake": wake.isoformat()} if wake else {})}
        if fut is None:
            return None
        try:
            async with asyncio.timeout(REPORT_TIMEOUT):
                return await fut
        except TimeoutError:
            return {"t": "timeout", "why": f"no render report within {REPORT_TIMEOUT:.0f} s"}
        finally:
            self._report_waiters = [(i, f) for i, f in self._report_waiters if f is not fut]

    async def async_clear(self) -> None:
        """Take HA's screen off the panel: it shows its placeholder, or an alert up on a bare document."""
        self._order.clear()
        self._stop_screen()
        self.screen = None
        self._check_missing()
        ir.async_delete_issue(self.hass, DOMAIN, f"{repairs.SCREEN_REFUSED}.{self.config_entry.entry_id}")
        repairs.async_copy_stopped(self.hass, self.config_entry.entry_id, self.config_entry.title, None)
        self.async_update_listeners()
        await self.async_reglass()

    async def async_set_brightness(self, value: int) -> None:
        await self.async_send(DN_BRIGHTNESS, str(int(value)))

    @callback
    def _on_state(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if new is None or old is None:
            self._check_missing()
        away = (None, STATE_UNAVAILABLE, STATE_UNKNOWN)
        was, now = old and old.state, new and new.state
        if self.screen and self._connected(self.screen) and was != now and (was in away or now in away):
            self.hass.async_create_task(self._recompiler.async_call(), eager_start=True)

    def _stop_screen(self) -> None:
        if self._gone_unsub:
            self._gone_unsub()
            self._gone_unsub = None
        if self._bindings:
            self._bindings.async_stop()
            self._bindings = None
        if self._flush_unsub:
            self._flush_unsub()
            self._flush_unsub = None
        if self._rotate_unsub:
            self._rotate_unsub()
            self._rotate_unsub = None
        self._pending = {}
        self._actions, self._controls, self._agreed, self._operated = {}, {}, {}, set()
        self._shapes = {}
        self._runs = None
        self._verbs = set()
        self._waits.stop()

    @callback
    def _bound_changed(self, diff: dict[str, Any]) -> None:
        """A bound value changed: within LEAD_FOR of a tap it may be the answer, so it leaves at once; else it waits."""
        self._queue(diff, self.hass.loop.time() < self._lead_until)

    @callback
    def _queue(self, diff: dict[str, Any], now: bool) -> None:
        self._pending.update(diff)
        if self._flush_unsub is not None:
            return
        if now:  # at the end of this tick, so a state's diff and a wait's clearing leave together
            self._flush_unsub = self.hass.loop.call_soon(self._flush, None).cancel
        else:
            self._flush_unsub = async_call_later(self.hass, PATCH_DEBOUNCE, self._flush)

    @callback
    def _flush(self, _now: Any) -> None:
        self._flush_unsub = None
        patch, self._pending = self._pending, {}
        if not patch:
            return
        self.hass.async_create_task(self._publish_patch(patch), eager_start=True)

    async def _publish_patch(self, patch: dict[str, Any], stamp: stamps.Stamp | None = None) -> None:  # @req HA-95
        # The retained state is the truth a reconnecting panel gets; the patch is the fast path. Both carry `~r`, one
        # past the last patch's: a live panel that took every patch since it last read a state whole skips this one.
        self._state.update(patch)
        head: dict[str, Any] = {}
        if self.stamped:
            self._revision += 1
            head = {stamps.WIRE_R: self._revision}
        try:
            if not self.sleeping:  # a sleeper's radio is off: the patch would only be lost
                wire = {**head, **patch, **(stamp.wire() if stamp else {})}
                await self.async_send(DN_PATCH, json.dumps(wire), qos=0)
            await self.async_send(DN_STATE, self._state_json(head), retain=True)
            await self._async_send_rev()
        except HomeAssistantError as err:
            self._unsent.setdefault(DN_STATE, "")  # the patch failed first: the retained state is behind it too
            _LOGGER.warning("%s: patch not sent: %s", self.panel_id, err)

    def diagnostics(self) -> dict[str, Any]:
        """What a support request needs: the glass, the screen and its hash, what is unresolved, open repairs."""
        doc = (self.screen or {}).get("document")
        return {
            "panel_id": self.panel_id,
            "data": self.data.__dict__,
            "display": self.display.as_dict(),
            "document_sha256": doc and hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest(),
            "unresolved": sorted(e for e in self.referenced() if self.hass.states.get(e) is None),
            "issues": sorted(
                i for d, i in ir.async_get(self.hass).issues if d == DOMAIN and self.config_entry.entry_id in i
            ),
            "screen": self.screen,
            "state": self._state,
            "status_topic": self._status,
            "last_seen": self.data.last_seen and self.data.last_seen.isoformat(),
            "listening_since": self._listening_since.isoformat(),
            "theme_sent": json.loads(self._theme_sent) if self._theme_sent else None,
            "optimiser": self.optimised,
            "alert": self.alert_kept,
            "cycle": {"screens": self.cycle.steps, "minutes": self.cycle.minutes},
        }
