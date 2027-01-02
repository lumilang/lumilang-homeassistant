"""The web addresses a document from elsewhere names for its pictures, and which of them the person chose (HA-287).

A design that came from the store, the studio or pasted text keeps the addresses the person said yes to: every other
source is left empty, one that cannot be followed to an address included. Icons, inline pictures, cameras and covers
Home Assistant serves itself are no address.
"""

from __future__ import annotations

from collections.abc import Collection
import re
from typing import Any

from homeassistant.core import HomeAssistant

from .assistant_document import Sources
from .write_out import async_readable

_ADDRESS = re.compile(r"^\s*//|https?:", re.IGNORECASE)
ASK = "pictures"  # the error code that asks the person, its message the addresses, one a line


def _provider(document: dict[str, Any]) -> str | None:
    icons = document.get("icons")
    provider = icons.get("provider") if isinstance(icons, dict) else None
    return provider if isinstance(provider, str) else None


def addresses(document: dict[str, Any], sidecar: dict[str, Any] | None = None) -> list[str]:  # @req HA-287
    """Every address the person can be asked about, sorted. `document`: as a panel gets it (written out)."""
    sources = Sources(document, sidecar or {})
    found = {p} if (p := _provider(document)) else set()
    waiting: list[Any] = [document]
    while waiting:
        node = waiting.pop()
        if isinstance(node, dict):
            if "src" in node:
                found |= sources.of(node["src"]) or set()
            waiting += node.values()
        elif isinstance(node, list):
            waiting += node
    return sorted(found)


def written_in(spec: Any, choice: bool = True) -> tuple[list[str], Any]:
    """(the addresses written into a spec's own drawn tiles, the spec without those in their nodes unless `choice`). A
    spec that comes from a file is asked about as it is read: what it compiles to is the integration's own. One in a
    tile's bindings stays written: what a panel gets is held to the addresses said yes to."""
    found: set[str] = set()

    def walk(node: Any, drawn: bool) -> Any:
        if isinstance(node, str):
            if drawn and _ADDRESS.search(node):
                found.add(node)
                return node if choice else ""
            return node
        if isinstance(node, list):
            return [walk(v, drawn) for v in node]
        if not isinstance(node, dict):
            return node
        raw = node.get("tile") == "lumilang"
        if raw or isinstance(node.get("tile"), dict):  # a drawn tile, or a saved document's part
            bound(node.get("bindings"))
        return {k: walk(v, drawn or (raw and k == "node") or k == "document") for k, v in node.items()}

    def bound(value: Any) -> None:
        if isinstance(value, str):
            if _ADDRESS.search(value) and "{" not in value:
                found.add(value)
        elif isinstance(value, (dict, list)):
            for v in value.values() if isinstance(value, dict) else value:
                bound(v)

    out = walk(spec, False)
    return sorted(found), out


def held(document: dict[str, Any], sidecar: dict[str, Any] | None, allowed: Collection[str]) -> dict[str, Any]:
    """The document without the sources nobody said yes to; itself when there is none to take out."""
    sources = Sources(document, sidecar or {})
    changed = False

    def walk(node: Any) -> Any:
        nonlocal changed
        if isinstance(node, list):
            return [walk(v) for v in node]
        if not isinstance(node, dict):
            return node
        out = {k: walk(v) for k, v in node.items()}
        if "src" in node:
            links = sources.of(node["src"])
            if links is None or not links <= set(allowed):
                out["src"], changed = "", True
        return out

    out = walk(document)
    if (provider := _provider(document)) is not None and provider not in allowed:
        out["icons"] = {k: v for k, v in out["icons"].items() if k != "provider"}
        changed = True
    return out if changed else document


async def async_held_screen(hass: HomeAssistant, spec: dict[str, Any], screen: dict[str, Any]) -> dict[str, Any]:
    """A compiled screen of a spec that came from elsewhere, without the sources nobody said yes to: of the document as
    a panel gets it."""  # @req HA-287
    if "pictures" not in spec:
        return screen
    document = await async_readable(hass, screen["document"])
    # Every drawn node of the design is read, whichever page is sent.
    pages = spec.get("pages") or [spec]
    tiles = [t for p in pages for t in p.get("tiles") or []] + [p["tile"] for p in spec.get("parts", {}).values()]
    nodes = [t["node"] for t in tiles if isinstance(t, dict) and "node" in t]
    side = {"bindings": screen["bindings"], "state": {**screen["state"], "": nodes}}
    kept = await hass.async_add_executor_job(held, document, side, spec["pictures"])
    return screen if kept is document else {**screen, "document": kept}
