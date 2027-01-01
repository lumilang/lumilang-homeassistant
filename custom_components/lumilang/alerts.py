"""lumilang.alert: a sheet over whatever a panel shows, answered by a button or gone after a timeout.

The alert is a LumiLang layer the panel adds to every document it sends while the alert is up (`DisplayPanel.overlay`),
shown by one state key, so the screen underneath keeps its nodes and state, and a screen rebuilt meanwhile (a room
change, a design saved, an AI change) carries it too (#32). On a panel HA shows nothing on, it goes on a bare document
and the panel's placeholder returns after it. A button hides it on the panel at once (`set`) and emits
`alert.<action>`, which reaches automations as `lumilang_emit`; however it goes, `lumilang_alert_ended` says
why. The alert is kept in the panel's store, so an HA restart puts it back for the rest of its timeout, or takes it off
the glass when that has passed (#27).
"""

from __future__ import annotations

from collections.abc import Callable
import logging
import math
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_AREA_ID, ATTR_ENTITY_ID, ATTR_FLOOR_ID, ATTR_LABEL_ID, ENTITY_MATCH_ALL
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr, entity_registry as er, target
from homeassistant.helpers.event import async_call_later
from homeassistant.util import slugify
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import camera_feed, icons, styles, wake
from .const import ALERT_LAYER as LAYER, ATTR_DEVICE_ID, DOMAIN, EVENT_ALERT_ENDED as EVENT_ENDED, PICTURE_STAND_SECONDS
from .display import Display
from .lumilang import check_document
from .panel import DisplayPanel
from .spec import SpecError, async_texts, device_entry_ids
from .tiles import SHEET_EDGE, SHEET_FILL, no_answer
from .values import check, cmp, pick

_LOGGER = logging.getLogger(__name__)

SERVICE = "alert"
OK, BUTTON2, TIMEOUT, REPLACED = "ok", "button2", "timeout", "replaced"  # why an alert ended
ALERTS: HassKey[dict[str, Alert]] = HassKey("lumilang_alerts")
PICTURE = f"{LAYER}_cam"  # the state key of the camera picture's link
SINCE = f"{PICTURE}_since"  # when its last new picture came, while there is none
AGE = "df_alert_age"  # the seconds since the feed last answered for it, which the panel counts
FLASH = f"{LAYER}_flash"  # the state key the flash turns; its class rings the sheet in the accent colour
FLASH_CLASS = FLASH
FLASH_EVERY = 0.5  # s between turns
FLASH_TURNS = 12  # 6 s of flashing, then it stays lit (even)
VERB = "alert."
DISMISSED = f"{VERB}dismissed"
MAX_LAYERS = 4  # SPEC §11: a panel refuses a document with more
# The panel's font roles, about this tall in pixels whatever the board (spec.HEAD_FONTS), with their line spacing.
ICON_PX, TITLE_PX, BODY_PX = 30, 30, 24
FULL_MM = 60  # a glass whose shorter side is less than this gives the alert all of it
_now = time.time  # epoch seconds: an alert's end outlives a restart (tests set it)
# What an alert goes over on a panel HA shows nothing on.
BARE = {"lumilang": 1, "id": LAYER, "root": {"type": "box", "width": "fill", "height": "fill"}}

BUTTON_SCHEMA = vol.All(
    vol.Any(cv.string, {vol.Required("title"): cv.string, vol.Optional("action"): cv.string}),
    lambda b: b if isinstance(b, dict) else {"title": b},
    lambda b: {"title": b["title"], "action": slugify(b.get("action") or b["title"])},
)
# What an alert says, whatever reaches it: the action, a notify entity, a blueprint.
FIELDS = {
    vol.Required("title"): cv.string,
    vol.Optional("text"): cv.string,
    vol.Optional("icon"): cv.icon,
    vol.Optional("buttons", default=[]): vol.All(cv.ensure_list, vol.Length(max=2), [BUTTON_SCHEMA]),
    vol.Optional("timeout", default=60): vol.All(vol.Coerce(float), vol.Range(min=0, max=3600)),
    # Empty is none, as a blueprint's optional input gives it.
    vol.Optional("camera"): vol.Any(vol.All(vol.Any(None, ""), lambda _: None), cv.entity_domain("camera")),
    # The picture element's `fit` and `object-position`: cut the edges (cover), show all (contain), stretch (fill).
    vol.Optional("camera_fit", default="cover"): vol.In(camera_feed.FITS),
    vol.Optional("camera_position", default="center"): cv.string,
    vol.Optional("flash", default=False): cv.boolean,
}
CONTENT_SCHEMA = vol.Schema(FIELDS)
TARGETS = (ATTR_DEVICE_ID, ATTR_AREA_ID, ATTR_FLOOR_ID, ATTR_LABEL_ID, ATTR_ENTITY_ID)
ALERT_SCHEMA = vol.All(
    vol.Schema(
        {
            # `all`: every panel, as `entity_id: all` is every entity.
            vol.Optional(ATTR_DEVICE_ID): vol.Any(
                vol.All(vol.Lower, ENTITY_MATCH_ALL), vol.All(cv.ensure_list, [cv.string])
            ),
            vol.Optional(ATTR_AREA_ID): vol.All(cv.ensure_list, [cv.string]),
            vol.Optional(ATTR_FLOOR_ID): vol.All(cv.ensure_list, [cv.string]),
            vol.Optional(ATTR_LABEL_ID): vol.All(cv.ensure_list, [cv.string]),
            vol.Optional(ATTR_ENTITY_ID): cv.entity_ids,
            **FIELDS,
        }
    ),
    cv.has_at_least_one_key(*TARGETS),
)


def _driven(entry: ConfigEntry) -> Any:
    """The panel this entry drives; None for an entry that drives none (the hub, a linked account)."""
    return getattr(entry, "runtime_data", None)


def _panel_of(hass: HomeAssistant, device_id: str) -> DisplayPanel | None:
    device = dr.async_get(hass).async_get(device_id)
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        if device and entry.entry_id in device_entry_ids(device) and isinstance(_driven(entry), DisplayPanel):
            return entry.runtime_data
    return None


def targets(hass: HomeAssistant, data: dict[str, Any]) -> list[DisplayPanel]:
    """The panels an alert's target names: `device_id: all` every one, else its devices, areas, floors, labels and
    entities (a panel's notify entity, say). A device that is not a panel, or a target that holds none, is refused."""
    panels = {
        panel.panel_id: panel
        for e in hass.config_entries.async_loaded_entries(DOMAIN)
        if isinstance(panel := _driven(e), DisplayPanel)
    }
    if data.get(ATTR_DEVICE_ID) == ENTITY_MATCH_ALL:
        found = list(panels.values())
    else:
        found = []
        for device_id in data.get(ATTR_DEVICE_ID) or []:
            if (panel := _panel_of(hass, device_id)) is None:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="unknown_panel",
                    translation_placeholders={"device_id": device_id},
                )
            found.append(panel)
        rest = {k: data[k] for k in TARGETS[1:] if data.get(k)}
        if rest:
            selected = target.async_extract_referenced_entity_ids(hass, target.TargetSelection(rest))
            entities = er.async_get(hass)
            devices = set(selected.referenced_devices)
            for entity_id in selected.referenced | selected.indirectly_referenced:
                if (entry := entities.async_get(entity_id)) is not None and entry.device_id:
                    devices.add(entry.device_id)
            found += [p for p in panels.values() if p.device_id in devices]
    unique = list({p.panel_id: p for p in found}.values())
    if not unique:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_panel_in_target")
    return unique


def _mm(glass: Display, mm: float) -> int:
    return round(mm * glass.dpi / 25.4)


def full(glass: Display) -> bool:
    """The alert takes the whole glass: a round one, or one too small for a sheet with the screen around it."""
    return glass.shape == "round" or min(glass.mm) < FULL_MM


def picture_box(glass: Display, data: dict[str, Any]) -> tuple[int, int] | None:
    """The camera picture's size in pixels: as wide as the sheet's inside, at most 16:9, in the height the icon, the
    title, the text and the buttons leave (the fonts are the panel's, about these pixels on every board). None:
    the glass has no room for one worth looking at (a round one), so the alert goes without it."""
    return _fit(glass, data)[0]


def _fit(glass: Display, data: dict[str, Any]) -> tuple[tuple[int, int] | None, bool]:
    # @req HA-160
    """(the picture's box, whether the title and the text keep to one line each): where their second lines would leave
    the picture no room, they are cut short instead, else the buttons would be pushed off the glass."""
    if not data.get("camera") or glass.shape == "round":
        return None, False
    inset, gap = _inset(glass), _mm(glass, _gap(glass))
    width = (glass.w if full(glass) else round(glass.w * 0.8)) - 2 * inset - 2 * _mm(glass, 1)
    words = [(data["title"], TITLE_PX)] + ([(data["text"], BODY_PX)] if data.get("text") else [])
    parts = [ICON_PX] * bool(data.get("icon")) + [px for _, px in words]
    if glass.touch:
        parts.append(_mm(glass, 9))
    used = 2 * inset + 2 * _mm(glass, 1) + sum(parts) + gap * len(parts)
    room = glass.h - used - (0 if full(glass) else round(glass.h * 0.1))
    # A character is about half its font's height wide.
    more = sum(px for text, px in words if "\n" in text or len(text) * px // 2 > width)
    whole = round(width * 9 / 16)
    # On a glass taller than wide the width ends the picture, not the room.  @req HA-306
    least = min(glass.h // 4, whole)
    for spare, short in ((room - more, False), (room, bool(more))):
        if (height := min(whole, spare)) >= least:
            return (width, height), short
    return None, False


def _gap(glass: Display) -> float:
    return 1.5 if full(glass) else 2


def _inset(glass: Display) -> int:
    """The sheet's padding: on a round glass, enough to keep a centred block inside the circle."""
    if glass.shape == "round":
        return round(glass.w * 0.15)
    return _mm(glass, 2 if full(glass) else 3)


def layer(data: dict[str, Any], glass: Display, ok: str, no_picture: str = "", picture_old: str = "") -> dict[str, Any]:
    """The alert as a LumiLang layer for `glass`, up while the state key `df_alert` is 1.

    On a small or round glass it takes the whole of it, centred; on a larger one it is a sheet. A glass without touch
    gets no buttons (it goes after its timeout); one with touch always has a way to answer: its buttons, else OK."""
    hide = {"set": {LAYER: 0}}
    small = full(glass)
    dismissible = glass.touch and not data["buttons"]  # no question to answer: a tap beside it or on its picture
    box, short = _fit(glass, data)
    lines = 1 if short else 2 if small or data.get("camera") else 4
    kids: list[dict[str, Any]] = []
    if data.get("icon") and glass.shape != "round":  # a round glass needs its height for the words
        glyph = icons.pick(data["icon"], "")
        kids.append({"type": "label", "style": {"font": "icon", "color": "accent"}, "text": glyph})
    title = {"font": "title", "color": "fg", "text-align": "center", "max-lines": 1 if short else 2}
    # The face has no emoji: they drew as boxes. Text past its lines ends in an ellipsis, never cut mid-line.
    head = {"type": "label", "style": title, "width": "fill", "text": icons.face(data["title"])}
    kids.append({**head, "text-overflow": "ellipsis"} if short else head)
    if text := icons.face(data.get("text") or ""):
        style = {"font": "body", "color": "muted", "text-align": "center", "max-lines": lines}
        kids.append({"type": "label", "style": style, "width": "fill", "text-overflow": "ellipsis", "text": text})
    if box:
        w, h = box
        fit, position = data.get("camera_fit", "cover"), data.get("camera_position", "center")
        picture = {"type": "image", "src": {"$": PICTURE}, "alt": data["title"], "fit": fit, "width": w, "height": h}
        picture |= {"object-position": position} if position != "center" else {}
        old, fresh = f"{AGE} > {PICTURE_STAND_SECONDS}", f"{AGE} <= {PICTURE_STAND_SECONDS}"
        shown = [picture | {"age": AGE, "hidden": f"{{{PICTURE} == '' || {old}}}"}]
        # In its place: when the last new picture came, that the camera sends none, or for how long none came (HA-170).
        why = no_answer(f"{PICTURE} == ''", AGE, f"'{picture_old} '", f"'{no_picture}'")
        said = {"type": "label", "style": {"font": "body", "color": "muted"}, "width": "fill", "text-align": "center"}
        lines = [
            said | {"text": f"{{{SINCE}}}", "hidden": f"{{{SINCE} == ''}}"},
            said | {"text": why, "hidden": f"{{{SINCE} != ''}}"},
        ]
        gone = {"type": "col", "width": w, "height": h, "align": "center", "justify": "center", "children": lines}
        shown.append(gone | {"hidden": f"{{{PICTURE} != '' && {fresh}}}"})
        if dismissible:  # a tap on it closes the alert, as on a camera's full-screen picture  @req HA-170
            tap = {"tap": {**hide, "emit": DISMISSED}}
            shown = [{"type": "col", "id": f"{LAYER}_pic", "width": w, "height": h, "on": tap, "children": shown}]
        kids += shown
    buttons = data["buttons"] or [{"title": ok, "action": DISMISSED.removeprefix(VERB)}]
    if glass.touch:
        button = {"background-color": "accent", "color": "on-accent", "border-radius": "2mm", "height": "9mm"}
        kids.append(
            {
                "type": "row",
                "width": "fill",
                "gap": "2mm",
                "children": [
                    {
                        "type": "button",
                        "id": f"{LAYER}_{n}",
                        "style": button,
                        "grow": 1,
                        "text": icons.face(b["title"]) or b["title"],
                        "on": {"tap": {**hide, "emit": VERB + b["action"]}},
                    }
                    for n, b in enumerate(buttons)
                ],
            }
        )
    sheet: dict[str, Any] = {
        "type": "col",
        "width": "fill",
        "style": {**(SHEET_FILL if small else SHEET_EDGE), "padding": _inset(glass)},
        "gap": f"{_gap(glass)}mm",
        "align": "center",
        "children": kids,
    }
    if small:
        sheet |= {"height": "fill", "justify": "center"}
    # The flash rings the sheet: a frame that paints only while the flash key is 1.
    ring = {"type": "col", "width": "fill", "padding": "1mm", "children": [sheet]}
    if small:
        ring["height"] = "fill"
    if data.get("flash") and not glass.paper:
        ring["class"] = pick(cmp(FLASH, "==", 1), FLASH_CLASS)
    return {
        "id": LAYER,
        "anchor": "fill" if small else "center",
        "dismiss": ("tap-outside" if dismissible else "button") if glass.touch else "none",
        "hidden": check(LAYER, "==", 0),
        **({"on": {"dismiss": {**hide, "emit": DISMISSED}}} if dismissible else {}),
        "root": ring,
    }


class Alert:
    """One panel's alert while it is up: what it says, its timeout, its picture and its flash."""

    def __init__(self, hass: HomeAssistant, panel: DisplayPanel) -> None:
        self.hass = hass
        self.panel = panel
        self.data: dict[str, Any] | None = None  # the alert up; None: none
        self.until: float | None = None  # its end, epoch seconds; None: until answered
        self.state: dict[str, Any] = {}  # its keys on the glass
        self.dark_after = False  # an automation turned the screen off under it: dark once it ends
        self._unlit = False  # its DISPLAY ON could not be sent yet
        self._ok, self._no_picture, self._picture_old = "OK", "", ""
        self._timer: Callable[[], None] | None = None
        self._flash: Callable[[], None] | None = None
        self._camera: Callable[[], None] | None = None
        self._unsub = panel.async_add_emit_listener(self._emitted)
        panel.config_entry.async_on_unload(self.close)

    @property
    def up(self) -> bool:
        return self.data is not None

    def left(self) -> int:
        """Seconds the alert still has; one until answered has as long as a panel holds its screen."""
        return wake.HOLD_MAX_S if self.until is None else max(1, math.ceil(self.until - _now()))

    def verbs(self) -> set[str]:
        """What the buttons of the alert that is up emit; none while none is."""
        if self.data is None:
            return set()
        return {VERB + b["action"] for b in self.data["buttons"]} or {DISMISSED}

    def glass(self, doc: dict[str, Any] | None) -> dict[str, Any]:
        """`doc` (None: the bare one) with the alert's layer, in the panel's look; SpecError when it has no room."""
        assert self.data is not None
        return self._compose(self.data, doc)

    def _compose(self, data: dict[str, Any], doc: dict[str, Any] | None) -> dict[str, Any]:
        doc = doc or BARE
        layers = [la for la in doc.get("layers") or [] if la.get("id") != LAYER]
        if len(layers) >= MAX_LAYERS:
            raise SpecError(f"the screen has {MAX_LAYERS} layers already, the most a panel builds")
        alert = layer(data, self.panel.display, self._ok, self._no_picture, self._picture_old)
        look, style = self.panel.look, self.panel.style
        alert = styles.layer(alert, style, self.panel.theme_mode(look, style) if style != styles.STANDARD else "dark")
        out = {**doc, "layers": [*layers, alert]}
        if data.get("flash") and not self.panel.display.paper:
            ring = {"background-color": "accent", "border-radius": styles.RADIUS}
            out["classes"] = {**(doc.get("classes") or {}), FLASH_CLASS: ring}
        check_document(out)
        return out

    async def async_show(self, data: dict[str, Any], until: float | None = None) -> None:
        """Put `data` up, replacing an alert already up (which ends `replaced`); `until`: its end, when resumed."""
        texts = await async_texts(self.hass)
        self._ok = texts.get("alert_ok", "OK")
        self._no_picture, self._picture_old = texts.get("no_picture_sent", ""), texts.get("picture_old", "")
        self._compose(data, self.panel.screen["document"] if self.panel.screen else None)  # refused: nothing changes
        if self.up:
            self._ended(REPLACED)
        self.data = data
        self.state = {LAYER: 1}
        if data.get("flash") and not self.panel.display.paper:
            self.state[FLASH] = 1
        if box := picture_box(self.panel.display, data):
            fit, position = camera_feed.picture_styles(layer(data, self.panel.display, self._ok))[PICTURE]
            link, self._camera = camera_feed.async_bind(
                self.hass, PICTURE, data["camera"], box, fit or "cover", 0.0, self._set, position=position, fault=True
            )
            self.state[PICTURE] = link or ""
            self.state |= {SINCE: "", AGE: -1}
        if self.panel.preview is not None:  # an alert is urgent: the editor's preview gives the glass back
            self.panel.preview.async_end("alert")
        self.panel.asks.end()  # as a question does: what it asked for is not run
        self.panel.overlay = self
        timeout = data["timeout"]
        self.until = until if until is not None else (_now() + timeout if timeout else None)
        await self.panel.async_reglass()
        await self.panel.async_keep_alert({"data": data, "until": self.until})
        if self.data is not data:
            return  # answered, dropped or replaced meanwhile: nothing to light or to time
        # A dimmed or dark screen shows nobody an alert: lit for as long as it is up (the panel holds 30 min at most).
        self._light()  # @req HA-131
        if self.until is not None:
            self._timer = async_call_later(self.hass, max(self.until - _now(), 0), self._timed_out)
        if FLASH in self.state:
            self._flash = async_call_later(self.hass, FLASH_EVERY, self._turner(1))

    @callback
    def _light(self) -> None:
        self._unlit = not wake.async_light(self.hass, self.panel, self.left())

    @callback
    def heard(self, back: bool) -> None:
        """The panel was heard; `back`: it just came online, so the hold it had is gone. @req HA-283"""
        if self.up and (back or self._unlit):
            self._light()

    @callback
    def _let_go(self, answered: bool) -> None:
        """The alert is gone: dark if an automation asked and nobody is there; after an answer, the panel's timers."""
        dark, self.dark_after = self.dark_after, False
        presence = self.panel.presence
        if dark and not (presence and presence.enabled and presence.someone):
            wake.async_dark(self.hass, self.panel)  # @req HA-283
        elif answered:
            wake.async_light(self.hass, self.panel, 0)

    @callback
    def _set(self, patch: dict[str, Any]) -> None:
        if self.up:
            self.state.update(patch)
            self.hass.async_create_task(self.panel.async_set_glass_state(patch), eager_start=True)

    @callback
    def _turn(self, n: int) -> None:
        self._flash = None
        if not self.up:
            return
        self._set({FLASH: 1 - n % 2})  # off on odd turns; the last (even) leaves it lit
        if n < FLASH_TURNS:
            self._flash = async_call_later(self.hass, FLASH_EVERY, self._turner(n + 1))

    def _turner(self, n: int) -> Callable[[Any], None]:
        @callback
        def turn(_now: Any) -> None:
            self._turn(n)

        return turn

    async def async_end(self, reason: str, action: str | None = None) -> None:
        """Take the alert off the glass, and say why."""
        if not self.up:
            return
        self._ended(reason, action)
        self._let_go(reason in (OK, BUTTON2))
        self.panel.overlay = None
        if self.panel.screen is None:
            await self.panel.async_clear()  # the panel's own placeholder again
        else:
            await self.panel.async_set_glass_state({LAYER: 0})
        await self.panel.async_keep_alert(None)

    @callback
    def dropped(self) -> None:
        """A screen the layer does not fit on went up instead: the alert has ended."""
        if self.up:
            _LOGGER.warning("%s: the new screen leaves no room for the alert, so it ended", self.panel.panel_id)
            self._ended(REPLACED)
            self._let_go(True)
            self.hass.async_create_task(self.panel.async_keep_alert(None), eager_start=True)

    @callback
    def _ended(self, reason: str, action: str | None = None) -> None:
        assert self.data is not None
        data, self.data, self.until, self.state = self.data, None, None, {}
        self._stop()
        fire_ended(self.hass, self.panel, data, reason, action)

    @callback
    def _emitted(self, emit: dict[str, Any]) -> None:
        if not self.up or not emit["verb"].startswith(VERB):
            return
        assert self.data is not None
        actions = [VERB + b["action"] for b in self.data["buttons"]]
        if emit["verb"] in actions:
            n = actions.index(emit["verb"])
            reason = OK if n == 0 else BUTTON2
        elif emit["verb"] == DISMISSED and not self.data["buttons"]:
            reason = OK
        else:
            return  # an earlier alert's button, answered already
        action = emit["verb"].removeprefix(VERB)
        self.hass.async_create_task(self.async_end(reason, action), eager_start=True)

    @callback
    def _timed_out(self, _t: Any) -> None:
        self._timer = None
        self.hass.async_create_task(self.async_end(TIMEOUT), eager_start=True)

    def _stop(self) -> None:
        for name in ("_timer", "_flash", "_camera"):
            if (stop := getattr(self, name)) is not None:
                stop()
                setattr(self, name, None)

    @callback
    def close(self) -> None:
        """The panel unloads: the alert stays in its store, and on the glass, until the panel is back."""
        self._stop()
        self._unsub()
        if self.panel.overlay is self:
            self.panel.overlay = None
        self.hass.data[ALERTS].pop(self.panel.panel_id, None)


@callback
def fire_ended(
    hass: HomeAssistant, panel: DisplayPanel, data: dict[str, Any], reason: str, action: str | None = None
) -> None:
    """`lumilang_alert_ended`: which panel, which alert (its title), why, and the button's action if one."""
    event = {"device_id": panel.device_id, "panel_id": panel.panel_id, "title": data["title"], "reason": reason}
    if action is not None:
        event["action"] = action
    hass.bus.async_fire(EVENT_ENDED, event)


def _alert(hass: HomeAssistant, panel: DisplayPanel) -> Alert:
    alerts = hass.data.setdefault(ALERTS, {})
    if (alert := alerts.get(panel.panel_id)) is None:
        alert = alerts[panel.panel_id] = Alert(hass, panel)
    return alert


async def async_alert(hass: HomeAssistant, panel: DisplayPanel, data: dict[str, Any]) -> None:
    """Put an alert over what `panel` shows, replacing one already up."""
    await _alert(hass, panel).async_show(CONTENT_SCHEMA({k: v for k, v in data.items() if k in _CONTENT}))


_CONTENT = {str(k) for k in FIELDS}


async def async_resume(hass: HomeAssistant, panel: DisplayPanel) -> None:
    """After a restart: the alert the panel's store kept goes up again for the rest of its timeout; one whose timeout
    passed meanwhile is taken off the glass and ends `timeout` (#27)."""
    kept, panel.alert_kept = panel.alert_kept, None
    if not kept:
        return
    data, until = kept.get("data"), kept.get("until")
    try:
        data = CONTENT_SCHEMA(data)
    except vol.Invalid:
        _LOGGER.warning("%s: the alert kept over the restart is unreadable; it is taken off", panel.panel_id)
        data = None
    if data is not None and (until is None or until > _now()):
        try:
            await _alert(hass, panel).async_show(data, until)
        except (SpecError, vol.Invalid) as err:
            _LOGGER.warning("%s: the alert kept over the restart could not go up again: %s", panel.panel_id, err)
        else:
            return
    await panel.async_keep_alert(None)
    if panel.screen is None:
        await panel.async_clear()  # the bare alert left on the broker
    else:
        await panel.async_set_glass_state({LAYER: 0})
    if data is not None:
        fire_ended(hass, panel, data, TIMEOUT)
