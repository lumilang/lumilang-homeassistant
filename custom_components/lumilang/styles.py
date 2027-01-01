"""A design's look: Standard, Material or Glass, for every tile, sheet, alert and the page around them.

A look is class patches over the compiler's own classes (tiles.py `CLASSES`, spec.py's page chrome, the `ha` library's
`tile`), the few inline styles a class can't reach (a sheet's, an alert's, a week's bar), a lit tile mirrored as
`checked` on its text, and for Glass a backdrop under the page. Tokens only: a look never names a colour. Standard is
the compiler's output unchanged. A look also names the theme direction its colours are derived in (Material: enamel,
Glass: lumen); the editor derives them with lumilang-theme and the integration sends them as any theme (themes.py
`styled`), so the panel and the editor wear the same colours.
"""

from __future__ import annotations

import base64
import copy
from functools import cache
import json
import math
import struct
from typing import Any

from .tiles import _WEIGHT, CLASSES, TONES, _body_as_while, _entries

STANDARD = "standard"
STYLES = (STANDARD, "material", "glass")
DIRECTIONS = {"material": "enamel", "glass": "lumen"}
GLASS = "glass"
SOFT_CAP = "fill_ramp"  # what a panel announces to draw a soft light (LumiLang `fill-glow`)
# The backdrop's widgets: the box under the page, the wall, its three glows (spec.py keeps them out of the budget).
BACKDROP_NODES = 5
RADIUS = "4mm"  # a card's corners in Material and Glass: a tile's, and every sheet's (#194)
_PILL = "4.5mm"  # a 9 mm key's


def direction(style: str | None) -> str | None:
    """The theme direction `style` wears; None: the theme's own (Standard)."""
    return DIRECTIONS.get(style or STANDARD)


def styled_key(direction_: str, seed: str, mode: str, overrides: dict[str, Any] | None = None) -> str:
    """What a look's colours are derived from: the direction, the theme's seed, its mode and its overrides."""
    return json.dumps([direction_, seed.lower(), mode, dict(sorted((overrides or {}).items()))], separators=(",", ":"))


def _material() -> dict[str, Any]:
    pressed = {"pressed": {"background-color": "outline"}}
    lit = {"checked": {"color": "on-accent-container"}}
    return {
        "tile": {
            "border-radius": RADIUS,
            "states": {
                "checked": {"background-color": "accent-container"},
                "pressed": {"background-color": "surface-3"},
            },
        },
        "chip": {"background-color": "surface-3"},
        "name": {"states": lit},
        "state": {"states": lit},
        "big": {"states": lit},
        "count": {"states": lit},
        "unit": {"states": lit},
        "head": {"border-radius": "3mm", "states": {"pressed": {"background-color": "surface-3"}}},
        "feature": {"background-color": "surface-3", "states": pressed},
        "step": {"background-color": "surface-3", "states": pressed},
        "key": {
            "background-color": "surface-3",
            "border-radius": "3.5mm",
            "states": {"checked": {"background-color": "accent-container", "color": "on-accent-container"}, **pressed},
        },
        "rail": {"background-color": "surface-3", "border-radius": _PILL},
        **{f: {"border-radius": _PILL} for f in ("fill", "fill_light", "fill_shade")},
        "trace": {"stroke-width": 3},
        "page_dot": {"background-color": "outline"},
        # The page shown is a pill, as Material's page indicator draws it.
        "page_dot_on": {"background-color": "accent", "width": "4mm"},
        "ha_tile": {
            "border-radius": RADIUS,
            "states": {
                "checked": {"background-color": "accent-container"},
                "pressed": {"background-color": "surface-3"},
            },
        },
        "ha_ico": {"background-color": "surface-3"},
        "ha_name": {"states": lit},
        # The library's note is `caption`; lit, `on-accent-container` read Lc 55 there. The compiler's state's `label`.
        "ha_note": {"font": "label", "states": lit},
    }


def _glass(mode: str) -> dict[str, Any]:
    """Frosted cards over the backdrop. The lit side is a different token in dark and light, so the look is per mode."""
    dark = mode != "light"
    card, under = ("surface-3", "surface-1") if dark else ("surface-1", "surface-2")
    rim = "outline" if dark else "surface-1"
    # A key sits on a card or a sheet of `card`: a step off it, whole, so it shows in light too; a press turns it a
    # further step (opacity alone moved light keys 3/255: nothing to see, TOUCH.md rule 6). Opaque and rimless: the
    # renderer paints a button's class on its text too, so a translucent or rimmed key drew a second pill inside.
    pressed = "outline" if dark else "surface-3"
    glass = {"background-color": "surface-3" if dark else "surface-2"}
    keyed = {
        "checked": {"background-color": "accent-container"},
        "pressed": {"background-color": pressed},
    }
    tile = {
        "background-color": card,
        "gradient-to": under,
        "gradient-direction": "to-bottom",
        "background-opacity": 55 if dark else 62,
        "border-width": 1,
        "border-color": rim,
        "border-radius": RADIUS,
        # The rim is inside the padding: 0.25 mm less keeps a 9 mm key whole in a 12 mm row.
        "padding": "1.25mm",
        "states": {"pressed": {"background-color": pressed, "background-opacity": 85}},
    }
    track = {"background-color": "surface-1" if dark else "surface-3", "background-opacity": 70, "border-radius": _PILL}
    return {
        "tile": tile,
        "chip": {"background-color": card, "background-opacity": 70},
        # A lit circle whole: at 70 % its colour goes muddy over the glass.
        **{f"tone_{t}": {"background-opacity": 100} for t in TONES},
        # Secondary text stays `fg` over a moving ground, a size down: `muted` fell under 60 over the bright glows.
        "state": {"font": "caption", "color": "fg"},
        "head": {
            "border-radius": "3mm",
            "states": {"pressed": {"background-color": "surface-3", "background-opacity": 60}},
        },
        "feature": {**glass, "states": keyed},
        "step": {**glass, "states": keyed},
        "key": {**glass, "border-radius": "3.5mm", "states": keyed},
        "rail": track,
        **{f: {"border-radius": _PILL} for f in ("fill", "fill_light", "fill_shade")},
        "page_dot": {"background-color": "fg", "background-opacity": 35},
        "page_dot_on": {"background-color": "fg"},
        "ha_tile": {**tile, "border-radius": RADIUS},
        "ha_ico": {"background-color": card, "background-opacity": 70},
        "ha_note": {"font": "caption", "color": "fg"},
    }


# Inline paint a class can't reach, by what it is now: the style a node carries that holds every key of `match` gets
# `patch` over it. A sheet (tiles.SHEET_EDGE), a page-filling sheet, an alert and its buttons, a week's bar track.
_SHEET = {"background-color": "surface-1", "border-width": 1, "border-color": "muted"}


def _inline(style: str, mode: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    dark = mode != "light"
    if style == "material":
        return [
            # A sheet keeps its `muted` edge (#191) and takes a tile's corners (#194).
            (_SHEET, {"background-color": "surface-2", "border-radius": RADIUS}),
            ({"background-color": "accent", "color": "on-accent", "height": "9mm"}, {"border-radius": _PILL}),
            ({"background-color": "surface-2", "border-radius": 6}, {"background-color": "surface-3"}),
        ]
    return [
        (
            _SHEET,
            {
                "background-color": "surface-2" if dark else "surface-1",
                "background-opacity": 92,
                "border-radius": RADIUS,
            },
        ),
        ({"background-color": "accent", "color": "on-accent", "height": "9mm"}, {"border-radius": _PILL}),
        # A week's day names and lows: `muted` fell to Lc 35 over the glows; `fg`, as Glass's states.
        ({"font": "caption", "color": "muted"}, {"color": "fg"}),
        (
            {"background-color": "surface-2", "border-radius": 6},
            {"background-color": "surface-1" if dark else "surface-3", "background-opacity": 70},
        ),
    ]


def variant(style: str, mode: str) -> str:
    """The name of `style`'s look in `mode`: Glass has one per light and dark (night is dark), Material one."""
    return f"glass_{'light' if mode == 'light' else 'dark'}" if style == GLASS else style


def patches(style: str, mode: str) -> dict[str, Any]:
    """The class patches `style` makes in `mode`; none for Standard."""
    if style == "material":
        return _material()
    if style == GLASS:
        return _glass(mode)
    return {}


# --- the backdrop -----------------------------------------------------------------------------------------------


def _glow(n: int = 64) -> str:
    """One soft disc as an LVGL A8 image, base64: a 0.44-wide disc blurred (sigma 0.07 n), transparent well inside its
    box so no edge shows where it stops. Tinted by the theme, so it follows the theme live."""
    r, sigma = 0.22 * n, 0.07 * n
    px = bytearray()
    for y in range(n):
        for x in range(n):
            d = math.hypot(x + 0.5 - n / 2, y + 0.5 - n / 2)
            px.append(round(255 * 0.5 * math.erfc((d - r) / (sigma * math.sqrt(2)))))
    head = struct.pack("<BBHHHHH", 0x19, 0x0E, 0, n, n, n, 0)
    return base64.b64encode(head + bytes(px)).decode()


GLOW = _glow()
GLOW_COMPONENT = "df_glow"
WALL_CLASSES = {
    "wall": {"background-color": "accent-container", "gradient-to": "bg", "gradient-direction": "to-bottom"},
}
# With soft glows the ramp under them is dithered too: its steps were the other half of the rings.
SOFT_WALL_CLASSES = {"wall": {**WALL_CLASSES["wall"], "fill-dither": True}}
# Where the three glows sit and how big, in % of the glass, and their tints: the round-2 backdrop.
_GLOWS = (("accent", 12, 15, "90%"), ("shade", 88, 30, "80%"), ("water", 40, 100, "100%"))


# A light page's glows: the low wide one under the cards is `accent-container`, as `water` there (a dark teal in light)
# left a card's text at Lc 42 through the glass.
LIGHT_GLOWS = ("accent", "shade", "accent-container")


def backdrop(mode: str = "dark", soft: bool = False) -> dict[str, Any]:
    """The wall under a Glass page, drawn once into a cached copy (display-fleet UI-94): scrolling and a toggle blit it
    rather than repaint three scaled images under every dirty area (display-fleet #1703). `soft`: the panel draws
    fills (`SOFT_CAP`), so each glow is the engine's dithered soft light (`fill-glow`), which leaves no rings; else a
    scaled image, whose 8-bit steps show as rings.  @req HA-159"""
    tints = LIGHT_GLOWS if mode == "light" else tuple(g[0] for g in _GLOWS)
    glows = [
        (
            {"type": "box", "style": {"background-color": tint, "fill-glow": 100}}
            if soft
            else {"type": GLOW_COMPONENT, "tint": tint}
        )
        | {"id": f"glow{k}", "width": d, "height": d, "at": [x, y]}
        for k, (tint, (_dark, x, y, d)) in enumerate(zip(tints, _GLOWS, strict=True))
    ]
    return {
        "type": "box",
        "id": "wall",
        "class": "wall",
        "width": "100%",
        "height": "100%",
        "at": [50, 50],
        "padding": 0,
        "cache": True,
        "children": glows,
    }


GLOW_DEF = {
    "params": {"tint": "accent"},
    "root": {
        "type": "image",
        "src": {"data": GLOW},
        "alt": "glow",
        "tint": {"param": "tint"},
        "fit": "fill",
    },
}


# --- the pass ---------------------------------------------------------------------------------------------------


def _with_states(body: dict[str, Any], states: dict[str, Any]) -> dict[str, Any]:
    """A class in the panel's `while` form with `states` over its own looks, state by state, lightest first."""
    entries = [dict(e) for e in body.get("while") or []]
    by = {e["state"]: e for e in entries if "state" in e}
    for look in _entries(states, "a look"):
        if look["state"] in by:
            by[look["state"]].update({k: v for k, v in look.items() if k != "duration"})
        else:
            entries.append(look)
    stated = sorted((e for e in entries if "state" in e), key=lambda e: _WEIGHT[e["state"]])
    return {**body, "while": stated + [e for e in entries if "state" not in e]}


def patch_class(body: dict[str, Any], patch: dict[str, Any], as_while: bool) -> dict[str, Any]:
    """`body` (a class) with `patch` over it: plain keys replaced, `states` merged state by state. `as_while`: `body`
    is in the panel's `while` form (a library class, or one the compiler wrote so)."""
    out = {**body, **{k: v for k, v in patch.items() if k != "states"}}
    if not (states := patch.get("states")):
        return out
    if as_while:
        return _with_states(out, states)
    own = out.get("states") or {}
    return {**out, "states": {**own, **{s: {**own.get(s, {}), **v} for s, v in states.items()}}}


def _lit_text(node: Any, checked: Any, names: tuple[str, ...]) -> Any:
    """`node` with `checked` on each label of a class in `names`: a lit tile recolours its text with it."""
    if isinstance(node, list):
        return [_lit_text(x, checked, names) for x in node]
    if not isinstance(node, dict):
        return node
    out = {k: _lit_text(v, checked, names) if k == "children" else v for k, v in node.items()}
    cls = node.get("class")
    mine = [cls] if isinstance(cls, str) else [c for c in cls if isinstance(c, str)] if isinstance(cls, list) else []
    if node.get("type") == "label" and set(mine) & set(names) and "checked" not in node:
        out["checked"] = checked
    return out


def _mirror_lit(node: Any) -> Any:
    """Every tile root that is `checked` (lit) passes it to its name and state, so a look can light the whole tile.
    A library tile is lit where its icon is: its root and its text take the icon's `checked`."""
    if isinstance(node, list):
        return [_mirror_lit(x) for x in node]
    if not isinstance(node, dict):
        return node
    out = {k: _mirror_lit(v) for k, v in node.items()}
    cls = node.get("class")
    if cls == "tile" and "checked" in node:
        out["children"] = _lit_text(
            out.get("children") or [], node["checked"], ("name", "state", "big", "count", "unit")
        )
    elif cls == "ha_tile" and "checked" not in node:
        ico = next((c for c in node.get("children") or [] if isinstance(c, dict) and c.get("class") == "ha_ico"), None)
        if ico and "checked" in ico:
            out["checked"] = ico["checked"]
            out["children"] = _lit_text(out.get("children") or [], ico["checked"], ("ha_name", "ha_note"))
    return out


def restyle(node: Any, rules: list[tuple[dict[str, Any], dict[str, Any]]]) -> Any:
    """`node` with every inline `style` a rule matches patched by it."""
    if isinstance(node, list):
        return [restyle(x, rules) for x in node]
    if not isinstance(node, dict):
        return node
    out = {k: restyle(v, rules) for k, v in node.items()}
    style = node.get("style")
    if isinstance(style, dict):
        for match, patch in rules:
            if all(style.get(k) == v for k, v in match.items()):
                out["style"] = {**style, **patch}
                break
    return out


def layer(lay: dict[str, Any], style: str | None, mode: str) -> dict[str, Any]:
    """A layer added to a document later (an alert) in `style`."""
    if (style or STANDARD) == STANDARD:
        return lay
    return restyle(lay, _inline(style or STANDARD, mode))


@cache
def own(style: str, mode: str, as_while: bool) -> dict[str, dict[str, Any]]:
    """The compiler's own classes `style` patches, as the document carries them: patched in their `states` form, then
    written as the panel takes them (`as_while`: as `while`)."""
    out = {}
    for name, patch in patches(style, mode).items():
        if name in CLASSES:
            body = patch_class(CLASSES[name], patch, False)
            out[name] = _body_as_while(body, _entries(body["states"], name)) if as_while and "states" in body else body
    return out


def apply(
    doc: dict[str, Any], style: str | None, mode: str, as_while: bool, flat: bool = False, soft: bool = False
) -> dict[str, Any]:
    """`doc` in `style` (`mode` the theme's: dark, light or night); `as_while`: the panel takes `while`, so the
    compiler's classes are in that form. `flat` (e-paper): no backdrop and no gradient, the page its theme's flat
    colour. `soft`: Glass's glows as soft lights (`backdrop`). Standard returns `doc` itself."""
    style = style or STANDARD
    if style == STANDARD:
        return doc
    doc = copy.deepcopy(doc)
    classes = doc["classes"]
    mine = own(style, mode, as_while)
    for name, patch in patches(style, mode).items():
        if name in mine:
            classes[name] = copy.deepcopy(mine[name])
        elif name in classes:  # the page's own (no looks), or a library class (`while`)
            classes[name] = patch_class(classes[name], patch, as_while or "while" in classes[name])
    rules = _inline(style, mode)
    doc["root"] = restyle(_mirror_lit(doc["root"]), rules)
    if "layers" in doc:
        doc["layers"] = restyle(_mirror_lit(doc["layers"]), rules)
    if "components" in doc:
        doc["components"] = {n: restyle(_mirror_lit(c), rules) for n, c in doc["components"].items()}
    if flat:
        for body in classes.values():
            body.pop("gradient-to", None)
            body.pop("gradient-direction", None)
    elif style == GLASS:
        root = {k: v for k, v in doc["root"].items() if k != "style"}
        root |= {"width": "100%", "height": "100%", "at": [50, 50]}
        doc["root"] = {
            "type": "box",
            "width": "fill",
            "height": "fill",
            "padding": 0,
            "children": [backdrop(mode, soft), root],
        }
        classes |= SOFT_WALL_CLASSES if soft else WALL_CLASSES
        if not soft:
            doc["components"] = {**(doc.get("components") or {}), GLOW_COMPONENT: GLOW_DEF}
    return doc


def tables() -> dict[str, Any]:
    """What the editor's compiler reads of this module (scripts/browser_compiler.py): every look's patches, the
    compiler's own classes as patched, the inline rules and the backdrop."""
    looks = {}
    for style, modes in (("material", ("dark",)), (GLASS, ("dark", "light"))):
        for mode in modes:
            looks[variant(style, mode)] = {
                "patches": patches(style, mode),
                "own": {"states": own(style, mode, False), "while": own(style, mode, True)},
                "inline": [list(r) for r in _inline(style, mode)],
                "backdrop": backdrop(mode),
                "soft_backdrop": backdrop(mode, True),
            }
    return {
        "STANDARD": STANDARD,
        "GLASS": GLASS,
        "STYLES": STYLES,
        "DIRECTIONS": DIRECTIONS,
        "BACKDROP_NODES": BACKDROP_NODES,
        "LOOKS": looks,
        "WALL_CLASSES": WALL_CLASSES,
        "SOFT_WALL_CLASSES": SOFT_WALL_CLASSES,
        "GLOW_COMPONENT": GLOW_COMPONENT,
        "GLOW_DEF": GLOW_DEF,
        "SOFT_CAP": SOFT_CAP,
        "WEIGHT": _WEIGHT,
    }
