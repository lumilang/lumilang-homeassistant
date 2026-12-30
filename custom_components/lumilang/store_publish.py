"""Share a design through the store (HA-30, HA-281, CLD-66, CLD-69): an assistant's version, a screen file, a tile
design or what a panel shows (share_source.py). Its entity keys become generic ports, the bytes that would leave are
shown and checked here first, and what is sent is a private draft unless the person asks for a link or a public
listing, which only their approval on the store website grants.

Parametrize: every key the document reads that names an entity of this house (`sensor.anna_room_temp`,
`light.kitchen.brightness`) becomes a port key (`temperature`, `brightness`) in the document, the sample state and
`bindings.json`; entity ids, addresses, email addresses and secrets are then looked for in every string that would
leave, and any found blocks the publish with its path. Names are not looked for: the person sees the screen and one
list of its texts, and replaces what they do not want to share. No value of this home leaves either: the sample state
is made up (screen_samples.py). The lineage (one design, file or assistant link, or one reused store item) keeps its
store item in `.storage`, so a later share of it is a new version, not a new item.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store as Storage
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import display as displays, works_with
from .bindings import SHORT, named_entity, numeric_keys
from .const import DOMAIN
from .lumilang import MOST_ENDS, ends_together, state_keys, strip_notes
from .screen_samples import samples
from .share_photos import MOST as MOST_PHOTOS, PHOTOS
from .share_source import (
    DESIGN_FILE,
    SLOT,
    SOURCE,
    Neutral,
    Shared,
    as_read_now,
    async_picture,
    async_source,
    named,
    neutral,
    sample_of,
    used,
)
from .store import _UUID, StoreError
from .store_client import StoreRefused, async_call, linked
from .store_ports import KEY
from .values import keys_in, rename_keys
from .write_out import async_readable

SHARES: HassKey[Shares] = HassKey(f"{DOMAIN}_store_shares")
LICENSES = ("CC-BY-4.0", "CC0-1.0")
TARGETS = ("private", "unlisted", "public")
_ENTITY_KEY = re.compile(r"^([a-z_]+)\.([a-z0-9_]+)(?:\.([a-z0-9_]+))?$")
MOST_TEXTS = 2000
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
_HOST = re.compile(
    r"(?i)\b(?:https?|mqtts?|wss?)://|\b\d{1,3}(?:\.\d{1,3}){3}\b|\b[a-z0-9-]+\.(?:local|lan|home|internal)\b"
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_SECRET = re.compile(r"\b(?:[A-Za-z0-9_-]{32,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+)\b")
_TAG = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
NAME_WORD = {"sensor": "sensor", "binary_sensor": "sensor", "weather": "forecast", "light": "light", "switch": "switch"}


class Shares:
    """lineage -> store item id, in `.storage` (a lineage: `design:<id>`, `file:<name>`, `link:<assistant link>`, or
    `store:<item>` for a reused one)."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Storage[dict[str, Any]] = Storage(hass, 1, f"{DOMAIN}.store_shares")
        self.items: dict[str, str] = {}
        self._loaded = False

    async def async_load(self) -> None:
        if not self._loaded:
            self.items = ((await self._store.async_load()) or {}).get("items", {})
            self._loaded = True

    async def async_set(self, lineage: str, item: str) -> None:
        self.items[lineage] = item
        await self._store.async_save({"items": self.items})


def _walk_dollars(v: Any, found: list[str]) -> None:
    if isinstance(v, str):
        found.extend(n for n in keys_in(v) if not n.startswith((".", "g.")))
    elif isinstance(v, dict):
        if isinstance(v.get("$"), str):
            found.append(v["$"])
        for x in v.values():
            _walk_dollars(x, found)
    elif isinstance(v, list):
        for x in v:
            _walk_dollars(x, found)


def _hint(domain: str, device_class: str | None, attribute: str | None) -> str:
    """A generic hint ("Temperature sensor", "Light brightness"): never a friendly name, an area or an entity id."""
    if attribute:
        return f"{domain.replace('_', ' ').capitalize()} {attribute.replace('_', ' ')}"[:80]
    word = NAME_WORD.get(domain, domain.replace("_", " "))
    device_class = "status" if device_class == "enum" else device_class
    return (f"{device_class.replace('_', ' ').capitalize()} {word}" if device_class else word.capitalize())[:80]


def _bound(binding: Any) -> tuple[str, str | None] | None:
    """(entity id, attribute) of a file's own binding that reads one entity; None for a template or a source."""
    if isinstance(binding, str):
        m = _ENTITY_KEY.match(binding)
        return (f"{m[1]}.{m[2]}", m[3]) if m else None
    if isinstance(binding, dict) and isinstance(binding.get("entity_id"), str):
        attribute = binding.get("attribute")
        return binding["entity_id"], attribute if isinstance(attribute, str) else None
    return None


def propose(
    hass: HomeAssistant, document: dict[str, Any], state: dict[str, Any], bindings: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """The ports a version would share: one per key it reads that names an entity here (or an entity-shaped key in its
    sample values), or that the file's own `bindings` give an entity, with a neutral key from the device class,
    attribute or domain, deduplicated (`temperature_2`)."""
    keys: list[str] = []
    _walk_dollars(document, keys)
    numeric = numeric_keys(document)
    out: list[dict[str, Any]] = []
    used: set[str] = set()
    domains = {s.domain for s in hass.states.async_all()}
    for key in dict.fromkeys([*keys, *state]):
        own = _bound((bindings or {}).get(key))
        m = _ENTITY_KEY.match(f"{own[0]}.{own[1]}" if own and own[1] else own[0] if own else key)
        if not m or not ((st := named_entity(hass, f"{m[1]}.{m[2]}")) or m[1] in domains):
            continue
        domain = st.domain if st else m[1]  # a short name's own
        dc = st.attributes.get("device_class") if st else None
        unit = st.attributes.get("unit_of_measurement") if st else None
        base = re.sub(r"[^a-z0-9_]", "_", (m[3] or dc or domain).lower()).strip("_") or "value"
        base = base if KEY.match(base) else f"p_{base}"[:60]
        name, n = base, 2
        while name in used:
            name, n = f"{base}_{n}", n + 1
        used.add(name)
        port: dict[str, Any] = {
            "from": key,
            "key": name,
            "domain": domain,
            "name_hint": _hint(domain, dc if isinstance(dc, str) else None, m[3]),
            "required": True,
        }
        if isinstance(dc, str) and not m[3]:
            port["device_class"] = dc[:32]
        if isinstance(unit, str) and not m[3]:
            port["unit"] = unit[:32]
        if m[3]:
            port["attribute"] = m[3]
        if key in numeric:
            port["as"] = "number"
        out.append(port)
    return out[:64]


def merge(proposed: list[dict[str, Any]], asked: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """The person's changes (key, hint, required) over the proposal, by the entity key each came from."""
    if not asked:
        return proposed
    by_from = {p.get("from"): p for p in asked if isinstance(p, dict)}
    out = []
    for p in proposed:
        mine = by_from.get(p["from"]) or {}
        out.append(
            {
                **p,
                **{k: mine[k] for k in ("key", "name_hint") if isinstance(mine.get(k), str)},
                **({"required": mine["required"]} if isinstance(mine.get("required"), bool) else {}),
            }
        )
    return out


def _rename(v: Any, keys: dict[str, str]) -> Any:
    if isinstance(v, str):
        return rename_keys(v, keys)
    if isinstance(v, dict):
        return {k: (keys.get(x, x) if k == "$" and isinstance(x, str) else _rename(x, keys)) for k, x in v.items()}
    if isinstance(v, list):
        return [_rename(x, keys) for x in v]
    return v


def bindings_file(ports: list[dict[str, Any]]) -> dict[str, Any]:
    """`bindings.json` as the store's bindings.schema.json spells it (format 1)."""
    out = []
    for p in ports:
        port: dict[str, Any] = {
            "key": p["key"],
            "placeholder": "{{" + p["key"] + "}}",
            "direction": "in",
            "domain": p["domain"],
            "required": p["required"],
        }
        for k in ("device_class", "unit", "attribute", "as", "name_hint"):
            if p.get(k):
                port[k] = p[k]
        out.append(port)
    return {"format": 1, "ports": out}


def _replaced(v: Any, path: str, said: dict[str, str], ids: dict[str, str], key: str = "") -> Any:
    """`v` with the person's replacements: a text by its path, a node's id wherever the document names it."""
    if isinstance(v, dict):
        return {k: _replaced(x, f"{path}/{k}", said, ids, k) for k, x in v.items()}
    if isinstance(v, list):
        return [_replaced(x, f"{path}/{i}", said, ids, key) for i, x in enumerate(v)]
    if not isinstance(v, str):
        return v
    if path in said:
        return said[path]
    return v if key in _FORMAT_KEYS else ids.get(v, v)


def _sample_said(v: Any, path: str, said: dict[str, str]) -> Any:
    """The sample values with the person's replacements; a number or a yes/no stays one where what they typed is one."""
    if isinstance(v, dict):
        return {k: _sample_said(x, f"{path}/{k}", said) for k, x in v.items()}
    if isinstance(v, list):
        return [_sample_said(x, f"{path}/{i}", said) for i, x in enumerate(v)]
    if path not in said:
        return v
    new = said[path]
    if isinstance(v, bool) and new.lower() in ("true", "false"):
        return new.lower() == "true"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        try:
            number = json.loads(new)
        except ValueError:
            return new
        return number if type(number) in (int, float) else new
    return new


def _ids_said(document: dict[str, Any], said: dict[str, str]) -> dict[str, str]:
    """The replacements that rename a node's id, as old id -> new id."""
    ids: dict[str, str] = {}
    for path, new in said.items():
        # The screen's own id (`#/id`) is named nowhere else, so changing it changes nothing else.
        if path.startswith("main.lumi.json#/") and path.endswith("/id") and path != "main.lumi.json#/id":
            at: Any = document
            for seg in path.split("#/", 1)[1].split("/"):
                try:
                    at = at[int(seg)] if isinstance(at, list) else at[seg]
                except (KeyError, IndexError, ValueError, TypeError):
                    at = None
                    break
            if isinstance(at, str):
                ids[at] = new
    return ids


def _where(tree: Any, path: str) -> dict[str, str]:
    """A leak's place in words: the text itself, the property it is, and the node (type and id) that has it."""
    at, node = tree, None
    segs = path.split("#/", 1)[1].split("/") if "#/" in path else []
    for seg in segs:
        if isinstance(at, dict) and isinstance(at.get("type"), str):
            node = at
        try:
            at = at[int(seg)] if isinstance(at, list) else at[seg]
        except (KeyError, IndexError, ValueError, TypeError):
            return {}
    out = {"field": segs[-1] if segs else ""}
    if isinstance(at, str):
        out["value"] = at[:200]
    if node:
        out["node"] = str(node["type"])[:40]
        if isinstance(node.get("id"), str):
            out["id"] = node["id"][:64]
    return out


# Keys whose text a person reads or wrote; elsewhere a text is listed when it looks written by a person.
_TEXT_KEYS = frozenset(
    {
        "text",
        "title",
        "label",
        "alt",
        "value",
        "placeholder",
        "options",
        "items",
        "name",
        "caption",
        "hint",
        "url",
        "src",
    }
)
_FORMAT_KEYS = frozenset({"type", "d", "points", "transform", "$"})
# A key in braces only: an expression with a quoted text in it is a text the person has to see.
_ONLY_PLACEHOLDER = re.compile(r"\{[^{}'\"]*\}")


def _written(key: str, text: str) -> bool:
    if key in _FORMAT_KEYS or not text.strip() or _ONLY_PLACEHOLDER.fullmatch(text.strip()):
        return False
    return key in _TEXT_KEYS or (not text.startswith("#") and (" " in text.strip() or text != text.lower()))


def texts(document: dict[str, Any], sample: dict[str, Any], leaks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The texts and sample values that would leave, as {path, value, field, node?, id?, why?}: what the person looks
    over and may replace. Every text a leak was found in is one of them."""
    flagged = {leak["path"]: leak["why"] for leak in leaks}
    out: list[dict[str, Any]] = []

    def walk(v: Any, path: str, key: str, every: bool) -> None:
        if isinstance(v, dict):
            for k, x in v.items():
                walk(x, f"{path}/{k}", k, every)
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, f"{path}/{i}", key, every)
        elif v is not None:
            listed = every or path in flagged or path == "main.lumi.json#/id"
            if listed or (isinstance(v, str) and _written(key, v)):
                value = v if isinstance(v, str) else json.dumps(v)
                why = {"why": flagged[path]} if path in flagged else {}
                out.append({"path": path, **_where(tree, path), "value": value, **why})

    for tree, name, every in ((document, "main.lumi.json", False), (sample, "state/sample.json", True)):
        walk(tree, f"{name}#", "", every)
    # What the person cannot be shown is not shared.
    if len(out) > MOST_TEXTS:
        raise StoreError("bad_document")
    return out


def parametrize(
    hass: HomeAssistant,
    document: dict[str, Any],
    state: dict[str, Any],
    ports: list[dict[str, Any]],
    said: dict[str, str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """(document, bindings, state) as they would leave, and every leak found in them as {path, why, ...where}. `said`:
    the person's replacements by leak path, put in before the search, so they are searched like the rest."""
    keys = {p["from"]: p["key"] for p in ports}
    names = {p["key"] for p in ports}
    bad = [p for p in ports if not isinstance(p.get("key"), str) or not KEY.match(p["key"])]
    doc = _rename(copy.deepcopy(document), keys)
    sample = {keys.get(k, k): v for k, v in (state or {}).items()}
    if said:
        ids = _ids_said(doc, said)
        doc = _replaced(doc, "main.lumi.json#", said, ids)
        sample = _sample_said(sample, "state/sample.json#", said)
    bindings = bindings_file(ports)
    leaks: list[dict[str, Any]] = [{"path": f"bindings.json#/ports/{ports.index(p)}/key", "why": "key"} for p in bad]
    if len(names) != len(ports):
        leaks.append({"path": "bindings.json#/ports", "why": "duplicate_key"})
    domains = {s.domain for s in hass.states.async_all()}
    for name, tree in (("main.lumi.json", doc), ("bindings.json", bindings), ("state/sample.json", sample)):
        found: list[dict[str, Any]] = []
        _scan(tree, f"{name}#", domains, found)
        leaks += [{**leak, **_where(tree, leak["path"])} for leak in found]
    return doc, bindings, sample, leaks[:50]


def _of_somebody(m: re.Match[str], domains: set[str]) -> bool:
    """Whether a dotted name is an entity's: of a kind this home has, a short name, or one of a kind it lacks."""
    domain, name = m[1].lower(), m[2]
    if domain in domains or SHORT.fullmatch(m[0]):
        return True
    return domain in _KINDS and name.lower() not in _WORDS and not name.isdigit() and not re.match("[A-Z][a-z]*$", name)


def _scan(v: Any, path: str, domains: set[str], out: list[dict[str, str]]) -> None:
    """Every entity id, address, email address and secret in `v`, its keys included."""
    if isinstance(v, dict):
        for k, x in v.items():
            if k != "$":
                _scan(k, f"{path}/{k}~key", domains, out)
            _scan(x, f"{path}/{k}", domains, out)
        return
    if isinstance(v, list):
        for i, x in enumerate(v):
            _scan(x, f"{path}/{i}", domains, out)
        return
    if not isinstance(v, str):
        return
    why = None
    if any(_of_somebody(m, domains) for m in _ID_IN_TEXT.finditer(v)):
        why = "entity_id"
    elif _HOST.search(v):
        why = "host"
    elif _EMAIL.search(v):
        why = "email"
    elif _SECRET.search(v) and not re.fullmatch(r"[0-9a-f]{64}", v):
        why = "secret"
    if why:
        out.append({"path": path.removesuffix("~key"), "why": why})


_VERB = re.compile(r"^([a-z_]+\.[a-z0-9_]+)((?:\.[a-z_]+)+)$")


def _buttons(hass: HomeAssistant, document: dict[str, Any], ports: list[dict[str, Any]]) -> tuple[dict[str, Any], int]:
    """The document with each control that names an entity (`light.kitchen.toggle`) named by its port instead, and how
    many there are: whoever opens the design connects them, since what they do is not carried along."""
    names = {".".join(p["from"].split(".")[:2]): p["key"] for p in ports if "attribute" not in p}
    taken = {p["key"] for p in ports}
    count = 0

    def name_of(entity_id: str) -> str:
        if entity_id not in names:
            domain, n = entity_id.partition(".")[0], 1
            while (name := f"{domain}_{n}") in taken:
                n += 1
            taken.add(name)
            names[entity_id] = name
        return names[entity_id]

    def walk(v: Any, on: bool) -> Any:
        nonlocal count
        if isinstance(v, dict):
            return {k: walk(x, on or k == "on") for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x, on) for x in v]
        if on and isinstance(v, str) and (m := _VERB.match(v)) and named(hass, m[1]):
            count += 1
            return name_of(m[1]) + m[2]
        return v

    return walk(document, False), count


def _made_up(shared: Shared, document: dict[str, Any], ports: list[dict[str, Any]]) -> dict[str, Any]:
    """The sample values a document leaves with: made up, but for a key that is the document's own (its page, a text
    nothing fills). They are made for the ports' names: a guess at an entity's would say its name."""
    of_home = {p["from"] for p in ports} | set(shared.bindings)
    read = state_keys(document)
    own = {k: v for k, v in shared.state.items() if k in read and k not in of_home and not _ENTITY_KEY.match(k)}
    guessed = samples(_rename(copy.deepcopy(document), {p["from"]: p["key"] for p in ports}))
    for p in ports:
        if p["key"] in guessed:
            guessed[p["key"]] = sample_of(p, guessed[p["key"]])
    return {**guessed, **own}


def _scan_design(hass: HomeAssistant, file: dict[str, Any], out: list[dict[str, str]]) -> None:
    """`_scan` of a tile design: its slots stand for entities, and a service Home Assistant has is named as such."""
    domains = {s.domain for s in hass.states.async_all()}

    def masked(v: Any, key: str = "") -> Any:
        if isinstance(v, dict):
            return {k: masked(x, k) for k, x in v.items()}
        if isinstance(v, list):
            return [masked(x, key) for x in v]
        if not isinstance(v, str):
            return v
        if key in ("action", "service"):
            domain, _, service = v.partition(".")
            if hass.services.has_service(domain, service) or domain not in domains:
                return ""
        return SLOT.sub("", v)

    _scan(masked(file), f"{DESIGN_FILE}#", domains, out)


def _design_texts(design: dict[str, Any], leaks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What a person wrote in a tile design: its titles and tile names, the texts of a drawn tile, all that its buttons
    send (a topic, a file, a message), and every text a leak was found in."""
    flagged = {leak["path"]: leak["why"] for leak in leaks}
    out: list[dict[str, Any]] = []

    def said(v: str, key: str, inside: str) -> bool:
        if not SLOT.sub("", v).strip():
            return False
        if inside in ("node", "bindings"):
            return _written(key, v)
        return key in ("name", "title", "empty", "text") or (inside != "" and key not in ("action", "service"))

    def walk(v: Any, path: str, key: str, inside: str = "") -> None:
        if isinstance(v, dict):
            for k, x in v.items():
                walk(
                    x,
                    f"{path}/{k}",
                    k,
                    inside or (k if k in ("tap", "hold", "actions", "data", "node", "bindings") else ""),
                )
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, f"{path}/{i}", key, inside)
        elif isinstance(v, str) and (path in flagged or said(v, key, inside)):
            why = {"why": flagged[path]} if path in flagged else {}
            out.append({"path": path, "field": key, "value": v, **why})

    walk(design, f"{DESIGN_FILE}#/design", "")
    return out


async def _async_design(hass: HomeAssistant, shared: Shared, said: dict[str, str]) -> dict[str, Any]:
    """What a tile design leaves as: itself with slots, and its first page drawn with made-up entities."""
    found: Neutral = neutral(hass, shared)
    root = f"{DESIGN_FILE}#/design"
    if said:
        found.file["design"] = _replaced(found.file["design"], root, said, {})
        found.spec = _replaced(found.spec, root, said, {})
    leaks: list[dict[str, Any]] = []
    _scan_design(hass, found.file, leaks)
    leaks = [{**leak, **_where(found.file, leak["path"])} for leak in leaks]
    display = shared.display or displays.BOARDS[displays.RECOMMENDED]
    document, sample = await async_picture(hass, found, display)
    domains = {s.domain for s in hass.states.async_all()}
    for name, tree in (("main.lumi.json", document), ("state/sample.json", sample)):
        drawn: list[dict[str, Any]] = []
        _scan(tree, f"{name}#", domains, drawn)
        # A text of the design is in its picture too: the design's own place is the one to change.
        leaks += [{**leak, **_where(tree, leak["path"])} for leak in drawn] if not leaks else []
    return {
        "ports": [],
        "document": document,
        "bindings": None,
        "state": sample,
        "leaks": leaks[:50],
        "texts": _design_texts(found.file["design"], leaks),
        "design": found.file,
        "left_out": list(dict.fromkeys(found.left_out)),
        "shows": [{"domain": s["domain"], "device_class": s.get("device_class")} for s in found.file["slots"]],
        "pages": len(found.file["design"]["pages"]),
        "boards": [f"{display.w}x{display.h}"],
    }


async def async_preview(
    hass: HomeAssistant,
    shared: Shared,
    asked: list[dict[str, Any]] | None,
    said: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Exactly what would leave, with its ports, its texts, any leak found, and what the sheet's draft is made of."""
    if shared.spec is not None:
        got = await _async_design(hass, shared, said or {})
    else:
        document = as_read_now(await async_readable(hass, shared.document or {}))
        ports = merge(propose(hass, document, {}, shared.bindings), asked)
        sample = _made_up(shared, document, ports)
        document, buttons = _buttons(hass, document, ports)
        doc, bindings, state, leaks = parametrize(hass, document, sample, ports, said)
        got = {
            "ports": ports,
            "document": doc,
            "bindings": bindings,
            "state": state,
            "leaks": leaks,
            "texts": texts(doc, state, leaks),
            "design": None,
            "left_out": ["buttons"] if buttons else [],
            "shows": [{"domain": p["domain"], "device_class": p.get("device_class")} for p in ports],
            "pages": 1,
            "boards": [f"{d.w}x{d.h}"] if (d := shared.display) else [],
        }
    trees = (shared.document or {}, got["document"], strip_notes(got["document"]), got["state"], got["design"] or {})
    # As it is sent from here and as whoever opens it reads it, without its notes (HA-111).
    if max(map(ends_together, trees)) > MOST_ENDS:
        raise StoreError("bad_document")
    return {**got, "title": shared.title}


PORT_IN = vol.Schema(
    {
        vol.Required("from"): str,
        vol.Optional("key"): str,
        vol.Optional("name_hint"): vol.All(str, vol.Length(max=80)),
        vol.Optional("required"): bool,
    },
    extra=vol.ALLOW_EXTRA,
)


async def _async_of(hass: HomeAssistant, msg: dict[str, Any]) -> Shared:
    """What a message shares: its `source`, or an assistant's version by `entry_id` as a page from before asks."""
    source = msg.get("source") or ({"kind": "assist", "id": msg["entry_id"]} if msg.get("entry_id") else None)
    if source is None:
        raise StoreError("no_entry")
    return await async_source(hass, source)


REPLACEMENTS = vol.All({str: vol.All(str, vol.Length(max=20000))}, vol.Length(max=MOST_TEXTS))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/assist/ports",
        vol.Exclusive("entry_id", "what"): str,
        vol.Exclusive("source", "what"): SOURCE,
        vol.Optional("ports"): [PORT_IN],
        vol.Optional("replacements"): REPLACEMENTS,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_assist_ports(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The ports a version would share, exactly what would leave Home Assistant, its texts and any leak found."""
    try:
        got = await async_preview(hass, await _async_of(hass, msg), msg.get("ports"), msg.get("replacements"))
        connection.send_result(msg["id"], got)
    except StoreError as err:
        connection.send_error(msg["id"], err.code, err.code)


def _tags(tags: list[str]) -> list[str]:
    out = []
    for t in tags:
        t = re.sub(r"[^a-z0-9-]+", "-", t.strip().lower()).strip("-")[:40]
        if _TAG.match(t) and t not in out:
            out.append(t)
    return out[:12]


def failed_lines(checklist: Any, target: str, params: dict[str, Any]) -> list[dict[str, str]]:
    """The gate's lines that keep this target back (failed or pending), as `{id, status, what, fix}`; the ids from
    `params.failed` when the store sent no checklist."""
    lines = checklist.get("lines") if isinstance(checklist, dict) else None
    out = [
        {
            "id": _cap(x.get("id"), 40),
            "status": _cap(x.get("status"), 10),
            "what": _cap(x.get("what"), 400),
            "fix": _cap(x.get("fix"), 400),
        }
        for x in (lines if isinstance(lines, list) else [])[:20]
        if isinstance(x, dict)
        and x.get("status") != "pass"
        and target in (x.get("required_for") if isinstance(x.get("required_for"), list) else [target])
    ]
    if not out:
        ids = str(params.get("failed") or "")
        out = [{"id": i.strip()[:40], "status": "fail", "what": "", "fix": ""} for i in ids.split(",") if i.strip()][
            :20
        ]
    return out


def _cap(v: Any, n: int) -> str:
    return v[:n] if isinstance(v, str) else ""


def _older(err: StoreRefused) -> bool:
    """Whether a store refused a field it does not know yet: it is from before designs were shared this way."""
    detail = str(err.params.get("detail") or "")
    return err.status == 400 and any(w in detail for w in ("handoff", "works_with"))


async def _async_photos(
    hass: HomeAssistant, item_id: str, photos: list[dict[str, Any]], kept: list[dict[str, Any]] | None
) -> list[str]:
    """Bring the item's photos to what the sheet shows: those it had and the person kept (None: the sheet did not know
    them, so all stay), then the picked ones, in that order with their words. Why each one failed that did."""
    failed = []
    if kept is not None:
        try:
            for row in await _async_item_photos(hass, item_id):
                if row["id"] not in {k["id"] for k in kept}:
                    await async_call(hass, "DELETE", f"/v1/items/{item_id}/photos/{row['id']}")
        except StoreError as err:
            failed.append(err.code)
    for photo in photos:
        held = hass.data[PHOTOS].get(photo["id"])
        if held is None:
            failed.append("photo_gone")
            continue
        try:
            row = await async_call(hass, "POST", f"/v1/items/{item_id}/photos", held[0], kind=held[1]) or {}
        except StoreError as err:
            failed.append(err.code)
            continue
        hass.data[PHOTOS].forget(photo["id"])
        photo["row"] = row.get("id")
    said = {p["row"]: p["alt"] for p in photos if p.get("row") and p.get("alt")}
    said |= {k["id"]: k.get("alt", "") for k in kept or []}
    if said:
        try:
            # Named together: the store takes the whole list, those the item had already with their own words.
            rows = await _async_item_photos(hass, item_id)
            order = [{"id": r["id"], "alt": said.get(r["id"], r["alt"])} for r in rows]
            if any(o["alt"] != r["alt"] for o, r in zip(order, rows, strict=True)):
                await async_call(hass, "PUT", f"/v1/items/{item_id}/photos", {"photos": order})
        except StoreError as err:
            failed.append(err.code)
    return failed


async def _async_item_photos(hass: HomeAssistant, item_id: str) -> list[dict[str, str]]:
    """The photos the item has at the store, in their order: `{id, alt}`."""
    rows = (await async_call(hass, "GET", f"/v1/me/items/{item_id}/photos") or {}).get("photos")
    return [
        {"id": r["id"], "alt": _cap(r.get("alt"), 200)}
        for r in (rows if isinstance(rows, list) else [])
        if isinstance(r, dict) and isinstance(r.get("id"), str) and _UUID.match(r["id"])
    ]


async def async_shared_before(hass: HomeAssistant, shared: Shared) -> dict[str, Any] | None:
    """What the person said of this design when they shared it before, so the sheet starts from their words and not
    from a new draft over them; None for one never shared, or deleted since."""
    shares = hass.data.setdefault(SHARES, Shares(hass))
    await shares.async_load()
    item_id = shares.items.get(shared.lineage)
    if item_id is None or not linked(hass):
        return None
    try:
        item = await async_call(hass, "GET", f"/v1/me/items/{item_id}") or {}
        photos = await _async_item_photos(hass, item_id)
    except StoreRefused as err:
        if err.status == 404:
            return None
        raise
    versions = item.get("versions")
    newest = versions[0] if isinstance(versions, list) and versions and isinstance(versions[0], dict) else {}
    tags = item.get("tags")
    return {
        "title": _cap(item.get("title"), 80),
        "summary": _cap(item.get("summary"), 280),
        "description": _cap(item.get("description"), 8000),
        "tags": [t for t in (tags if isinstance(tags, list) else []) if isinstance(t, str) and _TAG.match(t)][:12],
        "license": newest.get("license") if newest.get("license") in LICENSES else None,
        "works_with": works_with.clean(item.get("works_with")),
        "photos": photos,
        "share_url": item["share_url"] if isinstance(item.get("share_url"), str) else None,
    }


SAID = ("title", "summary", "description", "tags", "changelog")


def _all_photos(msg: dict[str, Any]) -> list[dict[str, Any]]:
    return [*msg.get("kept", []), *msg.get("photos", [])]


def listing_leaks(hass: HomeAssistant, words: dict[str, Any]) -> list[dict[str, str]]:
    """What must not leave in the words said of the design (SAID and `photos`, theirs): `{field, why}`, each once."""
    found: list[dict[str, str]] = []
    _scan(words, "", {s.domain for s in hass.states.async_all()}, found)
    return [dict(x) for x in dict.fromkeys((("field", f["path"].split("/")[1]), ("why", f["why"])) for f in found)]


async def async_publish(hass: HomeAssistant, msg: dict[str, Any]) -> dict[str, Any]:
    """Send the design as a private draft (a new item, or a new version of this lineage's item) with its photos; ask
    for a link or a listing when the target says so, under the number the person's waiting page has (`handoff`). A link
    or listing the store's checks refuse leaves the draft saved and says which checks (`gate`). StoreError:
    no_account, leak, store_older, or the store's code."""
    if not linked(hass):
        raise StoreError("no_account")
    shared = await _async_of(hass, msg)
    got = await async_preview(hass, shared, msg.get("ports"), msg.get("replacements"))
    if got["leaks"]:
        raise StoreRefused("leak", 422, {"path": got["leaks"][0]["path"], "why": got["leaks"][0]["why"]})
    words = {**{k: msg.get(k) or "" for k in SAID}, "photos": [p.get("alt", "") for p in _all_photos(msg)]}
    if found := listing_leaks(hass, words):
        raise StoreRefused("leak", 422, {"path": found[0]["field"], "why": found[0]["why"]})
    files = [{"path": "main.lumi.json", "content": json.dumps(got["document"], ensure_ascii=False)}]
    if got["bindings"] is not None:
        files.append({"path": "bindings.json", "content": json.dumps(got["bindings"], ensure_ascii=False)})
    if got["state"]:
        files.append({"path": "state/sample.json", "content": json.dumps(got["state"], ensure_ascii=False)})
    if got["design"]:
        files.append({"path": DESIGN_FILE, "content": json.dumps(got["design"], ensure_ascii=False)})
    version_body: dict[str, Any] = {"files": files, "license": msg["license"], "changelog": msg.get("changelog") or ""}
    if got["boards"]:
        version_body["board_classes"] = got["boards"]
    listed: dict[str, Any] = {"title": msg["title"].strip()[:80], "summary": msg.get("summary", "")[:280]}
    listed["tags"] = _tags(msg.get("tags", []))
    if "description" in msg:
        listed["description"] = msg["description"]
    if "works_with" in msg:
        listed["works_with"] = works_with.clean(msg["works_with"])
    shares = hass.data.setdefault(SHARES, Shares(hass))
    await shares.async_load()
    item_id = shares.items.get(shared.lineage)
    answer = None
    try:
        if item_id:
            try:
                answer = await async_call(hass, "POST", f"/v1/items/{item_id}/versions", version_body)
                # What is said of the design is the item's, not the version's: it says what the sheet said last.
                await async_call(hass, "PATCH", f"/v1/items/{item_id}", listed)
            except StoreRefused as err:
                if err.status != 404:
                    raise
                item_id = None  # the item was deleted on the website: share it as a new one
        if item_id is None:
            if "works_with" not in listed:  # sent before the sheet had found it out
                listed["works_with"] = await works_with.async_works_with(
                    hass, works_with.platforms_of(hass, used(hass, shared))
                )
            body = {**version_body, "kind": "scene", **listed}
            if shared.source and shared.source.get("version"):
                body["forked_from_version_id"] = shared.source["version"]
            answer = await async_call(hass, "POST", "/v1/items", body)
    except StoreRefused as err:
        if _older(err):
            raise StoreError("store_older") from err
        raise
    try:
        item_id = answer["item"]["id"]
        version = answer["version"]
        version_id, seq = version["id"], version.get("seq")
    except (KeyError, TypeError) as err:
        raise StoreError("bad_answer") from err
    await shares.async_set(shared.lineage, item_id)
    out: dict[str, Any] = {
        "item_id": item_id,
        "version_id": version_id,
        "seq": seq,
        "created": version.get("created", True) is not False,
        "submission": None,
        "photos_failed": await _async_photos(hass, item_id, [dict(p) for p in msg.get("photos", [])], msg.get("kept")),
    }
    if msg["target"] != "private":
        ask = {"target": msg["target"], **({"handoff": msg["handoff"]} if msg.get("handoff") else {})}
        try:
            sub = await async_call(hass, "POST", f"/v1/versions/{version_id}/submissions", ask)
        except StoreRefused as err:
            if _older(err):
                raise StoreError("store_older") from err
            if err.code != "store-gate-failed":
                raise
            # The draft is saved; the link or listing was refused. Which checks failed is the store's answer, as is.
            out["gate"] = {"target": msg["target"], "failed": failed_lines(err.checklist, msg["target"], err.params)}
            return out
        # The store answers `{submission: {id, status, approve_url, ...}, checklist}` (store/contract W6/W9).
        sub = (sub or {}).get("submission")
        sub = sub if isinstance(sub, dict) else {}
        out["submission"] = {"id": sub.get("id"), "approve_url": sub.get("approve_url"), "status": sub.get("status")}
    return out


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/store/publish",
        vol.Exclusive("entry_id", "what"): str,
        vol.Exclusive("source", "what"): SOURCE,
        vol.Required("title"): vol.All(str, vol.Length(min=1, max=80)),
        vol.Optional("summary", default=""): vol.All(str, vol.Length(max=280)),
        vol.Optional("description"): vol.All(str, vol.Length(max=8000)),
        vol.Optional("works_with"): vol.All([dict], vol.Length(max=works_with.MOST)),
        vol.Optional("photos", default=[]): vol.All(
            [
                {
                    vol.Required("id"): vol.Match(r"^[0-9a-f]{32}$"),
                    vol.Optional("alt"): vol.All(str, vol.Length(max=200)),
                }
            ],
            vol.Length(max=MOST_PHOTOS),
        ),
        # Those the design has at the store and keeps, with their words; the others go. Absent: all stay as they are.
        vol.Optional("kept"): vol.All(
            [
                {
                    vol.Required("id"): vol.All(str, vol.Match(_UUID)),
                    vol.Optional("alt", default=""): vol.All(str, vol.Length(max=200)),
                }
            ],
            vol.Length(max=MOST_PHOTOS),
        ),
        vol.Optional("handoff"): vol.All(str, vol.Match(r"^[A-Za-z0-9_-]{22,64}$")),
        vol.Optional("tags", default=[]): vol.All([str], vol.Length(max=12)),
        vol.Optional("license", default="CC-BY-4.0"): vol.In(LICENSES),
        vol.Optional("changelog"): vol.All(str, vol.Length(max=2000)),
        vol.Optional("ports"): [PORT_IN],
        vol.Optional("replacements"): REPLACEMENTS,
        vol.Optional("target", default="private"): vol.In(TARGETS),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_publish(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Share a version (CLD-66: a private draft, or a submission the person approves on the store website)."""
    try:
        connection.send_result(msg["id"], await async_publish(hass, msg))
    except StoreRefused as err:
        detail = err.params.get("path") or err.params.get("failed") or err.code
        connection.send_error(msg["id"], err.code, str(detail))
    except StoreError as err:
        connection.send_error(msg["id"], err.code, err.code)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/store/shared_before", vol.Required("source"): SOURCE}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_shared_before(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """What was said of this design when it was shared before, or `before: null`."""
    try:
        connection.send_result(msg["id"], {"before": await async_shared_before(hass, await _async_of(hass, msg))})
    except StoreError as err:
        connection.send_error(msg["id"], err.code, err.code)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/store/share_words",
        **{vol.Optional(k): vol.All(str, vol.Length(max=8000)) for k in SAID if k != "tags"},
        vol.Optional("tags"): vol.All([str], vol.Length(max=12)),
        vol.Optional("photos"): vol.All([str], vol.Length(max=2 * MOST_PHOTOS)),
    }
)
@websocket_api.require_admin
@callback
def ws_share_words(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What must not leave in the words the person writes about a design, said while they write."""
    words = {k: v for k, v in msg.items() if k in (*SAID, "photos")}
    connection.send_result(msg["id"], {"leaks": listing_leaks(hass, words)})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/store/share_result", vol.Required("submission"): vol.All(str, vol.Match(_UUID))}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_share_result(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Whether the person confirmed it on the store's page: `pending`, `approved` with its link, or how it ended."""
    try:
        answer = await async_call(hass, "GET", "/v1/me/submissions") or {}
    except StoreError as err:
        connection.send_error(msg["id"], err.code, err.code)
        return
    rows = answer.get("submissions")
    row = next((r for r in rows if isinstance(r, dict) and r.get("id") == msg["submission"]), {}) if rows else {}
    url = row.get("share_url")
    connection.send_result(
        msg["id"],
        {
            "status": _cap(row.get("status"), 20) or "unknown",
            "share_url": url
            if isinstance(url, str) and url.startswith(("https://", "http://")) and len(url) <= 300
            else None,
        },
    )


def async_setup(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_share_result)
    websocket_api.async_register_command(hass, ws_shared_before)
    websocket_api.async_register_command(hass, ws_share_words)
    websocket_api.async_register_command(hass, ws_assist_ports)
    websocket_api.async_register_command(hass, ws_publish)
