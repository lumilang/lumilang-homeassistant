"""Designs: screens drawn in the editor, kept in HA, shown on any number of panels, or on none yet.

A design is a name, the board it is laid out for, the room it is for, and a screen spec (spec.py) of
pages of tiles; a tile also carries what the editor sets: `hold`, `features` and `while`. It needs no
panel: a buyer draws for a board before owning one, tries it, and assigns it once a panel is there. Panels
hold the link (`screen["design"]`), so a design follows its saves onto every panel showing it. Every save
adds one to `rev`, so an editor saving an older version than the stored one is told (DesignConflict).
"""

from __future__ import annotations

from collections.abc import Callable
import copy
import json
import logging
import re
import secrets
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey
from homeassistant.util.yaml import dump
import voluptuous as vol
import yaml

from . import display as displays, document as documents, messages, picture_sources
from .const import DOMAIN
from .design_changes import changes
from .files import FILES
from .from_0_4_11 import (  # MIGRATION(from 0.4.11, remove after 2027-07-01)
    async_take_over as old_store,  # MIGRATION(from 0.4.11, remove after 2027-07-01)
    design as older_design,  # MIGRATION(from 0.4.11, remove after 2027-07-01)
)
from .library import LIBRARY
from .messages import KeyedError
from .spec import SPEC_SCHEMA
from .versions import HISTORY_MAX, Kept, Versions, VersionsDamaged

_LOGGER = logging.getLogger(__name__)
DESIGNS: HassKey[DesignStore] = HassKey(f"{DOMAIN}_designs")
STORE_VERSION = 1
# 1.2: designs carry `format` and bind tiles by `uid`; 1.3: `seeded`, the first-open display was made (HA-55). An
# older release reads them as they are.
STORE_MINOR = 3
# A design's own format, in each saved one, each version and each panel's screen (display-fleet HA-10). 5: every design
# is laid out as one document, and a raw LumiLang tile's node holds value strings (HA-311). 1 to 4: up to 0.4.12.
FORMAT = 5
READS_OLDER = "0.4.13"  # the release to update to first, for a design in a format this one does not read
MAX_NAME = 60
RESERVED = ("room", "configured")  # the names of a panel's built-in screens
FIELDS = ("name", "board", "area_id", "spec")
MAX_YAML = 256 * 1024
MAX_PAGES, MAX_TILES = 20, 240  # well past any glass; they bound what one save costs
# What "Copy layout from…" takes from the other design: its tiles and how they are arranged, not its name, board,
# room, title or look.
LAYOUT_KEYS = ("pages", "tiles", "area", "layout", "header", "empty", *documents.KEPT)
# The spec keys the editor shows beside `pages` and passes back unchanged.
WHOLE = {"id", "name", "spec", "rev", "created", "updated"}  # what every stored design has
SPEC_KEYS = ("title", "theme", "look", "layout", "header", "empty", "exposed_to", "library", "pictures")


def _version(design: dict[str, Any]) -> dict[str, Any]:
    """A design as its history keeps it."""
    return {"rev": design["rev"], "saved": design["updated"], "format": design["format"]} | copy.deepcopy(
        {k: design[k] for k in FIELDS}
    )


def board_ref(value: Any) -> str | dict[str, Any]:
    """A board a design targets: a catalogue id, or a glass of its own as display.from_dict takes it."""
    if isinstance(value, str):
        if value not in displays.CATALOGUE:
            raise vol.Invalid(f"no board {value!r}")
        return value
    if isinstance(value, dict) and (d := displays.from_dict(value)) is not None:
        glass = {"w": d.w, "h": d.h, "dpi": d.dpi, "shape": d.shape, "touch": d.touch, "color": d.color}
        if d.nodes != displays.Display.nodes:  # a browser panel's budget: its design splits into the same pages
            glass["nodes"] = d.nodes
        return (
            {**glass, "caps": sorted(d.caps)} if d.caps else glass
        )  # a panel's features: a preview compiles as it does
    raise vol.Invalid("a board id, or {w, h, dpi} with an optional shape, touch and color")


def board_display(ref: str | dict[str, Any]) -> displays.Display:
    """The glass a board reference stands for."""
    if isinstance(ref, str):
        return displays.BOARDS[ref]
    display = displays.from_dict(ref)
    if display is None:
        raise vol.Invalid(f"not a glass: {ref}")
    return display


def _name(value: Any) -> str:
    return vol.All(str, vol.Strip, vol.Length(min=1, max=MAX_NAME))(value)


class _NoAliases(yaml.SafeLoader):
    """Safe YAML without anchors or aliases: 250 KB of aliases would expand to millions of tiles."""

    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(yaml.AliasEvent):
            raise yaml.YAMLError("anchors and aliases (& and *) are not allowed in a screen")
        event = self.peek_event()
        if getattr(event, "anchor", None):
            raise yaml.YAMLError("anchors and aliases (& and *) are not allowed in a screen")
        return super().compose_node(parent, index)


def _plain_yaml(text: str) -> Any:
    return yaml.load(text, Loader=_NoAliases)


def _bounded(spec: dict[str, Any]) -> dict[str, Any]:
    pages = spec.get("pages") or [{"tiles": spec.get("tiles") or []}]
    tiles = max(sum(len(p.get("tiles") or []) for p in pages), len(spec.get("parts") or {}))
    if len(pages) > MAX_PAGES or tiles > MAX_TILES:
        raise vol.Invalid(f"a design has at most {MAX_PAGES} pages and {MAX_TILES} tiles")
    return spec


DESIGN_SCHEMA = vol.Schema(
    {
        vol.Required("name"): _name,
        vol.Optional("board", default=None): vol.Any(None, board_ref),
        vol.Optional("area_id", default=None): vol.Any(None, str),
        vol.Optional("spec", default=lambda: {"pages": [{"tiles": []}]}): vol.All(dict, _bounded, SPEC_SCHEMA),
    }
)


class DesignError(KeyedError):
    """A design that cannot be saved as asked: its name is taken, or there is no such design."""


class PicturesAsked(Exception):
    """An imported design names addresses nobody has said yes or no to yet."""

    def __init__(self, addresses: list[str]) -> None:
        super().__init__("\n".join(addresses))


class ControlsAsked(Exception):
    """An imported design controls security devices and nobody has said yes to that yet."""

    def __init__(self, devices: list[str]) -> None:
        super().__init__("\n".join(devices))


class DesignNotFound(DesignError):
    """No design has that id."""


class DesignConflict(DesignError):
    """The design changed since the editor read it: `rev` is newer than the one it saved over."""


class VersionNotFound(DesignNotFound):
    """The design keeps no saved version of that number (never saved, or dropped past HISTORY_MAX)."""


class _Store(Store[dict[str, Any]]):
    async def _async_migrate_func(self, old_major: int, old_minor: int, old_data: dict[str, Any]) -> dict[str, Any]:
        """Designs from an older release; 1.1 is the first, so there is nothing to change yet."""
        if old_major > STORE_VERSION:
            raise NotImplementedError(f"designs stored by a newer release ({old_major}.{old_minor})")
        return old_data


class DesignStore:
    """Every design by id, persisted in .storage; and who to tell when one is saved or deleted.

    A design is what the Displays page lists as a display (HA-55): virtual until a panel shows it."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store = _Store(hass, STORE_VERSION, f"{DOMAIN}.designs", minor_version=STORE_MINOR)
        self._designs: dict[str, dict[str, Any]] = {}
        self._unread: dict[str, dict[str, Any]] = {}  # the spec that says why, for a design this release cannot read
        self._broken: dict[str, Any] = {}  # what in the store is no design: kept as it is
        self._saving: dict[int, list[tuple[str | None, str]]] = {}  # the entities renamed during each save under way
        self._seeded = False
        self._versions = Versions(hass)
        self._listeners: list[Callable[[set[str]], None]] = []

    async def async_load(self) -> None:
        """The stored designs, each migrated to FORMAT and its tiles bound; then renames are followed."""
        stored = await self._store.async_load() or {}
        every = stored.get("designs", {})
        self._designs = {k: d for k, d in every.items() if isinstance(d, dict) and d.keys() >= WHOLE}
        self._broken = {k: d for k, d in every.items() if k not in self._designs}
        for design_id in self._broken:
            _LOGGER.error("The stored design %s is damaged: it is kept as it is and not shown", design_id)
        self._seeded = bool(stored.get("seeded")) or bool(every)
        await old_store(self.hass, self._versions, self._designs)  # MIGRATION(from 0.4.11, remove after 2027-07-01)
        changed = set()
        for design_id, design in list(self._designs.items()):
            before = copy.deepcopy(design)
            try:
                migrate(design, self._uid_of, self._resolve)
                [len(page["tiles"]) for page in pages_of(design["spec"])]
            except Exception as err:  # one that cannot be read takes no other with it
                _LOGGER.warning("%s: left as it is: %r", design["name"], err)
                self._designs[design_id] = design = before
                why = err if isinstance(err, DesignError) else DesignError("design_damaged", name=design["name"])
                self._unread[design_id] = await unread(self.hass, why)
            if design != before:
                changed.add(design_id)
        if changed:
            await self._store.async_save(self._data())
        self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._on_entity_registry)

    async def async_seed(self, theme: str | None = None) -> dict[str, Any] | None:
        """The Displays page's first open: one virtual display, made once, on a store that never had a design;
        deleting it makes none again. `theme`: HA's look in the mode the page is in (ha_light, ha_dark), so the
        first display starts as Home Assistant looks. The display made, else None.  @req HA-55"""
        if self._seeded:
            return None
        self._seeded = True
        name = await messages.async_text(self.hass, "first_display")
        spec: dict[str, Any] = {"pages": [{"tiles": [{"tile": "clock"}]}]}
        if theme in ("ha_light", "ha_dark"):
            spec["theme"] = theme
        return await self.async_create({"name": name, "board": displays.RECOMMENDED, "spec": spec})

    def _data(self) -> dict[str, Any]:
        return {"designs": {**self._broken, **self._designs}, "seeded": self._seeded}

    def _pin(self, spec: dict[str, Any]) -> None:
        """A design saved without a library pin is pinned to the one in use: it compiles with that copy from then on,
        and moves to a newer one only when the person asks (the editor drops the pin)."""  # @req HA-10
        lib = self.hass.data.get(LIBRARY)
        if lib is not None and "library" not in spec:
            spec["library"] = {"version": lib.version, "sha256": lib.sha256}

    def _uid_of(self, entity_id: str) -> str | None:
        """An entity's registry unique id as a design keeps it, `platform:unique_id`; None: not in the registry."""
        entry = er.async_get(self.hass).async_get(entity_id)
        return f"{entry.platform}:{entry.unique_id}" if entry else None

    def _exists(self, entity_id: str) -> bool:
        return self.hass.states.get(entity_id) is not None or er.async_get(self.hass).async_get(entity_id) is not None

    def _resolve(self, domain: str, uid: str) -> str | None:
        """The entity id a unique id (`platform:unique_id`) has now."""
        platform, _, unique_id = uid.partition(":")
        return er.async_get(self.hass).async_get_entity_id(domain, platform, unique_id)

    @callback
    def _on_entity_registry(self, event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        """An entity renamed, or back under a new id (its integration re-added): every design naming it follows,
        its tiles by their uid."""  # @req HA-5
        data = event.data
        old = data.get("old_entity_id") if data["action"] == "update" else None
        if not old and data["action"] != "create":
            return
        for names in self._saving.values():
            names.append((old, data["entity_id"]))
        changed = set()
        for design_id, design in self._designs.items():
            if design_id in self._unread:
                continue
            spec = self._followed(design["spec"], [(old, data["entity_id"])])
            if spec != design["spec"]:
                self._designs[design_id] = {**design, "spec": spec}
                changed.add(design_id)
        if changed:
            self.hass.async_create_task(self._async_changed(changed), eager_start=True)

    def _followed(self, was: dict[str, Any], names: list[tuple[str | None, str]]) -> dict[str, Any]:
        """A spec after entities got other names: its tiles by their uid, and its actions, a raw tile's bindings and
        templates by the name."""
        for old, new in names:
            spec = renamed(was, old, new) if old else copy.deepcopy(was)
            if "document" in spec and spec != was:
                documents.remark(spec, documents.by_hand(was))
            bind(spec, self._uid_of, self._resolve)
            was = spec
        return was

    async def _async_settled(self, spec: dict[str, Any], before: dict[str, Any] | None = None) -> dict[str, Any]:
        """`spec` as it is saved, with the names its entities got while it was made."""
        names: list[tuple[str | None, str]] = []
        self._saving[id(names)] = names
        try:
            made = await documents.async_settled(self.hass, spec, before)
        finally:
            del self._saving[id(names)]
        return self._followed(made, names)

    async def async_renew(self) -> None:
        """The tiles of saved documents whose device changed, made again (document.py)."""  # @req HA-311
        changed = set()
        for design_id, design in list(self._designs.items()):
            if design_id in self._unread or "document" not in design["spec"]:
                continue
            try:
                spec = await documents.async_settled(self.hass, design["spec"], design["spec"])
            except Exception as err:  # one design never stops the others
                _LOGGER.warning("%s: its tiles stay as they are: %s", design["name"], err)
                continue
            if spec != design["spec"] and self._designs.get(design_id) is design:
                self._designs[design_id] = {**design, "spec": spec}
                changed.add(design_id)
        if changed:
            await self._async_changed(changed)

    @callback
    def async_listen(self, listener: Callable[[set[str]], None]) -> Callable[[], None]:
        """`listener(ids)` after designs were saved or deleted."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def list(self) -> list[dict[str, Any]]:
        return sorted(map(self._shown, self._designs.values()), key=lambda d: d["name"].casefold())

    def get(self, design_id: str) -> dict[str, Any] | None:
        found = self._designs.get(design_id)
        return copy.deepcopy(self._shown(found)) if found else None

    def _shown(self, design: dict[str, Any]) -> dict[str, Any]:
        why = self._unread.get(design["id"])
        return {**design, "spec": why} if why else design

    def __contains__(self, design_id: object) -> bool:
        return design_id in self._designs

    def by_name(self, name: str) -> dict[str, Any] | None:
        return next((d for d in self._designs.values() if d["name"].casefold() == name.casefold()), None)

    async def async_create(self, data: dict[str, Any], design_id: str | None = None) -> dict[str, Any]:
        """A new design; a name that is taken is stored numbered ("Kitchen 2"), never refused (HA-56)."""
        valid = DESIGN_SCHEMA({k: v for k, v in data.items() if k in FIELDS})
        bind(valid["spec"], self._uid_of, self._resolve, self._exists)
        self._pin(valid["spec"])
        valid["spec"] = await self._async_settled(valid["spec"])
        valid["name"] = self.free_name(valid["name"])  # with nothing awaited until it is taken
        now = dt_util.utcnow().isoformat()
        design_id = design_id or f"d{secrets.token_hex(4)}"
        while design_id in self._designs:
            design_id = f"d{secrets.token_hex(4)}"
        self._designs[design_id] = {
            "id": design_id,
            **valid,
            "format": FORMAT,
            "rev": 1,
            "created": now,
            "updated": now,
        }
        made = self._designs[design_id]
        await self._async_changed({design_id})
        await self._versions.async_add(design_id, _version(made))
        return self.get(design_id) or {}

    async def async_update(
        self, design_id: str, changes: dict[str, Any], base_rev: int | None = None
    ) -> dict[str, Any]:
        """Save `changes` over the design; with `base_rev`, only if nobody saved since that version. A name another
        design or screen holds is saved numbered, as a new design's is (HA-56)."""
        current = self._readable(design_id)
        if base_rev is not None and base_rev != current["rev"]:
            raise DesignConflict("design_conflict", name=current["name"], rev=current["rev"])
        merged = {k: current[k] for k in FIELDS} | {k: v for k, v in changes.items() if k in FIELDS}
        valid = DESIGN_SCHEMA(merged)
        bind(valid["spec"], self._uid_of, self._resolve, self._exists)
        self._pin(valid["spec"])
        valid["spec"] = await self._async_settled(valid["spec"], current["spec"])
        if (now_rev := self._require(design_id)["rev"]) != current["rev"]:  # saved by another meanwhile
            raise DesignConflict("design_conflict", name=current["name"], rev=now_rev)
        valid["name"] = self.free_name(valid["name"], design_id)
        now = dt_util.utcnow().isoformat()
        # What it was before it became one document stays, however many versions follow.  @req HA-311
        turned = "document" in valid["spec"] and "document" not in current["spec"]
        self._designs[design_id] = {
            **current,
            **valid,
            **({"before": _version(current)} if turned else {}),
            "format": FORMAT,
            "rev": current["rev"] + 1,
            "updated": now,
        }
        saved = self._designs[design_id]
        await self._async_changed({design_id}, delay=True)
        # `current` too: a design saved before there was a history has the version this save replaces as its first
        await self._versions.async_add(design_id, _version(current), _version(saved))
        return self.get(design_id) or {}

    async def async_delete(self, design_id: str) -> None:
        self._require(design_id)
        del self._designs[design_id]
        await self._async_changed({design_id})
        await self._versions.async_remove(design_id)

    async def async_duplicate(self, design_id: str, name: str | None = None) -> dict[str, Any]:
        source = self._readable(design_id)
        return await self.async_create({**{k: source[k] for k in FIELDS}, "name": name or f"{source['name']} copy"})

    async def async_import_yaml(
        self, name: str, text: str, board: Any = None, pictures: bool | None = None, controls: bool = False
    ) -> dict[str, Any]:
        """A design from a screen file's YAML (schema/screen.schema.json). Addresses written into its drawn tiles are
        asked about (HA-287): PicturesAsked until `pictures` says to keep or to leave them. A panel loads no other.
        ControlsAsked until `controls`, for a file that controls a security device, or that holds steps of its own, in
        its tiles' settings or in its document."""
        if len(text.encode()) > MAX_YAML:
            raise vol.Invalid(f"a screen file is at most {MAX_YAML // 1024} KB")
        # Plain YAML: HA's loader would honour !include, !secret and !env_var, and put files into a design.
        try:
            spec = await self.hass.async_add_executor_job(_plain_yaml, text)
        except yaml.YAMLError as err:
            raise vol.Invalid(f"not YAML: {err}") from err
        from .asking import guarded  # asking reads modules that read this one

        read = DESIGN_SCHEMA({"name": name, "spec": copy.deepcopy(spec)})["spec"]
        asked, more = spec, set[str]()
        if "document" in read:
            spec = read
            asked = await documents.async_read(self.hass, spec)
            more = {step for part in asked["parts"].values() for step in documents.calls(part["actions"])}
        tiles = [part["tile"] for part in read.get("parts", {}).values()]
        for tile in (*tiles, *(t for page in pages_of(read) for t in page["tiles"])):
            more |= documents.calls(documents.written(tile))
        if not controls and (devices := sorted({*guarded(self.hass, asked), *more})):
            raise ControlsAsked(devices)
        found, without = picture_sources.written_in(spec, bool(pictures))
        if found and pictures is None:
            raise PicturesAsked(found)
        spec = without
        if isinstance(spec, dict):  # a file cannot say yes for the person, and one without a list holds no yes
            spec["pictures"] = found if pictures else []
        return await self.async_create({"name": name, "spec": spec, "board": board})

    # --- history (display-fleet-ha #247) ---------------------------------------------------------------------

    async def _async_kept(self, design_id: str) -> Kept:
        design = self._require(design_id)
        try:
            return await self._versions.async_read(design_id)
        except VersionsDamaged as err:
            raise VersionNotFound("versions_damaged", name=design["name"], file=str(err)) from err

    async def async_history(self, design_id: str) -> dict[str, Any]:
        """The design's saved versions, newest first, as the editor lists them; `dropped`: saves no longer kept."""
        entry = await self._async_kept(design_id)
        kept, known = len(entry["versions"]), self._with_before(design_id, entry["versions"])
        versions = [
            {
                "rev": v["rev"],
                "saved": v["saved"],
                "name": v["name"],
                "pages": len(pages_of(v["spec"])),
                "tiles": sum(len(p.get("tiles") or []) for p in pages_of(v["spec"])),
                "room": "area" in v["spec"],
                **({"changes": changes(before, v, pages_of, self._tile_name)} if before else {}),
            }
            for before, v in reversed([*zip([None, *known], known, strict=False)])
        ]
        return {
            "versions": versions,
            "kept": kept,
            "saves": max(entry["saves"], kept),
            "max": HISTORY_MAX,
            "dropped": max(0, entry["saves"] - kept),
        }

    def _with_before(self, design_id: str, versions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """`versions`, oldest first, with what the design was before it became one document, where that was dropped."""
        before = self._require(design_id).get("before")
        return versions if before is None or any(v["rev"] == before["rev"] for v in versions) else [before, *versions]

    def _tile_name(self, tile: dict[str, Any]) -> str:
        entity = str(tile.get("entity") or "")
        state = self.hass.states.get(entity) if entity else None
        return tile.get("name") or (state.name if state else entity or str(tile.get("tile") or ""))

    async def async_version(self, design_id: str, rev: int) -> dict[str, Any]:
        """One saved version's fields (name, board, area_id, spec)."""
        current = self._require(design_id)
        for v in self._with_before(design_id, (await self._async_kept(design_id))["versions"]):
            if v["rev"] == rev:
                current_form(v)
                return {k: v[k] for k in FIELDS}
        raise VersionNotFound("no_version", name=current["name"], rev=rev)

    async def async_restore(self, design_id: str, rev: int, base_rev: int | None = None) -> dict[str, Any]:
        """Put a saved version back, as a new save: the version it replaces stays in the history, so it is undone the
        same way."""
        return await self.async_update(design_id, await self.async_version(design_id, rev), base_rev)

    async def async_copy_layout(self, design_id: str, from_id: str, base_rev: int | None = None) -> dict[str, Any]:
        """Take another design's tiles and arrangement (LAYOUT_KEYS), keeping this one's name, board, room, title and
        look; a save like any other, so the history undoes it."""
        source, current = self._readable(from_id), self._readable(design_id)
        spec = {k: v for k, v in current["spec"].items() if k not in LAYOUT_KEYS}
        spec |= copy.deepcopy({k: v for k, v in source["spec"].items() if k in LAYOUT_KEYS})
        if "pictures" in source["spec"]:  # what holds for the tiles goes with them (HA-287)
            spec["pictures"] = list(source["spec"]["pictures"])
        return await self.async_update(design_id, {"spec": spec}, base_rev)

    def export_yaml(self, design_id: str) -> str:
        """The design's spec as a screen file (`/config/lumilang/screens/<name>.yaml`) would say it."""
        # Through JSON: what its parts and their tiles share is written out at each, for an import takes no YAML alias.
        return dump(json.loads(json.dumps(self._require(design_id)["spec"])))

    def _require(self, design_id: str) -> dict[str, Any]:
        if design_id not in self._designs:
            raise DesignNotFound("no_design", design_id=design_id)
        return self._designs[design_id]

    def _readable(self, design_id: str) -> dict[str, Any]:
        design = self._require(design_id)
        if design_id in self._unread:
            current_form(copy.deepcopy(design))  # says why, where its format does
            raise DesignError("design_damaged", name=design["name"])
        return current_form(design)

    def _taken(self, name: str, own_id: str | None = None) -> bool:
        """Whether `name` is another design's, a screen file's or a built-in screen's: a panel's Active screen select
        lists them by name, in one list."""
        mine = self.by_name(name)
        files = self.hass.data.get(FILES)
        return (
            (mine is not None and mine["id"] != own_id)
            or name.casefold() in RESERVED
            or bool(files and any(name.casefold() == f.casefold() for f in files.screens))
        )

    def free_name(self, base: str, own_id: str | None = None) -> str:
        """`base` if it is free, else the first free "base 2", "base 3"... within MAX_NAME.  @req HA-56"""
        name, n = base[:MAX_NAME], 2
        while self._taken(name, own_id):
            suffix = f" {n}"
            name, n = f"{base[: MAX_NAME - len(suffix)].rstrip()}{suffix}", n + 1
        return name

    async def _async_changed(self, ids: set[str], delay: bool = False) -> None:
        """Persist (an editor's saves at most once a second) and tell the listeners at once."""
        if delay:
            self._store.async_delay_save(self._data, 1)
        else:
            await self._store.async_save(self._data())
        for listener in list(self._listeners):
            listener(ids)


def renamed(obj: Any, old: str, new: str) -> Any:
    """`obj` with the entity id `old` replaced by `new` in every string, templates included."""
    if isinstance(obj, str):
        return re.sub(rf"(?<![\w.]){re.escape(old)}(?![\w])", new, obj)
    if isinstance(obj, dict):
        return {k: renamed(v, old, new) for k, v in obj.items()}
    if isinstance(obj, list):
        return [renamed(v, old, new) for v in obj]
    return obj


def bind(
    spec: dict[str, Any],
    uid_of: Callable[[str], str | None],
    resolve: Callable[[str, str], str | None],
    picked: Callable[[str], bool] | None = None,
) -> None:
    """Each tile's entity by its registry unique id (`uid`: `platform:unique_id`), its entity id a display cache.

    A tile follows its uid to the entity's id now: a rename, or an integration re-added under new ids. On a save,
    `picked` says whether HA has an entity id: one it has is the person's pick, and the uid follows it (or goes,
    for an entity with no unique id); one it hasn't was a stale id saved back, and follows its uid. A tile without
    a uid takes its entity's; one whose entity the registry doesn't have keeps its id alone. In place."""  # @req HA-5
    for tid, part in spec.get("parts", {}).items():  # one saved as its document: what feeds the tile follows too
        one: dict[str, Any] = {"tiles": [part["tile"]]}
        bind(one, uid_of, resolve, picked)
        if (now := one["tiles"][0]).get("entity") != (was := part["tile"].get("entity")):
            part = renamed(part, was, now["entity"])
        spec["parts"][tid] = {**part, "tile": now}
    for page in spec.get("pages") or [{"tiles": spec.get("tiles") or []}]:
        tiles = page.get("tiles") or []
        for i, t in enumerate(tiles):
            tile = {"entity": t} if isinstance(t, str) else t
            if not (entity_id := tile.get("entity")):
                continue
            domain, uid = entity_id.split(".", 1)[0], tile.get("uid")
            chosen = picked is not None and picked(entity_id)
            if (chosen or not uid) and (mine := uid_of(entity_id)):
                tiles[i] = {**tile, "uid": mine}
                continue
            if chosen:
                tiles[i] = {k: v for k, v in tile.items() if k != "uid"}
                continue
            # By its uid: what it is now (a stale id saved back, too); a uid the registry no longer has is kept.
            if uid and (now := resolve(domain, uid)) and now != entity_id:
                tiles[i] = {**tile, "entity": now}


def current_form(kept: dict[str, Any]) -> dict[str, Any]:
    """A design or a version of one, in place, in the format this release reads; DesignError says what to do about one
    that is not, for good."""
    if kept.get("format", 1) < FORMAT:  # MIGRATION(from 0.4.11, remove after 2027-07-01)
        try:  # MIGRATION(from 0.4.11, remove after 2027-07-01)
            older_design(kept)  # MIGRATION(from 0.4.11, remove after 2027-07-01)
        except (KeyError, TypeError, AttributeError) as err:  # MIGRATION(from 0.4.11, remove after 2027-07-01)
            name = kept.get("name")  # MIGRATION(from 0.4.11, remove after 2027-07-01)
            raise DesignError("design_damaged", name=name) from err  # MIGRATION(from 0.4.11, remove after 2027-07-01)
    if (is_in := kept.get("format", 1)) != FORMAT:
        key = "design_newer" if is_in > FORMAT else "design_older"
        raise DesignError(key, name=kept.get("name"), format=is_in, version=READS_OLDER)
    return kept


async def unread(hass: HomeAssistant, err: DesignError) -> dict[str, Any]:
    """The screen of what this release cannot read: it says what to do, never an empty one."""
    why = await messages.async_error_text(hass, err.translation_key, **err.translation_placeholders)
    return {"layout": documents.LAYOUT, "tiles": [], "empty": why}


def migrate(design: dict[str, Any], uid_of: Callable, resolve: Callable) -> dict[str, Any]:
    """A stored design in today's format (display-fleet HA-10), its tiles bound; in place."""
    bind(current_form(design)["spec"], uid_of, resolve)
    return design


def pages_of(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """A spec's pages, however it is written (`tiles` is one untitled page; a room screen has none)."""
    if "pages" in spec:
        return spec["pages"]
    if "tiles" in spec:
        return (
            [{"title": spec.get("title"), "tiles": spec["tiles"]}] if spec.get("title") else [{"tiles": spec["tiles"]}]
        )
    if "document" in spec:
        return documents.pages(spec)
    return []


def view(design: dict[str, Any], panels: list[str]) -> dict[str, Any]:
    """A design as the editor reads it: `pages` always, the spec's title and theme beside its own fields."""
    spec = design["spec"]
    out = {
        "id": design["id"],
        "name": design["name"],
        "board": design["board"],
        "area_id": design.get("area_id"),
        **{k: spec.get(k) for k in SPEC_KEYS},
        "pages": pages_of(spec),
        "rev": design["rev"],
        "format": design.get("format", 1),
        "created": design["created"],
        "updated": design["updated"],
        "panels": panels,
    }
    if design.get("looks_new") and "document" not in spec:  # MIGRATION(from 0.4.11, remove after 2027-07-01)
        out["older"] = True  # MIGRATION(from 0.4.11, remove after 2027-07-01)
    if "area" in spec:
        out["area"] = spec["area"]  # a room screen: its tiles are the room's, read at each compile
    return out


def spec_of(edited: dict[str, Any], base: dict[str, Any] | None = None) -> dict[str, Any]:
    """The spec the editor's view of a design stands for (the inverse of view()).

    `base` is the stored design's view: fields `edited` leaves out keep their stored value.
    """
    edited = {**(base or {}), **edited}
    spec: dict[str, Any] = (
        {"area": edited["area"]} if edited.get("area") else {"pages": edited.get("pages") or [{"tiles": []}]}
    )
    for key in SPEC_KEYS:
        if edited.get(key) is not None:
            spec[key] = edited[key]
    return spec
