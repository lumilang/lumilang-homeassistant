"""Icons as vector outlines: a compiled document's `mdi:` images drawn as paths where the panel's bitmap is no match.

A panel holds MDI_SUBSET as 24 px bitmaps. One drawn at 24 px stays that bitmap, the cheapest and the sharpest there;
at any other size, and for any other of the 7,447 names, the image becomes a `shapes` group of one `path`, the icon's
outline on its 24-unit view, which the panel draws at the size of the box. `d` is a text no value can change, so an
icon that follows a value is one path per name the value can be, all but one `hidden`: those its expression picks
between, or its binding's `map` holds. Where an outline is missing, or
the document already holds as many as its panel takes, the nearest built-in is drawn as before.

frontend/src/compile/vector.ts is this in the browser, held to it by CI's parity job.  @req HA-280"""

from __future__ import annotations

from collections.abc import Mapping
import json
import re
from typing import Any

from .icons import MDI_NEAR, MDI_SUBSET
from .values import NAME, lone_key, map_names, quote, quoted_names

NATIVE = 24  # px: the panel's bitmaps
VIEW = [0, 0, 24, 24]
NONE = 99  # the number of no icon
NAMES_MOST = 16  # what one value may choose between: every weather condition is 15
# What the outlines of one document may take of the panel's heap, by its widgets: a 320x240 ESP32-C3 has about 100 KB
# for a whole document, an S3 with PSRAM far more. An outline costs about `cost` (measured, docs/tiles.md).
HEAP_MOST = {False: 24_000, True: 96_000}
WRITTEN_MOST = 200  # characters of an expression written into another: the panel compiles one to 255 bytes at most
EXPRESSION_MOST = 1024  # characters of a value worth reading: the panel compiles no longer one
NAMED = re.compile(r"mdi:([a-z0-9-]+)")
_TEXT = re.compile(r"'((?:[^'\\]|\\.)*)'")
_MARK = re.compile(_TEXT.pattern + r"|[()?:]")
# An image's keys a group has too; the rest are its picture's (`alt`, `fit`, `tint`, `src`) or its looks (below).
_PLACE = frozenset(
    [
        "id",
        "at",
        "grow",
        "hidden",
        "margin",
        "margin-bottom",
        "margin-left",
        "margin-right",
        "margin-top",
        "max-height",
        "max-width",
        "min-height",
        "min-width",
        "note",
        "on",
        "span",
        "when",
    ]
)
# What an outline carries over in another form, or has no use for; with any other key the image stays an image.
_BACK = frozenset({"background-color", "border-radius"})  # painted behind the picture: the group's
_TAKEN = (
    _PLACE
    | _BACK
    | {
        "type",
        "src",
        "alt",
        "fit",
        "tint",
        "class",
        "style",
        "while",
        "checked",
        "width",
        "height",
        "opacity",
    }
)
_PAINT = frozenset({"font", "color", "tint", "fill-color"})  # a class of these alone paints an outline too


def cost(d: str) -> int:
    """About the bytes of heap one outline takes while its screen is up."""
    return 430 + 7 * len(d) // 5


def names_in(v: Any) -> set[str]:
    """Every `mdi:` name written anywhere in `v`, without the prefix."""
    return set(NAMED.findall(json.dumps(v).lower()))


def sized(v: Any) -> set[str]:
    """The names of the images in `v` that state a size."""
    if isinstance(v, dict):
        own = names_in(v.get("src")) if v.get("type") == "image" and {"width", "height"} & v.keys() else set()
        return own.union(*(sized(x) for x in v.values()))
    return set().union(*(sized(x) for x in v)) if isinstance(v, list) else set()


def chosen(value: str) -> set[str]:
    """The names quoted in a value string."""
    return {n[4:] for n in quoted_names(value) if NAMED.fullmatch(n)}


def picks(expression: str) -> tuple[list[str], str] | None:
    """The names an expression chooses between, and the expression giving 1 for the first, 2 for the second, 99 for
    none: a group works out numbers, not texts. None where it can give a text that is no name written in it."""
    names: list[str] = []
    out, at = "", 0
    for m in _TEXT.finditer(expression):
        before, after = expression[: m.start()].rstrip(), expression[m.end() :].lstrip()
        if before[-1:] in ("=", "<", ">") or after[:2] in ("==", "!=", "<=", ">=") or after[:1] in ("<", ">"):
            continue  # what a value is compared with
        name = NAMED.fullmatch(m[1])
        if before[-1:] not in ("?", ":", "(", "") or (m[1] and not name):
            return None
        if name and name[1] not in names:
            names.append(name[1])
        out += expression[at : m.start()] + str(names.index(name[1]) + 1 if name else NONE)
        at = m.end()
    return (names, out + expression[at:]) if names else None


def nearest(name: str) -> str | None:
    """The built-in for `name` where no outline is drawn: itself, or one that shows the same thing."""
    return name if name in MDI_SUBSET else MDI_NEAR.get(name)


def _side(v: Any, dpi: int) -> float | None:
    """A length in pixels; None for one only the panel knows (`fill`, a percentage, a value)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str) and (m := re.fullmatch(r"(\d+(?:\.\d+)?)mm", v)):
        return int(float(m[1]) * dpi / 25.4 + 0.5)
    return None


def _operand(v: Any) -> str:
    """A colour as an operand: a parameter's name, a value's expression, or the quoted token."""
    if isinstance(v, dict):
        return str(v["param"])
    if isinstance(v, str) and v[:1] == "{" and v[-1:] == "}":
        return f"({v[1:-1]})"
    return quote(str(v))


def as_classes(value: str, tokens: dict[str, str], taken: Mapping[str, Any]) -> str | None:
    """An expression that picks between written colours, each as the class painting it (`tokens` gets them by name, none
    of `taken`); None for one that picks anything else. The checker takes such a pick as a class, not as a colour."""
    text = value.strip()
    if m := _TEXT.fullmatch(text):
        name = plain = ("icon_" + re.sub("[^a-z0-9]+", "_", m[1].lower()).strip("_"))[:20]
        n = 1
        while name in taken or tokens.get(name, m[1]) != m[1]:
            n += 1
            name = f"{plain}_{n}"
        tokens[name] = m[1]
        return f"'{name}'"
    depth, open_, marks = 0, 0, {}
    for m in _MARK.finditer(text):
        depth += {"(": 1, ")": -1}.get(m[0], 0)
        if m[0] == ")" and not depth and m.end() < len(text):
            open_ = 1  # the first parenthesis closes before the end: it wraps no whole
        if not depth and m[0] in "?:":
            marks.setdefault(m[0], m.start())
    if text[:1] == "(" and text[-1:] == ")" and not open_:
        inner = as_classes(text[1:-1], tokens, taken)
        return inner and f"({inner})"
    if marks.keys() != {"?", ":"}:
        return None
    a, b = (
        as_classes(text[marks["?"] + 1 : marks[":"]], tokens, taken),
        as_classes(text[marks[":"] + 1 :], tokens, taken),
    )
    return f"{text[: marks['?']].strip()} ? {a} : {b}" if a and b else None


class _Pass:
    def __init__(
        self,
        doc: dict[str, Any],
        outlines: Mapping[str, str],
        dpi: int,
        most: int,
        near: Mapping[str, str],
        keys: Mapping[str, set[str]],
    ):
        self.outlines, self.dpi, self.left, self.near, self.keys = outlines, dpi, most, near, keys
        self.repeated = False
        self.classes = doc.get("classes") or {}
        self.comps: dict[str, Any] = doc.get("components") or {}
        self.colours: dict[str, str] = {}  # the classes that paint an outline, by name (as_classes)
        self.made: dict[str, Any] = {}  # by component, the same one drawing an outline
        self.twins = {n: f"own_icon_{k}" for k, n in enumerate(self.comps)}  # its name: the panel takes 24 characters
        self.times = 1  # how often what is being walked is on the page: a component's instances, a repeat's rows
        self.icon_params = {n: p for n, c in self.comps.items() if (p := _icon_param(c["root"]))}

    def take(self, names: list[str]) -> dict[str, str] | None:
        """The outlines of `names`, charged to the document; None where one is missing or they no longer fit."""
        found = {n: self.outlines.get(n) for n in names}
        price = self.times * sum(cost(d) for d in found.values() if d)
        if not all(found.values()) or price > self.left:
            return None
        self.left -= price
        return found  # type: ignore[return-value]

    def builtin(self, name: str) -> str | None:
        return self.near.get(name) or nearest(name)

    def walk(self, v: Any, listed: bool = False) -> Any:
        if isinstance(v, list):
            return [self.walk(x, listed) for x in v]
        if not isinstance(v, dict):
            return v
        if v.get("type") == "image":
            sized = self.sized(v)
            if isinstance(src := v.get("src"), str) and src != src.lower() and NAMED.fullmatch(src.lower()):
                sized = v = {**sized, "src": src.lower()}  # as Home Assistant reads it
            out = self.image(sized, listed)
            return v if out is sized else out
        listed = listed or "each" in v or v.get("type") == "shapes"  # the panel takes no group in a list or a group
        kind, rows = v.get("type"), v.get("count")
        most, repeated = self.times, self.repeated
        self.repeated = repeated or kind == "repeat"
        if kind == "repeat" and isinstance(rows, int):
            self.times *= max(1, rows)
        out = {k: self.walk(x, listed) for k, x in v.items()}
        self.times, self.repeated = most, repeated
        if isinstance(kind, str) and kind in self.icon_params:
            return self.instance(out, kind, *self.icon_params[kind])
        return out

    def instance(self, node: dict[str, Any], kind: str, param: str, image: dict[str, Any]) -> dict[str, Any]:
        """A component's instance: with an icon of its own to draw, one of the same component drawing an outline."""
        value = node.get(param)
        if not isinstance(value, str) or not (m := NAMED.fullmatch(value)) or not self.wanted([m[1]], image):
            return node
        group = self.group(image, [{"d": {"param": param}}])
        if group is not None and (found := self.take([m[1]])):
            if kind not in self.made:
                self.made[kind] = {**self.comps[kind], "root": _swap(self.comps[kind]["root"], image, group)}
            return {**node, "type": self.twins[kind], param: found[m[1]]}
        return {**node, param: f"mdi:{self.builtin(m[1]) or 'information-outline'}"}

    def wanted(self, names: Any, image: dict[str, Any]) -> bool:
        """Whether the panel's bitmaps are no match for these names at this image's size."""
        if any(n not in MDI_SUBSET for n in names):
            return True
        if image.get("fit") == "none":
            return False
        width, height = (_side(image.get(k, NATIVE), self.dpi) for k in ("width", "height"))
        if width is None or height is None:
            return True
        return (width, height) != (NATIVE, NATIVE) if image.get("fit") == "fill" else min(width, height) != NATIVE

    def sized(self, node: dict[str, Any]) -> dict[str, Any]:
        """The image with the size its classes state, the last one's first."""
        named = node.get("class")
        refs = named if isinstance(named, list) else [named] if named else []
        if any(not isinstance(r, str) or "{" in r for r in refs):
            return node
        stated = {k: c[k] for r in refs if (c := self.classes.get(r)) for k in ("width", "height") if k in c}
        return {**node, **{k: x for k, x in stated.items() if k not in node}} if stated.keys() - node.keys() else node

    def image(self, node: dict[str, Any], listed: bool) -> dict[str, Any]:
        src = node.get("src")
        if isinstance(src, dict) and isinstance(src.get("$"), str):
            src = "{" + src["$"] + "}"
        if not isinstance(src, str) or len(src) > EXPRESSION_MOST:
            return node
        if m := NAMED.fullmatch(src):
            if not self.wanted([m[1]], node):
                return node
            group = None if listed else self.group(node, [{"d": m[1]}])
            if group is not None and (found := self.take([m[1]])):
                group["children"][0]["d"] = found[m[1]]
                return group
            if near := self.builtin(m[1]):
                return {**node, "src": f"mdi:{near}"}
            return {"type": "box", **{k: x for k, x in node.items() if k in _PLACE | _BACK}} | {
                k: node.get(k, NATIVE) for k in ("width", "height")
            }
        if src[:1] != "{" or src[-1:] != "}":
            return node
        key = lone_key(src)
        picked = None if key else picks(src[1:-1])
        names = sorted(self.keys.get(key, ())) if key else picked[0] if picked else []
        if not names or not self.wanted(names, node):
            return node if key or not self.wanted(chosen(src), node) else {**node, "src": map_names(src, self._mapped)}
        if picked is None:
            hidden = ["{" + key + " != " + quote(f"mdi:{n}") + "}" for n in names]
        else:  # worked out once by the group; one in a repeat cannot read the row's names there, so each path does it
            value = f"({picked[1]})" if self.repeated else "icon"
            hidden = [f"{{{value} != {k}}}" for k in range(1, len(names) + 1)]
            if value == "icon" and (last := re.search(r"(\d+)\)*$", picked[1])):
                # Before a key's first value the number is 0: what the expression ends on is drawn, as an image is.
                hidden[int(last[1]) - 1] = f"{{icon != 0 && icon != {last[1]}}}"
        group = None
        if not listed and len(names) <= NAMES_MOST and (key or not self.repeated or len(value) <= WRITTEN_MOST):
            group = self.group(node, [{"d": n, "hidden": h} for n, h in zip(names, hidden, strict=True)])
        if group is not None and (found := self.take(names)):
            for path in group["children"]:
                path["d"] = found[path["d"]]
            if picked and not self.repeated:
                group["binding"] = {**group.get("binding", {}), "icon": "{" + picked[1] + "}"}
            return group
        return node if key else {**node, "src": map_names(src, self._mapped)}

    def _mapped(self, text: str) -> str:
        m = NAMED.fullmatch(text)
        return f"mdi:{near}" if m and (near := self.builtin(m[1])) else text

    def group(self, node: dict[str, Any], paths: list[dict[str, Any]]) -> dict[str, Any] | None:
        """The image as a group of `paths`; None where a group cannot do what the image does."""
        style = node.get("style") if isinstance(node.get("style"), dict) else {}
        if not node.keys() <= _TAKEN or not style.keys() <= {"tint", "opacity", "while"} | _PLACE | _BACK:
            return None
        width, height = node.get("width", NATIVE), node.get("height", NATIVE)
        if node.get("fit") == "cover" and width != height:
            return None
        named = node.get("class")
        refs = named if isinstance(named, list) else [named] if named else []
        if any(not isinstance(r, str) for r in refs):
            return None
        worn = [c for r in refs for c in ([r] if "{" not in r else quoted_names(r)) if c]
        known = _PAINT | _BACK | {"opacity"}
        if not any("{" in r for r in refs):
            known |= {"width", "height"}  # `sized` has read those
        if any(not (self.classes.get(c) or {}).keys() <= known for c in worn):
            return None  # a class that animates the picture, or sizes it by a value
        if refs and not any(c in self.classes for c in worn):
            return None  # a component's own class: what it paints is not read here
        if any("width" in w or "height" in w for w in (node.get("when") or {}).values() if isinstance(w, dict)):
            return None
        fill = node.get("tint", style.get("tint"))
        if fill is None and not any("tint" in (self.classes.get(c) or {}) for c in worn):
            fill = "fg"
        if any(not isinstance(v, list) for v in (style.get("while", []), node.get("while", []))):
            return None
        moves = []
        for entry in [*_entries(style.get("while")), *_entries(node.get("while"))]:
            state = entry.get("state")
            if "opacity" in entry:
                return None
            if "scale" in entry:
                moves.append({k: x for k, x in entry.items() if k not in ("tint", "rotate")})
            if state == "checked":
                state = node.get("checked")
            if "tint" in entry:
                if not isinstance(state, (str, int, dict)) or state in ("pressed", "focused", "disabled", "dragging"):
                    return None  # an outline's colour follows values, not a finger
                if fill is None:
                    return None
                fill = f"{{{_condition(state)} ? {_operand(entry['tint'])} : {_operand(fill)}}}"
        if len(str(fill)) > WRITTEN_MOST:
            return None
        out: dict[str, Any] = {"type": "shapes", **{k: x for k, x in node.items() if k in _PLACE | _BACK}}
        backed = any(_BACK & (self.classes.get(c) or {}).keys() for c in worn)
        if backed:
            out["class"] = named
        out |= {"width": width, "height": height}
        if moves:
            out["style"] = {"while": moves}
        if placed := {k: x for k, x in style.items() if k in _PLACE | _BACK}:
            out["style"] = {**placed, **out.get("style", {})}
        box: dict[str, Any] = {}
        if width != height and node.get("fit") != "fill":  # as an image is contained
            w, h = _side(width, self.dpi), _side(height, self.dpi)
            if w is not None and h is not None:
                box = dict.fromkeys(("width", "height"), int(min(w, h)))
            else:
                out["binding"] = {"side": "{min(w, h)}"}
                box = dict.fromkeys(("width", "height"), "{side}")
        paint: dict[str, Any] = {} if fill is None else {"fill-color": fill}
        for own in (node, style):
            if "opacity" in own:
                paint["opacity"] = own["opacity"]
        if "opacity" in paint and (backed or _BACK & (node.keys() | style.keys())):
            out["style"] = {**out.get("style", {}), "opacity": paint["opacity"]}  # the background's: no path has it so
        dims = any("opacity" in (self.classes.get(c) or {}) for c in worn)
        look: dict[str, Any] = {"class": named} if worn and (fill is None or dims) else {}
        if look and not box and any({"width", "height"} & (self.classes.get(c) or {}).keys() for c in worn):
            box = {"width": width, "height": height}  # the image's own size, not its class's
        picked = (
            as_classes(fill[1:-1], self.colours, self.classes) if isinstance(fill, str) and fill[:1] == "{" else None
        )
        if picked:
            del paint["fill-color"]
            look = {"class": [*(refs if look else []), "{" + picked + "}"]}
        if fill is None:
            for c in worn:
                if "tint" in self.classes[c]:
                    self.classes[c] = {**self.classes[c], "fill-color": self.classes[c]["tint"]}
        out["children"] = [
            {"type": "path", **box, "view": VIEW, **look, **({"style": paint} if paint else {}), **p} for p in paths
        ]
        return out


def _condition(state: Any) -> str:
    if isinstance(state, dict):
        return str(state["param"])
    text = str(state)
    inner = text[1:-1] if text[:1] == "{" and text[-1:] == "}" else text
    return inner if NAME.fullmatch(inner) else f"({inner})"


def _entries(v: Any) -> list[dict[str, Any]]:
    return [e for e in v if isinstance(e, dict)] if isinstance(v, list) else []


def _icon_param(root: Any) -> tuple[str, dict[str, Any]] | None:
    """The one parameter a component draws as its icon and as nothing else, and the image that does."""
    images: list[dict[str, Any]] = []
    reads: list[str] = []

    def look(v: Any) -> None:
        if isinstance(v, dict):
            if v.get("type") == "image" and isinstance(v.get("src"), dict) and "param" in v["src"]:
                images.append(v)
            if len(v) == 1 and isinstance(v.get("param"), str):
                reads.append(v["param"])
            for x in v.values():
                look(x)
        elif isinstance(v, list):
            for x in v:
                look(x)

    look(root)
    if len(images) != 1 or reads.count(images[0]["src"]["param"]) != 1:
        return None
    return images[0]["src"]["param"], images[0]


def _swap(v: Any, old: dict[str, Any], new: dict[str, Any]) -> Any:
    if v is old:
        return new
    if isinstance(v, dict):
        return {k: _swap(x, old, new) for k, x in v.items()}
    return [_swap(x, old, new) for x in v] if isinstance(v, list) else v


def names_sent(bindings: Mapping[str, Any]) -> dict[str, set[str]]:
    """The names each state key can be sent, where its binding maps HA's values to them (a weather tile's sky)."""
    out = {}
    for key, b in bindings.items():
        values = (
            [*b["map"].values(), b.get("default")] if isinstance(b, dict) and isinstance(b.get("map"), dict) else []
        )
        names = {m[1] for v in values if isinstance(v, str) and (m := NAMED.fullmatch(v))}
        if names:
            out[key] = names
    return out


def draw(
    doc: dict[str, Any],
    outlines: Mapping[str, str],
    dpi: int,
    many: bool,
    near: Mapping[str, str] | None = None,
    bindings: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """`doc` with its icons as the panel draws them best. `outlines` by name; `many`, a panel of over 100 widgets;
    `near`, the built-in to draw for a name that gets no outline; `bindings`, those of the document's state keys."""
    keys = names_sent(bindings or {})
    if not keys and "mdi:" not in json.dumps(doc):
        return doc
    if any(not isinstance(c, dict) or "root" not in c for c in (doc.get("components") or {}).values()):
        return doc  # the panel refuses it: the checker's to say
    work = _Pass(doc, outlines, dpi, HEAP_MOST[many], near or {}, keys)
    out = {k: work.walk(v) if k in ("root", "layers") else v for k, v in doc.items()}
    if work.comps:
        own = {}
        for n, c in work.comps.items():
            work.times = _count([out.get("root"), out.get("layers")], [n, work.twins[n]])
            outer, inner = work.classes, c.get("classes") or {}
            work.classes = {**outer, **inner}
            own[n] = {**c, "root": work.walk(c["root"])}
            for k, x in work.classes.items():
                (inner if k in inner else outer)[k] = x
            work.classes = outer
        used = _types([out.get("root"), out.get("layers"), [c["root"] for c in own.values()]])
        out["components"] = {n: c for n, c in own.items() if n not in work.made or n in used}
        out["components"] |= {work.twins[n]: c for n, c in work.made.items()}
    text = json.dumps([out.get("root"), out.get("layers"), out.get("components")]) if work.colours else ""
    if used := {n: {"fill-color": c} for n, c in work.colours.items() if f"'{n}'" in text}:
        out["classes"] = {**work.classes, **used}
    return out


def _count(v: Any, kinds: list[str]) -> int:
    """How often one of `kinds` is placed in `v`, a repeat's rows each."""
    if isinstance(v, dict):
        own = sum(_count(x, kinds) for x in v.values())
        rows = v.get("count") if v.get("type") == "repeat" else 1
        return own * (rows if isinstance(rows, int) else 1) + (v.get("type") in kinds)
    return sum(_count(x, kinds) for x in v) if isinstance(v, list) else 0


def _types(v: Any) -> set[str]:
    if isinstance(v, dict):
        own = {v["type"]} if isinstance(v.get("type"), str) else set()
        return own.union(*(_types(x) for x in v.values()))
    return set().union(*(_types(x) for x in v)) if isinstance(v, list) else set()
