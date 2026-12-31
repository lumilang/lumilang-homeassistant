"""Which of this home's entities fill what a design reads: the one matching the Connect sheet, a design from the studio
and one from an assistant share. Pure functions over the states and registries. It proposes; the person confirms.

A value is matched by its unit and by the words that name it (its name on the screen, its description, its key), and
the values of one screen mostly belong to one device: the device that fills most of them fills the rest. Two devices
that fit alike are a question, never a guess. Nothing unavailable and nothing of a lock, an alarm or a door is ever
proposed."""  # @req HA-145

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
import re
from typing import Any
import unicodedata

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr, entity_registry as er

from . import connect_hints
from .bindings import ON_OFF, unit_converted
from .controls import safety_of
from .store_ports import AWAY, _safety_allowed, is_safety_port

# Words that mean the same on a screen and in an entity's name, English and German; the first stands for all.
_ALIKE = (
    ("left", "remaining", "remain", "rest", "restlich", "restzeit", "verbleibend", "ubrig"),
    ("nozzle", "noz", "duse", "hotend", "extruder"),
    ("bed", "bett", "heizbett", "druckbett"),
    ("chamber", "kammer", "bauraum"),
    ("layer", "layers", "schicht", "schichten"),
    ("filament", "fil", "spool", "spule"),
    ("progress", "done", "fortschritt", "fertig", "complete", "completion"),
    ("temperature", "temp", "temperatur"),
    ("humidity", "hum", "feuchte", "feuchtigkeit"),
    ("discharge", "discharging", "entladung", "entladen", "entlade"),
    ("restart", "neustart", "reboot"),
    ("today", "heute", "daily", "taglich"),
    ("yesterday", "gestern"),
    ("week", "weekly", "woche", "wochentlich"),
    ("month", "monthly", "monat", "monatlich"),
    ("year", "yearly", "jahr", "jahrlich"),
    ("battery", "batt", "akku", "batterie", "charge", "soc", "ladung", "ladestand"),
    ("time", "zeit", "dauer", "duration"),
    ("light", "licht", "lamp", "lampe", "led"),
    ("fan", "lufter", "ventilator"),
    ("total", "gesamt", "insgesamt"),
    ("status", "state", "zustand"),
    ("power", "leistung"),
    ("energy", "energie"),
    ("consumption", "verbrauch", "uses", "usage", "load"),
    ("solar", "sun", "sonne", "photovoltaic", "photovoltaik"),
    ("grid", "netz", "mains", "stromnetz"),
    ("car", "auto", "vehicle", "fahrzeug"),
    ("range", "reichweite"),
    ("moisture", "bodenfeuchte", "soil", "wet"),
    ("rain", "regen", "niederschlag", "precipitation"),
    ("outside", "outdoor", "aussen", "draussen"),
    ("inside", "indoor", "innen", "drinnen"),
    ("bathroom", "bath", "bad", "badezimmer"),
    ("bedroom", "schlafzimmer"),
    ("kitchen", "kuche"),
    ("living", "wohnzimmer", "stube"),
    ("flow", "supply", "vorlauf"),
    ("return", "rucklauf", "ruecklauf"),
    ("hotwater", "warmwasser", "brauchwasser", "dhw"),
    ("carbon", "dioxide", "kohlendioxid"),
    ("dust", "feinstaub", "particulate"),
    ("phase", "step", "schritt"),
    ("volume", "lautstarke"),
    ("target", "soll", "sollwert", "setpoint", "set", "ziel", "zielwert", "eingestellt", "eingestellte"),
    ("washer", "washing", "waschmaschine", "waschen"),
    ("dryer", "trockner", "tumble"),
    ("pause", "pausieren", "anhalten"),
    ("resume", "fortsetzen", "weiter", "continue"),
    ("stop", "stopp", "stoppen", "abbrechen", "cancel", "abort"),
    ("start", "starten"),
    ("home", "homing", "referenz", "house", "haus"),
    ("file", "filename", "datei", "dateiname", "druckdatei"),
    ("title", "titel"),
    ("model", "modell"),
    ("used", "verbraucht", "benutzt"),
    ("eta", "finish", "finishes", "endzeit", "endet"),
)
_CANON = {word: group[0] for group in _ALIKE for word in group}
# Only German joins words into one: "Orange" has no range, "Discharge" no charge, "Restart" no start in it.
_STEMS = (
    "waschmaschine",
    "brauchwasser",
    "photovoltaik",
    "schlafzimmer",
    "niederschlag",
    "feuchtigkeit",
    "fortschritt",
    "warmwasser",
    "badezimmer",
    "lautstarke",
    "temperatur",
    "reichweite",
    "ventilator",
    "wohnzimmer",
    "feinstaub",
    "druckbett",
    "entladung",
    "verbrauch",
    "stromnetz",
    "ladestand",
    "restzeit",
    "neustart",
    "referenz",
    "rucklauf",
    "sollwert",
    "trockner",
    "heizbett",
    "fahrzeug",
    "draussen",
    "batterie",
    "leistung",
    "zielwert",
    "entlade",
    "bauraum",
    "zustand",
    "endzeit",
    "energie",
    "vorlauf",
    "schicht",
    "feuchte",
    "drinnen",
    "schritt",
    "ladung",
    "fertig",
    "aussen",
    "gesamt",
    "kammer",
    "lufter",
    "licht",
    "lampe",
    "spule",
    "sonne",
    "dauer",
    "kuche",
    "datei",
    "regen",
)
_ENDS = frozenset({"duse", "bett", "zeit", "rest", "akku", "soll", "ziel"})  # the short ones only at its start or end
# Too common to say which entity is meant when nothing else does.
_QUANTITY = frozenset({"temperature", "time", "status", "power", "energy", "humidity", "battery", "moisture"})
_FILLER = frozenset(
    {"value", "sensor", "the", "and", "von", "der", "die", "now", "today", "current", "level", "aktuell", "heute"}
)
# What a counter counts over: "Total solar energy" is never "Solar energy today".
_PERIODS = frozenset({"total", "today", "yesterday", "week", "month", "year"})
_COMMON = frozenset({"temperature", "time", "status", "power", "energy", "light"}) | _FILLER | _PERIODS - {"total"}
# A value of a lock, an alarm or a door is the person's own choice, whatever it is called.
# A binary sensor without a class, or with one that is not here, may be a door by any name: it is offered, never filled.
_HARMLESS = frozenset(
    {"battery", "battery_charging", "cold", "connectivity", "heat", "light", "moisture", "motion", "occupancy", "plug"}
    | {"power", "presence", "problem", "running", "sound", "update", "vibration"}
)
_SAYS = frozenset({"fan", "light", "climate", "vacuum", "media_player"})  # a domain that is a word people use
_THERMOSTATS = frozenset({"climate", "water_heater"})
_DEGREES = frozenset({"°C", "°F", "K"})
_HEATING = frozenset({"target", "temperature", "heating", "heizung", "thermostat", "room", "raum"})
_WHOLE = frozenset({"total", "used"})  # in one name only, it is another amount
_TELLS = frozenset({"total", "left"})  # in one name only, they mean another thing: "Total layers" is not the layer
# "Fertig um", "Done at": a time of day, though the word alone means the progress.
_CLOCK = re.compile(r"\b(?:fertig|done|ready|finished|finishes|complete|ends?|endet)\s+(?:um|gegen|at|by)\b")
_FORMULAS = (
    ("hotwater", re.compile(r"\bhot water\b")),
    ("carbon", re.compile(r"\bco2\b")),
    ("dust", re.compile(r"\bpm(?:\b|_|\s?\d)")),
)
_BOTH = {
    "restzeit": {"left", "time"},
    "tagesverbrauch": {"today", "consumption"},
    "tagesertrag": {"today", "yield"},
}
_TEXT = frozenset({"file", "title"})  # what they name is written, never counted
_CALLED = frozenset({"model", "name"})
_TIMED = frozenset({"time", "eta", "left"})
_TIMES = frozenset({"ms", "s", "min", "h", "d"})
_WHEN = frozenset({"timestamp", "date", "duration"})
ACTIONS = frozenset({"pause", "resume", "stop", "start", "home"})
STRONG = 3
MARGIN = 2


_KNOWN = frozenset(_CANON.values())


def _inside(word: str) -> set[str]:
    """The known words a German compound is made of, the longest first and each letter once."""
    out: set[str] = set()
    left = word
    for stem in _STEMS:
        if stem in left:
            out.add(_CANON[stem])
            left = left.replace(stem, " ")
    for part in left.split():
        for stem in _ENDS:
            if stem not in (part[: len(stem)], part[-len(stem) :]):
                continue
            # "Restfilament" is what is left; "Restart" and "Restaurant" are not.
            rest = part.removeprefix("rest")
            if stem != "rest" or part != left or rest in _CANON or any(map(rest.endswith, _ENDS)):
                out.add(_CANON[stem])
    return out


@lru_cache(maxsize=16384)
def tokens(text: str | None) -> frozenset[str]:
    """The words of a name, each as the one that stands for its like."""
    plain = unicodedata.normalize("NFKD", (text or "").lower()).encode("ascii", "ignore").decode()
    out: set[str] = {"eta"} if _CLOCK.search(plain) else set()
    plain = _CLOCK.sub(" ", plain)
    out |= {word for word, spelt in _FORMULAS if spelt.search(plain)}
    for word in re.findall(r"[a-z]+", plain):
        if word in _BOTH:
            out |= _BOTH[word]
        elif word in _CANON:
            out.add(_CANON[word])
        elif stems := _inside(word):
            out |= stems
        elif len(word) > 2:
            out.add(word)
    return frozenset(out)


@dataclass(frozen=True)
class Entity:
    """An entity as the matching reads it: its own words (without its device's name) and its device."""

    state: State
    words: frozenset[str]
    device: str | None
    belongs: frozenset[str] = frozenset()  # its device's name: "Family Car" says whose battery it is
    unit: str | None = None
    kind: str | None = None  # its device class
    number: bool = False


@dataclass
class Suggestion:
    """What is proposed: `values` (key: entity id), why each other value is open, and the devices that could fill the
    screen; `ask`: they fit alike, the person says which."""

    values: dict[str, str] = field(default_factory=dict)
    open: dict[str, str] = field(default_factory=dict)
    rated: dict[str, list[str]] = field(default_factory=dict)  # what fits each value, the best first
    devices: list[dict[str, Any]] = field(default_factory=list)
    ask: bool = False
    asked: dict[str, tuple[dict[str, Any], Need]] = field(default_factory=dict)  # each value that was looked for
    known: dict[str, Entity] = field(default_factory=dict)  # what was looked among, by id
    targets: set[str] = field(default_factory=set)  # the values that are something to reach, not a reading

    def unlike(self, key: str, entity_id: str) -> bool:
        """Whether an entity is another kind of thing than the value."""
        entity = self.known.get(entity_id)
        return key in self.asked and entity is not None and wrong_kind(*self.asked[key], entity)

    def by_hand(self, key: str, entity_id: str) -> bool:
        """Whether an entity is only ever the person's own pick: a guarded one, or any for a guarded value."""
        return key not in self.asked or entity_id not in self.known

    def lacks(self, key: str, fits: list[Any]) -> dict[str, str]:
        """What to say where nothing of the right kind is there: "target" for a target value, "match" for any other."""
        return (
            {}
            if fits or self.open.get(key) == "your_choice"
            else {"lacks": "target" if key in self.targets else "match"}
        )

    def counts(self) -> dict[str, Any]:
        """How many are filled and why the others are open, for a place that may not learn the home's devices."""
        return {"filled": len(self.values), "open": dict(self.open)}


def entities(hass: HomeAssistant) -> list[Entity]:
    """Every entity that may fill a value by itself: none of a safety kind, no cover, no binary sensor of an unknown
    or guarded class, and nothing called like one, by its own name or its device's. Built once for a check: a home has
    thousands."""
    ents, devs = er.async_get(hass), dr.async_get(hass)
    out = []
    for st in hass.states.async_all():
        unit, cls = st.attributes.get("unit_of_measurement"), st.attributes.get("device_class")
        if safety_of(st.entity_id, cls) is not None or st.domain == "cover":
            continue
        if st.domain == "binary_sensor" and cls not in _HARMLESS:
            continue
        ent = ents.async_get(st.entity_id)
        dev = devs.async_get(ent.device_id) if ent and ent.device_id else None
        name = st.name
        if connect_hints.guarded(st.entity_id, name, dev and dev.name_by_user, dev and dev.name):
            continue
        if dev and (called := dev.name_by_user or dev.name) and name.lower().startswith(called.lower()):
            name = name[len(called) :].strip() or name  # the device's one and only thing is called like it
        called = (dev.name_by_user or dev.name or "") if dev else ""
        words = tokens(name) | (tokens(st.domain) if st.domain in _SAYS else frozenset())
        if st.domain in ("number", "input_number") and unit in _DEGREES:
            words |= {"target"}  # a number a person sets is what is aimed at, never what is measured
        out.append(Entity(st, words, dev.id if dev else None, tokens(called), unit, cls, _is_number(st.state)))
    return out


@dataclass(frozen=True)
class Need:
    """What a value is called, and what is only said about it. An author's description is anybody's text: it may settle
    between two that fit, it never makes one fit."""

    named: frozenset[str]
    said: frozenset[str]
    periods: frozenset[str] = frozenset()
    guarded: bool = False  # it names a lock, a door or an alarm


def need_words(port: dict[str, Any]) -> Need:
    """The words that say what a value is: its name on the screen and its key; the words beside it where those say
    nothing ("t"), since what stands beside a value can belong to its neighbour."""
    key, near = tokens(port.get("key")), tokens(port.get("near"))
    named = tokens(port.get("name_hint")) | key
    beside = not port.get("name_hint") and not key & (_KNOWN - _FILLER)
    if beside:
        named |= near
    if "target" in near and not port.get("name_hint"):
        named |= {"target"}  # "Soll {nozzle}": the measured one would look right and be wrong
    if "total" in near and not port.get("name_hint"):
        named |= {"total"}  # "Layer {layer} of {layers}": the present layer would read "118 of 118"
    guarded = connect_hints.guarded(port.get("name_hint"), port.get("key"), port.get("near") if beside else None)
    said = (near | tokens(port.get("description"))) - named - _FILLER
    return Need(named - _FILLER, said, named & _PERIODS, guarded)


def _unit_fits(port: dict[str, Any], st: State) -> int | None:
    """How well an entity's unit fits: 3 the same, 2 converted, 1 a share of the design's own range, 0 nothing known;
    None for one that cannot be shown as the design wants it."""
    want, have = port.get("unit"), st.attributes.get("unit_of_measurement")
    if want and have:
        if want == have:
            return 3
        if unit_converted(1.0, have, want) is not None:
            return 2
        return 1 if have == "%" and port.get("range") else None
    return None if want else 0  # a thermostat's or a cover's number is an attribute: the person picks it


_AMOUNT = re.compile(r"[-+~]?\d[\d.,:]*(?:[^\W\d_]{0,3}|/)[%°/³²]*(?:[CFh])?")
_BESIDE = frozenset({"h", "std", "min", "sek", "sec", "s", "d", "of", "von", "left", "rest", "uhr", "am", "pm", "/"})
_BESIDE_UNITS = frozenset(u.lower() for u in connect_hints.UNITS)
_AT = re.compile(r"\d:\d\d")


def is_text(sample: Any) -> bool:
    """Whether a design's own example value is words ("Gear housing", "Benchy v2"), not a number, a clock or a dash."""
    if not isinstance(sample, str) or not any(map(str.isalpha, sample)) or _AT.search(sample):
        return False
    parts = sample[:80].lower().split()
    said = [p for p in parts if not _AMOUNT.fullmatch(p) and p.rstrip(".") not in _BESIDE | _BESIDE_UNITS]
    return bool(said) or not _AMOUNT.fullmatch(parts[0])


def wrong_kind(port: dict[str, Any], need: Need, entity: Entity) -> bool:
    """Whether an entity is another kind of thing than the value, however alike the names: a wrong value on a screen
    looks right, so an empty line is better. A target is never filled with what is measured, nor the other way round;
    a time never with a percentage or a bare number; a device's battery only where a battery is meant; a name or a text
    never with a number or a time, and nothing with a time that does not say so ("Job" is not "Job time")."""
    aims = entity.state.domain in _THERMOSTATS and port.get("unit") in _DEGREES  # it knows both, and which is meant
    if not aims and ("target" in need.named) != ("target" in entity.words):
        return True
    unit, kind = entity.unit, entity.kind
    if ("discharge" in need.named) != ("discharge" in entity.words):
        return True  # what goes in is not what comes out
    if need.periods and (counted := entity.words & _PERIODS) and not need.periods & counted:
        return True
    if (kind == "battery" or "battery" in entity.words) and "battery" not in need.named:
        return True
    timed = unit in _TIMES or kind in _WHEN
    if need.named and need.named <= _CALLED and (unit or timed or entity.number):
        return True  # "Model" is a name, whatever number is called so
    if (is_text(port.get("sample")) or need.named & _TEXT) and (unit or timed or entity.number):
        return True
    if timed and "time" in entity.words and port.get("unit") not in _TIMES and not need.named & _TIMED:
        return True
    if port.get("unit") in _TIMES or need.named & {"time", "eta"}:
        if timed:
            return False
        return bool(unit) or entity.number
    return False


def score(port: dict[str, Any], need: Need, entity: Entity, about: frozenset[str] = frozenset()) -> int:
    """How well an entity of the right kind (`wrong_kind`) fits a value: 0 for not at all, STRONG and more for one
    that its words name. `about`: what
    the whole design is about ("Living room air"), which settles between rooms."""
    st = entity.state
    if not _safety_allowed(port, st) or port["domain"] not in ("*", st.domain):
        return 0
    if st.domain in _THERMOSTATS and "target" in need.named and port.get("unit") in _DEGREES:
        # "Target" is the thermostat's; "Nozzle target" is not, unless it says so itself.
        if "target" not in tokens(port.get("key")) | tokens(port.get("name_hint")):
            return 0  # only the words beside it say so, and those may be its neighbour's
        rest = need.named - _HEATING - entity.words - entity.belongs - about
        return (
            0
            if rest or st.attributes.get("temperature") is None
            else STRONG + 1 + 2 * bool(about & entity.belongs - _COMMON)
        )
    if port.get("device_class") and st.attributes.get("device_class") != port["device_class"]:
        return 0
    if (unit := _unit_fits(port, st)) is None:
        return 0
    if port.get("numeric") and st.state not in AWAY and not _numeric(port, need, st):
        return 0
    own, whose = need.named & entity.words, (need.named & entity.belongs) - entity.words
    left = need.named - entity.words - entity.belongs - {"time", "status"}
    hints = min(2, len(need.said & (entity.words | entity.belongs) - _COMMON)) + 2 * bool(
        about & entity.belongs - _COMMON
    )
    telling = own - _COMMON
    if (need.named ^ entity.words) & _WHOLE or "left" in need.named - entity.words:
        return min(unit + len(own), STRONG - 1)  # "Filament total" is not "Filament used": offered, not filled
    if telling:
        odd = len((need.named ^ entity.words) & _TELLS)
        return max(
            1,
            4 * len(telling)
            + 2 * len(whose - _COMMON)
            + len(own - telling)
            + unit
            + hints
            - 2 * odd
            - min(2, len(left)),
        )
    # "Temperature" alone, or "Car power" by its device: only where nothing in the name is left over.
    # "Solar today" in kWh is the solar inverter's "Energy today".
    if (own & _QUANTITY or (unit == 3 and whose - _COMMON)) and not left and unit:
        return STRONG + 2 * len(whose - _COMMON) + unit + hints
    return min(unit + len(own), STRONG - 1)


def _numeric(port: dict[str, Any], need: Need, st: State) -> bool:
    """Whether a value the screen counts with can be had: a number, one a control states (a fan's speed), or on and off
    as 1 and 0 where a lamp or a switch is meant by name ("Front bed" may be its moisture)."""
    if _is_number(st.state):
        return True
    if name := connect_hints.attribute_for(port, st, True):
        return isinstance(st.attributes.get(name), (int, float))
    return st.state in ON_OFF and not port.get("unit") and bool(tokens(st.domain) & need.named)


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


Rated = tuple[int, Entity]


def _clear(found: list[Rated], margin: int) -> Rated | None:
    """The one that stands out by `margin`, else None."""
    found = sorted(found, key=lambda f: -f[0])
    if not found or (len(found) > 1 and found[0][0] - found[1][0] < margin):
        return None
    return found[0]


def _one_each(out: Suggestion, picks: dict[str, Rated], needs: dict[str, Need]) -> None:
    """An entity fills one value: of several that got the same one, those that name it best keep it."""
    for eid in {e.state.entity_id for _, e in picks.values()}:
        keys = [k for k, (_, e) in picks.items() if e.state.entity_id == eid]
        best = max(picks[k][0] for k in keys)
        top = [k for k in keys if picks[k][0] == best]
        alike = len({needs[k].named & (picks[k][1].words | picks[k][1].belongs) for k in top}) == 1
        for k in keys:
            if k not in top or not alike:
                out.open[k] = "no_match"
                del picks[k]


def _alike(
    rated: dict[str, list[Rated]],
    per_device: dict[str, dict[str, Rated]],
    picks: dict[str, Rated],
    out: Suggestion,
    meant: set[str | None],
) -> list[str]:
    """What several entities fit is settled by the device that has all of it: the one such device fills it, more than
    one ("Washer" and "Dryer") are returned for the person to choose from."""
    taken = {e.state.entity_id for _, e in picks.values()}
    left = {k for k, found in rated.items() if found and k not in picks}
    has = {d: {k for k in left & set(p) if p[k][1].state.entity_id not in taken} for d, p in per_device.items()}
    most = max(map(len, has.values()), default=0)
    if most < 2:
        return []
    best = sorted(d for d, keys in has.items() if len(keys) == most)
    best = [d for d in best if d in meant] or best
    if len(best) > 1:
        return best
    for k in has[best[0]]:
        picks[k] = per_device[best[0]][k]
        out.open.pop(k, None)
    return []


def suggest(
    hass: HomeAssistant,
    ports: list[dict[str, Any]],
    device: str | None = None,
    about: str | None = None,
    known: list[Entity] | None = None,
) -> Suggestion:
    """The entities for a design's values (`ports` that are read); `device`: the one the person chose for them;
    `about`: what the design is called; `known`: the home's `entities`, when they are at hand."""
    live = [e for e in (entities(hass) if known is None else known) if e.state.state not in AWAY]
    out = Suggestion(known={e.state.entity_id: e for e in live})
    rated: dict[str, list[Rated]] = {}
    needs: dict[str, Need] = {}
    topic = frozenset(tokens(about)) - {"home"} - _COMMON - _QUANTITY
    for port in ports:
        if port["direction"] != "in":
            continue
        need = needs[port["key"]] = need_words(port)
        if is_safety_port(port) or need.guarded:
            out.open[port["key"]] = "your_choice"
            continue
        if "target" in need.named:
            out.targets.add(port["key"])
        out.asked[port["key"]] = (port, need)
        # Without a word in common none fits; only a thermostat's target needs no name.
        near = [e for e in live if need.named & e.words or need.named & e.belongs or e.state.domain in _THERMOSTATS]
        fits = [e for e in near if not wrong_kind(port, need, e)]
        rated[port["key"]] = [(s, e) for e in fits if (s := score(port, need, e, topic)) >= STRONG]
        order = sorted(rated[port["key"]], key=lambda f: (-f[0], f[1].device != device, f[1].state.entity_id))
        out.rated[port["key"]] = [e.state.entity_id for _, e in order]
    per_device: dict[str, dict[str, Rated]] = {}
    for key, found in rated.items():
        for dev in {e.device for _, e in found if e.device}:
            if best := _clear([f for f in found if f[1].device == dev], 1):
                per_device.setdefault(dev, {})[key] = best
    # One value alone does not make a device the screen's: a thermometer in every room fits one reading.
    several = {d: picks for d, picks in per_device.items() if len(picks) > 1 or d == device}
    order = sorted(several, key=lambda d: (-len(several[d]), -sum(s for s, _ in several[d].values()), d))
    # One device may be what the whole screen is about; two of them that fit alike are the person's to tell apart.
    meant = {e.device for e in live if topic & e.belongs}  # "Washer" in the design's name
    whole = max(3, 0.6 * sum(1 for found in rated.values() if found))
    chosen, rivals = device if device in several else None, []
    if device is None and order and len(several[order[0]]) >= whole:
        rivals = [d for d in order if len(several[d]) >= 0.7 * len(several[order[0]])]
        rivals = [d for d in rivals if d in meant] or rivals
        if len(rivals) == 1:
            chosen, rivals = rivals[0], []
    asked = set().union(*(several[d] for d in rivals)) if rivals else set()
    picks: dict[str, Rated] = {}
    for key, found in rated.items():
        pick = several[chosen].get(key) if chosen else None
        if pick is None and key not in asked:
            pick = _clear(found, MARGIN)
        if pick:
            picks[key] = pick
        else:
            out.open[key] = "several" if found else "no_match"
    _one_each(out, picks, needs)
    if device is None and not rivals:
        rivals = _alike(rated, per_device, picks, out, meant)
    out.ask = bool(rivals)
    devs = dr.async_get(hass)
    for d in rivals or order:
        entry = devs.async_get(d)
        out.devices.append(
            {"id": d, "name": ((entry.name_by_user or entry.name) if entry else None) or "", "n": len(per_device[d])}
        )
    out.values = {k: e.state.entity_id for k, (_, e) in picks.items()}
    return out


def suggest_press(
    known: dict[str, Entity], text: str, candidates: list[dict[str, Any]], devices: set[str | None]
) -> str | None:
    """The control a button's own words name ("Stopp" is the printer's "Stop print"), to be offered to the person and
    never filled in: what the button does has to be what the entity does, each of its words has to be in the entity's
    name ("Home Z" is not "Home XY"), and only one may fit. Never a lock, an alarm or a door: `known`, the home's
    `entities` by id, holds none."""
    plain = unicodedata.normalize("NFKD", (text or "").lower()).encode("ascii", "ignore").decode()
    asked = {_CANON.get(w, w) for w in re.findall(r"[a-z0-9]+", plain)}
    if not asked & ACTIONS:
        return None
    fits = []
    for c in candidates:
        if c["safety"] or not (e := known.get(c["entity_id"])) or (devices and e.device not in devices):
            continue
        bare = unicodedata.normalize("NFKD", e.state.name.lower()).encode("ascii", "ignore").decode()
        does = e.words | {_CANON.get(w, w) for w in re.findall(r"[a-z0-9]+", bare)}
        if asked <= does and len(presses := [r for r in c["controls"] if r.endswith(".press")]) == 1:
            fits.append(presses[0])
    return fits[0] if len(fits) == 1 else None
