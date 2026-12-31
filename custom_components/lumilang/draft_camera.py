"""A camera in an AI's drawing: the AI names the camera and says where its picture sits; the rest is written here.

The AI never gets a picture, an address or a token of one: it writes an image that shows an input of the camera, and the
panel is served the picture as for a camera tile (camera_feed.py). While there is none, a quiet box with the camera's
name stands in its place.  @req HA-117"""

from __future__ import annotations

from collections.abc import Collection, Iterator
import re
from typing import Any

from homeassistant.core import HomeAssistant, State

from . import icons
from .camera_feed import FITS, MAX_PIXELS

ATTRIBUTE = "picture"
AS_WRITTEN = (None, "state", ATTRIBUTE, "entity_picture")  # what an AI writes for the input an image shows
PACE = 5.0  # s between two pictures at the least, as a camera tile's
MOST = 4  # on one screen: each is a stream of pictures to the panel
NODE = "lumilang-camera"  # what such an image is called while the drawing is built; no answer can write it
SHOWS = re.compile(r"\{\s*([a-z][a-z0-9_]*)\s*\}")
MM = re.compile(r"(\d+(?:\.\d+)?)mm")
PLACED = ("id", "at", "width", "height", "margin", "hidden", "on")  # what the box takes over from the image

RULE = """# A camera
The picture of a camera in the data is an image that shows an input of it: "inputs":{"cam":{"entity":"camera.x",\
"attribute":"picture"}} and {"type":"image","src":"{cam}","alt":"its name","fit":"cover","width":"fill","height":200}. \
Give it a height in px, about 9/16 of its width, and make it large: it is what the person wants to see. While there is \
no picture a quiet box with its name stands there by itself; draw none for that. Use the input nowhere else, and never \
draw a made-up picture in a camera's place."""


def binding(state: State, attribute: Any, is_image: bool) -> dict[str, Any] | None:
    """The picture of a camera, where an image shows it; None for anything else, which is no picture then."""
    if state.domain != "camera" or attribute not in AS_WRITTEN or not (is_image or attribute == ATTRIBUTE):
        return None
    return {"camera": state.entity_id, "pace": PACE}


def _all(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
    for v in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
        yield from _all(v)


def shown(root: Any) -> set[str]:
    """The names an image shows whole."""
    return {key for node in _all(root) if (key := _shown(node, None))}


def _shown(node: Any, cameras: Collection[str] | None) -> str | None:
    src = node.get("src") if isinstance(node, dict) and node.get("type") == "image" else None
    src = f"{{{src['$']}}}" if isinstance(src, dict) and set(src) == {"$"} else src
    m = SHOWS.fullmatch(src.strip()) if isinstance(src, str) else None
    return m[1] if m and (cameras is None or m[1] in cameras) else None


def marked(node: Any, cameras: Collection[str]) -> Any:
    """The drawing with each image of a camera set apart, so that nothing takes it for a symbol."""
    if isinstance(node, list):
        return [marked(v, cameras) for v in node]
    if not isinstance(node, dict):
        return node
    if key := _shown(node, cameras):
        return {k: v for k, v in node.items() if k != "src"} | {"type": NODE, "camera": key}
    return {k: marked(v, cameras) for k, v in node.items()}


def _px(value: Any, dpi: float) -> int | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return round(value) if value >= 1 else None
    m = MM.fullmatch(value) if isinstance(value, str) else None
    return round(float(m[1]) * dpi / 25.4) or None if m else None


def framed(
    hass: HomeAssistant, root: Any, bindings: dict[str, Any], room: tuple[int, int], dpi: float
) -> tuple[Any, list[str]]:
    """(the drawing with each camera in its frame, what is wrong). Its binding gets the box the picture is made for:
    `room` is the most there is."""
    faults: list[str] = []
    drawn: dict[str, tuple[int, int]] = {}

    def frame(node: Any) -> Any:
        if isinstance(node, list):
            return [frame(v) for v in node]
        if not isinstance(node, dict):
            return node
        if node.get("type") != NODE:
            return {k: frame(v) for k, v in node.items()}
        key = node["camera"]
        state = hass.states.get(bindings[key]["camera"])
        name = str(node.get("alt") or (state.name if state else ""))[:80]
        wide = min(_px(node.get("width"), dpi) or room[0], room[0])
        high = min(_px(node.get("height"), dpi) or round(wide * 9 / 16), room[1])
        if key in drawn and drawn[key] != (wide, high):
            faults.append(f"inputs.{key}: a camera's input is shown in one size; give the other picture its own input")
        drawn[key] = (wide, high)
        fit = node["fit"] if node.get("fit") in FITS else "cover"
        size = {"width": "fill", "height": "fill"}
        style = node.get("style") if isinstance(node.get("style"), dict) else {}
        radius = style.get("border-radius", node.get("radius", 0))
        words = {"type": "label", "width": "fill", "text-align": "center", "text": name.replace("{", "(")}
        words |= {"max-lines": 1, "text-overflow": "ellipsis", "style": {"font": "label", "color": "muted"}}
        glyph = {"type": "label", "text": icons.glyph("camera"), "style": {"font": "icon", "color": "muted"}}
        return {
            "width": "fill",
            "height": high,
            **{k: node[k] for k in PLACED if k in node},
            "type": "col",
            "children": [
                {"type": "image", "src": f"{{{key}}}", "alt": name, "fit": fit, "radius": radius, **size}
                | {"hidden": f"{{{key} == ''}}"},
                {"type": "col", **size, "align": "center", "justify": "center", "gap": 4}
                | {"style": {"background-color": "surface-2", "border-radius": radius}}
                | {"hidden": f"{{{key} != ''}}", "children": [glyph, words]},
            ],
        }

    root = frame(root)
    if len(drawn) > MOST:
        faults.append(f"inputs: at most {MOST} cameras on one screen")
    for key, (wide, high) in drawn.items():
        less = min(1.0, (MAX_PIXELS / (wide * high)) ** 0.5)
        bindings[key] |= {"width": max(1, int(wide * less)), "height": max(1, int(high * less))}
    return root, faults


def astray(root: Any, cameras: Collection[str]) -> list[str]:
    """What is wrong where a marked drawing reads a camera's input beside its picture: it holds a link, no words."""
    found: set[str] = set()
    for node in _all(root):
        for k, v in node.items():
            if isinstance(v, str) and not (node.get("type") == NODE and k == "camera"):
                found |= {c for c in cameras if "{" in v and re.search(rf"\b{re.escape(c)}\b", v)}
            elif k == "$" and v in cameras:
                found.add(v)
    return [f'inputs.{c}: a camera is only shown as "src" of an image' for c in sorted(found)]


def cameras(bindings: dict[str, Any]) -> set[str]:
    return {k for k, b in bindings.items() if isinstance(b, dict) and "camera" in b}
