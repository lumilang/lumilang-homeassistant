"""The `ha` LumiLang library (display-fleet FMT-5): shipped in vendor/, pinned by sha256, inlined.

vendor/ha-<LIB_HA_VERSION>.lib.json is lumilang-engine's lumilang/lib/ha as deps/lumilang.json builds it (CI's
library-pin job checks it); a file whose bytes are not LIB_HA_SHA256 is refused, never drawn. No network is read.
Tiles use a library component as `ha_<name>`, and a document carries exactly the components and classes it reaches,
renamed `ha_` so they can't meet this integration's own names.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN
from .values import map_names, quoted_names

_LOGGER = logging.getLogger(__name__)

VENDOR = Path(__file__).parent / "vendor"
# The tiles' library: the shipped file must hash to this (tests/test_lib_pin.py, scripts/lib_pin_check.py).
# 2.4.0 is the first whose `tile` takes `note`, `lines` and `busy`, which library_tile needs (tiles.py).
# 3.0.0 spells its keys and tokens kebab-case (background-color, surface-1): a key read changed, so a major (FMT-5).
# 4.0.0 reads and writes value strings ("{temp}", picks, compares), the only form the engine reads (FMT-29): a major.
LIB_HA_VERSION = "4.0.0"
LIB_HA_SHA256 = "f030aa15c56b6121f3cd3ae3ece859e19f20f1e7d00a46b29b3b48db353c1745"
PREFIX = "ha_"
MAX_LIB = 2 << 20
CAPS = frozenset({"mdi", "tint_state", "while"})  # what a panel announces to draw the library (DEV-18)


class LibraryError(HomeAssistantError):
    """A library that is not published, not reachable, or not the bytes it is pinned to."""


class LibraryRefused(LibraryError):
    """A library that is not the one pinned: the index does not list the pin, or the bytes are other. No retry helps."""


def _sha(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


@dataclass
class Library:
    """One parsed library: its components and classes, and what it was pinned as."""

    version: str
    sha256: str
    components: dict[str, dict[str, Any]] = field(default_factory=dict)
    classes: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def parse(cls, blob: bytes, version: str = LIB_HA_VERSION, sha256: str = LIB_HA_SHA256) -> Library:
        """The library in `blob`, refused unless its sha256 and version are the pinned ones and its shape is one
        `inline` renames exactly: no `use` of its own, no looks, no component inside a component."""
        if len(blob) > MAX_LIB or _sha(blob) != sha256:
            raise LibraryRefused(f"ha library {version}: its sha256 is {_sha(blob)}, pinned {sha256}")
        try:
            lib = json.loads(blob)
        except ValueError as err:
            raise LibraryError(f"ha library {version}: not JSON") from err
        if lib.get("lib") != "ha" or lib.get("version") != version:
            raise LibraryRefused(f"ha library {version}: the file names {lib.get('lib')}@{lib.get('version')}")
        if lib.get("use") or lib.get("looks"):
            raise LibraryError(f"ha library {version}: a `use` or `looks` this integration does not inline")
        comps = lib.get("components") or {}
        nested = sorted({t for c in comps.values() for t in _types(c.get("root"))} & set(comps))
        if nested:
            raise LibraryError(f"ha library {version}: components inside components ({', '.join(nested)})")
        return cls(version, sha256, comps, lib.get("classes") or {})

    def inline(self, used: set[str]) -> tuple[dict[str, Any], dict[str, Any]]:
        """The `ha_`-named components among `used`, and the classes they name, with their class names renamed."""
        names = {n.removeprefix(PREFIX) for n in used if n.startswith(PREFIX)} & set(self.components)
        # `example` is documentation: lumilanglib leaves it out of a resolved component, the checker refuses it.
        components = {
            PREFIX + n: _rename({k: v for k, v in self.components[n].items() if k != "example"}, set(self.classes))
            for n in sorted(names)
        }
        for c in components.values():  # the library's rows leave their text at a taller cell's top
            for part in c["root"].get("children", []) if c["root"].get("type") == "row" else []:
                if part.get("type") == "col":
                    part.setdefault("justify", "center")
        reached: set[str] = set()
        for c in components.values():
            _classes(c, reached)
        classes = {c: self.classes[c.removeprefix(PREFIX)] for c in sorted(reached)}
        return components, classes


def _types(v: Any) -> set[str]:
    if isinstance(v, dict):
        own = {v["type"]} if isinstance(v.get("type"), str) else set()
        return own.union(*(_types(x) for x in v.values()))
    if isinstance(v, list):
        return set().union(*(_types(x) for x in v))
    return set()


def _class_ref(v: Any, known: set[str]) -> Any:
    """A `class` value with each library class name prefixed: a name, a list, or a condition's then/else."""
    if isinstance(v, str):
        if "{" in v:  # a pick chooses between quoted names
            return map_names(v, lambda name: PREFIX + name if name in known else name)
        return PREFIX + v if v in known else v
    if isinstance(v, list):
        return [_class_ref(x, known) for x in v]
    if isinstance(v, dict) and ("then" in v or "else" in v):
        return {k: _class_ref(x, known) if k in ("then", "else") else x for k, x in v.items()}
    return v


def _rename(v: Any, known: set[str]) -> Any:
    if isinstance(v, dict):
        return {k: _class_ref(x, known) if k == "class" else _rename(x, known) for k, x in v.items()}
    if isinstance(v, list):
        return [_rename(x, known) for x in v]
    return v


def _classes(v: Any, out: set[str]) -> None:
    """The `ha_` class names a renamed tree uses."""
    if isinstance(v, dict):
        for k, x in v.items():
            if k == "class":
                _class_names(x, out)
            else:
                _classes(x, out)
    elif isinstance(v, list):
        for x in v:
            _classes(x, out)


def _class_names(v: Any, out: set[str]) -> None:
    if isinstance(v, str) and "{" in v:
        out.update(n for n in quoted_names(v) if n.startswith(PREFIX))
    elif isinstance(v, str) and v.startswith(PREFIX):
        out.add(v)
    elif isinstance(v, list):
        for x in v:
            _class_names(x, out)
    elif isinstance(v, dict):
        for k in ("then", "else"):
            if k in v:
                _class_names(v[k], out)


async def async_load(hass: HomeAssistant, version: str = LIB_HA_VERSION, sha256: str = LIB_HA_SHA256) -> Library:
    """The library `version`: the shipped one, or a copy kept under `.storage` when an earlier install shipped it (a
    design keeps the library it was saved with, HA-10). The shipped one is kept there too, for after an update."""
    kept = Path(hass.config.path(".storage", "lumilang", "lib", f"ha-{version}.lib.json"))
    shipped = VENDOR / f"ha-{version}.lib.json"

    def read() -> tuple[bytes | None, bool]:
        for path in (shipped, kept):
            if path.is_file() and _sha(blob := path.read_bytes()) == sha256:
                return blob, path == shipped
        return None, False

    blob, from_vendor = await hass.async_add_executor_job(read)
    if blob is None:
        raise LibraryError(f"ha library {version}: neither shipped nor kept with sha256 {sha256}")
    lib = Library.parse(blob, version, sha256)

    def keep() -> None:
        if not kept.is_file() or kept.read_bytes() != blob:
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.with_suffix(".part").write_bytes(blob)
            kept.with_suffix(".part").rename(kept)

    if from_vendor:
        try:
            await hass.async_add_executor_job(keep)
        except OSError as err:  # in use now; a later update may then not open designs saved with it
            _LOGGER.warning("the ha library %s could not be kept under .storage: %s", version, err)
    return lib


LIBRARY: HassKey[Library] = HassKey("lumilang_library")
LIBRARY_ERROR: HassKey[str] = HassKey("lumilang_library_error")  # why it is not in use (diagnostics)
ISSUE = "library_unavailable"


async def async_start(hass: HomeAssistant) -> None:
    """Load the shipped library; if it can't be (a damaged install), every tile is this one's own, and a repair says so
    (#157)."""
    try:
        hass.data[LIBRARY] = await async_load(hass)
    except LibraryError as err:
        hass.data[LIBRARY_ERROR] = str(err)
        _LOGGER.warning("the ha library is not in use, every tile is drawn without it: %s", err)
        ir.async_create_issue(
            hass,
            DOMAIN,
            ISSUE,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE,
            translation_placeholders={"version": LIB_HA_VERSION, "error": str(err)},
        )
    else:
        hass.data.pop(LIBRARY_ERROR, None)
        ir.async_delete_issue(hass, DOMAIN, ISSUE)
