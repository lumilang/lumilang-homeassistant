"""The document optimiser: a LumiLang document rewritten into one the panel draws identically from less memory.

Run where every document leaves for a panel (panel.py's publish), on a copy: HA keeps what was asked for, for the
editor, and sends this. Every pass is exact on every board - the same pixels, events and report - and holds only what
it can prove from the document alone; anything it cannot read (a name passed through a component's parameters, an
expression the panel would refuse) is left as written. tests/test_lumilangopt.py holds each pass, and the equivalence
gate (scripts/lumilangopt_equiv.py, frontend/perf/lumilangopt.mjs) renders a corpus before and after on the pinned
renderer.

    notes     `_` members at every depth (lumilang.strip_notes: the panel drops them on parse)
    defaults  a shapes child's `width`/`height` "100%" and `at` [50, 50], its stated defaults
    lists     a `class` list of plain names: one generated class, merged as the panel reads the list
    classes   classes nothing names; classes with identical bodies merged into one
    lines     consecutive static lines of one shapes group, same paint and box, one's end the next's start: one line
    split     (option, off) a run of >= 4 children of an out-of-flow group sharing one `hidden`: its own group

With the size classes the panel says it lays documents out in (its announce, display-fleet DEV-25), two board passes
run first, exact for that panel only:

    when      every `when` keeps only its active classes' patches (the panel reads no other), and a node's `hidden`
              from them is folded into the node
    hidden    a node that is literally `hidden: true` (never built) is dropped with its subtree
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator
import copy
import json
from typing import Any

from .lumilang import strip_notes
from .values import map_names, quoted_names

PASSES = ("notes", "defaults", "lists", "classes", "lines")  # the default set, in order
BOARD = ("when", "hidden")  # first, when the panel's size classes are known
SIZE_CLASSES = ("round", "compact", "regular", "wide", "portrait", "landscape")  # the panel's order: a later one wins
OPTIONAL = ("split",)
TOP_DATA = frozenset({"state", "globals", "lumilang", "id", "meta"})  # top-level keys that hold no expressions
SHAPE_KIDS = ("polygon", "line", "box")
MAX_LINE_POINTS = 16  # SPEC §5: a line takes 2 to 16 points


def _obj(v: Any) -> bool:
    return isinstance(v, dict)


def compact(doc: Any) -> str:
    """The document as panel.py sends it."""
    return json.dumps(doc, separators=(",", ":"))


# --- walking ---------------------------------------------------------------------


def roots(doc: dict[str, Any], components: bool = True) -> Iterator[tuple[str, dict[str, Any]]]:
    """(where, root) of the screen, each layer and (`components`) each component's body."""
    if _obj(doc.get("root")):
        yield "root", doc["root"]
    for i, layer in enumerate(doc.get("layers") or []):
        if _obj(layer) and _obj(layer.get("root")):
            yield f"layers/{i}", layer["root"]
    if components and _obj(doc.get("components")):
        for name, comp in doc["components"].items():
            if _obj(comp) and _obj(comp.get("root")):
                yield f"components/{name}", comp["root"]


def nodes(node: dict[str, Any], parents: tuple[dict[str, Any], ...] = ()) -> Iterator[tuple[dict, tuple]]:
    """Every node under `node` with its ancestors, `node` first."""
    yield node, parents
    for c in node.get("children") or []:
        if _obj(c):
            yield from nodes(c, (*parents, node))


def all_nodes(doc: dict[str, Any], components: bool = True) -> Iterator[tuple[str, dict, tuple]]:
    for where, r in roots(doc, components):
        for n, parents in nodes(r):
            yield where, n, parents


def in_shapes(parents: tuple[dict[str, Any], ...]) -> bool:
    """A node drawn by a shapes group: its parent is the group, or a repeat inside one."""
    for p in reversed(parents):
        if p.get("type") == "shapes":
            return True
        if p.get("type") != "repeat":
            return False
    return False


def strings(v: Any, skip_keys: frozenset[str] = frozenset()) -> Iterator[str]:
    """Every string value under `v` (not the keys)."""
    if isinstance(v, str):
        yield v
        if "{" in v:  # a pick names the classes it chooses between
            yield from quoted_names(v)
    elif isinstance(v, list):
        for x in v:
            yield from strings(x, skip_keys)
    elif _obj(v):
        for k, x in v.items():
            if k not in skip_keys:
                yield from strings(x, skip_keys)


def keys(v: Any) -> Iterator[str]:
    """Every key under `v`."""
    if isinstance(v, list):
        for x in v:
            yield from keys(x)
    elif _obj(v):
        for k, x in v.items():
            yield k
            yield from keys(x)


def _when_sets(holder: dict[str, Any], key: str) -> bool:
    w = holder.get("when")
    return _obj(w) and any(_obj(p) and key in p for p in w.values())


# --- notes -----------------------------------------------------------------------


def p_notes(doc: dict[str, Any], **_: Any) -> dict[str, int]:
    before = len(compact(doc))
    new = strip_notes(doc)
    doc.clear()
    doc.update(new)
    return {"bytes": before - len(compact(doc))} if before != len(compact(doc)) else {}


# --- expr ------------------------------------------------------------------------


# --- defaults --------------------------------------------------------------------


def _class_names(ref: Any) -> list[str] | None:
    """Every class a reference can name, or None when one is not a plain name (a parameter, say)."""
    out: list[str] = []
    stack = [ref]
    while stack:
        r = stack.pop()
        if r is None:
            continue
        if isinstance(r, str):
            out.extend(quoted_names(r) if "{" in r else [r])
        elif isinstance(r, list):
            stack.extend(r)
        else:
            return None
    return out


def _sets(body: Any, key: str) -> bool:
    """A class body (or `style`) that states `key`, itself or in a `when` patch."""
    return _obj(body) and (key in body or _when_sets(body, key))


def _class_free(node: dict[str, Any], key: str, classes: dict[str, Any]) -> bool:
    """`key` comes from no class of the node, no `style` and no `when` patch: the node's own value is the only one."""
    if _sets(node.get("style"), key) or _when_sets(node, key):
        return False
    refs = [node.get("class")]
    w = node.get("when")
    if _obj(w):
        refs += [p.get("class") for p in w.values() if _obj(p)]
    for ref in refs:
        found = _class_names(ref)
        if found is None:
            return False
        for name in found:
            if name not in classes or _sets(classes[name], key):
                return False
    return True


def p_defaults(doc: dict[str, Any], **_: Any) -> dict[str, int]:
    """A shapes child's box: `width`/`height` default to the group's (a class may state them, so only when none can),
    `at` to its centre."""
    st: Counter[str] = Counter()
    classes = doc.get("classes") if _obj(doc.get("classes")) else {}
    for _where, node, parents in all_nodes(doc, components=False):
        if node.get("type") not in SHAPE_KIDS or not in_shapes(parents):
            continue
        for key in ("width", "height"):
            if node.get(key) == "100%" and _class_free(node, key, classes):
                del node[key]
                st[key] += 1
        at = node.get("at")
        if (at == [50, 50] or at == {"x": 50, "y": 50}) and not _when_sets(node, "at"):
            del node["at"]
            st["at"] += 1
    return dict(st)


# --- classes ---------------------------------------------------------------------


def _ref_sites(doc: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Each holder of a `class` reference on the screen and its layers (a component's body reads its own first)."""
    for _where, node, _parents in all_nodes(doc, components=False):
        if "class" in node:
            yield node
        w = node.get("when")
        if _obj(w):
            for p in w.values():
                if _obj(p) and "class" in p:
                    yield p


def _rename(ref: Any, m: dict[str, str]) -> Any:
    if isinstance(ref, str):
        return map_names(ref, lambda n: m.get(n, n)) if "{" in ref else m.get(ref, ref)
    if isinstance(ref, list):
        return [_rename(x, m) for x in ref]
    return ref


def p_classes(doc: dict[str, Any], **_: Any) -> dict[str, int]:
    """A class no string in the document names is dropped. Classes with the same body become one: precedence is
    the order of the names in a `class` list (SPEC §5), so a list naming either reads the same. A name is renamed
    only when every place it is written is a reference this pass rewrites."""
    cls = doc.get("classes")
    if not _obj(cls) or not cls:
        return {}
    st: Counter[str] = Counter()
    if "use" in doc:  # a library's classes patched by name: what they read is not in this document
        return {}
    rest = {k: v for k, v in doc.items() if k != "classes"}
    anywhere = Counter(strings(rest)) + Counter(strings(list(cls.values()))) + Counter(keys(rest))
    for name in list(cls):
        if not anywhere[name]:
            del cls[name]
            st["unused"] += 1
    sites = list(_ref_sites(doc))
    at_sites: Counter[str] = Counter()
    for h in sites:
        at_sites.update(strings(h["class"]))
    by_body: dict[str, list[str]] = defaultdict(list)
    for name, body in cls.items():
        by_body[json.dumps(body, sort_keys=True)].append(name)
    m: dict[str, str] = {}
    for same in by_body.values():
        movable = [n for n in same if anywhere[n] == at_sites[n]]
        if len(movable) < 2:
            continue
        keep = min(movable, key=lambda n: (len(n), n))
        m.update({n: keep for n in movable if n != keep})
    if m:
        for h in sites:
            h["class"] = _rename(h["class"], m)
        for n in m:
            del cls[n]
        st["merged"] = len(m)
    if not cls:
        del doc["classes"]
    return dict(st)


# --- lists ------------------------------------------------------------------------------

MAX_NODE_CLASSES = 8  # LUMILANG_NODE_CLASSES: past it a list's tail is not applied, so such a list is left
MIN_LIST_USES = 4  # measured: a generated class costs about what a list named by 2-3 nodes saves


def _mergeable(body: Any) -> bool:
    """A class whose keys each simply override an earlier class's: no `when` (whose patch would rank inside it), no
    legacy `states`."""
    return _obj(body) and not any(k in body for k in ("when", "states", "class"))


def p_lists(doc: dict[str, Any], **_: Any) -> dict[str, int]:
    """A `class` list of plain names becomes one generated class: per key the last class that states it, as P()
    reads it (SPEC §5: a later class wins, `when` or not), and their `while` looks one after the other, in class
    order, as the panel layers them. Only a list MIN_LIST_USES nodes name: a class of its own costs memory too."""
    cls = doc.get("classes")
    if not _obj(cls) or "use" in doc:
        return {}
    st: Counter[str] = Counter()
    taken = set(cls) | {n for c in (doc.get("components") or {}).values() if _obj(c) for n in (c.get("classes") or {})}
    made: dict[tuple[str, ...], str] = {}
    serial = 0

    def plain(ref: Any) -> bool:
        return isinstance(ref, list) and 2 <= len(ref) <= MAX_NODE_CLASSES and all(isinstance(n, str) for n in ref)

    sites = [h for h in _ref_sites(doc) if plain(h["class"])]
    uses = Counter(tuple(h["class"]) for h in sites)
    for h in sites:
        key = tuple(h["class"])
        if uses[key] < MIN_LIST_USES or not all(n in cls and _mergeable(cls[n]) for n in key):
            continue
        if key not in made:
            body: dict[str, Any] = {}
            for n in key:
                for k, v in cls[n].items():
                    body[k] = body.get(k, []) + v if k == "while" and isinstance(v, list) else v
            while f"m{serial}" in taken:
                serial += 1
            made[key] = f"m{serial}"
            taken.add(made[key])
            cls[made[key]] = body
        h["class"] = made[key]
        st["nodes"] += 1
    if made:
        st["classes"] = len(made)
    return dict(st)


# --- lines -----------------------------------------------------------------------


def _number_pair(p: Any) -> bool:
    return isinstance(p, list) and len(p) == 2 and all(isinstance(c, (int, float)) for c in p)


def _static_line(n: Any) -> bool:
    """A line of literal points whose every other key is a literal box or a plain class: drawn once, never moved."""
    if not _obj(n) or n.get("type") != "line":
        return False
    pts = n.get("points")
    if not isinstance(pts, list) or not all(_number_pair(p) for p in pts):
        return False
    for k, v in n.items():
        if k in ("type", "points"):
            continue
        if k == "class":
            if not (isinstance(v, str) or (isinstance(v, list) and all(isinstance(x, str) for x in v))):
                return False
        elif k in ("width", "height"):
            if not isinstance(v, (str, int, float)):
                return False
        elif k == "at":
            if not _number_pair(v):
                return False
        else:
            return False
    return True


def p_lines(doc: dict[str, Any], **_: Any) -> dict[str, int]:
    st: Counter[str] = Counter()
    for _where, node, _parents in all_nodes(doc):
        if node.get("type") != "shapes" or not isinstance(node.get("children"), list):
            continue
        out: list[Any] = []
        for c in node["children"]:
            prev = out[-1] if out else None
            if (
                _static_line(prev)
                and _static_line(c)
                and {k: v for k, v in prev.items() if k != "points"} == {k: v for k, v in c.items() if k != "points"}
                and prev["points"][-1] == c["points"][0]
                and len(prev["points"]) + len(c["points"]) - 1 <= MAX_LINE_POINTS
            ):
                out[-1] = {**prev, "points": prev["points"] + c["points"][1:]}
                st["joined"] += 1
                continue
            out.append(c)
        node["children"] = out
    return dict(st)


# --- split (option) ----------------------------------------------------------------

_CMP = {"eq": "==", "ne": "!=", "gt": ">", "lt": "<", "ge": ">=", "le": "<="}


def _flag_expr(v: Any) -> str | None:
    """A `hidden` value string as expression text with the same truth, or None."""
    if isinstance(v, str) and v[:1] == "{" and v[-1:] == "}" and "{" not in v[1:] and "'" not in v:
        return f"({v[1:-1]})"
    return None


def p_split(doc: dict[str, Any], min_run: int = 4, **_: Any) -> dict[str, int]:
    """A run of a group's children sharing one `hidden` becomes a group of its own, hidden as a whole, so its
    children are drawn as static shapes. Only for a group placed out of flow in a `box` (`at`), with no id, binding,
    drag, `on`, `when` or `tick`: the groups overlay exactly where it was, and draw in the same order."""
    st: Counter[str] = Counter()

    def parts(kids: list[Any]) -> list[tuple[Any, list[Any]]]:
        out: list[tuple[Any, list[Any]]] = []
        k = 0
        while k < len(kids):
            h = kids[k].get("hidden") if _obj(kids[k]) else None
            j = k
            while (
                j < len(kids)
                and h is not None
                and _obj(kids[j])
                and kids[j].get("hidden") == h
                and kids[j].get("type") != "repeat"
            ):
                j += 1
            if h is not None and j - k >= min_run:
                out.append((h, kids[k:j]))
                k = j
                continue
            if out and out[-1][0] is None:
                out[-1][1].append(kids[k])
            else:
                out.append((None, [kids[k]]))
            k += 1
        return out

    for _where, box, _parents in list(all_nodes(doc)):
        if box.get("type") != "box" or not isinstance(box.get("children"), list):
            continue
        new: list[Any] = []
        for g in box["children"]:
            ok = (
                _obj(g)
                and g.get("type") == "shapes"
                and "at" in g
                and not any(k in g for k in ("binding", "drag", "on", "when", "tick", "id"))
                and isinstance(g.get("children"), list)
                and (g.get("hidden") in (None, False) or _flag_expr(g["hidden"]) is not None)
            )
            ps = parts(g["children"]) if ok else []
            if not any(h is not None for h, _ in ps):
                new.append(g)
                continue
            base = {k: v for k, v in g.items() if k != "children"}
            for h, kids in ps:
                ng = dict(base)
                if h is not None:
                    gh = g.get("hidden")
                    if gh not in (None, False):
                        a, b = _flag_expr(gh), _flag_expr(h)
                        if b is None:
                            new.append({**base, "children": kids})
                            continue
                        h = f"{{({a}!=0)+({b}!=0)}}"
                    ng["hidden"] = h
                    kids = [{k: v for k, v in c.items() if k != "hidden"} for c in kids]
                    st["hoisted"] += len(kids)
                ng["children"] = kids
                new.append(ng)
            st["groups"] += len(ps) - 1
        box["children"] = new
    return dict(st)


# --- board: when, hidden ---------------------------------------------------------------


def size_classes(text: Any) -> frozenset[str] | None:
    """The classes an announce's `display.classes` names ("regular,landscape"), or None when it names none."""
    if not isinstance(text, str) or not text:
        return None
    return frozenset(c for c in text.split(",") if c in SIZE_CLASSES)


def _instances(doc: dict[str, Any]) -> set[str]:
    return set(doc["components"]) if _obj(doc.get("components")) else set()


def p_when(doc: dict[str, Any], classes: frozenset[str] = frozenset(), **_: Any) -> dict[str, int]:
    """patched_in() and patched_node() read a `when` only for the active classes, the last of them first; so every
    other patch goes. A node's `hidden` is then folded in from them: build_hidden() reads it through P(). Not in a
    shapes group, which reads a child's `hidden` as written; not on a component instance, whose `when` places its
    root over the definition's own (an emptied one stays, `{}`, so it still does), nor in a definition."""
    st: Counter[str] = Counter()
    comps = _instances(doc)

    def prune(holder: Any, instance: bool = False) -> None:
        w = holder.get("when") if _obj(holder) else None
        if not _obj(w):
            return
        keep = {k: v for k, v in w.items() if k in classes and _obj(v) and v}
        st["dropped"] += len(w) - len(keep)
        if keep or instance:
            holder["when"] = keep
        else:
            del holder["when"]

    for where, node, parents in list(all_nodes(doc)):
        instance = node.get("type") in comps
        prune(node, instance)
        prune(node.get("style"))
        w = node.get("when")
        # A definition's root may be placed by an instance's own `when`, which hides its `when` from P().
        if (
            not _obj(w)
            or instance
            or where.startswith("components/")
            or in_shapes(parents)
            or node.get("type") == "repeat"
        ):
            continue
        found = [w[c]["hidden"] for c in SIZE_CLASSES if c in w and "hidden" in w[c]]
        if not found:
            continue
        node["hidden"] = copy.deepcopy(found[-1])
        for c in list(w):
            w[c].pop("hidden", None)
            if not w[c]:
                del w[c]
        if not w:
            del node["when"]
        st["hidden_folded"] += 1
    bodies = list((doc.get("classes") or {}).values()) if _obj(doc.get("classes")) else []
    for comp in (doc.get("components") or {}).values() if _obj(doc.get("components")) else []:
        if _obj(comp) and _obj(comp.get("classes")):
            bodies += list(comp["classes"].values())
    for body in bodies:
        prune(body)
    return dict(st)


def _subtree_ids(node: dict[str, Any]) -> list[str]:
    return [n["id"] for n, _p in nodes(node) if isinstance(n.get("id"), str)]


def p_hidden(doc: dict[str, Any], **_: Any) -> dict[str, int]:
    """A node whose `hidden` is literally true is never built (build_node() returns before it counts, lays out or
    reports it), so it goes with its subtree: not a root, a repeat (whose copies are built without it), a component
    instance, a shapes child (drawn by its group), or one with an id written anywhere else in the document."""
    st: Counter[str] = Counter()
    comps = _instances(doc)
    named = Counter(strings(doc, frozenset({"id"})))

    def gone(c: Any, parent: dict[str, Any], parents: tuple[dict[str, Any], ...]) -> bool:
        return (
            _obj(c)
            and c.get("hidden") is True
            and not _when_sets(c, "hidden")
            and c.get("type") not in comps
            and c.get("type") != "repeat"
            and not in_shapes((*parents, parent))
            and not any(named[i] for i in _subtree_ids(c))
        )

    def visit(node: dict[str, Any], parents: tuple[dict[str, Any], ...]) -> None:
        kids = node.get("children")
        if not isinstance(kids, list):
            return
        keep = []
        for c in kids:
            if gone(c, node, parents):
                st["removed"] += sum(1 for _ in nodes(c))
                continue
            keep.append(c)
        node["children"] = keep
        for c in keep:
            if _obj(c):
                visit(c, (*parents, node))

    for _where, r in roots(doc, components=False):
        visit(r, ())
    return dict(st)


FUNCS = {"notes": p_notes, "defaults": p_defaults, "classes": p_classes, "lines": p_lines}
FUNCS.update(split=p_split, when=p_when, hidden=p_hidden, lists=p_lists)


def optimise(
    doc: dict[str, Any], passes: tuple[str, ...] | list[str] = PASSES, classes: frozenset[str] | None = None
) -> tuple[dict[str, Any], dict]:
    """A copy of `doc` through `passes` - after the board passes when the panel's size `classes` are known - and what
    each did ({"bytes_in", "bytes_out", "passes": {name: counts}})."""
    out = copy.deepcopy(doc)
    report: dict[str, Any] = {}
    for p in (*BOARD, *passes) if classes is not None else passes:
        report[p] = FUNCS[p](out, classes=classes)
    return out, {"bytes_in": len(compact(doc)), "bytes_out": len(compact(out)), "passes": report}
