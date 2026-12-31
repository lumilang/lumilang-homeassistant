"""Which of this home's entities fill what a design reads: the one matching the Connect sheet, a design from the studio
and one from an assistant share. Pure functions over the states and registries. It proposes; the person confirms.

A value is matched by its unit and by the words that name it (its name on the screen, its description, its key), and
the values of one screen mostly belong to one device: the device that fills most of them fills the rest. Two devices
that fit alike are a question, never a guess. Nothing unavailable and nothing of a lock, an alarm or a door is ever
proposed."""  # @req HA-145

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
import re
from typing import Any
import unicodedata

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .bindings import unit_converted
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
    ("battery", "akku", "batterie"),
    ("time", "zeit", "dauer", "duration"),
    ("light", "licht", "lamp", "lampe", "led"),
    ("fan", "lufter", "ventilator"),
    ("total", "gesamt", "insgesamt"),
    ("status", "state", "zustand"),
    ("power", "leistung"),
    ("energy", "energie", "verbrauch"),
    ("volume", "lautstarke"),
    ("target", "soll", "sollwert", "setpoint", "set", "ziel", "zielwert", "eingestellt", "eingestellte"),
    ("pause", "pausieren", "anhalten"),
    ("resume", "fortsetzen", "weiter", "continue"),
    ("stop", "stopp", "stoppen", "abbrechen", "cancel", "abort"),
    ("start", "starten"),
    ("home", "homing", "referenz"),
    ("eta", "finish", "finishes", "endzeit", "endet"),
)
_CANON = {word: group[0] for group in _ALIKE for word in group}
_STEMS = sorted((w for w in _CANON if len(w) >= 5), key=len, reverse=True)  # inside a German compound
_ENDS = frozenset({"duse", "bett", "zeit", "rest", "akku", "soll", "ziel"})  # the short ones only at its start or end
# Too common to say which entity is meant when nothing else does.
_COMMON = frozenset({"temperature", "time", "status", "value", "sensor", "light", "the", "and", "von", "der", "die"})
_TELLS = frozenset({"total", "left"})  # in one name only, they mean another thing: "Total layers" is not the layer
# "Fertig um", "Done at": a time of day, though the word alone means the progress.
_CLOCK = re.compile(r"\b(?:fertig|done|ready|finished|finishes|complete|ends?|endet)\s+(?:um|gegen|at|by)\b")
_BOTH = {"restzeit": {"left", "time"}}
_TIMES = frozenset({"ms", "s", "min", "h", "d"})
_WHEN = frozenset({"timestamp", "date", "duration"})
ACTIONS = frozenset({"pause", "resume", "stop", "start", "home"})
STRONG = 3
MARGIN = 2


def _at_an_end(stem: str, word: str) -> bool:
    return word.startswith(stem) or word.endswith(stem)


def tokens(text: str | None) -> set[str]:
    """The words of a name, each as the one that stands for its like."""
    plain = unicodedata.normalize("NFKD", (text or "").lower()).encode("ascii", "ignore").decode()
    out: set[str] = {"eta"} if _CLOCK.search(plain) else set()
    for word in re.findall(r"[a-z]+", _CLOCK.sub(" ", plain)):
        if word in _BOTH:
            out |= _BOTH[word]
        elif word in _CANON:
            out.add(_CANON[word])
        elif stems := {_CANON[s] for s in (*_STEMS, *_ENDS) if s in word and (len(s) > 4 or _at_an_end(s, word))}:
            out |= stems
        elif len(word) > 2:
            out.add(word)
    return out


@dataclass(frozen=True)
class Entity:
    """An entity as the matching reads it: its own words (without its device's name) and its device."""

    state: State
    words: frozenset[str]
    device: str | None


@dataclass
class Suggestion:
    """What is proposed: `values` (key: entity id), why each other value is open, and the devices that could fill the
    screen; `ask`: they fit alike, the person says which."""

    values: dict[str, str] = field(default_factory=dict)
    open: dict[str, str] = field(default_factory=dict)
    rated: dict[str, list[str]] = field(default_factory=dict)  # what fits each value, the best first
    devices: list[dict[str, Any]] = field(default_factory=list)
    ask: bool = False
    unlike: dict[str, set[str]] = field(default_factory=dict)  # what is another kind of thing than the value: never proposed
    targets: set[str] = field(default_factory=set)  # the values that are something to reach, not a reading

    def lacks(self, key: str, fits: list[Any]) -> dict[str, str]:
        """What to say where nothing of the right kind is there: "target" for a target value, "match" for any other."""
        return {} if fits else {"lacks": "target" if key in self.targets else "match"}

    def counts(self) -> dict[str, Any]:
        """How many are filled and why the others are open, for a place that may not learn the home's devices."""
        return {"filled": len(self.values), "open": dict(self.open)}


def entities(hass: HomeAssistant) -> list[Entity]:
    """Every entity something could be read from, without the safety ones."""
    ents, devs = er.async_get(hass), dr.async_get(hass)
    out = []
    for st in hass.states.async_all():
        if safety_of(st.entity_id, st.attributes.get("device_class")) is not None:
            continue
        ent = ents.async_get(st.entity_id)
        dev = devs.async_get(ent.device_id) if ent and ent.device_id else None
        name = st.name
        if dev and (called := dev.name_by_user or dev.name) and name.lower().startswith(called.lower()):
            name = name[len(called) :]
        out.append(Entity(st, frozenset(tokens(name)), dev.id if dev else None))
    return out


def need_words(port: dict[str, Any]) -> set[str]:
    """The words that say what a value is: the author's name and description, the words beside it, its key."""
    fields: Iterable[str] = ("name_hint", "description", "near", "key")
    return set().union(*(tokens(port.get(k)) for k in fields))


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


def wrong_kind(port: dict[str, Any], words: set[str], entity: Entity) -> bool:
    """Whether an entity is another kind of thing than the value, however alike the names: a wrong value on a screen
    looks right, so an empty line is better. A target is never filled with what is measured, nor the other way round;
    a time never with a percentage or a bare number."""
    if ("target" in words) != ("target" in entity.words):
        return True
    unit = entity.state.attributes.get("unit_of_measurement")
    if port.get("unit") in _TIMES or words & {"time", "eta"}:
        if unit in _TIMES or entity.state.attributes.get("device_class") in _WHEN:
            return False
        return bool(unit) or _is_number(entity.state.state)
    return False


def score(port: dict[str, Any], words: set[str], entity: Entity) -> int:
    """How well an entity fits a value: 0 for not at all, STRONG and more for one that its words name."""
    st = entity.state
    if not _safety_allowed(port, st) or port["domain"] not in ("*", st.domain):
        return 0
    if port.get("device_class") and st.attributes.get("device_class") != port["device_class"]:
        return 0
    if wrong_kind(port, words, entity) or (unit := _unit_fits(port, st)) is None:
        return 0
    if port.get("numeric") and st.state not in AWAY and not _is_number(st.state):
        return 0
    both = words & entity.words
    telling = both - _COMMON
    if not telling:
        return min(unit + len(both), STRONG - 1)
    odd = len((words ^ entity.words) & _TELLS)
    return max(1, STRONG * len(telling) + len(both - telling) + unit - 2 * odd)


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


def suggest(hass: HomeAssistant, ports: list[dict[str, Any]], device: str | None = None) -> Suggestion:
    """The entities for a design's values (`ports` that are read); `device`: the one the person chose for them."""
    live = [e for e in entities(hass) if e.state.state not in AWAY]
    out = Suggestion()
    rated: dict[str, list[Rated]] = {}
    for port in ports:
        if port["direction"] != "in":
            continue
        if is_safety_port(port):
            out.open[port["key"]] = "your_choice"
            continue
        words = need_words(port)
        if "target" in words:
            out.targets.add(port["key"])
        out.unlike[port["key"]] = {e.state.entity_id for e in live if wrong_kind(port, words, e)}
        rated[port["key"]] = [(s, e) for e in live if (s := score(port, words, e)) >= STRONG]
        order = sorted(rated[port["key"]], key=lambda f: (-f[0], f[1].device != device, f[1].state.entity_id))
        out.rated[port["key"]] = [e.state.entity_id for _, e in order]
    per_device: dict[str, dict[str, Rated]] = {}
    for key, found in rated.items():
        for dev in {e.device for _, e in found if e.device}:
            if best := _clear([f for f in found if f[1].device == dev], 1):
                per_device.setdefault(dev, {})[key] = best
    # One value alone does not make a device the screen's: a thermometer in every room fits one reading.
    several = {d: picks for d, picks in per_device.items() if len(picks) > 1 or d == device}
    order = sorted(several, key=lambda d: (-len(several[d]), -sum(s for s, _ in several[d].values())))
    devs = dr.async_get(hass)
    for d in order:
        entry = devs.async_get(d)
        name = (entry.name_by_user or entry.name) if entry else None
        out.devices.append({"id": d, "name": name or "", "n": len(several[d])})
    chosen, asked = device if device in several else None, set()
    if device is None and order:
        rivals = [d for d in order if len(several[d]) >= 0.7 * len(several[order[0]])]
        if len(rivals) > 1:
            out.ask, asked = True, set().union(*(several[d] for d in rivals))
        else:
            chosen = order[0]
    for key, found in rated.items():
        pick = several[chosen].get(key) if chosen else None
        if pick is None and key not in asked:
            pick = _clear(found, MARGIN)
        if pick:
            out.values[key] = pick[1].state.entity_id
        else:
            out.open[key] = "several" if found else "no_match"
    return out


def suggest_press(hass: HomeAssistant, text: str, candidates: list[dict[str, Any]], devices: set[str | None]) -> str | None:
    """The control a button's own words name ("Stopp" is the printer's "Stop print"), to be offered to the person and
    never filled in: what the button does has to be what the entity does, each of its words has to be in the entity's
    name ("Home Z" is not "Home XY"), and only one may fit. Never a lock, an alarm or a door."""
    plain = unicodedata.normalize("NFKD", (text or "").lower()).encode("ascii", "ignore").decode()
    asked = {_CANON.get(w, w) for w in re.findall(r"[a-z0-9]+", plain)}
    if not asked & ACTIONS:
        return None
    names = {e.state.entity_id: e for e in entities(hass)}
    fits = []
    for c in candidates:
        if c["safety"] or not (e := names.get(c["entity_id"])) or (devices and e.device not in devices):
            continue
        bare = unicodedata.normalize("NFKD", e.state.name.lower()).encode("ascii", "ignore").decode()
        does = e.words | {_CANON.get(w, w) for w in re.findall(r"[a-z0-9]+", bare)}
        if asked <= does and len(presses := [r for r in c["controls"] if r.endswith(".press")]) == 1:
            fits.append(presses[0])
    return fits[0] if len(fits) == 1 else None
