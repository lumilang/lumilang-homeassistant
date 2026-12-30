"""Share an assistant's version through the store (HA-30, CLD-66, CLD-69): its entity keys become generic ports, the
bytes that would leave are shown and checked here first, and what is sent is a private draft unless the person asks
for a link or a public listing, which only their approval on the store website grants.

Parametrize: every key the document reads that names an entity of this house (`sensor.anna_room_temp`,
`light.kitchen.brightness`) becomes a port key (`temperature`, `brightness`) in the document, the sample state and
`bindings.json`; entity ids, addresses, email addresses and secrets are then looked for in every string that would
leave, and any found blocks the publish with its path. Names are not looked for: the person sees the screen and one
list of its texts, and replaces what they do not want to share. The lineage (one assistant link, or one reused store
item) keeps its store item in
`.storage`, so a later share of it is a new version, not a new item.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store as Storage
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from .assist_history import HISTORY
from .bindings import SHORT, named_entity, numeric_keys
from .const import DOMAIN
from .lumilang import MOST_ENDS, PICTURE_AGE, ends_together, strip_notes
from .store import StoreError
from .store_client import StoreRefused, async_call, linked
from .store_ports import KEY
from .values import keys_in, rename_keys

SHARES: HassKey[Shares] = HassKey(f"{DOMAIN}_store_shares")
LICENSES = ("CC-BY-4.0", "CC-BY-SA-4.0", "CC0-1.0", "MIT")
TARGETS = ("private", "unlisted", "public")
_ENTITY_KEY = re.compile(r"^([a-z_]+)\.([a-z0-9_]+)(?:\.([a-z0-9_]+))?$")
MOST_TEXTS = 2000
# Case-blind: "Light.Kitchen_Ceiling" typed into a label is still this house's entity id.
_ID_IN_TEXT = re.compile(r"(?i)(?<![\w.])([a-z_]+)\.([a-z0-9_]+)(?!\w)")
_HOST = re.compile(
    r"(?i)\b(?:https?|mqtts?|wss?)://|\b\d{1,3}(?:\.\d{1,3}){3}\b|\b[a-z0-9-]+\.(?:local|lan|home|internal)\b"
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_SECRET = re.compile(r"\b(?:[A-Za-z0-9_-]{32,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+)\b")
_TAG = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
NAME_WORD = {"sensor": "sensor", "binary_sensor": "sensor", "weather": "forecast", "light": "light", "switch": "switch"}


class Shares:
    """lineage -> store item id, in `.storage` (a lineage: an assistant link, or `store:<item>` for a reused one)."""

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


def lineage_of(entry: dict[str, Any]) -> str:
    source = entry.get("source")
    return f"store:{source['item']}" if isinstance(source, dict) and source.get("item") else f"link:{entry['link']}"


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
    return (f"{device_class.replace('_', ' ').capitalize()} {word}" if device_class else word.capitalize())[:80]


def propose(hass: HomeAssistant, document: dict[str, Any], state: dict[str, Any]) -> list[dict[str, Any]]:
    """The ports a version would share: one per key it reads that names an entity here (or an entity-shaped key in its
    sample values), with a neutral key from the device class, attribute or domain, deduplicated (`temperature_2`)."""
    keys: list[str] = []
    _walk_dollars(document, keys)
    numeric = numeric_keys(document)
    out: list[dict[str, Any]] = []
    used: set[str] = set()
    domains = {s.domain for s in hass.states.async_all()}
    for key in dict.fromkeys([*keys, *state]):
        m = _ENTITY_KEY.match(key)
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
    ages = {old + PICTURE_AGE: new + PICTURE_AGE for old, new in keys.items()}  # a picture's age follows its key
    doc = _rename(copy.deepcopy(document), keys | ages)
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
    if any(m[1].lower() in domains or SHORT.fullmatch(m[0]) for m in _ID_IN_TEXT.finditer(v)):
        why = "entity_id"
    elif _HOST.search(v):
        why = "host"
    elif _EMAIL.search(v):
        why = "email"
    elif _SECRET.search(v) and not re.fullmatch(r"[0-9a-f]{64}", v):
        why = "secret"
    if why:
        out.append({"path": path.removesuffix("~key"), "why": why})


def _entry(hass: HomeAssistant, entry_id: str) -> dict[str, Any]:
    entry = hass.data[HISTORY].get(entry_id)
    if entry is None:
        raise StoreError("no_entry")
    if not isinstance(entry.get("document"), dict):
        raise StoreError("bad_document")
    return entry


def preview(
    hass: HomeAssistant,
    entry: dict[str, Any],
    asked: list[dict[str, Any]] | None,
    said: dict[str, str] | None = None,
) -> dict[str, Any]:
    ports = merge(propose(hass, entry["document"], entry.get("state") or {}), asked)
    doc, bindings, sample, leaks = parametrize(hass, entry["document"], entry.get("state") or {}, ports, said)
    # As it is sent from here and as whoever opens it reads it, without its notes (HA-111).
    if max(map(ends_together, (doc, strip_notes(doc), sample))) > MOST_ENDS:
        raise StoreError("bad_document")
    return {
        "ports": ports,
        "document": doc,
        "bindings": bindings,
        "state": sample,
        "leaks": leaks,
        "texts": texts(doc, sample, leaks),
    }


PORT_IN = vol.Schema(
    {
        vol.Required("from"): str,
        vol.Optional("key"): str,
        vol.Optional("name_hint"): vol.All(str, vol.Length(max=80)),
        vol.Optional("required"): bool,
    },
    extra=vol.ALLOW_EXTRA,
)

REPLACEMENTS = vol.All({str: vol.All(str, vol.Length(max=20000))}, vol.Length(max=MOST_TEXTS))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/assist/ports",
        vol.Required("entry_id"): str,
        vol.Optional("ports"): [PORT_IN],
        vol.Optional("replacements"): REPLACEMENTS,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_assist_ports(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The ports a version would share, exactly what would leave Home Assistant, its texts and any leak found."""
    try:
        got = preview(hass, _entry(hass, msg["entry_id"]), msg.get("ports"), msg.get("replacements"))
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


async def async_publish(hass: HomeAssistant, msg: dict[str, Any]) -> dict[str, Any]:
    """Send the version as a private draft (a new item, or a new version of this lineage's item); ask for a link or a
    listing when the target says so. A link or listing the store's checks refuse leaves the draft saved and says
    which checks (`gate`). StoreError: no_account, leak, or the store's code."""
    if not linked(hass):
        raise StoreError("no_account")
    entry = _entry(hass, msg["entry_id"])
    got = preview(hass, entry, msg["ports"], msg.get("replacements"))
    if got["leaks"]:
        raise StoreRefused("leak", 422, {"path": got["leaks"][0]["path"], "why": got["leaks"][0]["why"]})
    listing: list[dict[str, str]] = []
    said_of_it = {k: msg.get(k) or "" for k in ("title", "summary", "tags", "changelog")}
    _scan(said_of_it, "listing#", {s.domain for s in hass.states.async_all()}, listing)
    if listing:
        raise StoreRefused("leak", 422, listing[0])
    files = [
        {"path": "main.lumi.json", "content": json.dumps(got["document"], ensure_ascii=False)},
        {"path": "bindings.json", "content": json.dumps(got["bindings"], ensure_ascii=False)},
    ]
    if got["state"]:
        files.append({"path": "state/sample.json", "content": json.dumps(got["state"], ensure_ascii=False)})
    version_body: dict[str, Any] = {"files": files, "license": msg["license"], "changelog": msg.get("changelog") or ""}
    shares = hass.data.setdefault(SHARES, Shares(hass))
    await shares.async_load()
    lineage = lineage_of(entry)
    item_id = shares.items.get(lineage)
    answer = None
    if item_id:
        try:
            answer = await async_call(hass, "POST", f"/v1/items/{item_id}/versions", version_body)
        except StoreRefused as err:
            if err.status != 404:
                raise
            item_id = None  # the item was deleted on the website: share it as a new one
    if answer is None:
        body = {
            **version_body,
            "kind": "scene",
            "title": msg["title"].strip()[:80],
            "summary": msg.get("summary", "")[:280],
            "tags": _tags(msg.get("tags", [])),
        }
        source = entry.get("source")
        if isinstance(source, dict) and source.get("version"):
            body["forked_from_version_id"] = source["version"]
        answer = await async_call(hass, "POST", "/v1/items", body)
    try:
        item_id = answer["item"]["id"]
        version = answer["version"]
        version_id, seq = version["id"], version.get("seq")
    except (KeyError, TypeError) as err:
        raise StoreError("bad_answer") from err
    await shares.async_set(lineage, item_id)
    out: dict[str, Any] = {
        "item_id": item_id,
        "version_id": version_id,
        "seq": seq,
        "created": version.get("created", True) is not False,
        "submission": None,
    }
    if msg["target"] != "private":
        try:
            sub = await async_call(hass, "POST", f"/v1/versions/{version_id}/submissions", {"target": msg["target"]})
        except StoreRefused as err:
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
        vol.Required("entry_id"): str,
        vol.Required("title"): vol.All(str, vol.Length(min=1, max=80)),
        vol.Optional("summary", default=""): vol.All(str, vol.Length(max=280)),
        vol.Optional("tags", default=[]): vol.All([str], vol.Length(max=12)),
        vol.Optional("license", default="CC-BY-4.0"): vol.In(LICENSES),
        vol.Optional("changelog"): vol.All(str, vol.Length(max=2000)),
        vol.Required("ports"): [PORT_IN],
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


def async_setup(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_assist_ports)
    websocket_api.async_register_command(hass, ws_publish)
