"""What the Share sheet shares (HA-281): an assistant's version, a screen file, a tile design, or whatever a panel
shows, and each as the files that would leave.

An assistant's version and a screen file go as their document with ports (store_publish.py). A tile design has no
document of its own, so it goes as two things made here. `generator/design.json` is the design with every entity
replaced by a slot (`{{light_1}}`, the same entity the same slot, in its buttons' actions too); an area's screen is
written out into its tiles, and ids of areas and devices, unique ids and who made a tile stay here. `main.lumi.json`
is its first page compiled with made-up entities that keep only what changes how a tile looks, and `state/sample.json`
their made-up values, so no value of this home is in either.
"""  # @req HA-281

from __future__ import annotations

from collections.abc import Callable, Iterable
import copy
from dataclasses import dataclass, field
import json
import re
from types import SimpleNamespace
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import TemplateError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.template import Template
from homeassistant.helpers.translation import async_get_translations
import voluptuous as vol

from . import display as displays, document as documents, icons, theme as looks, vector_icons
from .assist_history import HISTORY
from .assistant_document import async_refusal
from .bindings import SHORT, SOURCES, Binding, convert, parse_bindings, read_out
from .calls import CALL
from .designs import DESIGN_SCHEMA, DESIGNS, board_display, board_ref, pages_of, renamed
from .energy import Setup
from .files import FILES, templated
from .library import LIBRARY
from .lineage import async_shares
from .lumilang import MOST_ENDS, LumiLangError, ends_together, parse_outside
from .outlines import async_outlines
from .screen_samples import samples
from .spec import SIZED_ICONS, Context, async_texts, compile_spec, expand
from .store import StoreError
from .tiles import Entity, states_as_while
from .write_out import WriteOutError, async_write_out

KINDS = ("assist", "design", "file", "panel")
SOURCE = vol.Schema({vol.Required("kind"): vol.In(KINDS), vol.Required("id"): vol.All(str, vol.Length(1, 200))})
FORMAT, KIND = 1, "ha-tiles"
DESIGN_FILE = "generator/design.json"
MAX_SLOTS = 64
MAX_DESIGN = 256 * 1024
SPEC_KEPT = ("title", "theme", "look", "layout", "header", "empty")
PAGE_KEPT = ("title", "layout", "fill")
_ID = re.compile(r"(?<![\w.])([a-z_]+)\.([a-z0-9_]+)(?!\w)")
SLOT = re.compile(r"\{\{([a-z_]{1,40}_[0-9]{1,3})\}\}")
# Case-blind: "Light.Kitchen_Ceiling" typed into a label is still this house's entity id.
_ID_IN_TEXT = re.compile(r"(?i)(?<![\w.])([a-z_]+)\.([a-z0-9_]+)(?!\w)")
# An id of a kind this home has nothing of (any more) is somebody's still. Of those only what is written like a name
# counts: `light.brightness` is a property, `Close the cover.Then` two sentences; the store looks once more.
_KINDS = frozenset(
    re.findall(
        r"\w+",
        """alarm_control_panel automation binary_sensor button calendar camera climate cover device_tracker fan
        humidifier input_boolean input_button input_datetime input_number input_select input_text lawn_mower
        light lock media_player person remote scene script sensor siren switch timer todo vacuum valve water_heater""",
    )
)
_WORDS = frozenset(
    re.findall(
        r"\w+",
        """name title state value unit icon label count id type text url json png svg md on off open close opened closed
        stop start pause set toggle level brightness color colour color_temp effect position tilt temperature target
        setpoint current_temperature humidity mode hvac_mode fan_mode preset preset_mode power speed percentage volume
        muted source play next previous tap hold press change locked unlocked lock unlock turn_on turn_off""",
    )
)
# Where an action names what it reaches by something only this home has.
_PLACES = frozenset({"device_id", "area_id", "floor_id", "label_id"})
# Services a person's own devices or scripts are named in (`notify.mobile_app_…`): said and left out.
_NAMED_SERVICES = frozenset(
    {"notify", "script", "rest_command", "shell_command", "python_script", "pyscript", "esphome", "command_line"}
)
# What a button sends to open a lock or switch an alarm off, however it is named: said and left out.
_CODE = re.compile(
    r"(?i)(?:^|[_-]|user|pass|access|door|lock|alarm)(?:code|pin)s?$|passw|passphrase|pwd|secret|token|api[_-]?key"
)
_LOOKS = ("supported_features", "min", "max", "step", "min_temp", "max_temp", "target_temp_step", "percentage_step")
_LISTS = ("options", "source_list", "sound_mode_list", "preset_modes", "effect_list")
_HVAC = ("off", "heat", "cool", "heat_cool", "auto", "dry", "fan_only")
_COLOUR_MODES = frozenset({"onoff", "brightness", "color_temp", "hs", "xy", "rgb", "rgbw", "rgbww", "white"})
_ON = "on"
_STATES = {
    "light": _ON,
    "switch": "off",
    "input_boolean": _ON,
    "fan": _ON,
    "automation": _ON,
    "binary_sensor": "off",
    "cover": "open",
    "valve": "open",
    "lock": "locked",
    "media_player": "playing",
    "climate": "heat",
    "water_heater": "eco",
    "humidifier": _ON,
    "vacuum": "docked",
    "alarm_control_panel": "disarmed",
    "weather": "partlycloudy",
    "sun": "above_horizon",
    "person": "home",
    "device_tracker": "home",
    "timer": "idle",
    "calendar": "off",
    "todo": "3",
    "update": "off",
    "camera": "idle",
}
_READINGS = {
    "temperature": 21.4,
    "humidity": 48,
    "moisture": 42,
    "battery": 80,
    "power": 320,
    "energy": 4.2,
    "carbon_dioxide": 620,
    "illuminance": 240,
    "atmospheric_pressure": 1013,
    "pressure": 1013,
    "wind_speed": 12,
    "voltage": 230,
    "current": 1.4,
}
_ENERGY = {
    "sensor.demo_solar_power": 3400,
    "sensor.demo_grid_power": -400,
    "sensor.demo_battery_power": -200,
}
WORDS = {"alarm_control_panel": "Alarm", "climate": "Thermostat", "cover": "Blind", "media_player": "Player"}


@dataclass
class Shared:
    """One thing to share: `kind` and `id` of what it is, its lineage (sharing it again makes a new version), the name
    it has here, and either its document (with its own bindings) or its spec."""

    kind: str
    lineage: str
    title: str
    document: dict[str, Any] | None = None
    state: dict[str, Any] = field(default_factory=dict)
    bindings: dict[str, Any] = field(default_factory=dict)
    actions: dict[str, Any] = field(default_factory=dict)
    source: dict[str, Any] | None = None  # {item, version} of the shared design it came from
    spec: dict[str, Any] | None = None
    area_id: str | None = None
    device_id: str | None = None  # the panel showing it, whose room `area: this` is
    display: displays.Display | None = None


def _glass(ref: Any) -> displays.Display | None:
    """The glass a board's name or measures stand for; `480x480` is any glass of that size."""
    if isinstance(ref, str) and (m := re.fullmatch(r"(\d{2,4})x(\d{2,4})", ref)):
        w, h = int(m[1]), int(m[2])
        return next((d for d in displays.BOARDS.values() if (d.w, d.h) == (w, h)), None)
    try:
        return board_display(board_ref(ref)) if ref is not None else None
    except (vol.Invalid, KeyError):
        return None


def _of_file(hass: HomeAssistant, name: str) -> Shared:
    screen = hass.data[FILES].screens.get(name)
    if screen is None:
        raise StoreError("no_entry")
    title = re.sub(r"[-_]+", " ", name.partition(".")[0]).strip().capitalize()
    if screen.spec is not None:
        return Shared("design", f"file:{name}", str(screen.spec.get("title") or title), spec=screen.spec)
    side = screen.sidecar or {}
    pin = side.get("store")
    return Shared(
        "file",
        f"store:{pin['item']}" if pin else f"file:{name}",
        title,
        document=screen.document,
        state=side.get("state") or {},
        bindings=side.get("bindings") or {},
        actions=side.get("actions") or {},
        source={"item": pin["item"], "version": pin["version"]} if pin else None,
    )


def _of_design(hass: HomeAssistant, design_id: str) -> Shared:
    if (design := hass.data[DESIGNS].get(design_id)) is None:
        raise StoreError("no_entry")
    return Shared(
        "design",
        f"design:{design_id}",
        design["name"],
        spec=design["spec"],
        area_id=design.get("area_id"),
        display=_glass(design.get("board")),
    )


def _of_assist(hass: HomeAssistant, entry_id: str) -> Shared:
    if (entry := hass.data[HISTORY].get(entry_id)) is None:
        raise StoreError("no_entry")
    source = entry.get("source")
    own = isinstance(source, dict) and source.get("item")
    copied = source.get("copy") if own else None  # a copy made here is its own lineage, not the item's
    title = entry["document"].get("title") if isinstance(entry.get("document"), dict) else None
    return Shared(
        "assist",
        f"copy:{copied}" if copied else f"store:{source['item']}" if own else f"link:{entry['link']}",
        title if isinstance(title, str) else "",
        document=entry.get("document"),
        state=entry.get("state") or {},
        source=source if isinstance(source, dict) else None,
        display=_glass(entry.get("board")),
    )


def _of_panel(hass: HomeAssistant, panel_id: str) -> Shared:
    from .websocket import _loaded  # it reads this module's callers

    panel = next((p for p in _loaded(hass) if p.panel_id == panel_id), None)
    if panel is None:
        raise StoreError("no_panel")
    screen = panel.screen or {}
    if panel.design:
        shared = _of_design(hass, panel.design)
    elif panel.file:
        shared = _of_file(hass, panel.file)
    elif screen.get("spec"):
        spec = screen["spec"]
        shared = Shared("design", f"panel:{panel_id}", str(spec.get("title") or ""), spec=spec)
    elif isinstance(screen.get("document"), dict):
        shared = Shared(
            "file",
            f"panel:{panel_id}",
            "",
            document=screen["document"],
            state=screen.get("state") or {},
            bindings=screen.get("bindings") or {},
            actions=screen.get("actions") or {},
        )
    else:
        raise StoreError("no_entry")
    shared.display, shared.device_id = panel.display, panel.device_id
    return shared


async def async_source(hass: HomeAssistant, source: dict[str, str]) -> Shared:
    """What `{kind, id}` names, or StoreError: `no_entry`, `no_panel`, `bad_document`."""
    of: dict[str, Callable[[HomeAssistant, str], Shared]] = {
        "assist": _of_assist,
        "design": _of_design,
        "file": _of_file,
        "panel": _of_panel,
    }
    shared = of[source["kind"]](hass, source["id"])
    if shared.spec is None and not isinstance(shared.document, dict):
        raise StoreError("bad_document")
    if shared.source is None:  # a tile design made here from a shared one
        shared.source = (await async_shares(hass)).origins.get(shared.lineage)
    if shared.source is None and source["kind"] == "assist":
        shared.source = await _async_of_screen(hass, hass.data[HISTORY].get(source["id"]).get("screen"))
    return shared


async def _async_of_screen(hass: HomeAssistant, ref: dict[str, Any] | None) -> dict[str, Any] | None:
    """Whose design the screen an edit started from is: its file's pin, or what its design came from."""
    if not ref:
        return None
    if ref["kind"] == "design":
        return (await async_shares(hass)).origins.get(f"design:{ref['id']}")
    screen = hass.data[FILES].screens.get(ref["id"])
    pin = (screen.sidecar or {}).get("store") if screen else None
    if pin:
        return {"item": pin["item"], "version": pin["version"]}
    return (await async_shares(hass)).origins.get(f"file:{ref['id']}")


# --- the entities it names ------------------------------------------------------------------------------------------


def _strings(v: Any) -> Iterable[str]:
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for k, x in v.items():
            if isinstance(k, str):
                yield k
            yield from _strings(x)
    elif isinstance(v, list):
        for x in v:
            yield from _strings(x)


def _known(hass: HomeAssistant, entity_id: str) -> bool:
    return hass.states.get(entity_id) is not None or er.async_get(hass).async_get(entity_id) is not None


def _of_somebody(m: re.Match[str], domains: set[str]) -> bool:
    """Whether a dotted name is an entity's: of a kind this home has, a short name, or one of a kind it lacks."""
    domain, name = m[1].lower(), m[2]
    if domain in domains or SHORT.fullmatch(m[0]):
        return True
    return domain in _KINDS and name.lower() not in _WORDS and not name.isdigit() and not re.match("[A-Z][a-z]*$", name)


def named(hass: HomeAssistant, v: Any) -> list[str]:
    """Every entity of this home a value names, in the order it does, in actions and templates too."""
    found = (f"{m[1]}.{m[2]}" for s in _strings(v) for m in _ID.finditer(s))
    return [e for e in dict.fromkeys(found) if _known(hass, e)]


def used(hass: HomeAssistant, shared: Shared) -> list[str]:
    """Every entity the shared thing shows or its buttons use."""
    if shared.spec is not None:
        return named(hass, _written(hass, shared)[0])
    return named(hass, [shared.document, shared.bindings, shared.actions])


# --- a tile design ----------------------------------------------------------------------------------------------------


def _written(hass: HomeAssistant, shared: Shared) -> tuple[dict[str, Any], bool]:
    """A design's spec with a room's tiles written out, in the fields that may leave; whether an own theme stayed."""
    spec = copy.deepcopy(shared.spec or {})
    if spec.get("area") == "this" and shared.area_id:
        spec["area"] = shared.area_id
    room = "area" in spec
    full = expand(hass, spec, shared.device_id)
    out: dict[str, Any] = {k: spec[k] for k in SPEC_KEPT if spec.get(k) is not None}
    if own_theme := looks.custom_id(str(out.get("theme") or "")) is not None:
        del out["theme"]
    pages = [{"tiles": full.get("tiles") or []}] if room else pages_of(full)
    out["pages"] = [
        {
            **{k: p[k] for k in PAGE_KEPT if p.get(k) is not None},
            "tiles": [
                {k: v for k, v in (t if isinstance(t, dict) else {"entity": t}).items() if k not in ("uid", "made")}
                for t in p.get("tiles") or []
            ],
        }
        for p in pages
    ]
    return out, own_theme


def _personal(call: str) -> bool:
    return call.lower().partition(".")[0] in _NAMED_SERVICES  # HA takes a name in any case


def _codeless(v: Any, left: list[str]) -> Any:
    """What a button sends without the code, PIN or password in it."""
    if isinstance(v, list):
        return [_codeless(x, left) for x in v]
    if not isinstance(v, dict):
        return v
    kept = {k: _codeless(x, left) for k, x in v.items() if not (isinstance(k, str) and _CODE.search(k))}
    if len(kept) != len(v):
        left.append("code")
    return kept


def _renamed(v: Any, old: str, new: str) -> Any:
    """`renamed`, keys too: `scene.apply` names its entities as keys."""
    if isinstance(v, dict):
        return {renamed(k, old, new): _renamed(x, old, new) for k, x in v.items()}
    if isinstance(v, list):
        return [_renamed(x, old, new) for x in v]
    return renamed(v, old, new)


def _everything(step: dict[str, Any]) -> bool:
    """Whether a step reaches `all` of a kind: nobody who opens the design could pick those."""
    return any(
        "all" in (of if isinstance(of, list) else str(of).split(","))
        for held in (step.get("target"), step.get("data"), step)
        if isinstance(held, dict) and (of := held.get("entity_id"))
    )


def _placeless(v: Any, left: list[str]) -> Any:
    """A script's fields without the places of this home."""
    if isinstance(v, list):
        return [_placeless(x, left) for x in v]
    if not isinstance(v, dict):
        return v
    kept = {k: _placeless(x, left) for k, x in v.items() if k not in _PLACES}
    if len(kept) != len(v):
        left.append("place")
    return kept


def _action(hass: HomeAssistant, step: Any, left: list[str]) -> Any:
    """One step of an action without the places of this home; None for a step that reaches something by them alone, or
    whose service carries a name of its own."""
    if isinstance(step, list):
        return [s for x in step if (s := _action(hass, x, left)) is not None]
    if not isinstance(step, dict):
        return step
    call = step.get("action") or step.get("service") or step.get("call")
    if isinstance(call, str) and _personal(call) and not (call.startswith("script.") and _known(hass, call)):
        left.append("service")
        return None
    if _everything(step):
        left.append("all")
        return None
    out: dict[str, Any] = {}
    lost = False
    for k, v in step.items():
        if k in _PLACES:
            lost = True
            continue
        if isinstance(v, dict):
            kept = {x: y for x, y in v.items() if x not in _PLACES}
            lost = lost or len(kept) != len(v)
            v = {x: _action(hass, y, left) if isinstance(y, (dict, list)) else y for x, y in kept.items()}
        elif isinstance(v, list):
            v = _action(hass, v, left)
        out[k] = v
    if lost and not named(hass, {k: v for k, v in out.items() if k not in ("action", "service")}):
        left.append("place")
        return None
    return {k: v for k, v in out.items() if v != {} or k not in ("target",)}


def _sendable(hass: HomeAssistant, tile: dict[str, Any], left: list[str]) -> dict[str, Any]:
    out = {k: _codeless(v, left) if k in ("tap", "hold", "actions", "data") else v for k, v in tile.items()}
    if isinstance(out.get("data"), dict):
        out["data"] = _placeless(out["data"], left)
        if _everything({"data": out["data"]}):
            left.append("all")
            del out["data"]["entity_id"]
    for key in ("tap", "hold"):
        if isinstance(out.get(key), list):
            out[key] = _action(hass, out[key], left) or "none"
    if isinstance(out.get("actions"), dict):
        kept = {k: _action(hass, v, left) for k, v in out["actions"].items()}
        out["actions"] = {k: v for k, v in kept.items() if v}
    return out


def word_for(domain: str, device_class: str | None) -> str:
    """A neutral name for a slot: "Light", "Temperature"; never the entity's own."""
    device_class = "status" if device_class == "enum" else device_class  # one of a few words: "Enum" says nothing
    word = device_class if device_class and domain in ("sensor", "binary_sensor") else WORDS.get(domain, domain)
    return word.replace("_", " ").capitalize()[:60]


def made_up(domain: str, name: str, real: dict[str, Any], entity_id: str) -> Entity:
    """An entity that looks as the real one does and says nothing of it: what a tile's shape depends on is kept, each
    list a person or a device named reads "Option 1", and every value is made up."""
    dc = real.get("device_class")
    dc = dc if isinstance(dc, str) and re.fullmatch(r"[a-z0-9_]{1,40}", dc) else None
    attrs: dict[str, Any] = {k: v for k in _LOOKS if isinstance(v := real.get(k), (int, float))}
    unit = real.get("unit_of_measurement")
    if isinstance(unit, str) and len(unit) <= 12:
        attrs["unit_of_measurement"] = unit
    if dc:
        attrs["device_class"] = dc
    for k in _LISTS:
        if isinstance(real.get(k), list):
            attrs[k] = [f"Option {i + 1}" for i in range(min(len(real[k]), 12))]
    if isinstance(modes := real.get("supported_color_modes"), (list, tuple, set)):
        attrs["supported_color_modes"] = sorted({str(m) for m in modes} & _COLOUR_MODES)
        if set(attrs["supported_color_modes"]) - {"onoff"}:
            attrs["brightness"] = 204
    if isinstance(modes := real.get("hvac_modes"), list):
        attrs["hvac_modes"] = [m for m in _HVAC if m in {str(x) for x in modes}]
    state = _STATES.get(domain, "2026-01-01T12:00:00+00:00" if domain in ("button", "input_button", "scene") else "")
    if domain == "climate":
        attrs |= {"current_temperature": 20.5, "temperature": 21}
        if "temperature_unit" in real and real["temperature_unit"] in ("°C", "°F"):
            attrs["temperature_unit"] = real["temperature_unit"]
        if attrs.get("hvac_modes") and state not in attrs["hvac_modes"]:
            state = attrs["hvac_modes"][-1]
    elif domain == "cover":
        attrs |= {k: 70 for k in ("current_position", "current_tilt_position") if real.get(k) is not None}
    elif domain == "fan" and real.get("percentage") is not None:
        attrs["percentage"] = 50
    elif domain == "media_player":
        attrs |= {"media_title": "Song title", "media_artist": "Artist", "volume_level": 0.4}
    elif domain == "weather":
        unit = real.get("temperature_unit")
        attrs |= {
            "temperature": 64 if unit == "°F" else 18,
            "temperature_unit": unit if unit in ("°C", "°F") else "°C",
            "humidity": 64,
            "wind_speed": 12,
            "wind_speed_unit": "km/h",
        }
    elif domain in ("number", "input_number"):
        low, high = attrs.get("min", 0), attrs.get("max", 100)
        step = attrs.get("step") or 1
        state = f"{round(low + round((high - low) / 2 / step) * step, 4):g}"
    elif domain in ("select", "input_select"):
        state = (attrs.get("options") or ["Option 1"])[0]
    elif domain == "sensor" or not state:
        if attrs.get("options"):
            state = attrs["options"][0]
        elif dc in ("timestamp", "date"):
            state = "2026-01-01T12:00:00+00:00"
        elif unit or dc or real.get("state_class"):
            state = f"{_READINGS.get(dc or '', 50):g}"
        else:
            state = "Text"
    return Entity(entity_id, name, None, dc, attrs, state)


@dataclass
class Neutral:
    """A tile design without this home in it: `design.json`, and its slots' made-up entities by the id they compile
    under (`light.slot_1`)."""

    file: dict[str, Any]
    spec: dict[str, Any]
    entities: dict[str, Entity]
    left_out: list[str]


def neutral(hass: HomeAssistant, shared: Shared) -> Neutral:
    """A tile design as it may leave this home. StoreError `too_many` past MAX_SLOTS entities."""
    left: list[str] = []
    spec, own_theme = _written(hass, shared)
    if own_theme:
        left.append("theme")
    if "document" in (shared.spec or {}) and documents.by_hand(shared.spec):
        left.append("by_hand")
    if (shared.spec or {}).get("grouped"):
        left.append("grouped")
    for page in spec["pages"]:
        page["tiles"] = [_sendable(hass, t, left) for t in page["tiles"]]
    tiles = [t["entity"] for p in spec["pages"] for t in p["tiles"] if t.get("entity")]
    ids = list(dict.fromkeys([*tiles, *named(hass, spec)]))
    if len(ids) > MAX_SLOTS:
        raise StoreError("too_many")
    if len(spec["pages"]) > 1:
        left.append("pages")
    slots, entities, counted, words = [], {}, {}, {}
    hints: dict[str, tuple[str, str | None]] = {}
    for entity_id in ids:
        domain = entity_id.partition(".")[0]
        st = hass.states.get(entity_id)
        dc = st.attributes.get("device_class") if st else None
        hints[entity_id] = (word_for(domain, dc if isinstance(dc, str) else None), dc if isinstance(dc, str) else None)
    total: dict[str, int] = {}
    for word, _dc in hints.values():
        total[word] = total.get(word, 0) + 1
    compiled = copy.deepcopy(spec)
    for entity_id in ids:
        domain = entity_id.partition(".")[0]
        counted[domain] = n = counted.get(domain, 0) + 1
        word, dc = hints[entity_id]
        words[word] = k = words.get(word, 0) + 1
        name = f"{word} {k}" if total[word] > 1 else word
        st = hass.states.get(entity_id)
        made = made_up(domain, name, dict(st.attributes) if st else {}, f"{domain}.slot_{n}")
        slot = f"{domain}_{n}"
        spec = _renamed(spec, entity_id, "{{" + slot + "}}")
        compiled = _renamed(compiled, entity_id, made.entity_id)
        entities[made.entity_id] = made
        slots.append(
            {
                "key": slot,
                "domain": domain,
                **({"device_class": dc} if made.device_class else {}),
                "name_hint": name,
                "required": entity_id in tiles,
            }
        )
    return Neutral({"format": FORMAT, "kind": KIND, "design": spec, "slots": slots}, compiled, entities, left)


_ATTRIBUTES = {
    "brightness": 128,
    "temperature": 21,
    "current_temperature": 21.4,
    "current_position": 60,
    "volume_level": 0.4,
    "percentage": 50,
    "humidity": 48,
}


def sample_of(port: dict[str, Any], guess: Any) -> Any:
    """A made-up value for a port: what a device of its kind says where the document alone says only a word or a
    plain number, the document's own guess (a slider's middle, a list) otherwise."""
    if port.get("attribute"):
        value: Any = _ATTRIBUTES.get(port["attribute"])
    else:
        value = _READINGS.get(port.get("device_class") or "", _STATES.get(port["domain"]))
    if value is None or not (isinstance(guess, str) or (guess == 20 and not isinstance(value, str))):
        return guess
    return value


def _setup(entities: dict[str, Entity]) -> Setup:
    """A made-up home's Energy, for a tile of it: its sensors join `entities`."""
    for entity_id, watts in _ENERGY.items():
        attrs = {"unit_of_measurement": "W", "device_class": "power"}
        entities[entity_id] = Entity(entity_id, "Power", None, "power", attrs, str(watts))
    solar, grid, battery = _ENERGY
    return Setup((solar,), (grid,), (battery,))


def as_read_now(document: dict[str, Any]) -> dict[str, Any]:
    """A document with its looks per state written as `while`: the store refuses the older `states`, as panels do."""
    try:
        return states_as_while(document)
    except (ValueError, TypeError, KeyError, AttributeError):
        return document  # not one to rewrite: the store says what is wrong with it


class _Nowhere:
    """What stands for Home Assistant while a made-up picture's templates run: it holds nothing to read."""

    def __init__(self) -> None:
        self.data: dict[Any, Any] = {}
        self.config = SimpleNamespace(legacy_templates=False)


def _rendered(template: str, entities: dict[str, Entity], nowhere: Any) -> Any:
    """A tile's own template over the made-up entities. It is rendered with no Home Assistant behind it, so it can
    reach no state, area or device of this home: a template that asks for one fails, and its key keeps its default."""

    def states(entity_id: str, _rounded: Any = None, with_unit: bool = False, **_k: Any) -> str:
        if not (e := entities.get(entity_id)):
            return "unknown"
        unit = e.attributes.get("unit_of_measurement") if with_unit else None
        return f"{e.state} {unit}" if unit else (e.state or "unknown")

    def state_attr(entity_id: str, name: str) -> Any:
        return e.attributes.get(name) if (e := entities.get(entity_id)) else None

    return Template(template, nowhere).async_render(
        {
            "states": states,
            "state_attr": state_attr,
            "is_state": lambda e, s: states(e) in (s if isinstance(s, list) else [s]),
            "is_state_attr": lambda e, n, v: state_attr(e, n) == v,
            "has_value": lambda e: states(e) not in ("unknown", "unavailable"),
            "state_translated": lambda e: states(e).replace("_", " ").capitalize(),
        }
    )


def _value(b: Binding, entities: dict[str, Entity], nowhere: Any) -> Any:
    if b.template is not None:
        try:
            return convert(b, _rendered(b.template.template, entities, nowhere))
        except (TemplateError, AttributeError, TypeError, ValueError):
            return b.default
    if b.entity_id and (e := entities.get(b.entity_id)):
        raw = e.attributes.get(b.attribute) if b.attribute else e.state
        return read_out(b, raw, e.attributes, lambda: str(raw)) if b.as_type in ("reading", "unit") else convert(b, raw)
    return b.default


async def async_picture(
    hass: HomeAssistant, found: Neutral, display: displays.Display
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The design's first page as a document with the sample values it is drawn with, from made-up entities only."""
    texts = await async_texts(hass)
    entities = dict(found.entities)
    tiles = [t for p in found.spec["pages"] for t in p["tiles"]]
    domains = {e.domain for e in entities.values()}
    translations = await async_get_translations(hass, hass.config.language, "entity_component", domains)
    names = vector_icons.names_in(found.spec) | SIZED_ICONS | {icons.mdi_name(t.get("icon")) for t in tiles}
    ctx = Context(
        entities,
        translations,
        "°C",
        texts,
        hass.data.get(LIBRARY),
        {},
        _setup(entities) if any(t.get("tile") == "energy" for t in tiles) else None,
        await async_outlines(hass, names - {""}),
    )
    theme = found.spec.get("theme") or looks.DEFAULT_THEME
    colours = None if display.paper else looks.look_message(theme, None, looks.message(None))
    screen = compile_spec(found.spec, display, ctx, None, 0, colours)
    # A raw tile's own templates are the person's: they get the document's samples, and are never run for this.
    raw = {t.get("tile") == "lumilang" for t in tiles} == {True}
    bound = parse_bindings(hass, screen["bindings"])
    guessed = samples(screen["document"])
    nowhere = _Nowhere()
    values = {b.key: v for b in bound if (v := guessed.get(b.key) if raw else _value(b, entities, nowhere)) is not None}
    try:
        document = await async_write_out(hass, screen["document"])
    except WriteOutError as err:
        raise StoreError("bad_document") from err
    return as_read_now(document), {**screen["state"], **values}


# --- a shared tile design, opened -------------------------------------------------------------------------------------

SLOT_SCHEMA = vol.Schema(
    {
        vol.Required("key"): vol.All(str, vol.Match(r"^[a-z_]{1,40}_[0-9]{1,3}$")),
        vol.Required("domain"): vol.All(str, vol.Match(r"^[a-z_]{1,40}$")),
        vol.Optional("device_class"): vol.All(str, vol.Match(r"^[a-z0-9_]{1,40}$")),
        vol.Optional("name_hint", default=""): vol.All(str, vol.Length(max=80)),
        vol.Optional("required", default=True): bool,
    }
)
FILE_SCHEMA = vol.Schema(
    {
        vol.Required("format"): 1,
        vol.Required("kind"): KIND,
        vol.Required("design"): vol.Schema(
            {vol.Required("pages"): [dict], **{vol.Optional(k): object for k in SPEC_KEPT}}
        ),
        vol.Required("slots"): vol.All([SLOT_SCHEMA], vol.Length(max=MAX_SLOTS)),
    }
)


def _filled(design: dict[str, Any], given: Callable[[str], str]) -> Any:
    def put(v: Any) -> Any:
        if isinstance(v, str):
            return SLOT.sub(lambda m: given(m[1]), v)
        if isinstance(v, dict):
            return {put(k): put(x) for k, x in v.items()}
        return [put(x) for x in v] if isinstance(v, list) else v

    return put(design)


_VALUE = re.compile(r"\{\{\s*value\s*(?:\|\s*(?:int|float|round)\s*(?:\(\s*\d*\s*\))?\s*)*\}\}")


# Keys of a step's data that name what runs or what is reached: no template stands there, the control's value neither.
_NAMES = _PLACES | {"entity_id", "entity_ids", "entities", "action", "service", "scene", "event"}


# A field that says what is reached.
_NAMING = re.compile(r"entit|members|^(device|area|floor|label)_ids?$|^(topic|addon|app)$")


def _said(step: Any) -> Any:
    """A call mapping (calls.py) as the step it stands for, its `from` aside; anything else as it is."""
    if not isinstance(step, dict) or "call" not in step:
        return step
    data = step.get("data") if isinstance(step.get("data"), dict) else {}
    if "field" in step:
        data = {**data, str(step["field"]): "{{ value }}"}
    out = {"action": step["call"], **({"data": data} if data else {})}
    return {**out, "target": step["target"]} if "target" in step else out


def _runs(v: Any, data: bool = False) -> bool:
    """Whether a value holds a template Home Assistant would run, slots aside. The control's own value may stand as a
    value of a step's `data` and nowhere else: what a step runs and reaches is read from the list of steps."""
    if isinstance(v, str):
        text = SLOT.sub("sensor.slot", v)  # as it is filled: taking a slot out could join what hides a template
        if data:
            text = _VALUE.sub("", text)
        return "{{" in text or "{%" in text or "{#" in text
    if isinstance(v, list):
        return any(_runs(x, data) for x in v)
    if not isinstance(v, dict):
        return False
    return any(
        _runs(k)
        or _runs(x, k not in _NAMES and not _NAMING.search(str(k)) and (data or (k == "data" and isinstance(x, dict))))
        for k, x in v.items()
    )


def _harmless(design: dict[str, Any]) -> int:
    """A stranger's design without what the person opening it would not have chosen, in place: the templates Home
    Assistant would run for it (those could carry what this home reports out of it, in an action's data or a picture's
    address) and an alarm's keys, which the person switches on in the editor. How many parts went."""
    gone = 0

    def steps(v: list[Any]) -> list[Any]:
        nonlocal gone
        kept = [x for x in v if not _runs(_said(x))]
        gone += len(v) - len(kept)
        return kept

    for page in design["pages"]:
        for tile in page.get("tiles") if isinstance(page.get("tiles"), list) else []:
            if not isinstance(tile, dict):
                continue
            # Another home's registry id, which would bind the tile to the entity that has it here; a draft's name.
            tile.pop("uid", None)
            tile.pop("made", None)
            if tile.pop("write", None):  # @req HA-74
                gone += 1
            for on in ("tap", "hold"):
                if isinstance(tile.get(on), list):
                    tile[on] = steps(tile[on]) or "none"
            if isinstance(tile.get("actions"), dict):
                kept = {k: steps(v if isinstance(v, list) else [v]) for k, v in tile["actions"].items()}
                tile["actions"] = {k: v for k, v in kept.items() if v}
            if isinstance(tile.get("data"), dict) and _runs(tile["data"], True):
                del tile["data"]
                gone += 1
            if isinstance(bindings := tile.get("bindings"), dict):
                own = {k: b for k, b in bindings.items() if not _runs(b) and not (isinstance(b, dict) and templated(b))}
                gone += len(bindings) - len(own)
                tile["bindings"] = own
    return gone


_GLUED = re.compile(rf"[\w.]{SLOT.pattern}|{SLOT.pattern}\w")  # a slot made part of another id
_SCRIPT_SERVICES = frozenset({"turn_on", "turn_off", "toggle", "reload"})  # any other `script.x` runs the script x
_SOURCE_KEYS = ("entity_id", "camera", "forecast", "history", "battery_entity", *SOURCES)
_BOUND = re.compile(rf"{SLOT.pattern}(\.[a-z0-9_]+)?")


def _slot(v: Any) -> bool:
    return isinstance(v, str) and SLOT.fullmatch(v.strip()) is not None


def _unpicked(design: dict[str, Any], hass: HomeAssistant) -> bool:
    """Whether a shared design shows or reaches something that is no slot, so the person opening it would not have
    picked it: an entity written out, `all`, a place, a script by its service name."""
    domains = {s.domain for s in hass.states.async_all()}

    def written(text: str) -> bool:
        if _GLUED.search(text):
            return True
        return any(
            _known(hass, m[0])
            or (_of_somebody(m, domains) and (m[2] not in _WORDS or SHORT.fullmatch(m[0]) is not None))
            for m in _ID_IN_TEXT.finditer(SLOT.sub(" ", text))
        )

    def reaches(v: Any, step: bool) -> bool:
        if isinstance(v, str):
            return written(v)
        if isinstance(v, list):
            return any(reaches(x, step) for x in v)
        if not isinstance(v, dict):
            return False
        if step and "call" in v:
            if {"action", "service"} & set(v):
                return True
            CALL(v)
            v = _said(v)
        return any(written(str(k)) or entry(v, k, x, step) for k, x in v.items())

    def entry(of: dict[str, Any], k: str, x: Any, step: bool) -> bool:
        if x in (None, "", []):
            return False
        if k in ("entity_id", "entity_ids"):
            many = x.split(",") if isinstance(x, str) else x if isinstance(x, list) else [x]
            return not all(_slot(one) for one in many)
        if k in _PLACES:
            return True
        if step and k == "service_template":
            return True
        if step and k in ("action", "service") and isinstance(x, str):
            # A service's own name, but not one that is a person's own script, device or command: sharing drops those.
            domain, _, name = x.lower().partition(".")
            own = _personal(x) and not (domain == "script" and name in _SCRIPT_SERVICES)
            return _GLUED.search(x) is not None or own
        if k in ("trigger", "condition", "platform") and isinstance(x, str):  # `light.turned_on` names no entity
            return _known(hass, x) or _GLUED.search(x) is not None
        if step and k == "scene" and not {"action", "service"} & set(of):
            return not _slot(x)
        return reaches(x, step and k not in ("data", "event_data", "variables"))

    def bound(b: Any) -> bool:
        if isinstance(b, str):
            return _BOUND.fullmatch(b) is None
        return not isinstance(b, dict) or any(k in b and not _slot(b[k]) for k in _SOURCE_KEYS)

    def tile(t: Any) -> bool:
        if not isinstance(t, dict):
            return not _slot(t)
        if "entity" in t and not _slot(t["entity"]):
            return True
        if any(reaches(t.get(k), False) for k in ("node", "while", "data")):
            return True
        if isinstance(t.get("bindings"), dict) and any(bound(b) for b in t["bindings"].values()):
            return True
        actions = t.get("actions")
        steps = [t.get("tap"), t.get("hold"), *(actions.values() if isinstance(actions, dict) else [])]
        return any(isinstance(s, (list, dict)) and reaches(s, True) for s in steps)

    return any(tile(t) for p in design["pages"] if isinstance(p.get("tiles"), list) for t in p["tiles"])


def _checked(spec: dict[str, Any]) -> dict[str, Any]:
    return DESIGN_SCHEMA({"name": "x", "spec": spec})["spec"]


async def async_opened(hass: HomeAssistant, raw: bytes) -> dict[str, Any]:
    """A shared `design.json`, which a stranger wrote: its shape, sizes and every field checked by the schema a design
    of this home is saved with, before anything reads it. StoreError `bad_design`, `needs_newer`."""
    if len(raw) > MAX_DESIGN:
        raise StoreError("bad_design")
    try:
        file = json.loads(raw)
    except (ValueError, UnicodeDecodeError, RecursionError) as err:
        raise StoreError("bad_design") from err
    if not isinstance(file, dict) or ends_together(file) > MOST_ENDS:
        raise StoreError("bad_design")
    if type(file.get("format")) is int and file["format"] > FORMAT:
        raise StoreError("needs_newer")
    try:
        file = FILE_SCHEMA(file)
        slots = {s["key"]: s for s in file["slots"]}
        asked = {m for s in _strings(file["design"]) for m in SLOT.findall(s)}
        if len(slots) != len(file["slots"]) or not asked <= set(slots):
            raise vol.Invalid("a slot is named twice or not at all")
        file["left_out"] = _harmless(file["design"])
        if _unpicked(file["design"], hass):
            raise vol.Invalid("an entity is not a slot")
        spec = _checked(_filled(file["design"], lambda k: f"{slots[k]['domain']}.slot"))
        for tile in (t for p in spec["pages"] for t in p["tiles"] if isinstance(t.get("node"), dict)):
            # A drawn tile whose picture could be a link is refused as an assistant's document is.
            drawn = parse_outside({"lumilang": 1, "id": "tile", "root": tile["node"]})
            if await async_refusal(hass, drawn, {"bindings": tile.get("bindings") or {}}):
                raise vol.Invalid("a drawn tile shows a picture from outside")
    except (vol.Invalid, LumiLangError) as err:
        raise StoreError("bad_design") from err
    return file


def ports_of(file: dict[str, Any]) -> list[dict[str, Any]]:
    """A shared design's slots as the ports a person maps, one entity each."""
    return [
        {
            "key": s["key"],
            "direction": "in",
            "domain": s["domain"],
            "required": s["required"],
            "name_hint": s["name_hint"],
            **({"device_class": s["device_class"]} if s.get("device_class") else {}),
        }
        for s in file["slots"]
    ]


# Where one step of an action holds more of them, and what says nothing of what a step does.
_STEPS = ("choose", "default", "then", "else", "repeat", "sequence", "parallel")
_ASIDE = frozenset({"action", "service", "alias", "metadata", "enabled", "continue_on_error", "response_variable"})
_WAITS = frozenset({"delay", "condition", "wait_template", "wait_for_trigger"})


def _reaches(step: dict[str, Any]) -> list[str]:
    """What a step reaches that is no slot, so nobody chose it: `all`, an entity, a device or an area by its id."""
    found: list[str] = []
    for held in (step.get("target"), step.get("data"), step):
        for key in ("entity_id", *sorted(_PLACES)) if isinstance(held, dict) else ():
            of = held.get(key)
            for one in of.split(",") if isinstance(of, str) else of if isinstance(of, list) else []:
                if (one := str(one).strip()) and not SLOT.fullmatch(one):
                    found.append(one if key == "entity_id" else f"{key.removesuffix('_id')} {one}")
    return list(dict.fromkeys(found))


def _calls(v: Any) -> Iterable[dict[str, Any]]:
    """Every step in `v` that does something, whole: a person can only agree to what they were shown."""
    if isinstance(v, list):
        for x in v:
            yield from _calls(x)
    if not isinstance(v, dict):
        return
    v = _said(v)
    data = {k: x for k, x in v.items() if k not in _ASIDE and k not in _STEPS and k != "target" and x not in (None, {})}
    call = v.get("action") or v.get("service")
    if not isinstance(call, str):
        if "device_id" in v:
            call = f"{data.pop('domain', 'device')}.{data.pop('type', '?')}"
        elif kind := next((k for k in ("event", "scene") if k in v), None):
            call = f"{kind}: {data.pop(kind)}"
        elif data and not _WAITS & set(v) and not any(k in v for k in _STEPS):
            call = next(iter(data))
    if isinstance(call, str):
        shown = data.get("data", data) if set(data) <= {"data"} else data
        yield {
            "call": call,
            "slots": sorted({m for s in _strings(v) for m in SLOT.findall(s)}),
            "reaches": _reaches(v),
            "data": json.dumps(shown, ensure_ascii=False) if shown else "",
        }
    for k in _STEPS:
        yield from _calls(v.get(k))


def actions_of(file: dict[str, Any]) -> list[dict[str, Any]]:
    """Every action the design's buttons run beyond their own entity: `{tile, on, call, slots, reaches, data}`, to be
    read by the person before anything is made. Nothing is cut: what was left out could hide what a button does."""
    out = []
    for page in file["design"]["pages"]:
        for tile in page.get("tiles") or []:
            if not isinstance(tile, dict):
                continue
            name = str(tile.get("name") or tile.get("entity") or tile.get("tile") or "")[:80]
            fields = tile.get("data") if isinstance(tile.get("data"), dict) else {}
            if field := tile.get("field"):
                fields = {**fields, str(field): "{{ value }}"}
            if fields:  # a script's own fields, set by the design
                of = str(tile.get("entity") or "")
                slots = {m for s in _strings(fields) for m in SLOT.findall(s)} - set(SLOT.findall(of))
                out.append(
                    {
                        "tile": name,
                        "on": "data",
                        "call": of,
                        "slots": sorted(slots),
                        "reaches": _reaches({"data": fields}),
                        "data": json.dumps(fields, ensure_ascii=False),
                    }
                )
            for on in ("tap", "hold", "actions"):
                does = tile.get(on)
                does = list(does.values()) if on == "actions" and isinstance(does, dict) else does
                if isinstance(does, list):
                    out += [{"tile": name, "on": on, **c} for c in _calls(does)]
    return out


def filled(file: dict[str, Any], mapping: dict[str, str]) -> dict[str, Any]:
    """The design's spec with this home's entities in its slots; a slot nobody filled keeps a name no entity has, and
    its tile shows it as missing. StoreError `bad_design` where the result is no design."""
    slots = {s["key"]: s for s in file["slots"]}
    try:
        return _checked(_filled(file["design"], lambda k: mapping.get(k) or f"{slots[k]['domain']}.not_chosen"))
    except (vol.Invalid, KeyError) as err:
        raise StoreError("bad_design") from err
