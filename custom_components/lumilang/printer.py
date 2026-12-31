"""A 3D printer as a ready card (HA-303): its device's parts, found by what its integration calls them, laid out for
the card's size.

An entity's unique id carries the integration's own name for the part, the same in every language and after a rename;
a name or an entity id is never read. A part the printer has no entity for is left out.
"""  # @req HA-303

from __future__ import annotations

from collections.abc import Callable
import json
from typing import Any, NamedTuple

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

Node = dict[str, Any]

# What a printer says it does, as one of these; `LIVE` has a print on its bed.
STATES: dict[str, tuple[str, ...]] = {
    "run": ("printing", "running", "processing", "printing_sd", "printing_streaming", "resuming", "finishing"),
    "paused": ("paused", "pause", "pausing"),
    "busy": (
        "prepare", "preparing", "init", "slicing", "self-testing", "starting", "starting_sd", "starting_streaming",
        "transferring_file", "connecting", "open_serial", "detect_serial", "cancelling", "busy",
    ),
    "idle": ("idle", "ready", "standby", "operational"),
    "done": ("completed", "complete", "finish", "finished"),
    "stopped": ("stopped", "cancelled"),
    "error": ("error", "failed", "attention"),
    "offline": ("offline", "offline_after_error", "off", "unavailable", "unknown"),
}  # fmt: skip
LIVE = ("run", "paused", "busy")


class Brand(NamedTuple):
    """How one integration names its parts: `key` takes the part's name out of a unique id."""

    key: Callable[[er.RegistryEntry], str]
    parts: dict[str, str]  # "domain.name" -> part
    drawings: tuple[str, ...] = ()  # its cameras that show the file and not the printer


def _by_entry(entry: er.RegistryEntry) -> str:
    return entry.unique_id.removeprefix(f"{entry.config_entry_id}_")


_CREALITY = {
    "sensor.print_status": "state", "sensor.print_progress": "done", "sensor.current_object": "file",
    "sensor.nozzle_temperature": "nozzle", "sensor.bed_temperature": "bed", "sensor.total_layers": "layers",
    "number.nozzle_target": "nozzle_to", "button.pause_print": "pause", "button.resume_print": "resume",
    "button.stop_print": "stop", "light.light": "light",
}  # fmt: skip
BRANDS: dict[str, Brand] = {
    "ha_creality_ws": Brand(
        lambda e: e.unique_id.rpartition("-")[2],
        {
            **_CREALITY, "sensor.print_left_time": "left", "sensor.box_temperature": "chamber",
            "sensor.current_layer": "layer", "number.bed_target_0": "bed_to", "number.box_target": "chamber_to",
            "button.home_all": "home",
        },
    ),
    "creality": Brand(
        _by_entry,
        {
            **_CREALITY, "sensor.print_time_left": "left", "sensor.working_layer": "layer",
            "number.bed_target": "bed_to", "button.home_xy_then_z": "home",
        },
    ),
    "bambu_lab": Brand(
        lambda e: e.unique_id.partition("_")[2],
        {
            "sensor.print_status": "state", "sensor.print_progress": "done", "sensor.remaining_time": "left",
            "sensor.subtask_name": "file", "sensor.nozzle_temp": "nozzle", "sensor.target_nozzle_temp": "nozzle_to",
            "sensor.bed_temp": "bed", "sensor.target_bed_temp": "bed_to", "sensor.chamber_temp": "chamber",
            "sensor.current_layer": "layer", "sensor.total_layers": "layers", "button.pause": "pause",
            "button.resume": "resume", "button.stop": "stop", "light.chamber_light": "light",
        },
    ),
    "moonraker": Brand(
        _by_entry,
        {
            "sensor.print_state": "state", "sensor.progress": "done", "sensor.print_time_left": "left",
            "sensor.filename": "file", "sensor.extruder_temp": "nozzle", "number.extruder_target": "nozzle_to",
            "sensor.heater_bed_temp": "bed", "number.heater_bed_target": "bed_to", "sensor.current_layer": "layer",
            "sensor.total_layer": "layers", "button.pause_print": "pause", "button.resume_print": "resume",
            "button.cancel_print": "stop", "button.home_all_axes": "home",
        },
        ("thumbnail",),
    ),
    "octoprint": Brand(
        lambda e: e.unique_id.partition("-")[0] if e.domain != "camera" else "camera",
        {
            "sensor.Current State": "state", "sensor.Job Percentage": "done", "sensor.Estimated Finish Time": "ends",
            "sensor.Current File": "file", "sensor.actual tool0 temp": "nozzle",
            "sensor.target tool0 temp": "nozzle_to",
            "sensor.actual bed temp": "bed", "sensor.target bed temp": "bed_to", "button.Pause Job": "pause",
            "button.Resume Job": "resume", "button.Stop Job": "stop",
        },
    ),
    "prusalink": Brand(
        _by_entry,
        {
            "sensor.printer.state": "state", "sensor.job.progress": "done", "sensor.job.finish": "ends",
            "sensor.job.filename": "file", "sensor.printer.telemetry.temp-nozzle": "nozzle",
            "sensor.printer.telemetry.temp-nozzle.target": "nozzle_to", "sensor.printer.telemetry.temp-bed": "bed",
            "sensor.printer.telemetry.temp-bed.target": "bed_to", "button.job.pause_job": "pause",
            "button.job.resume_job": "resume", "button.printer.cancel_job": "stop",
        },
        ("job_preview",),
    ),
}  # fmt: skip


def _parts(hass: HomeAssistant, device_id: str | None) -> dict[str, str]:
    """The printer's parts and the entity each is read from; empty for a device that says no print state."""
    found: dict[str, str] = {}
    for e in er.async_entries_for_device(er.async_get(hass), device_id) if device_id else ():
        if (brand := BRANDS.get(e.platform)) is None or hass.states.get(e.entity_id) is None:  # turned off
            continue
        key = brand.key(e)
        part = "camera" if e.domain == "camera" and key not in brand.drawings else brand.parts.get(f"{e.domain}.{key}")
        if part:
            found.setdefault(part, e.entity_id)
    return found if "state" in found else {}


def parts_of(hass: HomeAssistant, entity_id: str) -> tuple[str, dict[str, str]]:
    """The printer an entity belongs to, by name, with its parts; what hangs on a printer (a spool changer) is its."""
    devices = dr.async_get(hass)
    entry = er.async_get(hass).async_get(entity_id)
    device = devices.async_get(entry.device_id) if entry and entry.device_id else None
    if device and not _parts(hass, device.id) and device.via_device_id:
        device = devices.async_get(device.via_device_id)
    if device is None:
        return "", {}
    return device.name_by_user or device.name or "", _parts(hass, device.id)


def printers(hass: HomeAssistant, may_read: Callable[[str], bool]) -> list[dict[str, Any]]:
    """Every printer of the home the person may read: the entity a card names it by, and whether it has a camera."""
    out = []
    for device in dr.async_get(hass).devices.values():
        if (parts := _parts(hass, device.id)) and all(may_read(e) for e in parts.values()):
            name = device.name_by_user or device.name or ""
            out.append({"entity": parts["state"], "name": name, "camera": "camera" in parts})
    return sorted(out, key=lambda p: (not p["camera"], p["name"]))


# --- its values --------------------------------------------------------------------------


def _choice(entity_id: str, words: dict[str, Any], other: str) -> str:
    table = {raw: words[state] for state, raws in STATES.items() for raw in raws}
    return f"({json.dumps(table)}.get(states({entity_id!r}) | lower) | default({other}, true))"


def _minutes(parts: dict[str, str]) -> str:
    """The minutes left, whether the integration tells them in any unit of time or as the hour it ends."""
    if e := parts.get("left"):
        unit = f"{{'s': 1 / 60, 'min': 1, 'h': 60, 'd': 1440}}.get(state_attr({e!r}, 'unit_of_measurement'), 1)"
        return f"((states({e!r}) | float(0) * {unit}) | round | int)"
    if e := parts.get("ends"):
        return f"(((as_timestamp(states({e!r}), 0) - as_timestamp(now())) / 60) | round | int)"
    return "0"


def _bindings(
    name: str, parts: dict[str, str], say: dict[str, str], box: tuple[int, int] | None, short: bool, ring: bool
) -> dict[str, Any]:
    """`short`: there is little room for the state's line; `ring`: the progress is drawn, and not said in it."""
    state = parts["state"]
    phase = _choice(state, {s: s for s in STATES}, "'idle'")
    said = _choice(state, {s: say[f"printer_{s}"] for s in STATES}, f"state_translated({state!r})")
    text = lambda template: {"template": template, "as": "string"}  # noqa: E731  a file may be named 100
    file = "''"
    if e := parts.get("file"):
        file = (
            f"('' if states({e!r}) in ('unknown', 'unavailable', 'not_printing', 'none') else "
            f"states({e!r}).split('/')[-1] | regex_replace('(\\\\.gcode)?(\\\\.3mf)?$', ''))"
        )
    live = f"{phase} in {LIVE!r}"
    percent = f"(states({parts['done']!r}) | float(0) | round | int) ~ '\u00a0%'" if "done" in parts else "''"
    time = "((m // 60) ~ ' h ' ~ '%02d' | format(m % 60) ~ ' min' if m > 59 else m ~ ' min')"
    left = f"({json.dumps(say['printer_left'])}.replace('{{time}}', {time}) if m > 0 else '')"
    first = f"('' if {phase} == 'run' and m > 0 else {said})" if short else said
    out: dict[str, Any] = {
        "phase": text(f"{{{{ {phase} }}}}"),
        "title": text(f"{{{{ ({file} if {live} else '') or {json.dumps(name)} }}}}"),
        "under": text(
            f"{{% set m = {_minutes(parts)} %}}{{{{ [{first}, {chr(39) * 2 if ring else percent}, {left}] | select | "
            f"join(' · ') if {live} else {said} }}}}"
        ),
        "ask": {"template": "{{ 0 }}"},
    }
    for part in ("done", "nozzle", "nozzle_to", "bed", "bed_to", "chamber", "chamber_to", "layer", "layers"):
        if e := parts.get(part):
            out[part] = {"template": f"{{{{ states({e!r}) | float(0) | round | int }}}}"}
    if e := parts.get("light"):
        out["lamp"] = {"template": f"{{{{ 1 if is_state({e!r}, 'on') else 0 }}}}"}
    if box and (e := parts.get("camera")):
        out["camera"] = {"camera": e, "width": box[0], "height": box[1], "fit": "cover"}
    return out


def _actions(parts: dict[str, str]) -> dict[str, Any]:
    press = {p: ("button.press", parts[p]) for p in ("pause", "resume", "stop", "home") if p in parts}
    if e := parts.get("light"):
        press["light"] = ("light.toggle", e)
    return {p: [{"action": does, "target": {"entity_id": e}}] for p, (does, e) in press.items()}


# --- its picture --------------------------------------------------------------------------
# Lengths are the card's pixels: the layout is made for the size the card has, and made again when that changes.

GAP, EDGE, KEY = 8, 12, 42
OWN = 5  # of the edge, what a card keeps by itself (spec.CARD_PAD)
ROOMY = 250  # a card this high has room for the camera, or for the ring in its place
BESIDE = 640  # and this wide, for the values beside it
_IS_LIVE = " || ".join(f"phase == '{p}'" for p in LIVE)
_NOT_LIVE = " && ".join(f"phase != '{p}'" for p in LIVE)
_QUIET = f"{{{_NOT_LIVE}}}"  # hidden while nothing is printed
_ASKED = f"{{ask == 1 && ({_IS_LIVE})}}"  # hidden while a stop is asked for
ASK = 90  # the question's height: its line and its two keys


def _label(text: str, font: str = "label", color: str = "fg", **more: Any) -> Node:
    return {"type": "label", "text": text, "font": font, "color": color, **more}


def _line(text: str, font: str = "label", color: str = "fg", **more: Any) -> Node:
    return _label(text, font, color, **{"width": "fill", "max-lines": 1, "text-overflow": "ellipsis"} | more)


def _icon(name: str, tint: str, size: int = 22, alt: str = "") -> Node:
    return {
        "type": "image",
        "src": name,
        "alt": alt or name.partition(":")[2],
        "tint": tint,
        "width": size,
        "height": size,
    }


def _row(*children: Node | None, **more: Any) -> Node:
    return {"type": "row", "gap": GAP, "align": "center", **more, "children": [c for c in children if c]}


def _col(*children: Node | None, **more: Any) -> Node:
    return {"type": "col", "gap": 0, **more, "children": [c for c in children if c]}


def _key(nid: str, icon: str, text: str, tap: Any, *, hidden: str = "", loud: str = "", words: bool = False) -> Node:
    ground, ink = (loud, "surface-1") if loud else ("surface-2", "fg")
    return {
        "type": "row", "id": nid, "gap": GAP, "align": "center", "justify": "center", "height": KEY,
        "width": "fill" if words else KEY, "border-radius": "2.5mm", "background-color": ground,
        "while": [{"state": "pressed", "background-opacity": 70}], "on": {"tap": tap},
        **({"hidden": hidden} if hidden else {}),
        "children": [*([_icon(icon, ink, alt=text)] if icon else []), *([_label(text, "label", ink)] if words else [])],
    }  # fmt: skip


def _keys(parts: dict[str, str], say: dict[str, str], *, words: bool, light: bool = True) -> list[Node]:
    """The keys there is a use for now. A stop is asked for first, and its question ends with the print."""
    busy = f"ask == 1 || ({_NOT_LIVE})"
    out = []
    if "pause" in parts:
        hidden = "ask == 1 || phase == 'paused' || (" + _NOT_LIVE + ")" if "resume" in parts else busy
        out.append(_key("pause", "mdi:pause", say["printer_pause"], "pause", hidden=f"{{{hidden}}}", words=words))
    if "resume" in parts:
        out.append(
            _key("resume", "mdi:play", say["printer_resume"], "resume",
                 hidden="{ask == 1 || phase != 'paused'}", loud="accent", words=words)
        )  # fmt: skip
    if "stop" in parts:
        out.append(
            _key("ask_stop", "mdi:stop", say["printer_stop"], {"set": {"ask": 1}}, hidden=f"{{{busy}}}", words=words)
        )
    if "home" in parts:  # a head that is sent home while it prints ruins the print
        out.append(_key("home", "mdi:home", say["printer_home"], "home", hidden=f"{{{_IS_LIVE}}}", words=words))
    if light and "light" in parts:
        out.append(
            _key("light", "{lamp == 1 ? 'mdi:lightbulb' : 'mdi:lightbulb-outline'}", say["printer_light"], "light",
                 hidden="{ask == 1}", words=words)
        )  # fmt: skip
    return out


def _question(say: dict[str, str]) -> Node:
    """In the place of the keys and the state, until it is answered or the print is over."""
    return _col(
        _line(say["printer_stop_ask"], "body"),
        _row(
            _key("stop", "", say["printer_stop_yes"], {"set": {"ask": 0}, "emit": "stop"},
                 loud="danger", words=True),
            _key("keep", "", say["printer_stop_no"], {"set": {"ask": 0}}, words=True),
            width="fill",
        ),
        width="fill", gap=GAP, hidden=f"{{ask != 1 || ({_NOT_LIVE})}}", justify="center",
    )  # fmt: skip


def _values(parts: dict[str, str], say: dict[str, str], *, tall: bool, most: int) -> list[Node]:
    """A field for each value there is, in the order they are looked for."""
    fields = []
    for part, icon in (("nozzle", "printer-3d-nozzle"), ("bed", "radiator"), ("chamber", "thermometer")):
        if part in parts:
            to = f"{part}_to"
            warm = f"{{{to} > 0 ? 'heat' : 'muted'}}" if to in parts else "muted"
            fields.append(
                (icon, warm, say[f"printer_{part}"], f"{{{part}}}°", f"/ {{{to}}}" if to in parts else "", to)
            )
    if "layer" in parts:
        fields.append(
            (
                "layers-triple",
                "muted",
                say["printer_layer"],
                "{layer}",
                "/ {layers}" if "layers" in parts else "",
                "layers",
            )
        )
    out = []
    for icon, tint, name, value, more, key in fields[:most]:
        aim = _label(more, "caption", "muted", hidden=f"{{{key} == 0}}") if more else None
        number = _row(_label(value, "body" if tall else "label"), aim, gap=4, align="end" if tall else "center")
        text = _col(_line(name, "caption", "muted"), number, width="fill", justify="center") if tall else number
        look = {"border-radius": "2.5mm", "background-color": "surface-2"}
        out.append(
            _row(_icon(f"mdi:{icon}", tint, 18, name), text, gap=5, width="fill", height="fill", padding=5,
                 justify="center", **look, **({"hidden": _QUIET} if key == "layers" else {}))
        )  # fmt: skip
    return out


def _ring(size: int, font: str) -> Node:
    return {
        "hidden": _QUIET,
        "type": "arc", "width": size, "height": size, "value": {"$": "done", "min": 0, "max": 100}, "from": 270,
        "to": 270, "arc-width": max(4, size // 11), "arc-knob": False, "arc-color": "accent",
        "track-color": "surface-2",
        "children": [_label("{done}%", font)],
    }  # fmt: skip


def _news(on: str = "fg", soft: str = "muted", font: str = "body") -> Node:
    """What is printed, or the printer's name while nothing is; under it the state and the time left."""
    return _col(_line("{title}", font, on), _line("{under}", "label", soft), width="fill", justify="center", gap=2)


FOOT, INSET = 66, 6  # the field in the camera's lower edge, with what is printed and its keys


def _camera(parts: dict[str, str], say: dict[str, str], w: int, h: int) -> Node:
    """The camera's own picture with the print in its lower edge; without a picture it says since when."""
    wide = w - 2 * INSET
    low = lambda high: {"at": [50, 100 - 100 * (high / 2 + INSET) / h], "width": wide, "height": high}  # noqa: E731
    none = _col(
        _icon("mdi:cctv-off", "muted", 32),
        _line("{camera_since}", "label", "muted", **{"text-align": "center", "max-lines": 2}),
        at=[50, 50 * (h - FOOT - INSET) / h], width="90%", align="center", gap=GAP, hidden="{camera != ''}",
    )  # fmt: skip
    picture = {
        "type": "image", "src": "{camera}", "alt": say["printer_camera"], "fit": "cover", "radius": "2.5mm",
        "at": [50, 50], "width": "100%", "height": "100%", "hidden": "{camera == ''}",
    }  # fmt: skip
    dark = {"background-color": "#0c1216", "background-opacity": 82, "border-radius": "2mm"}
    done = {"type": "box", "height": 4, "width": "{done * 1%}", "background-color": "accent", "border-radius": 2}
    track = {"type": "box", "width": "fill", "height": 4, "border-radius": 2, "background-color": "#59626a"}
    edge = _col(
        _row(_news("#ffffff", "#dfe5ea"), *_keys(parts, say, words=False), width="fill", height=KEY),
        track | {"hidden": _QUIET, "children": [done]} if "done" in parts else None,
        **low(FOOT), padding=8, gap=4, justify="center", hidden=_ASKED, **dark,
    )  # fmt: skip
    asked = _question(say) | low(ASK) | {"padding": 8, "background-color": "surface-1", "border-radius": "2mm"}
    return {
        "type": "box", "id": "camera", "width": w, "height": h, "clip": True, "border-radius": "2.5mm",
        "background-color": "surface-2", "children": [none, picture, edge, asked],
    }  # fmt: skip


def tile(name: str, parts: dict[str, str], say: dict[str, str], w: int, h: int) -> dict[str, Any]:
    """The printer drawn for a card of `w` by `h` pixels: one row on a low card; its camera, or a ring where it has
    none, on a high one, the values under it or beside it."""
    in_w, in_h, box = w - 2 * EDGE, h - 2 * EDGE, None
    ring = "done" in parts and in_w >= 300
    if h < ROOMY:
        small = {"width": "fill", "hidden": _ASKED}
        news, keys, most = _news(), _keys(parts, say, words=False), 4 if in_w >= 420 else 3
        if in_w >= 300:
            head = [_row(_ring(46, "caption") if ring else None, news, *keys, **small)]
        else:  # the words and the keys each take a line, and the values go first
            head, most = [_row(news, **small), _row(*keys, **small)], 2
        rest = in_h - sum(46 + GAP for _ in head)
        chips = _values(parts, say, tall=rest >= 52, most=most) if rest >= 34 else []
        gone = {"hidden": _ASKED} if rest < 60 else {}  # the question takes its place
        root = _col(
            *head, _question(say), _row(*chips, width="fill", height="fill", **gone) if chips else None, gap=GAP
        )
        short = in_w < 420
    else:
        beside, chips = in_w >= BESIDE, _values(parts, say, tall=True, most=4 if in_w >= 420 else 3)
        if "camera" in parts:
            ring = False
            box = (in_w * 6 // 10, in_h) if beside else (in_w, in_h - (52 + GAP if chips else 0))
            picture = _camera(parts, say, *box)
            if beside:
                root = _row(picture, _col(*chips, width="fill", height="fill", gap=GAP) if chips else None, gap=EDGE)
            else:
                root = _col(picture, _row(*chips, width="fill", height=52) if chips else None, gap=GAP)
            short = box[0] < 420
        else:
            size = min(150, in_h - 52 - KEY - 3 * GAP, in_w // 2 - GAP)
            about = [_ring(size, "title") if ring else None, _news(font="title")]
            root = _col(
                _row(*about, width="fill", height="fill", gap=16), _question(say),
                _row(*chips, width="fill", height=52) if chips else None,
                _row(*_keys(parts, say, words=in_w >= 420), width="fill"), gap=GAP,
            )  # fmt: skip
            short = in_w < 420
    root |= {"width": "fill", "height": "fill", "padding": EDGE - OWN}
    bindings = _bindings(name, parts, say, box, short, ring)
    return {"tile": "lumilang", "node": root, "bindings": bindings, "actions": _actions(parts)}


def spec(hass: HomeAssistant, entity_id: str, say: dict[str, str], glass: dict[str, int]) -> dict[str, Any] | None:
    """The card's screen for the printer this entity belongs to; None once there is no such printer."""
    name, parts = parts_of(hass, entity_id)
    if not parts:
        return None
    page = {"layout": "focus", "tiles": [tile(name, parts, say, glass["w"], glass["h"])]}
    return {"header": "none", "theme": "ha", "pages": [page]}
