"""Editing a screen somebody imported: a file, or one kept from an assistant. @req HA-150

The file stays the screen. It is never turned into a tile design: a change is spliced into its text (screen_text), and
what a person adds gets its device in the sidecar, as Connect keeps it (screen_connect). Nothing is written before the
person saves; the pair a save replaces is kept, so it can be put back. The sidecar's claim, actions and templates stay
as they are, so what an assistant's screen may do does not change, and what opens the home still asks (HA-103).
A store design is pinned to its version and has its own sheet.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import copy
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import dump, parse_yaml
import voluptuous as vol

from . import assistant_document, connect_hints, controls, kept_screen, messages, screen_text
from .bindings import async_values, parse_bindings, pictures_named
from .calls import async_problems
from .const import DOMAIN
from .files import FILES, SIDECAR, SIDECAR_SCHEMA, ScreenFile
from .lumilang import LumiLangError, emit_verbs, parse_document, state_keys
from .store_install import NAME
from .store_ports import unmapped_state
from .write_out import WriteOutError, async_readable, async_write_out, needs_writing

MAX_TEXT = 256 * 1024  # a design, counted without its white space: keeping one indents it
MAX_SENT = 2 * 1024 * 1024  # the same with it
KEPT = 20  # earlier pairs of one screen
HISTORY = ".history"  # in the screens folder; the folder's watcher reads files only
# What a new button does with a device, the first it offers. A lock has no toggle: the button unlocks, says so, and the
# panel asks before it does (HA-103).
TAPS = ("toggle", "press", "run", "trigger", "turn_on", "unlock")


class EditError(Exception):
    """Why nothing was done: no_screen, not_editable, bad_document, no_part, no_text, cannot_add, no_entity,
    changed, bad_mapping, no_version."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


def _digest(document: str, sidecar: str | None) -> str:
    return hashlib.sha256(json.dumps([document, sidecar]).encode()).hexdigest()


def _paths(folder: Path, file: str) -> tuple[Path, Path]:
    return folder / file, folder / f"{file.rsplit('.', 2)[0]}{SIDECAR}"


def _read(folder: Path, file: str) -> tuple[str, str | None]:
    """The pair as it is written, its line ends kept."""
    doc, side = _paths(folder, file)
    text = doc.read_bytes().decode()
    return text, side.read_bytes().decode() if side.exists() else None


def _put(path: Path, text: str | None) -> None:
    if text is None:
        path.unlink(missing_ok=True)
        return
    part = path.with_name(f".{path.name}.tmp")
    try:
        part.write_bytes(text.encode())
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)


def versions(folder: Path, file: str) -> list[dict[str, str]]:
    """The earlier pairs of a screen, newest first."""
    kept = sorted((folder / HISTORY / file).glob("*.json"), reverse=True)
    return [{"id": p.stem, "at": json.loads(p.read_text("utf-8"))["at"]} for p in kept]


def keep(folder: Path, file: str) -> None:
    """The pair as it is now, before something replaces it; nothing when there is none yet."""
    if not (folder / file).exists():
        return
    document, sidecar = _read(folder, file)
    now = dt_util.utcnow()
    into = folder / HISTORY / file
    into.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%dT%H%M%S%f")
    _put(into / f"{stamp}.json", json.dumps({"at": now.isoformat(), "document": document, "sidecar": sidecar}))
    for old in sorted(into.glob("*.json"), reverse=True)[KEPT:]:
        old.unlink()


def keep_saved(folder: Path, file: str, at: str, document: str, sidecar: str | None) -> None:
    """A pair replaced at `at`, among the earlier ones, once; none of those is dropped for it."""
    into = folder / HISTORY / file
    for old in into.glob("*.json"):
        have = json.loads(old.read_text("utf-8"))
        if (have["document"], have["sidecar"]) == (document, sidecar):
            return
    stamp = datetime.fromisoformat(at).astimezone(UTC).strftime("%Y%m%dT%H%M%S%f")
    into.mkdir(parents=True, exist_ok=True)
    _put(into / f"{stamp}.json", json.dumps({"at": at, "document": document, "sidecar": sidecar}))


def _editable(hass: HomeAssistant, file: str) -> Path:
    """The screens folder, for a screen file that may be edited."""
    folder = hass.data[FILES].folder
    if "/" in file or not file.endswith((".lumi.json", ".lumi.xml")):
        raise EditError("not_editable", file)
    if not NAME.match(file.removesuffix(".lumi.json").removesuffix(".lumi.xml")):
        raise EditError("not_editable", file)
    return folder


async def _open(hass: HomeAssistant, file: str) -> tuple[Path, str, str | None, dict[str, Any]]:
    folder = _editable(hass, file)
    try:
        text, side_text = await hass.async_add_executor_job(_read, folder, file)
    except (OSError, UnicodeDecodeError) as err:
        raise EditError("no_screen", file) from err
    try:
        side = (parse_yaml(side_text) if side_text else None) or {}
    except HomeAssistantError as err:
        raise EditError("bad_document", f"{file}: its sidecar does not read") from err
    if not isinstance(side, dict) or "store" in side:
        raise EditError("not_editable", file)
    return folder, text, side_text, side


def _size(text: str) -> int:
    """Its length as JSON without the white space between its parts; as it is where it is no JSON or far too long."""
    if MAX_TEXT < len(text) <= MAX_SENT:
        try:
            return len(json.dumps(json.loads(text), separators=(",", ":"), ensure_ascii=False))
        except (ValueError, RecursionError):
            pass
    return len(text)


def _parse(text: str, side: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """(the document a panel would take with what `side` fills, the document as written)."""
    if _size(text) > MAX_TEXT:
        raise EditError("bad_document", f"more than {MAX_TEXT // 1024} KB")
    try:
        given = {} if "claim" in (held := side or {}) else held.get("state") or {}
        return parse_document(text, held.get("bindings"), given), screen_text.raw(text)
    except (LumiLangError, ValueError) as err:
        raise EditError("bad_document", str(err)) from err


def _device(spec: Any) -> str | None:
    if isinstance(spec, dict):
        spec = spec.get("entity_id") or spec.get("control")
    return ".".join(spec.split(".")[:2]) if isinstance(spec, str) and "{" not in spec else None


def _parts(written: dict[str, Any], side: dict[str, Any], added: dict[str, Any]) -> list[dict[str, Any]]:
    """What the screen is made of, as a person can pick it out."""
    filled = {**(side.get("bindings") or {}), **added["values"]}
    pressed = {
        **{v: c.get("control") for v, c in ((side.get("connect") or {}).get("controls") or {}).items()},
        **added["controls"],
    }
    components = written.get("components") or {}
    out = []
    for path, depth, node in screen_text.walk(written):
        own = {k: v for k, v in node.items() if k != "children"}
        kind = str(node.get("type"))
        looked = json.dumps([own, components.get(kind)])
        reads = connect_hints._reads(node, "")
        verbs = [verb for verb, _ in connect_hints._acts(node, "") if verb]
        devices = [
            d for d in [*(_device(filled.get(k)) for k in sorted(reads)), *map(_device, map(pressed.get, verbs))]
        ]
        text = node.get("text")
        out.append(
            {
                "path": path,
                "depth": depth,
                "type": kind,
                "text": text if isinstance(text, str) else None,
                "clock": "clock" in kind or "g.time." in looked,
                "devices": list(dict.fromkeys(d for d in devices if d)),
                "removable": "/" in path,
            }
        )
    return out


def _fresh(base: str, taken: set[str]) -> str:
    name, n = base, 2
    while name in taken:
        name, n = f"{base}_{n}", n + 1
    return name


def add_device(hass: HomeAssistant, text: str, side: dict[str, Any], added: dict[str, Any], entity_id: str) -> str:
    """One more part for `entity_id`, showing its state and, where the device takes a tap, running it; `added` gets
    what fills it."""
    st = hass.states.get(entity_id)
    if st is None:
        raise EditError("no_entity", entity_id)
    document, written = _parse(text)
    path = screen_text.container(written)
    taken = state_keys(document) | emit_verbs(document) | set(added["values"]) | set(added["controls"])
    for part in ("bindings", "actions", "state"):
        taken |= set(side.get(part) or {})
    taken |= set((side.get("connect") or {}).get("controls") or {})
    taken |= {n["id"] for _, _, n in screen_text.walk(written) if isinstance(n.get("id"), str)}
    key = re.sub(r"[^a-z0-9_]+", "_", st.object_id.lower()).strip("_")[:48] or "device"
    if not key[0].isalpha():
        key = f"d_{key}"
    tap = next((c for c in TAPS if c in controls.offered(st)), None)
    needs = written.get("_needs")
    listed = needs.get("ports") if isinstance(needs, dict) else None
    taken |= {str(p.get("key")) for p in listed or [] if isinstance(p, dict)}
    key = _fresh(key, taken | {t.removesuffix(f"_{c}") for t in taken for c in TAPS})
    name = re.sub(r"[{}$]", "", st.name).strip() or key
    shown = f"{name}: {{{key}}}"
    unit = str(st.attributes.get("unit_of_measurement") or "")
    if tap == "unlock":
        shown = f"Unlock {shown}"
    if st.domain == "climate" and "current_temperature" in st.attributes:
        added["values"][key] = f"{entity_id}.current_temperature"
        unit = str(hass.config.units.temperature_unit)
    elif tap not in ("press", "run", "trigger"):
        added["values"][key] = entity_id
    else:
        shown = name
    if unit and not re.search(r"[{}]", unit):
        shown = f"{shown} {unit}"
    node: dict[str, Any] = {"type": "label", "text": shown}
    verb = None
    if tap:
        verb = f"{key}_{tap}"  # no dot: a `_needs` port key takes none
        added["controls"][verb] = f"{entity_id}.{tap}"
        node = {"type": "button", "id": key, "text": shown, "width": "fill", "height": "9mm", "on": {"tap": verb}}
    out = screen_text.append(text, path, node)

    def ports(have: list[Any]) -> list[Any]:
        new = (
            [{"key": key, "direction": "in", "domain": st.domain, "required": False}] if key in added["values"] else []
        )
        if verb:
            new.append({"key": verb, "direction": "out", "domain": st.domain, "required": False, "control": tap})
        return [*have, *new]

    return screen_text.edit_needs(out, ports)


def _without_gone(old: str, new: str) -> tuple[str, set[str], set[str]]:
    """(`new` with the `_needs` of what left it taken out, the state keys gone, the verbs gone)."""
    before, after = _parse(old)[0], _parse(new)[0]
    keys, verbs = state_keys(before) - state_keys(after), emit_verbs(before) - emit_verbs(after)

    def ports(have: list[Any]) -> list[Any]:
        return [p for p in have if not (isinstance(p, dict) and p.get("key") in keys | verbs)]

    return screen_text.edit_needs(new, ports), keys, verbs


def apply(
    hass: HomeAssistant, text: str, side: dict[str, Any], added: dict[str, Any], op: dict[str, Any] | None
) -> str:
    """The text after one change."""
    if op is None:
        return text
    try:
        if op["op"] == "add":
            return add_device(hass, text, side, added, op["entity_id"])
        _parse(text)
        if op["op"] == "text":
            return screen_text.set_text(text, op["path"], op["text"])
        new, keys, verbs = _without_gone(text, screen_text.remove(text, op["path"]))
    except screen_text.TextError as err:
        raise EditError(str(err)) from err
    added["values"] = {k: v for k, v in added["values"].items() if k not in keys}
    added["controls"] = {k: v for k, v in added["controls"].items() if k not in verbs}
    return new


def sidecar_after(
    hass: HomeAssistant, old: str, new: str, side: dict[str, Any], added: dict[str, Any]
) -> dict[str, Any]:
    """The sidecar a save of `new` needs: what left the screen loses its device and permission, what was added gets
    them. The claim, the actions and every template stay."""
    from .screen_connect import ConnectError, _bindings, _control, _value_of  # it keeps a version through `keep`

    document = _parse(new, side)[0]
    before = _parse(old, side)[0]
    keys, verbs = state_keys(before) - state_keys(document), emit_verbs(before) - emit_verbs(document)
    out = copy.deepcopy(side)
    values = {k: v for k, v in added["values"].items() if k in state_keys(document)}
    allowed = {k: v for k, v in added["controls"].items() if k in emit_verbs(document)}
    bindings = {k: b for k, b in (out.get("bindings") or {}).items() if not (k in keys and _value_of(b) is not None)}
    try:
        bindings |= _bindings(hass, document, [], values)
        new = state_keys(document) - state_keys(before)
        bindings |= pictures_named(hass, new, {*bindings, *(side.get("state") or {})})
        new_controls = {verb: _control(hass, document, verb, spec) for verb, spec in allowed.items()}
    except ConnectError as err:
        raise EditError("bad_mapping", err.detail) from err
    if bindings or "bindings" in out:
        out["bindings"] = bindings
    if "connect" in out or new_controls:
        pin = out.get("connect") or {"at": dt_util.utcnow().isoformat()}
        inputs = sorted((set(pin.get("inputs") or []) - keys) | set(values))
        kept = {v: c for v, c in (pin.get("controls") or {}).items() if v not in verbs}
        out["connect"] = {**pin, "inputs": inputs, "controls": {**kept, **new_controls}}
    return out


async def _view(hass: HomeAssistant, text: str, side: dict[str, Any], added: dict[str, Any]) -> dict[str, Any]:
    """The text, its parts and what a panel would draw of it; `problem` for one that does not read."""
    out: dict[str, Any] = {"text": text, "added": added, "parts": [], "document": None, "state": {}, "problem": None}
    try:
        document, written = _parse(text, side)
    except EditError as err:
        return out | {"problem": err.detail}
    out["parts"] = _parts(written, side, added)
    out["document"] = await async_readable(hass, document)
    bindings = {**(side.get("bindings") or {}), **added["values"]}
    bindings |= pictures_named(hass, state_keys(document), {*bindings, *(side.get("state") or {})})
    state = {**(side.get("state") or {}), **unmapped_state({**side, "bindings": bindings}, document)}
    try:
        state |= async_values(hass, parse_bindings(hass, bindings))
    except (vol.Invalid, HomeAssistantError) as err:
        out["problem"] = str(err)
    out["state"] = state
    try:
        screen_text.container(written)
        out["can_add"] = True
    except screen_text.TextError:
        out["can_add"] = False
    return out


def _writing(hass: HomeAssistant) -> asyncio.Lock:
    """One write at a time: what a save compared is still what it replaces."""
    return hass.data.setdefault(f"{DOMAIN}_screen_edit", asyncio.Lock())


async def async_save(hass: HomeAssistant, file: str, text: str, base: str, added: dict[str, Any]) -> dict[str, Any]:
    """Write what the person edited, the pair before it kept; every panel showing the file follows."""
    async with _writing(hass):
        return await _async_save(hass, file, text, base, added)


async def _async_save(hass: HomeAssistant, file: str, text: str, base: str, added: dict[str, Any]) -> dict[str, Any]:
    folder, old, side_text, side = await _open(hass, file)
    if _digest(old, side_text) != base:
        raise EditError("changed", file)
    if "\r\n" in old and "\r" not in text:  # a browser's text box gives a Windows file back with bare line ends
        text = text.replace("\n", "\r\n")
    document = _parse(text, side)[0]
    sidecar = sidecar_after(hass, old, text, side, added) if _reads(old) else side
    try:
        checked = SIDECAR_SCHEMA(copy.deepcopy(sidecar))
        parse_bindings(hass, checked["bindings"])
        written = await async_write_out(hass, document) if needs_writing(document) else document
    except (vol.Invalid, WriteOutError) as err:
        raise EditError("bad_document", str(err)) from err
    if "claim" in sidecar and (why := await hass.async_add_executor_job(assistant_document.refusal, written, checked)):
        raise EditError("bad_document", await messages.async_reason(hass, why))
    if found := await async_problems(hass, checked["actions"], document):
        raise EditError("bad_document", "; ".join(found))
    new_side = dump(sidecar) if sidecar != side else side_text
    if (text, new_side) != (old, side_text):
        await _async_write(hass, folder, file, text, new_side)
    return await _async_opened(hass, file)


def _reads(text: str) -> bool:
    try:
        _parse(text)
    except EditError:
        return False  # a broken file being repaired: there is nothing to compare with
    return True


async def _async_write(hass: HomeAssistant, folder: Path, file: str, text: str, side: str | None) -> None:
    def write() -> None:
        keep(folder, file)
        doc, sidecar = _paths(folder, file)
        _put(sidecar, side)  # the sidecar first: a document is never seen with the permissions of the one before
        _put(doc, text)

    await hass.async_add_executor_job(write)
    await hass.data[FILES].async_poll()


async def async_restore(hass: HomeAssistant, file: str, version: str) -> dict[str, Any]:
    """Put an earlier pair back; the one it replaces is kept like any other."""
    folder = (await _open(hass, file))[0]
    if not re.fullmatch(r"[0-9T]{1,30}", version):
        raise EditError("no_version", version)
    try:
        kept = json.loads(
            await hass.async_add_executor_job((folder / HISTORY / file / f"{version}.json").read_text, "utf-8")
        )
    except (OSError, ValueError) as err:
        raise EditError("no_version", version) from err
    async with _writing(hass):
        await _async_write(hass, folder, file, kept["document"], kept["sidecar"])
    return await _async_opened(hass, file)


async def _async_opened(hass: HomeAssistant, file: str) -> dict[str, Any]:
    folder, text, side_text, side = await _open(hass, file)
    out = await _view(hass, text, side, {"values": {}, "controls": {}})
    if out["document"] is not None:  # the buttons that do nothing until the person allows them
        screen = ScreenFile(file, document=_parse(text)[0], sidecar=SIDECAR_SCHEMA(copy.deepcopy(side)))
        out["idle"] = kept_screen.waiting(hass, screen)
    out["base"] = _digest(text, side_text)
    out["versions"] = await hass.async_add_executor_job(versions, folder, file)
    return out


_FILE = vol.All(str, vol.Length(max=80))
_TEXT = vol.All(str, vol.Length(max=MAX_SENT))
_ADDED = vol.Schema(
    {vol.Optional("values", default=dict): {str: str}, vol.Optional("controls", default=dict): {str: str}}
)
_OP = vol.Any(
    vol.Schema({vol.Required("op"): "remove", vol.Required("path"): str}),
    vol.Schema(
        {vol.Required("op"): "text", vol.Required("path"): str, vol.Required("text"): vol.All(str, vol.Length(max=500))}
    ),
    vol.Schema({vol.Required("op"): "add", vol.Required("entity_id"): str}),
)


async def _answer(connection: websocket_api.ActiveConnection, msg_id: int, work: Callable[[], Any]) -> None:
    try:
        connection.send_result(msg_id, await work())
    except EditError as err:
        connection.send_error(msg_id, err.code, err.detail or err.code)
    except OSError:
        connection.send_error(msg_id, "write_failed", "write_failed")


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/screens/edit",
        vol.Required("file"): _FILE,
        vol.Optional("text"): _TEXT,
        vol.Optional("added", default=dict): _ADDED,
        vol.Optional("op"): _OP,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_edit(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Open a screen to edit (no `text`), or one change to the person's draft of it; nothing is written."""

    async def work() -> dict[str, Any]:
        if "text" not in msg:
            return await _async_opened(hass, msg["file"])
        side = (await _open(hass, msg["file"]))[3]
        added = copy.deepcopy(msg["added"]) or {"values": {}, "controls": {}}
        text = apply(hass, msg["text"], side, added, msg.get("op"))
        return await _view(hass, text, side, added)

    await _answer(connection, msg["id"], work)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/screens/edit_save",
        vol.Required("file"): _FILE,
        vol.Required("text"): _TEXT,
        vol.Required("base"): str,
        vol.Required("added"): _ADDED,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_edit_save(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    await _answer(connection, msg["id"], lambda: async_save(hass, msg["file"], msg["text"], msg["base"], msg["added"]))


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/screens/edit_restore", vol.Required("file"): _FILE, vol.Required("version"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_edit_restore(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    await _answer(connection, msg["id"], lambda: async_restore(hass, msg["file"], msg["version"]))


def async_setup(hass: HomeAssistant) -> None:
    for command in (ws_edit, ws_edit_save, ws_edit_restore):
        websocket_api.async_register_command(hass, command)
