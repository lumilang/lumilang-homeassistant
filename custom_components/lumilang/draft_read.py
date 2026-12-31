"""An AI's answer read as it was meant: slips with exactly one meaning are put right, what cannot be put right is named
with its reason, so that the one second try mends the real fault.  @req HA-270"""

from __future__ import annotations

from collections.abc import Callable, Iterator
import json
import math
import re
from typing import Any

from .spec import DRAWN_GAP, _length, _moments, _shown, drawn_size
from .values import texts_named

PLACES = 3  # in an answer where closing braces too many are dropped
GOES_ON = re.compile(r'[\s}]*(?=,\s*"(inputs|controls|state|note|title|size)"\s*:)')
OWN_NAMES = ("total", "i", "w", "h", "use")  # the language reads these itself: as a key they show another value
WORD = re.compile(r"'(?:\\.|[^'\\])*'|[A-Za-z_][\w.]*")
BRACES = re.compile(r"\{[^{}]*\}")
ICON_CHOICE = re.compile(r"mdi:(\{[^{}]*\})")
ICON_TEXT = re.compile(r"[=!<>]=?\s*'[^']*'|'[^']*'(?=\s*[=!<>])|'([a-z0-9-]+)'")
QUOTED = re.compile(r"'(?:\\.|[^'\\])*'")
ICON_PICKED = re.compile(r"[=!<>]=?\s*'[^']*'|'[^']*'(?=\s*[=!<>])|'mdi:([^']*)'")
NAME_HELD = re.compile(r"[?:]\s*[A-Za-z_][\w.]*\s*[:)}]")
PIXELS = re.compile(r"\s*(\d{1,4})(\.\d+)?\s*(px)?\s*")
SIZE_MOST = 9999
SIZES = ("width", "height", "gap", "padding", "margin", "border-radius", "border-width")  # px, written as a number
PERCENT = re.compile(r"-?\d+(\.\d+)?\s*%")
SHARE = re.compile(r"(\d+(?:\.\d+)?)%")
VALUE_BYTES, VALUE_KEYS, VALUE_TEXTS = 255, 8, 12  # what the panel reads of one value (its VALUE_LIMITS)


def object_at(text: str, at: int) -> tuple[Any, int]:
    """The JSON value that starts at `at` and where it ends; ValueError where there is none. An object that ends while
    another of the answer's keys follows had one closing brace too many: it is dropped, and the rest is read with it."""
    decoder = json.JSONDecoder()
    found, end = decoder.raw_decode(text, at)
    for _ in range(PLACES):
        if not isinstance(found, dict) or not (more := GOES_ON.match(text, end)):
            break
        longer = text[: end - 1] + text[more.end() :]
        try:
            found, end = decoder.raw_decode(longer, at)
        except ValueError:
            if "inputs" in found:  # words after a whole answer
                break
            raise
        text = longer
    return found, end


def _dicts(node: Any, drawn: bool = False) -> Iterator[tuple[dict[str, Any], bool]]:
    """Each object of a drawing, and whether it stands in a `shapes` group."""
    if isinstance(node, dict):
        yield node, drawn
        for value in node.values():
            yield from _dicts(value, drawn or node.get("type") == "shapes")
    elif isinstance(node, list):
        for value in node:
            yield from _dicts(value, drawn)


# --- names the language keeps for itself -------------------------------------------------------------------------


def _renamed(node: Any, name: str, fresh: str, counted: bool = False) -> Any:
    """`node` where the key `name` is read as `fresh`. Inside a `repeat`, `total` and `i` are that repeat's own, and
    `w` and `h` a group's inside `shapes`: there they stay."""
    if isinstance(node, list):
        return [_renamed(v, name, fresh, counted) for v in node]
    if isinstance(node, dict):
        own = ("i", "total") if node.get("type") == "repeat" else ("w", "h") if node.get("type") == "shapes" else ()
        out = {}
        for k, v in node.items():
            inside = counted or (k == "children" and name in own)
            if k == "$" and v == name:
                out[k] = fresh
            elif k == "set" and isinstance(v, dict):
                out[k] = {fresh if n == name else n: _renamed(x, name, fresh, counted) for n, x in v.items()}
            else:
                out[k] = _renamed(v, name, fresh, inside)
        return out
    if isinstance(node, str) and not counted and "{" in node:
        word = lambda m: fresh if m[0] == name else m[0]  # noqa: E731
        return BRACES.sub(lambda m: WORD.sub(word, m[0]), node)
    return node


def own_names(answer: dict[str, Any]) -> dict[str, Any]:
    for name in OWN_NAMES:
        held = [w for w in ("inputs", "state") if isinstance(answer.get(w), dict) and name in answer[w]]
        if not held:
            continue
        taken = {n for w in ("inputs", "state") if isinstance(answer.get(w), dict) for n in answer[w]}
        fresh = next(n for n in (f"{name}_{end}" for end in ("value", "now", *range(2, 99))) if n not in taken)
        answer = {**answer, "root": _renamed(answer.get("root"), name, fresh)}
        for w in held:
            answer[w] = {fresh if n == name else n: v for n, v in answer[w].items()}
    return answer


# --- a state and its word, an icon's name ------------------------------------------------------------------------


def _strings(node: Any, change: Callable[[str], str]) -> Any:
    """`node` with each text in it that holds a value as `change` gives it."""
    if isinstance(node, dict):
        return {k: _strings(v, change) for k, v in node.items()}
    if isinstance(node, list):
        return [_strings(v, change) for v in node]
    return change(node) if isinstance(node, str) and "{" in node else node


Said = Callable[[str, str], str]  # an entity and a plain state of it: the word Home Assistant shows for that


def _taken(answer: dict[str, Any]) -> set[str]:
    return {n for w in ("inputs", "state") if isinstance(answer.get(w), dict) for n in answer[w]}


def plain_states(answer: dict[str, Any], said: Said | None) -> dict[str, Any]:
    """A state's word ("Playing") compared with the plain state ('playing') is never equal: the plain state is read
    there, by the input itself where its word is never shown, else by one more. A text that is no state of the entity
    stays: it may be the word itself. So does a value that would read more keys than the panel does."""
    inputs = answer.get("inputs")
    if said is None or not isinstance(inputs, dict):
        return answer
    for name, read in list(inputs.items()):
        if not _word_of(read):
            continue
        entity, key = read["entity"], re.escape(name)
        fresh = next(n for n in (f"{name[:26]}_{end}" for end in ("plain", *range(2, 99))) if n not in _taken(answer))
        held = re.compile(
            rf"(?P<a>(?<![\w.]){key})(?=\s*[=!]=\s*'(?P<b>[a-z][a-z0-9_]*)')"
            rf"|(?P<c>'(?P<d>[a-z][a-z0-9_]*)'\s*[=!]=\s*){key}(?![\w.])|'(?:\\.|[^'\\])*'"
        )

        def swap(m: re.Match[str], entity: str = entity, fresh: str = fresh) -> str:
            plain = m["b"] or m["d"]
            return (m["c"] or "") + fresh if plain and said(entity, plain) != plain else m[0]

        def value(text: str, held: re.Pattern[str] = held, swap: Callable[..., str] = swap) -> str:
            made = BRACES.sub(lambda m: held.sub(swap, m[0]), text)
            return text if texts_named(made)[0] > VALUE_KEYS or len(made.encode()) > VALUE_BYTES else made

        root = _strings(answer.get("root"), value)
        if root == answer.get("root"):
            continue
        plain = {k: v for k, v in read.items() if k != "attribute"}
        if name in reads(root):
            answer = {**answer, "root": root, "inputs": {**answer["inputs"], fresh: plain}}
        else:
            answer = {**answer, "root": _renamed(root, fresh, name), "inputs": {**answer["inputs"], name: plain}}
    return answer


def reads(node: Any) -> set[str]:
    """The names a drawing reads: in the braces of its values, and bound with `$`."""
    if isinstance(node, dict):
        bound = {node["$"]} if isinstance(node.get("$"), str) else set()
        return bound.union(*(reads(v) for v in node.values()))
    if isinstance(node, list):
        return set().union(*(reads(v) for v in node))
    if not isinstance(node, str):
        return set()
    return {w for part in BRACES.findall(node) for w in WORD.findall(part) if w[0] != "'"}


def _word_of(read: Any) -> bool:
    return isinstance(read, dict) and read.get("attribute") == "state_words" and isinstance(read.get("entity"), str)


def _icon_named(text: str) -> str:
    """`mdi:{on ? 'play' : 'pause'}` as the choice of whole names it means; a text compared with stays."""
    if not (m := ICON_CHOICE.fullmatch(text)):
        return text
    named = ICON_TEXT.sub(lambda t: f"'mdi:{t[1]}'" if t[1] else t[0], m[1])
    held = NAME_HELD.search(QUOTED.sub("", named))  # a name a value holds: nothing here says which
    return text if held or named == m[1] else named


def icons_named(root: Any) -> Any:
    """A drawing with each icon chosen after its prefix as the choice of whole names it means."""
    return _strings(root, _icon_named)


def there_are(src: str, known: Callable[[str], bool]) -> str | None:
    """A picture chosen between icons, the names that do not exist as none (''); None where no other is left."""
    names = [m[1] for m in ICON_PICKED.finditer(src) if m[1] is not None]
    if all(map(known, names)):
        return src
    if not any(map(known, names)) and not NAME_HELD.search(QUOTED.sub("", src)):
        return None
    return ICON_PICKED.sub(lambda m: "''" if m[1] is not None and not known(m[1]) else m[0], src)


# --- places ------------------------------------------------------------------------------------------------------


def _side(node: dict[str, Any], key: str, room: float | None) -> float | None:
    """How much of its box a node takes along one side, in percent; None where that is not written."""
    size = node.get(key)
    if isinstance(size, (int, float)) and not isinstance(size, bool) and room:
        return size / room * 100
    if isinstance(size, str) and (share := SHARE.fullmatch(size)):
        return min(float(share[1]), SIZE_MOST)
    return 100.0 if size == "fill" else None


def _percent(value: Any) -> Any:
    """A place is a percent already: `"20.7%"` is 20.7."""
    return float(value.rstrip("% ")) if isinstance(value, str) and PERCENT.fullmatch(value.strip()) else value


def _anchored(node: dict[str, Any], room: tuple[float | None, float | None]) -> dict[str, Any] | str:
    """A node outside a `shapes` group with an `anchor`, which only a drawn shape has: the place its centre comes to
    when it stands as the anchor says; a text that starts or ends there gets the room up to the edge. A sentence where
    its size is not written, so where it stands cannot be reckoned."""
    out = {k: v for k, v in node.items() if k != "anchor"}
    anchor, at = node["anchor"], node.get("at")
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
    pair = lambda v: isinstance(v, list) and len(v) == 2 and all(map(number, v))  # noqa: E731
    if not pair(anchor) or not pair(at):
        return out
    place = list(at)
    for k, side in enumerate(("width", "height")):
        if anchor[k] == 50:
            continue
        takes = _side(node, side, room[k])
        if takes is None and node.get("type") == "label" and k == 1:
            continue  # half a line's height: not worth a second try
        if takes is None and number(node.get(side)):
            continue  # its size is written and its box's is not: nothing to ask for, it stays where `at` says
        if takes is None and node.get("type") == "label" and anchor[k] in (0, 100):
            free = max(1.0, 98 - at[k] if anchor[k] == 0 else at[k] - 2)
            out |= {"width": f"{round(free, 2):g}%", "text-align": "start" if anchor[k] == 0 else "end"}
            takes = free
        if takes is None:
            return (
                f"a {node.get('type')} at {at} has an `anchor`, which only a child of `shapes` has: write `at` as its "
                f"centre, or give it a `{side}`"
            )
        place[k] = round(at[k] + (50 - anchor[k]) / 100 * takes, 2)
    return out | {"at": place}


def pixels(size: Any) -> Any:
    """A size as the whole px the panel takes: "150" is 150 (as a text it drew nothing, and the page was blank), 6.5 is
    7, never a pixel short, and a hair's line is a line. Any other size as it is."""
    if isinstance(size, str) and (px := PIXELS.fullmatch(size)):
        size = float(px[1] + (px[2] or ""))
    if isinstance(size, (int, float)) and not abs(size) < SIZE_MOST:
        return 0 if size != size or size < 0 else SIZE_MOST  # no glass has it, and reckoning with it is no number
    return max(int(size + 0.5), int(size > 0)) if isinstance(size, float) and size >= 0 else size


def sized(node: dict[str, Any]) -> dict[str, Any]:
    return node | {k: pixels(node[k]) for k in SIZES if k in node}


Room = tuple[float | None, float | None]


def _px(value: Any, dpi: int) -> float | None:
    """A written length in px, no larger than any glass."""
    size = _length(pixels(value), dpi)
    return None if size is None or size != size else min(max(size, 0.0), SIZE_MOST)


def _given(node: dict[str, Any]) -> dict[str, Any]:
    return {**(node["style"] if isinstance(node.get("style"), dict) else {}), **node}


def _margins(node: dict[str, Any], key: str, dpi: int) -> float:
    """The px a node keeps free on both its sides, outside its `width` or its `height`."""
    given = _given(node)
    whole = given.get("margin", 0)
    ends = ("left", "right") if key == "width" else ("top", "bottom")
    return sum(_px(given.get(f"margin-{e}", whole), dpi) or 0.0 for e in ends)


def _most(node: dict[str, Any], key: str, size: float, dpi: int) -> float:
    most = _px(_given(node).get(f"max-{key}"), dpi)
    return size if most is None else min(size, most)


def _as_drawn(node: Any, dpi: int) -> Any:
    """What stands beside a ring with the heights the integration gives it: a slider is a touch high on a panel, and a
    ring no share is known of has its own size."""
    if isinstance(node, list):
        return [_as_drawn(v, dpi) for v in node]
    if not isinstance(node, dict):
        return node
    if node.get("type") == "slider":
        return {**node, "height": math.ceil(6.5 * dpi / 25.4 - 1e-6)}
    if node.get("type") == "arc" and _px(node.get("height", node.get("width")), dpi) is None:
        return {**node, "height": 120}
    node = sized(node)
    return {**node, "children": _as_drawn(node["children"], dpi)} if isinstance(node.get("children"), list) else node


def _round(node: dict[str, Any], room: Room, dpi: int) -> dict[str, Any]:
    """A ring as the px of the square that fits its room: the panel draws one in the corner of a box that is not
    square, and cuts one that is larger. As it is where its room is not known, and where it is written and fits."""
    if room[0] is None or room[1] is None:
        return node
    left = [
        _most(node, k, max(0.0, r - _margins(node, k, dpi)), dpi) for k, r in (("width", room[0]), ("height", room[1]))
    ]
    if (size := _px(node.get("width"), dpi)) is not None:
        most = int(min(left))
        return node if size <= most else {**node, "width": most, "height": most}
    if (wide := _side(node, "width", room[0])) is None:
        return node
    high = _px(node.get("height"), dpi)
    if high is None:
        part = _side(node, "height", room[1])
        high = room[1] if part is None else part * room[1] / 100
    side = int(min(wide * room[0] / 100, high, *left))
    return {**node, "width": side, "height": side}


def _shares(
    kids: list[dict[str, Any]], key: str, whole: float, gap: float, dpi: int, known: dict[int, float | None]
) -> tuple[float | None, bool]:
    """Along a row (`width`) or a column (`height`) of `whole` px: what each child that fills it has,
    None where a width is only known once it is drawn; and whether what is written fits. A ring in a column without a
    height is as high as it is wide, up to what is left. A text's height is what the page's own check takes for it.
    `known`: what each child takes, reckoned once for all the moments it shows in."""
    fill: list[float | None] = []  # the most each takes, where that is written
    left = whole - gap * (len(kids) - 1)
    for kid in kids:
        ring = kid.get("type") == "arc" and key == "height" and key not in kid
        if kid.get(key) == "fill" or ring:
            fill.append(_px(kid.get("width"), dpi) if ring else None)
            left -= 0 if kid.get("type") == "arc" else _margins(kid, key, dpi)  # a ring takes its own off
            continue
        if id(kid) not in known:
            as_drawn = _as_drawn(kid, dpi)
            takes = _px(as_drawn.get(key), dpi)
            if takes is None and (part := _side(as_drawn, key, whole)) is not None:
                takes = part * whole / 100
            if takes is None and key == "height":
                takes = drawn_size(as_drawn, dpi)[1]
            known[id(kid)] = None if takes is None else takes + _margins(as_drawn, key, dpi)
        if (takes := known[id(kid)]) is None:
            return None, True
        left -= takes
    while fill and (small := [f for f in fill if f is not None and f <= left / len(fill)]):
        left -= sum(small)
        fill = [f for f in fill if f is None or f not in small]
    return (max(0.0, left) / len(fill) if fill else None), left >= 0


def _shares_shown(
    flow: list[dict[str, Any]], key: str, whole: float, gap: float, dpi: int
) -> list[tuple[float | None, bool]]:
    """`_shares` of each child beside what shows with it: the pages of a drawing take no room from each other. Of the
    moments one key makes the tightest counts, and of several keys the one that says most.  @req HA-171"""
    order = lambda one: (one[1], -1.0 if one[0] is None else one[0])  # noqa: E731
    known: dict[int, float | None] = {}
    out = [_shares(flow, key, whole, gap, dpi, known)] * len(flow)
    for moments in _moments({"children": flow}, flow):
        shares = [({id(k) for k in some}, _shares(some, key, whole, gap, dpi, known)) for some in moments]
        for n, kid in enumerate(flow):
            if mine := [has for ids, has in shares if id(kid) in ids]:
                out[n] = max(out[n], min(mine, key=order), key=order)
    return out


def _rooms(node: dict[str, Any], inner: Room, dpi: int) -> Iterator[tuple[Any, Room]]:
    """Each child and the px it has: what edge and border leave, and along a row or a column what the others leave.
    None where that is only known once it is drawn, or they do not fit."""
    given = _given(node)
    pad, line = (_px(given.get(k, 0), dpi) for k in ("padding", "border-width"))
    gap = _px(given.get("gap", DRAWN_GAP), dpi)
    room = [None if r is None or pad is None or line is None else max(0.0, r - 2 * (pad + line)) for r in inner]
    along = {"row": 0, "col": 1}.get(str(node.get("type")))
    key, shares = "height" if along else "width", iter(())
    if along is not None and (whole := room[along]) is not None and gap is not None:
        flow = [sized(k) for k in node["children"] if isinstance(k, dict) and "at" not in k]
        shares = iter(_shares_shown(flow, key, whole, gap, dpi))
    for kid in node["children"]:
        own = list(room)
        if along is not None and isinstance(kid, dict) and "at" not in kid:
            share, fits = next(shares, (None, True))
            ring = kid.get("type") == "arc" and along == 1 and key not in kid
            mine = _px(kid.get("width"), dpi) if ring else None
            if kid.get(key) == "fill" or ring:  # a ring smaller than its share has what it takes
                own[along] = mine if mine is not None and share is None and fits else share
            elif not fits:
                own[along] = None
        yield kid, (own[0], own[1])


def _within(node: dict[str, Any], room: Room, dpi: int) -> Room:
    """The px of a node itself in its room: what fills it ends at its own margin."""

    def one(key: str, r: float | None) -> float | None:
        if r is None or (part := _side(node, key, r)) is None:
            return None
        most = r - (_margins(node, key, dpi) if node.get(key) == "fill" else 0)
        return _most(node, key, max(0.0, min(r * part / 100, most) if node.get(key) == "fill" else r * part / 100), dpi)

    return one("width", room[0]), one("height", room[1])


# A part with one of these has a place of its own in a box, or shows at its own time.
OWN_PLACE = frozenset({"at", "anchor", "hidden", "margin", "margin-top", "margin-bottom"})


def _reads(node: Any) -> bool:
    """Whether a part holds text."""
    return any(kid.get("type") in ("label", "button") and kid.get("text") for kid, _ in _dicts(node))


def _apart(node: dict[str, Any], dpi: int) -> dict[str, Any]:
    """A box whose texts have no place, so that they lie on each other, with them under each other. What is a layer
    stays one: a part with a place or a time of its own, one as high as the box, a picture or a ring under a text."""
    kids = node["children"]
    heap = [
        k for k in kids
        if isinstance(k, dict)
        and not OWN_PLACE & _given(k).keys()
        and not (k.get("type") == "label" and "align" in k)  # in a row or a col it lines up what is inside
        and k.get("height", "hug") not in ("fill", "100%")
        and _reads(k)
    ]  # fmt: skip
    if len(heap) < 2 or any(k == heap[0] for k in heap[1:]):  # the same text twice is a shadow
        return node
    if len(heap) == len(kids):
        col = {**node, "type": "col"}
        own = _px(node.get("height"), dpi)
        if own is not None and drawn_size({**col, "height": "hug"}, dpi)[1] > own:
            col["height"] = "hug"  # it was as high as one of them
        return col
    under = {"type": "col", "width": "fill" if any(k.get("width") == "fill" for k in heap) else "hug", "height": "hug"}
    under |= {"gap": node.get("gap", 4), "children": heap}
    if "align" in node:
        under["align"] = node["align"]
    out: list[Any] = []
    for kid in kids:
        if not any(kid is k for k in heap):
            out.append(kid)
        elif kid is heap[0]:
            out.append(under)
    return {**node, "children": out}


def _apart_within(node: Any, room: float | None, dpi: int) -> Any:
    """A box placed in one `room` px high, with its texts under each other: where that made it stick out at the top or
    the bottom, it is moved in, for its last line would be cut."""
    if not (isinstance(node, dict) and node.get("type") == "box" and isinstance(node.get("children"), list)):
        return node
    made, at = _apart(node, dpi), node.get("at")
    if made is node or not room or not (isinstance(at, list) and len(at) == 2):
        return made
    y, half = _percent(at[1]), min(50.0, drawn_size(made, dpi)[1] / room * 50)
    if isinstance(y, bool) or not isinstance(y, (int, float)) or half <= y <= 100 - half:
        return made
    return {**made, "at": [at[0], round(min(max(y, half), 100 - half), 1)]}


PICTURE_LEAST, PICTURE_SHARE = 100, 0.6  # px, and the share of its height a picture keeps when it makes room


def _fills(node: Any, high: float, dpi: int) -> bool:
    """Whether a part is a picture as high as the box it stands in."""
    return (
        isinstance(node, dict)
        and node.get("type") == "image"
        and (node.get("height") in ("fill", "100%") or _px(node.get("height"), dpi) == high)
    )


def smaller_picture(root: Any, over: float, dpi: int) -> Any | None:
    """`root` with its highest picture `over` px less high, None where that would leave too little of it."""
    best: tuple[float, dict[str, Any]] | None = None
    for node, drawn in _dicts(root):
        kids = node.get("children")
        if drawn or not (high := _px(node.get("height"), dpi)):
            continue
        if node.get("type") == "image":
            if str(node.get("src", "")).startswith("mdi:"):
                continue
        elif not (
            node.get("type") == "box"
            and isinstance(kids, list)
            and any(_fills(k, high, dpi) for k in kids)
            and all(_fills(k, high, dpi) or drawn_size(k, dpi)[1] <= high - over for k in _shown(node))
        ):
            continue  # neither a picture nor a box that one fills
        if high - over >= max(PICTURE_LEAST, high * PICTURE_SHARE) and (best is None or high > best[0]):
            best = high, node
    if best is None:
        return None
    high, picture = best

    def less(node: Any) -> Any:
        if node is picture:
            size = {"height": math.floor(high - over)}
            kids = node.get("children")
            if not isinstance(kids, list):
                return {**node, **size}
            inner = [{**k, **size} if _fills(k, high, dpi) and k["height"] not in ("fill", "100%") else k for k in kids]
            return {**node, **size, "children": inner}
        if isinstance(node, list):
            return [less(v) for v in node]
        return {k: less(v) for k, v in node.items()} if isinstance(node, dict) else node

    return less(root)


def _placed(node: Any, room: Room, near: Room, drawn: bool, faults: list[str], dpi: int) -> Any:
    """`room`: the px a node has, where they are certain, which is what a ring's size takes; `near`: about how many,
    without its neighbours, which is enough for the place an `anchor` means."""
    if not isinstance(node, dict):
        return node
    if isinstance(at := node.get("at"), list):
        node = {**node, "at": [_percent(v) for v in at]}
    node = sized(node)
    if node.get("type") == "arc":
        node = _round(node, room, dpi)
    if node.get("type") == "bar" and "bind" in node:  # nothing is set on a bar: it shows a value, and drew empty
        node = {"value": node["bind"], **{k: v for k, v in node.items() if k != "bind"}}
    if "anchor" in node and "type" in node and not drawn:
        made = _anchored(node, near)
        if isinstance(made, str):
            faults.append(made)
        else:
            node = made
    if not isinstance(node.get("children"), list):
        return node
    if node.get("type") == "box" and not drawn:
        node = _apart(node, dpi)
    inside, about = drawn or node.get("type") == "shapes", _within(node, near, dpi)
    if node.get("type") == "box" and not drawn:
        node = {**node, "children": [_apart_within(k, about[1], dpi) for k in node["children"]]}
    kids = [_placed(k, own, about, inside, faults, dpi) for k, own in _rooms(node, _within(node, room, dpi), dpi)]
    return {**node, "children": kids}


def put_right(
    answer: dict[str, Any], room: dict[str, Any] | None = None, said: Said | None = None
) -> tuple[dict[str, Any], list[str]]:
    """`answer` with what has one meaning put right, and what has not, said. `room`: what a page has of its glass;
    `said`: Home Assistant's word for a state."""
    faults: list[str] = []
    answer = plain_states(own_names(answer), said)
    answer = {**answer, "root": icons_named(answer.get("root"))}
    if isinstance(root := answer.get("root"), dict):
        size, dpi = ((room["w"], room["h"]), room["dpi"]) if room else ((None, None), 160)
        root = {**root, "width": "fill", "height": "fill"}
        answer = {**answer, "root": _placed(root, size, size, False, faults, dpi)}
    return answer, faults


# --- what the panel reads of one value ----------------------------------------------------------------------------


def too_long(root: Any) -> list[str]:
    """Each value past what the panel reads of one: it would show the expression itself, or nothing."""
    out: list[str] = []
    for node, _drawn in _dicts(root):
        for key, value in node.items():
            if not isinstance(value, str) or "{" not in value:
                continue
            keys, texts = texts_named(value)
            why = (
                f"names {texts} texts and keys, and the panel reads {VALUE_TEXTS}: use `state_words`, which is the "
                "state as a word, or keep the few choices that matter here"
                if texts > VALUE_TEXTS
                else f"reads {keys} keys, and the panel reads {VALUE_KEYS}: split it over two labels"
                if keys > VALUE_KEYS
                else f"is {len(value.encode())} bytes long, and the panel reads {VALUE_BYTES}: shorten it"
                if len(value.encode()) > VALUE_BYTES
                else None
            )
            if why:
                out.append(f"`{key}` {value[:60]!r} {why}")
    return out[:6]
