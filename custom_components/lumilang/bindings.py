"""Entity bindings: LumiLang state keys that follow HA entity states.

A binding is one of
    "light.kitchen"                       the entity's state
    "light.kitchen.brightness"            one of its attributes
    "{{ states('sensor.t') | round(1) }}" a template
    {"entity_id": ..., "attribute": ..., "as": "bool|number|string|state|reading|unit|auto",
     "map": {"on": "On"}, "default": ...}  or {"template": ..., ...}
                                          `state` is `auto` that also says `unavailable` and `unknown`; `reading` and
                                          `unit` are a measured value as HA writes it, in two parts (reading.py), with
                                          "decimal": "," and "percent": "{n} %"
    {"entity_id": ..., "scale": [0, 255, 0, 100], "step": 1, "unit": "°F"}
                                          a number in the screen's unit (HA's converters), on its range (clamped),
                                          to its step (R77)
    {"camera": "camera.door", "width": 240, "height": 135, "fit": "contain|cover|fill|none", "pace": 15}
                                          a link to the camera's frame, or a media player's artwork
                                          (camera_feed.py); the glass by default; `pace` (s) only slows it. A camera's
                                          key goes empty while there is no current picture, `<key>_since` saying why.
                                          Their `entity_picture` is the same
    {"forecast": "weather.home", "part": "highs", "days": 7, "names": [...], "map": {...}}
                                          one array of the daily forecast (forecast.py)
    {"entity_id": "weather.home", "as": "string", "translate": true}
                                          the state in Home Assistant's own words for it, in its language (a `map` wins)
    {"forecast": "weather.home", "type": "hourly", "part": "pos", "hours": 12, "offset": 12}
                                          `hours` of the next 24 hours from the hour running now, one part of the hourly
                                          forecast (forecast.py): temperature curve and rain, on the whole day's scale
    {"history": "sensor.humidity", "part": "read5", "unit": "%", "decimal": ","}
                                          one part of the last 24 hours (history.py)
    {"calendar": "calendar.family", "part": "titles", "count": 4, "within_hours": 48}
                                          one array of the coming events (agenda.py); more kinds read the same way
                                          (sources.py)
    {"person": "person.anna", "part": "distance"}
                                          where they are: zone, distance from home, since when (person.py)
    {"sun": "sun.sun", "part": "arc"}
                                          the sun's day: rise, set, length, elevation, a 12-bar arc, the slot now
                                          (daylight.py, computed from the house's place)
    {"todo": "todo.shopping", "part": "titles", "count": 5}
                                          a to-do list's first items, open ones first (todo.py)
    {"vacuum": "vacuum.robot", "part": "battery", "battery_entity": "sensor.robot_battery"}
                                          a vacuum's or lawn mower's state or battery (`87%`) as a text (robot.py)
    {"energy": "zone.home", "part": "grid"}
                                          today's kWh since midnight as a text: grid, solar, home or export, from the
                                          Energy preferences (energy_day.py)
    {"alarm": "alarm_control_panel.home", "part": "state"}
                                          an alarm panel's state, or `by` (changed_by), as texts (alarm_panel.py)
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Container, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from functools import partial
import logging
import math
import re
from typing import Any

from homeassistant.components.sensor import async_rounded_state
from homeassistant.components.weather import WeatherEntityFeature
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError, TemplateError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import (
    TrackTemplate,
    TrackTemplateResult,
    async_track_state_change_event,
    async_track_template_result,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.template import Template
from homeassistant.helpers.translation import async_get_cached_translations
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import (
    DistanceConverter,
    DurationConverter,
    EnergyConverter,
    MassConverter,
    PowerConverter,
    PressureConverter,
    SpeedConverter,
    TemperatureConverter,
    VolumeConverter,
)
import voluptuous as vol

from . import (
    agenda,
    alarm_panel,
    daylight,
    energy_day,
    forecast as forecasts,
    history as histories,
    person,
    reading as readings,
    robot,
    todo,
)
from .camera_feed import FITS, async_bind, picture_styles
from .own_picture import DOMAINS as WITH_PICTURE, PICTURE, is_pictured
from .sources import Source
from .values import SHORT, numeric_keys_in, short_name

_LOGGER = logging.getLogger(__name__)

PICTURED = ("camera", "media_player")  # what camera_feed.py has a picture of
AS_TYPES = ("auto", "bool", "number", "string", "state", "reading", "unit")
FORECAST_EVERY = timedelta(minutes=30)  # a forecast changes slowly; this also turns "Today" over within the half hour
FORECASTS = ("daily", "hourly")  # a forecast binding's `type`
SOURCES: dict[str, Source] = {
    s.key: s
    for s in (
        agenda.SOURCE,
        alarm_panel.SOURCE,
        daylight.SOURCE,
        energy_day.SOURCE,
        person.SOURCE,
        robot.SOURCE,
        todo.SOURCE,
    )
}  # the bindings a read computes (sources.py)
FORECAST_SETTLE = timedelta(minutes=5)  # the entity's own updates ask again, at most this often
HISTORY_EVERY = timedelta(minutes=5)  # the hour running now moves; a sensor's own updates ask again at most this often
ICON = re.compile(r"mdi:[a-z0-9]+(?:-[a-z0-9]+)*")
ADDRESS = re.compile(r"\s*(https?:|//)", re.IGNORECASE)  # an address, whether or not a panel would fetch it
TRUTHY = frozenset(
    {"on", "true", "open", "opening", "home", "playing", "unlocked", "active", "heat", "cool", "heat_cool", "auto"}
)

BINDING_SCHEMA = vol.Any(
    cv.string,
    vol.Schema(
        {
            vol.Exclusive("entity_id", "source"): cv.entity_id,
            vol.Exclusive("template", "source"): cv.string,
            vol.Exclusive("camera", "source"): cv.entity_domain(PICTURED),
            vol.Exclusive("forecast", "source"): cv.entity_domain("weather"),
            vol.Exclusive("history", "source"): cv.entity_id,
            **{
                vol.Exclusive(k, "source"): cv.entity_domain(s.domains[0] if len(s.domains) == 1 else s.domains)
                for k, s in SOURCES.items()
            },
            vol.Optional("part"): vol.In(
                (
                    *forecasts.PARTS,
                    *forecasts.HOURLY_PARTS,
                    *histories.PARTS,
                    *(p for s in SOURCES.values() for p in s.parts),
                )
            ),
            vol.Optional("count"): vol.All(vol.Coerce(int), vol.Range(min=1, max=64)),
            vol.Optional("battery_entity"): cv.entity_domain("sensor"),
            vol.Optional("within_hours"): vol.All(vol.Coerce(int), vol.Range(min=1, max=24 * 366)),
            vol.Optional("type"): vol.In(FORECASTS),
            vol.Optional("hours"): vol.All(vol.Coerce(int), vol.Range(min=1, max=forecasts.WINDOW)),
            vol.Optional("offset"): vol.All(vol.Coerce(int), vol.Range(min=0, max=forecasts.WINDOW - 1)),
            vol.Optional("unit"): str,
            vol.Optional("decimal"): vol.All(str, vol.Length(min=1, max=1)),
            vol.Optional("percent"): str,
            vol.Optional("days"): vol.All(vol.Coerce(int), vol.Range(min=1, max=forecasts.MAX_DAYS)),
            vol.Optional("names"): vol.All([cv.string], vol.Length(min=8, max=8)),
            vol.Inclusive("width", "box"): vol.All(vol.Coerce(int), vol.Range(min=1, max=4096)),
            vol.Inclusive("height", "box"): vol.All(vol.Coerce(int), vol.Range(min=1, max=4096)),
            vol.Optional("fit", default="contain"): vol.In(FITS),
            vol.Optional("pace"): vol.All(vol.Coerce(float), vol.Range(min=1, max=3600)),
            vol.Optional("attribute"): cv.string,
            vol.Optional("as", default="auto"): vol.In(AS_TYPES),
            vol.Optional("map"): {cv.string: object},
            vol.Optional("translate"): bool,
            vol.Optional("default"): object,
            vol.Optional("scale"): vol.All([vol.Coerce(float)], vol.Length(min=4, max=4)),
            vol.Optional("step"): vol.All(vol.Coerce(float), vol.Range(min=0, min_included=False)),
        }
    ),
)
BINDINGS_SCHEMA = vol.Schema({cv.string: BINDING_SCHEMA})


@dataclass
class Binding:
    """One state key and where its value comes from."""

    key: str
    entity_id: str | None = None
    attribute: str | None = None
    template: Template | None = None
    as_type: str = "auto"
    mapping: dict[str, Any] | None = None
    default: Any = None
    camera: str | None = None
    box: tuple[int, int] | None = None
    fit: str = "contain"
    pace: float | None = None
    forecast: str | None = None  # a weather entity: `part` of its first `days` days of daily forecast
    part: str = "days"
    days: int = forecasts.MAX_DAYS
    kind: str = "daily"  # "hourly": `part` of `hours` hours from `offset` of the next 24 instead (forecast.py)
    hours: int = forecasts.WINDOW
    offset: int = 0
    names: list[str] | None = None
    history: str | None = None  # a sensor: `part` of its last 24 hours (history.py)
    unit: str = ""
    decimal: str | None = "."  # an hourly forecast's, None: the language's
    source: str | None = None  # a key of SOURCES: `subject` is read for `part` (sources.py), with these `args`
    subject: str | None = None
    args: dict[str, Any] = field(default_factory=dict)
    shape: Shape | None = None  # an entity's number fitted to the screen's unit and range (R77)

    @property
    def entity(self) -> str | None:
        """The entity whose state this binding follows or reads, if any."""
        return self.entity_id or self.camera or self.forecast or self.history or self.subject


def _is_picture(b: Binding) -> bool:
    """Whether it reads the picture of a camera or a player as such, and not whether there is one (a map)."""
    domain = (b.entity_id or "").partition(".")[0]
    return (
        b.attribute == "entity_picture" and domain in PICTURED and b.mapping is None and b.as_type in ("auto", "string")
    )


def parse_bindings(hass: HomeAssistant, raw: dict[str, Any]) -> list[Binding]:
    """Validated bindings; raises vol.Invalid."""
    out = []
    for key, spec in BINDINGS_SCHEMA(raw or {}).items():
        if isinstance(spec, str):
            spec = {"template": spec} if "{{" in spec or "{%" in spec else _entity_spec(spec)
        b = Binding(
            key,
            spec.get("entity_id"),
            spec.get("attribute"),
            None,
            spec.get("as", "auto"),
            spec.get("map"),
            spec.get("default"),
        )
        if _is_picture(b):  # its address is Home Assistant's own, with a token in it: the panel gets a link it can load
            b.camera, b.entity_id, b.attribute = b.entity_id, None, None
        if spec.get("translate") and b.entity_id:
            b.mapping = state_words(hass, b.entity_id.split(".")[0]) | (b.mapping or {})
        b.args = {k: spec[k] for k in ("decimal", "percent") if k in spec}
        if b.entity_id and (shape := shape_of(spec)) is not None:
            b.shape = shape
        if "template" in spec:
            b.template = Template(spec["template"], hass)
        elif "camera" in spec:
            b.camera, b.fit, b.pace = spec["camera"], spec["fit"], spec.get("pace")
            b.box = (spec["width"], spec["height"]) if "width" in spec else None
        elif "forecast" in spec:
            b.forecast, b.kind = spec["forecast"], spec.get("type", "daily")
            if b.kind == "hourly":
                b.part, b.hours, b.offset = (
                    spec.get("part", "pos"),
                    spec.get("hours", forecasts.WINDOW),
                    spec.get("offset", 0),
                )
                if b.part not in forecasts.HOURLY_PARTS or "days" in spec or "names" in spec:
                    raise vol.Invalid(f"binding {key}: an hourly forecast has no part {b.part!r}, days or names")
                if b.offset + b.hours > forecasts.WINDOW:
                    raise vol.Invalid(f"binding {key}: {b.hours} hours from {b.offset} runs past {forecasts.WINDOW}")
                b.decimal = spec.get("decimal")
                if b.default is None:
                    b.default = forecasts.hourly_empty(b.part, b.hours)
            else:
                b.part = spec.get("part", "days")
                if b.part not in forecasts.PARTS or "hours" in spec or "offset" in spec:
                    raise vol.Invalid(f"binding {key}: a daily forecast has no part {b.part!r}, hours or offset")
                b.days, b.names = spec.get("days", forecasts.MAX_DAYS), spec.get("names")
                if b.default is None:
                    b.default = forecasts.empty(b.part, b.days)
        elif "history" in spec:
            b.history, b.part = spec["history"], spec.get("part", "first")
            if b.part not in histories.PARTS:
                raise vol.Invalid(f"binding {key}: a history has no part {b.part!r}")
            b.unit, b.decimal = spec.get("unit", ""), spec.get("decimal", ".")
            if b.default is None:
                b.default = histories.empty(b.part)
        elif src := next((s for k, s in SOURCES.items() if k in spec), None):
            b.source, b.subject, b.part = src.key, spec[src.key], spec.get("part", src.parts[0])
            if b.part not in src.parts:
                raise vol.Invalid(
                    f"binding {key}: a {src.key} has no part {b.part!r}; its parts are {', '.join(src.parts)}"
                )
            b.args = src.options(key, spec)
            if b.default is None:
                b.default = src.empty(b.part, b.args)
        elif not b.entity:
            raise vol.Invalid(
                f"binding {key}: needs entity_id, template, camera, forecast, history or a {', '.join(SOURCES)}"
            )
        out.append(b)
    return out


# The domains whose state is on or off: read as a number by a document, 1 or 0, as a tile's bindings give it.
TWO_STATE = frozenset(
    {"automation", "binary_sensor", "fan", "humidifier", "input_boolean", "light", "remote", "siren", "switch"}
)
ON_OFF = {"on": 1, "off": 0}


def numeric_keys(document: Any) -> set[str]:
    """The keys a document reads as numbers: those a value string does arithmetic or a compare with (`{level > 5}`),
    and a `{"$": key}` with a number beside it (`min`, `max`)."""
    found: set[str] = set()

    def walk(v: Any) -> None:
        if isinstance(v, str):
            found.update(numeric_keys_in(v))
        elif isinstance(v, dict):
            key = v.get("$")
            if isinstance(key, str) and any(
                isinstance(x, (int, float)) and not isinstance(x, bool) for k, x in v.items() if k != "$"
            ):
                found.add(key)
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(document)
    return found


def short_names(hass: HomeAssistant) -> dict[str, list[str]]:
    """The home's entities by short name: read once where many names are looked up."""
    out: dict[str, list[str]] = {}
    for e in hass.states.async_entity_ids():
        out.setdefault(short_name(e), []).append(e)
    return out


def named_entity(hass: HomeAssistant, name: str, short: dict[str, list[str]] | None = None) -> State | None:
    """The entity an id or a short name means; none for a short name two entities share."""
    if not SHORT.fullmatch(name):
        return hass.states.get(name)
    if short is None:
        found = [e for e in hass.states.async_entity_ids() if short_name(e) == name]
    else:
        found = short.get(name, [])
    return hass.states.get(found[0]) if len(found) == 1 else None


def pictures_named(hass: HomeAssistant, keys: Iterable[str], held: Container[str]) -> dict[str, str]:
    """The bindings of the keys that are a camera's, an image's or a player's picture (`camera.door.entity_picture`)
    and that nothing in `held` fills, there now or not. A short name no entity has stands for itself."""
    out: dict[str, str] = {}
    for key in keys:
        name, dot, attribute = key.rpartition(".")
        if key in held or f"{dot}{attribute}" != PICTURE or not is_pictured(name):
            continue
        meant = named_entity(hass, name) if SHORT.fullmatch(name) else None
        if meant is None or meant.domain in WITH_PICTURE:
            out[key] = f"{meant.entity_id if meant else name}{PICTURE}"
    return out


def implied(
    hass: HomeAssistant, keys: Iterable[str], numeric: set[str] | frozenset[str] = frozenset()
) -> dict[str, Any]:
    """The bindings a document's own state keys imply where a key names an entity of this house (`light.kitchen`,
    its state) or one of its attributes (`light.kitchen.brightness`): an assistant's document binds entity ids and
    carries no bindings, so without these a panel (and Try it) would get no value for them. A two-state entity reads
    1 or 0 where the document reads the key as a number (`numeric`, numeric_keys), else HA's word for it (`on`); a
    number reads as a number; an entity's short name stands for its id. An entity that is unavailable or unknown says so
    where the document reads its state as text, else a screen would show an unreachable blind as open. A key that names
    nothing here is left out (its sample value, if any, stays)."""
    out: dict[str, dict[str, Any]] = {}
    for key in keys:
        parts = key.split(".")
        if len(parts) not in (2, 3) or (st := named_entity(hass, ".".join(parts[:2]))) is None:
            continue
        if len(parts) == 3:
            if parts[2] in st.attributes:
                out[key] = {"entity_id": st.entity_id, "attribute": parts[2]}
        else:
            two = {"map": dict(ON_OFF)} if st.domain in TWO_STATE else {}
            out[key] = {"entity_id": st.entity_id, **(two if key in numeric else {"as": "state"})}
    return out


def state_words(hass: HomeAssistant, domain: str) -> dict[str, str]:
    """A domain's states in HA's words for them in its language (`entity_component` translations, loaded when its
    entities were), English for a word that has none or whose letters the panel's faces lack."""
    prefix = f"component.{domain}.entity_component._.state."
    found = {}
    for language in ("en", hass.config.language):
        got = async_get_cached_translations(hass, language, "entity_component", domain)
        found |= {k.removeprefix(prefix): v for k, v in got.items() if k.startswith(prefix) and forecasts.drawable(v)}
    return found


def _entity_spec(s: str) -> dict[str, Any]:
    parts = s.split(".")
    if len(parts) == 3:
        return {"entity_id": cv.entity_id(".".join(parts[:2])), "attribute": parts[2]}
    return {"entity_id": cv.entity_id(s)}


def convert(b: Binding, raw: Any, unit: str | None = None) -> Any:
    """A raw state or attribute as the LumiLang value the binding asks for; `unit`, the one the entity reports it in."""
    if isinstance(raw, tuple):  # Home Assistant reads a template's "20,5" as two numbers
        raw = getattr(raw, "render_result", raw)
    if isinstance(raw, str):
        raw = raw.removesuffix("\u2060")  # document.py's mark that a number is a text
    value = _converted(b, raw)
    missing = raw is None or raw in (STATE_UNAVAILABLE, STATE_UNKNOWN)  # its default, never shaped
    if b.shape is None or missing or isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    return b.shape.forward(value, unit)


def read_out(b: Binding, raw: Any, attributes: Mapping[str, Any], rounded: Callable[[], str]) -> str:
    """`raw` as the part of a reading the binding asks for (reading.py)."""
    if raw in (None, STATE_UNAVAILABLE, STATE_UNKNOWN):
        return "" if b.as_type == "reading" else (b.mapping or {}).get(raw, b.default)
    number, unit = readings.parts(raw, attributes, b.entity_id.partition(".")[0], b.attribute, rounded)
    return readings.said(b.as_type, number, unit, b.args.get("decimal", "."), b.args.get("percent", "{n}%"))


def _names_icons(mapping: dict[str, Any]) -> bool:
    return bool(mapping) and all(isinstance(v, str) and v.startswith("mdi:") for v in mapping.values())


def _converted(b: Binding, raw: Any) -> Any:
    if b.mapping is not None and raw is not None and str(raw) in b.mapping:  # a map may name unavailable and unknown
        return b.mapping[str(raw)]
    if b.mapping is not None and (isinstance(raw, (list, dict)) or ADDRESS.match(str(raw))):
        # A map gives words: never an address an entity reports, nor a list that may hold one (HA-82).
        return b.default
    if b.mapping is not None and _names_icons(b.mapping) and not ICON.fullmatch(str(raw)):
        return b.default  # a picture reads it: it gets an icon's name and nothing else an entity reports
    if raw is None or (raw in (STATE_UNAVAILABLE, STATE_UNKNOWN) and b.as_type != "state"):
        return b.default
    if b.as_type == "bool":
        return raw if isinstance(raw, bool) else (str(raw).lower() in TRUTHY or _num(raw) not in (None, 0))
    if b.as_type == "number":
        n = _num(raw)
        return b.default if n is None else n
    if b.as_type == "string":
        return str(raw)
    if isinstance(raw, str):
        n = _num(raw)
        return raw if n is None else n
    return raw


_CONVERTERS = (
    DurationConverter,
    TemperatureConverter,
    SpeedConverter,
    PressureConverter,
    DistanceConverter,
    VolumeConverter,
    EnergyConverter,
    PowerConverter,
    MassConverter,
)
# Attributes whose number is in the home's temperature unit, which the entity does not state beside them.
_TEMPERATURES = frozenset(
    {"temperature", "current_temperature", "target_temp_high", "target_temp_low", "min_temp", "max_temp"}
)


def unit_of(hass: HomeAssistant, st: State, attribute: str | None) -> str | None:
    """The unit an entity reports a value in: its state's own, or the home's temperature unit for such an attribute."""
    if attribute is None:
        unit = st.attributes.get("unit_of_measurement")
        return unit if isinstance(unit, str) else None
    return hass.config.units.temperature_unit if attribute in _TEMPERATURES else None


def unit_converted(value: float, have: str | None, want: str | None) -> float | None:
    """`value` from unit `have` in unit `want` by Home Assistant's own converters; None when no converter joins them."""
    if not want or have == want:
        return value
    for converter in _CONVERTERS:
        if have in converter.VALID_UNITS and want in converter.VALID_UNITS:
            return converter.convert(value, have, want)
    return None


@dataclass(frozen=True)
class Shape:
    """How an entity's number meets a screen's (R77): `unit`, the screen's unit; `scale` (entity lo, hi, screen lo,
    hi), a straight line clamped to the screen's end; `step`, what the result is rounded to. A button runs it back."""

    scale: tuple[float, float, float, float] | None = None
    step: float | None = None
    unit: str | None = None

    def forward(self, value: float, unit: str | None) -> int | float:
        """An entity's value as the screen shows it: in the screen's unit, on its scale, to its step."""
        if (converted := unit_converted(value, unit, self.unit)) is not None:
            value = converted
        if self.scale:
            value = _line(value, *self.scale)
        return _stepped(value, self.step, self.scale[2] if self.scale else 0.0)

    def back(self, value: float, unit: str | None) -> int | float:
        """A screen's value as the entity takes it: off the screen's scale, in the entity's unit, to the step."""
        if self.scale:
            lo, hi, screen_lo, screen_hi = self.scale
            value = _line(value, screen_lo, screen_hi, lo, hi)
        if (converted := unit_converted(value, self.unit, unit)) is not None:
            value = converted
        return _stepped(value, self.step, self.scale[0] if self.scale else 0.0)


def shape_of(spec: dict[str, Any]) -> Shape | None:
    """The Shape a binding's or a control's `scale`, `step` and `unit` ask for; None when it asks for none."""
    scale, step, unit = spec.get("scale"), spec.get("step"), spec.get("unit")
    if scale is None and step is None and not unit:
        return None
    if scale is not None and (len(scale) != 4 or scale[0] == scale[1] or scale[2] == scale[3]):
        raise vol.Invalid("scale is [entity low, entity high, screen low, screen high], each pair apart")
    return Shape(tuple(float(x) for x in scale) if scale else None, float(step) if step else None, unit or None)


def _line(value: float, lo: float, hi: float, to_lo: float, to_hi: float) -> float:
    out = to_lo + (value - lo) * (to_hi - to_lo) / (hi - lo)
    return min(max(out, min(to_lo, to_hi)), max(to_lo, to_hi))


def _stepped(value: float, step: float | None, origin: float) -> int | float:
    if step:
        value = origin + round((value - origin) / step) * step
    value = round(value, 6)
    return int(value) if value == int(value) else value


def _num(v: Any) -> int | float | None:
    if isinstance(v, bool):
        return int(v)
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return int(f) if f.is_integer() else f


@callback
def async_values(hass: HomeAssistant, bindings: list[Binding]) -> dict[str, Any]:
    """What `bindings` are now, tracking nothing; a camera's is left out (its image shows its placeholder), a
    forecast's, a history's or a source's is its default (each asks HA for its rows, which this does not wait for)."""
    once = BindingSet(
        hass,
        [b for b in bindings if not b.camera and not b.forecast and not b.history and not b.source],
        lambda _diff: None,
    )
    try:
        return once.async_start() | {b.key: b.default for b in bindings if b.forecast or b.history or b.source}
    finally:
        once.async_stop()


async def async_forecast_values(hass: HomeAssistant, bindings: list[Binding]) -> dict[str, Any]:
    """The forecast bindings' values now, one call an entity, tracking nothing (the editor's preview)."""
    once = BindingSet(hass, [b for b in bindings if b.forecast], lambda _diff: None)
    by_entity: dict[str, list[Binding]] = {}
    for b in once.bindings:
        by_entity.setdefault(b.forecast, []).append(b)  # type: ignore[arg-type]
    for eid, bs in by_entity.items():
        await once._fetch_forecast(eid, bs)
    return {b.key: once.values.get(b.key, b.default) for b in once.bindings}


async def async_history_values(hass: HomeAssistant, bindings: list[Binding]) -> dict[str, Any]:
    """The history bindings' values now, one recorder read a sensor, tracking nothing (the editor's preview)."""
    once = BindingSet(hass, [b for b in bindings if b.history], lambda _diff: None)
    by_entity: dict[str, list[Binding]] = {}
    for b in once.bindings:
        by_entity.setdefault(b.history, []).append(b)  # type: ignore[arg-type]
    for eid, bs in by_entity.items():
        await once._fetch_history(eid, bs)
    return {b.key: once.values.get(b.key, b.default) for b in once.bindings}


async def async_source_values(hass: HomeAssistant, bindings: list[Binding]) -> dict[str, Any]:
    """The source bindings' values now, one read an entity, tracking nothing (the editor's preview)."""
    once = BindingSet(hass, [b for b in bindings if b.source], lambda _diff: None)
    by_entity: dict[tuple[str, str], list[Binding]] = {}
    for b in once.bindings:
        by_entity.setdefault((b.source, b.subject), []).append(b)  # type: ignore[arg-type]
    for (source, eid), bs in by_entity.items():
        await once._fetch_source(SOURCES[source], eid, bs)
    return {b.key: once.values.get(b.key, b.default) for b in once.bindings}


class BindingSet:
    """Tracks bindings and reports the keys whose value changed."""

    def __init__(
        self,
        hass: HomeAssistant,
        bindings: list[Binding],
        on_change: Callable[[dict[str, Any]], None],
        glass: tuple[int, int] = (0, 0),
        on_reason: Callable[[str, str | None], None]
        | None = None,  # why a camera's key has no picture (camera_feed.py)
        document: dict[str, Any] | None = None,  # its image elements say how each camera's picture sits
    ) -> None:
        self.pictures = picture_styles(document)
        self.hass = hass
        self.on_reason = on_reason
        self.glass = glass
        self.bindings = bindings
        self.on_change = on_change
        self.values: dict[str, Any] = {}
        self._unsubs: list[Callable[[], None]] = []
        self._fetched: dict[
            str, float
        ] = {}  # a forecast's or a history's entity: when its last read started (monotonic)
        self._tasks: set[asyncio.Task[None]] = set()

    def _entity_value(self, b: Binding) -> Any:
        st = self.hass.states.get(b.entity_id)
        if st is None:
            return b.default
        raw = st.attributes.get(b.attribute) if b.attribute else st.state
        if b.as_type in ("reading", "unit"):
            return read_out(b, raw, st.attributes, lambda: async_rounded_state(self.hass, st.entity_id, st))
        if raw is None and b.attribute == "brightness" and st.state == "off" and (b.shape or b.default is None):
            raw = 0  # a lamp that is off reports no brightness: its level is 0 then (HA-145)
        return convert(b, raw, unit_of(self.hass, st, b.attribute))

    @callback
    def async_start(self) -> dict[str, Any]:
        """Start tracking; the initial values."""
        entities = {b.entity_id for b in self.bindings if b.entity_id}
        for b in self.bindings:
            if b.entity_id:
                self.values[b.key] = self._entity_value(b)
        if entities:
            self._unsubs.append(async_track_state_change_event(self.hass, list(entities), self._state_changed))
        for b in self.bindings:
            if b.camera:
                self._start_camera(b)
        self._start_forecasts()
        self._start_histories()
        for src in SOURCES.values():
            self._start_fetching(src.key, partial(self._fetch_source, src), src.every, settle=src.settle)
        templated = [b for b in self.bindings if b.template]
        if templated:
            by_tpl = {id(b.template): b for b in templated}

            @callback
            def tpl_changed(_event: Event | None, updates: list[TrackTemplateResult]) -> None:
                diff = {}
                for u in updates:
                    b = by_tpl[id(u.template)]
                    v = b.default if isinstance(u.result, TemplateError) else convert(b, u.result)
                    if self.values.get(b.key, object()) != v:
                        self.values[b.key] = v
                        diff[b.key] = v
                if diff and _event is not None:
                    self.on_change(diff)

            info = async_track_template_result(
                self.hass, [TrackTemplate(b.template, None) for b in templated], tpl_changed
            )
            info.async_refresh()
            self._unsubs.append(info.async_remove)
        return dict(self.values)

    def _start_camera(self, b: Binding) -> None:
        box = b.box or self.glass

        @callback
        def rotated(diff: dict[str, Any]) -> None:
            self.values.update(diff)
            self.on_change(diff)

        # The element that draws it says how it sits; the binding's own `fit` is for one that says nothing.
        fit, position = self.pictures.get(b.key, (None, None))
        faults = b.camera.startswith("camera.")  # a camera that sends nothing is told to its tile (HA-170)
        self.values[b.key], stop = async_bind(
            self.hass,
            b.key,
            b.camera,
            box,
            fit if fit in FITS else b.fit,
            b.pace or 0.0,
            rotated,
            fault=faults,
            on_reason=self.on_reason if faults else None,
            position=position,
        )
        self._unsubs.append(stop)

    def _start_forecasts(self) -> None:
        hourly = any(b.forecast and b.kind == "hourly" for b in self.bindings)
        self._start_fetching("forecast", self._fetch_forecast, FORECAST_EVERY, on_the_hour=hourly)

    def _start_histories(self) -> None:
        self._start_fetching("history", self._fetch_history, HISTORY_EVERY)

    def _start_fetching(
        self,
        source: str,
        fetch: Callable[[str, list[Binding]], Any],
        every: timedelta,
        on_the_hour: bool = False,
        settle: timedelta = FORECAST_SETTLE,
    ) -> None:
        """Bindings whose value HA computes from a read (a service call, the recorder): read now, when the entity
        changes at most every `settle`, every `every` and, if `on_the_hour`, as each hour begins."""
        by_entity: dict[str, list[Binding]] = {}
        for b in self.bindings:
            if eid := (b.subject if b.source == source else getattr(b, source, None)):
                by_entity.setdefault(eid, []).append(b)
                self.values[b.key] = b.default
        if not by_entity:
            return

        @callback
        def refresh(eid: str, at_most: float = 0.0) -> None:
            now = self.hass.loop.time()
            if now - self._fetched.get(f"{source}:{eid}", -math.inf) < at_most:
                return
            self._fetched[f"{source}:{eid}"] = now
            task = self.hass.async_create_task(fetch(eid, by_entity[eid]), eager_start=False)
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

        @callback
        def changed(event: Event[EventStateChangedData]) -> None:
            refresh(event.data["entity_id"], settle.total_seconds())

        @callback
        def tick(_now: Any) -> None:
            for eid in by_entity:
                refresh(eid)

        for eid in by_entity:
            refresh(eid)
        self._unsubs.append(async_track_state_change_event(self.hass, list(by_entity), changed))
        self._unsubs.append(async_track_time_interval(self.hass, tick, every))
        if on_the_hour:
            self._unsubs.append(async_track_time_change(self.hass, tick, minute=0, second=3))

    async def _forecast(self, eid: str, kind: str) -> Any:
        """The entity's forecast of `kind` as the service answers; None when it has none, or cannot say."""
        feature = WeatherEntityFeature.FORECAST_HOURLY if kind == "hourly" else 0
        state = self.hass.states.get(eid)
        if feature and state is not None and not state.attributes.get("supported_features", 0) & feature:
            _LOGGER.debug("%s: no hourly forecast: the entity does not advertise it", eid)
            return None
        try:
            got = await self.hass.services.async_call(
                "weather", "get_forecasts", {"entity_id": eid, "type": kind}, blocking=True, return_response=True
            )
            return ((got or {}).get(eid) or {}).get("forecast")
        except (HomeAssistantError, vol.Invalid, ValueError) as err:
            _LOGGER.debug("%s: no %s forecast: %s", eid, kind, err)
            return None

    async def _fetch_forecast(self, eid: str, bindings: list[Binding]) -> None:
        texts, diff = await self._texts(), {}
        if daily_bs := [b for b in bindings if b.kind == "daily"]:
            daily = await self._forecast(eid, "daily")
            names = next((b.names for b in daily_bs if b.names), None) or [texts["today"], *texts["weekdays"].split()]
            glyphs = next((b.mapping for b in daily_bs if b.mapping), None)
            for days in {b.days for b in daily_bs}:
                computed = forecasts.parts(daily, days, dt_util.now().date(), names, glyphs)
                for b in daily_bs:
                    if b.days == days and self.values.get(b.key) != computed[b.part]:
                        self.values[b.key] = diff[b.key] = computed[b.part]
        if hourly_bs := [b for b in bindings if b.kind == "hourly"]:
            hourly = await self._forecast(eid, "hourly")
            state = self.hass.states.get(eid)
            unit = (state.attributes.get("precipitation_unit") if state else None) or "mm"
            for decimal in {b.decimal or texts["decimal"] for b in hourly_bs}:
                window = forecasts.hourly_parts(hourly, dt_util.now(), unit, decimal, texts["next_24h"])
                for b in hourly_bs:
                    v = forecasts.hourly_slice(b.part, window, b.hours, b.offset)
                    if (b.decimal or texts["decimal"]) == decimal and self.values.get(b.key) != v:
                        self.values[b.key] = diff[b.key] = v
        if diff and self._unsubs:  # stopped: nobody to tell
            self.on_change(diff)

    async def _fetch_history(self, eid: str, bindings: list[Binding]) -> None:
        now = dt_util.now()
        start, end = histories.window(now)
        means = await async_hour_means(self.hass, eid, start, end, now)
        if means is None:  # the recorder failed this time: the bars stay as they were
            return
        diff = {}
        for unit, decimal in {(b.unit, b.decimal) for b in bindings}:
            computed = histories.parts(means, start, unit, decimal)
            for b in bindings:
                if (b.unit, b.decimal) == (unit, decimal) and self.values.get(b.key) != computed[b.part]:
                    self.values[b.key] = diff[b.key] = computed[b.part]
        if diff and self._unsubs:  # stopped: nobody to tell
            self.on_change(diff)

    async def _texts(self) -> dict[str, str]:
        from .spec import async_texts  # the house's language: Today, the weekdays, the decimal sign, our own words

        return await async_texts(self.hass)

    async def _fetch_source(self, src: Source, eid: str, bindings: list[Binding]) -> None:
        got = await src.read(self.hass, eid, bindings, await self._texts())
        if got is None:  # the read failed this time: the rows stay as they were
            return
        diff = {k: v for k, v in got.items() if self.values.get(k) != v}
        self.values.update(diff)
        if diff and self._unsubs:  # stopped: nobody to tell
            self.on_change(diff)

    @callback
    def _state_changed(self, event: Event[EventStateChangedData]) -> None:
        diff = {}
        for b in self.bindings:
            if b.entity_id == event.data["entity_id"]:
                v = self._entity_value(b)
                if self.values.get(b.key, object()) != v:
                    self.values[b.key] = v
                    diff[b.key] = v
        if diff:
            self.on_change(diff)

    @callback
    def async_stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()
        for task in self._tasks:
            task.cancel()


async def async_hour_means(hass: HomeAssistant, eid: str, start: Any, end: Any, now: Any) -> list[float | None] | None:
    """A sensor's 24 hour means: the recorder's hourly statistics, and for each hour they lack (a sensor without
    `state_class`, the hour running now) the time-weighted mean of its state history. No recorder: no hours; a
    recorder that fails: None, the last values kept."""
    try:
        from homeassistant.components.recorder import get_instance, history
        from homeassistant.components.recorder.statistics import statistics_during_period

        rec = get_instance(hass)
    except (ImportError, KeyError) as err:
        _LOGGER.debug("%s: no recorder: %s", eid, err)
        return [None] * histories.HOURS
    try:
        stats = await rec.async_add_executor_job(
            statistics_during_period, hass, start, end, {eid}, "hour", None, {"mean"}
        )
        means = histories.means_from_stats((stats or {}).get(eid, []), start)
        if all(m is not None for m in means):
            return means
        states = await rec.async_add_executor_job(
            lambda: history.state_changes_during_period(
                hass, start, end, entity_id=eid, include_start_time_state=True, no_attributes=True
            )
        )
        points = [(st.last_changed.timestamp(), histories.as_number(st.state)) for st in (states or {}).get(eid, [])]
        return histories.merged(means, histories.means_from_states(points, start, now))
    except Exception as err:  # a recorder or database fault in a background refresh
        _LOGGER.debug("%s: no history this time: %s", eid, err)
        return None
