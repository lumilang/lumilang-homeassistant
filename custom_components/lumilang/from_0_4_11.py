"""MIGRATION(from 0.4.11, remove after 2027-07-01): what 0.4.11 and earlier saved, taken to today's form.

It is read once: designs and their versions when Home Assistant starts (designs.py), a panel's own screen when the panel
does (panel.py). Only a spec somebody writes by hand may say an old layout at any time (spec.py).

To remove it: delete this file, tests/test_from_0_4_11.py, tests/e2e/test_upgrade_designs.py with its line in
split.json, tests/fixtures/designs_v*.json with their lines in tests/test_leftovers.py, and every line that holds the
mark above; set designs.READS_OLDER to the last release that had this file. A design in an older format is then
recognised by its number, and its screen says which release to update to first."""  # @req HA-311

from __future__ import annotations

from functools import partial
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .display import BOARDS, from_dict
from .legacy import COMPARE, FORMS, KEPT, WRITE_BACK, old as is_old
from .lumilang import state_keys
from .values import decimals, literal, quote
from .versions import Kept, Versions, VersionsDamaged

TO = 5  # the format (designs.FORMAT) it takes a design to
# What a spec said of how its tiles were laid out before every design was one document; `flow` says that it is.
LAYOUTS = ("grid", "scroll", "carousel", "focus", "hero", "list", "split", "sections", "bedside", "flow")
ALIKE = ("grid", "flow", "hero", "split")  # whose tiles stand as they stood
FORM_OF = {"hero": "wide", "split": "tall", "list": "list", "focus": "one", "carousel": "one"}  # a page's `form` now
BEDSIDE = {"tile": "clock", "size": "2x2"}
NAME = re.compile(r"[A-Za-z_./][A-Za-z0-9_.]*")
NAME_MAX = 63
TEMPLATE_PARTS = 8


def design(kept: dict[str, Any]) -> None:
    """A design or one of its versions, in place."""
    spec = kept["spec"]
    for page in spec.get("pages") or [spec]:
        for tile in page.get("tiles") or []:
            if isinstance(tile, dict) and tile.get("tile") == "lumilang" and isinstance(tile.get("node"), dict):
                tile["node"] = lower(tile["node"])
    kinds = {page.get("layout") or spec.get("layout", "grid") for page in spec.get("pages") or [spec]}
    made = kept.get("board")
    board = from_dict(made) if isinstance(made, dict) else BOARDS.get(made or "")
    if kinds - {*ALIKE} or (board and board.shape == "round"):
        kept["looks_new"] = True  # until it is saved: the editor says that its tiles stand elsewhere now
    kept |= {"spec": one_form(_in_columns(spec)), "format": TO}


def _in_columns(spec: dict[str, Any]) -> dict[str, Any]:
    """A saved spec whose filled pages keep the columns their tiles stood in."""
    if "pages" not in spec or spec.get("layout") == "flow":
        return spec
    fill = lambda page: {"fill": "columns"} if page.get("fill") is True and len(page["tiles"]) > 1 else {}  # noqa: E731
    return {**spec, "pages": [{**page, **fill(page)} for page in spec["pages"]]}


def one_form(spec: dict[str, Any]) -> dict[str, Any]:
    """A spec from before every screen was one document: its tiles and pages stay, a bedside page gets the large clock
    that made it one, a design all in groups keeps their headings, a page its form, and a grid page its tiles' cells and
    whether it is filled. Any other comes back as it is."""
    were = spec.get("pages", [spec] if "tiles" in spec else [])
    if not {spec.get("layout", "grid"), *(page.get("layout", "flow") for page in were)} <= {*LAYOUTS}:
        return spec  # a word no release knew
    if "document" in spec or (spec.get("layout") == "flow" and not any("layout" in p for p in spec.get("pages", []))):
        return spec
    pages = []
    if were and all((page.get("layout") or spec.get("layout")) == "sections" for page in were):
        spec = {**spec, "grouped": True}
    for page in were:
        kind = page.get("layout") or spec.get("layout")
        tiles = [{"entity": t} if isinstance(t, str) else t for t in page.get("tiles") or []]
        if kind != "flow":  # a clock was as large as its words until then
            tiles = [{**t, "size": "2x1"} if t.get("tile") == "clock" and t.get("size") == "2x2" else t for t in tiles]
        if kind == "bedside":
            tiles = [{**t, "size": "1x1"} for t in tiles if t.get("tile") != "clock"]
            page, tiles = {**page, "keys": True}, [dict(BEDSIDE), *tiles]
        if kind == "focus" and len(tiles) == 1:  # one tile a screen: it fills it
            page, kind = {**page, "fill": True}, "grid"
        if kind in ("hero", "split") and tiles and "node" not in tiles[0]:  # the first was drawn in its largest size
            tiles = [{**tiles[0], "size": "2x2"}, *tiles[1:]]
        if kind in FORM_OF:
            page = {**page, "form": FORM_OF[kind]}
        gone = {"layout"} if kind in (None, "grid", "flow") else {"layout", "fill", "at"}
        tiles = [{k: v for k, v in t.items() if k not in gone} for t in tiles]
        pages.append({**{k: v for k, v in page.items() if k not in gone}, "tiles": tiles})
    if "pages" in spec or (pages and pages[0].keys() & {"fill", "keys", "form"}):  # only a page holds those
        own = ("title", "fill", "keys", "form", "tiles")
        now = {"pages": [{k: v for k, v in page.items() if k in own} for page in pages]}
        spec = {k: v for k, v in spec.items() if k != "tiles"}
    else:
        now = {"tiles": pages[0]["tiles"]} if pages else {}
    return {**spec, **now, "layout": "flow"}


async def async_take_over(hass: HomeAssistant, versions: Versions, designs: dict[str, Any]) -> None:
    """The versions of the one store all designs shared (up to 0.4.12), before those kept since; that store goes once
    every one is on the disk."""  # @req HA-304
    store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.design_history")
    if (history := await store.async_load()) is None:
        return

    def take(was: Kept, kept: Kept) -> None:
        have = {v["rev"] for v in kept["versions"]}
        more = [v for v in was["versions"] if v["rev"] not in have]
        for version in list(more):
            try:
                design(version)
            except Exception:  # a damaged one stays in the old store, and takes no other with it
                more.remove(version)
                whole.clear()
        before = 0 if kept.get("taken") else max(0, was["saves"] - len(was["versions"]))
        kept["taken"] = True  # those of the old store are in it
        kept["versions"] = sorted([*kept["versions"], *more], key=lambda v: v["rev"])
        kept["saves"] += before + len(more)

    done, whole = True, [True]
    for key, was in history.get("designs", {}).items():
        if key in designs:
            try:
                done &= await versions.async_change(key, partial(take, was))
                await versions.async_read(key)
            except VersionsDamaged:
                done = False
    if done and whole:
        await store.async_remove()


def panel_screen(stored: dict[str, Any]) -> dict[str, Any]:
    """What a panel's store says it shows, and the screen before an AI's."""
    from .files import templated  # these read specs, which read this module
    from .store_ports import missing_inputs

    out = {**stored}
    if out.get("before_ai"):
        out["before_ai"] = panel_screen(out["before_ai"])
    if out.get("spec"):
        return out | {"spec": one_form(_in_columns(out["spec"]))}
    if not out.get("document"):
        return out
    bindings, actions = out.get("bindings") or {}, out.get("actions") or {}
    if "studio_version" in out:  # a studio screen stored before its addresses were asked
        out.setdefault("pictures", [])
    if out.get("file") and "assistant" not in out:  # before its origin was: an assistant's as likely as the person's
        own = {k: b for k, b in bindings.items() if not templated(b)}
        out |= {"assistant": True, "stopped": bool(actions) or len(own) < len(bindings), "bindings": own, "actions": {}}
    if out.get("file") and "store" not in out:  # by 0.3.0, a store design's samples among its values: not told apart
        unbound = missing_inputs(out["document"], state_keys(out["document"]), out.get("bindings") or {})
        out["state"] = {**(out.get("state") or {}), **unbound}
    return out


def lower(doc: Any) -> Any:
    """`doc` with every old read form rewritten as a value string; what has none stays as written. The rules are
    display-fleet's tools/valuemigrate.py's, with a pick over a class list (a chain) added."""
    return _walk(doc, None, None, [])


class _Keep(Exception):
    """A form with no value string: it stays as written."""


def _operand(x: Any) -> str:
    if isinstance(x, bool):
        return "1" if x else "0"
    if isinstance(x, (int, float)):
        text = repr(x)
        return text[:-2] if text.endswith(".0") else text
    if isinstance(x, str):
        return quote(x)
    if is_old(x):
        return f"({_pick(x)})"
    if isinstance(x, list):
        return f"({_chain(x)})"
    if isinstance(x, dict) and list(x) == ["param"] and isinstance(x["param"], str):
        return x["param"]
    raise _Keep(f"an operand that is no number, text or pick: {x!r}")


def _source(old: dict[str, Any]) -> tuple[str, bool]:
    """The expression an old form reads (and whether it is a lone key): its key, or its expression."""
    form = "$" if "$" in old else "expr"
    text = old[form]
    if not isinstance(text, str) or not text.strip():
        raise _Keep(f"an empty or non-text {form}")
    if form == "$":
        if not NAME.fullmatch(text) or len(text) > NAME_MAX or text in ("i", "total"):
            raise _Keep(f"a $ key a value cannot name: {text!r}")
        return text, True
    if "{" in text or "'" in text:
        raise _Keep(f"an expression holding a brace or a quote: {text!r}")
    return re.sub(r"(?<![\w.])tick(?![\w.(])", "g.uptime", text), False


def _condition(old: dict[str, Any]) -> tuple[str, bool]:
    text, simple = _source(old)
    ops = [k for k in COMPARE if k in old]
    if len(ops) > 1:
        raise _Keep("two compares in one form")
    if not ops:
        return text, simple
    return f"{text if simple else f'({text})'} {COMPARE[ops[0]]} {_operand(old[ops[0]])}", False


def _pick(old: dict[str, Any]) -> str:
    text = _condition(old)[0]
    return f"{f'({text})' if '?' in text else text} ? {_operand(old.get('then', ''))} : {_operand(old.get('else', ''))}"


def _chain(entries: list[Any]) -> str:
    """Picks on one key, each for a value of its own, as one pick: a class list holds at most 8 entries."""
    keys = {(e.get("$"), e.get("eq")) for e in entries if is_old(e) and set(e) == {"$", "eq", "then"}}
    if len(keys) != len(entries) or len({k for k, _ in keys}) != 1:
        raise _Keep("a list of picks that are not one chain")
    out = "''"
    for e in reversed(entries):
        out = f"{_condition(e)[0]} ? {_operand(e['then'])} : {out if out == chr(39) * 2 else f'({out})'}"
    return out


def _text(old: dict[str, Any]) -> str:
    """The expression one old form is, between its braces: a pick, or a read (`step` as fixed, `digits` as pad)."""
    unknown = set(old) - set(FORMS) - set(COMPARE) - {"step", "digits", "then", "else"}
    if unknown:
        raise _Keep(f"options a value has no form for: {sorted(unknown)}")
    if "then" in old or "else" in old:
        return _pick(old)
    text = _condition(old)[0]
    if (shown := decimals(old["step"]) if "step" in old else None) is not None:
        text = f"fixed({text}, {shown})"
    if isinstance(old.get("digits"), int) and not isinstance(old["digits"], bool) and old["digits"] > 0:
        text = f"pad({text}, {old['digits']})"
    return text


def _template(parts: list[Any]) -> str:
    if not 1 <= len(parts) <= TEMPLATE_PARTS:
        raise _Keep(f"a text list of {len(parts)} parts")
    out = ""
    for p in parts:
        if isinstance(p, str):
            out += literal(p)
        elif is_old(p):
            out += "{" + _text({k: v for k, v in p.items() if k not in KEPT}) + "}"
        else:
            raise _Keep("a text list part that is no text and no value")
    return out


def _walk(v: Any, key: str | None, parent: str | None, left: list[str]) -> Any:
    if isinstance(v, list):
        if key == "text" and any(is_old(p) for p in v):
            try:
                return _template(v)
            except _Keep as why:
                left.append(f"text: {why}")
                return v
        if key == "while":
            return [_look(e, left) for e in v]
        if key == "change":  # a watched change: its `$` or `expr` is what it watches
            return v
        return [_walk(x, key, parent, left) for x in v]
    if not isinstance(v, dict):
        return v
    if is_old(v):
        return _form(v, key, parent, left)
    return {n: _walk(x, n, key, left) for n, x in v.items()}


def _form(old: dict[str, Any], key: str | None, parent: str | None, left: list[str]) -> Any:
    """One old form as its value string; the form itself where a control writes its key, or a binding array."""
    if (
        ("$" in old and key in WRITE_BACK and not (set(old) & (set(COMPARE) | {"then", "else"})))
        or key == "change"
        or (parent == "binding" and set(old) == {"$"})
    ):
        return old
    if set(old) & KEPT and not ("then" in old or "else" in old):
        return {n: m if n in FORMS else _walk(m, n, key, left) for n, m in old.items()}
    try:
        return "{" + _text(old) + "}"
    except _Keep as why:
        left.append(f"{key}: {why}")
        return old


def _look(entry: Any, left: list[str]) -> Any:
    """A `while` entry whose condition is a key or an expression: the condition goes in its `state`."""
    if isinstance(entry, dict) and ("$" in entry or "expr" in entry) and "state" not in entry:
        cond = {k: v for k, v in entry.items() if k in FORMS or k in COMPARE}
        try:
            text = _condition(cond)[0]
        except _Keep as why:
            left.append(f"while: {why}")
            return entry
        return {"state": "{" + text + "}", **{k: _walk(v, k, "while", left) for k, v in entry.items() if k not in cond}}
    return _walk(entry, "while", None, left)
