"""The home's screens by the names they have now, for a connected assistant to read and edit (HA-148).

A screen is a screen file (kept from an assistant, installed from the store or written by hand) or a design of the tile
editor; a panel's name stands for what that panel shows. An answer carries the document, its sample values and which
entity each of its keys shows. It never carries what a tap runs, a template, a picture's link or a secret, and reading
changes nothing. Only a connection the person made with everything readable is answered (`consent["all"]`): one made
before, with a picked list, is not widened by this.
"""

from __future__ import annotations

from collections.abc import Iterator
import hashlib
import json
import re
from typing import Any

from homeassistant.core import HomeAssistant

from . import pictures
from .designs import DESIGNS
from .display import CATALOGUE
from .files import FILES, templated
from .lumilang import state_keys

MAX_DOCUMENT = 200 * 1024  # characters of the documents of one answer: the relay's frame and the assistant's context
MAX_LISTED = 200
FILE, DESIGN = "file", "design"


def stem(file: str) -> str:
    return re.sub(r"\.(lumi\.json|lumi\.xml|yaml)$", "", file)


def _key(name: str) -> str:
    """A name as a person says it: case, spaces, `-` and `_` make no difference."""
    return re.sub(r"[\s_-]+", " ", name).strip().casefold()


# What `read` appends to the id of each document it hands out: which screen, and of a design from which revision. The id
# comes back with every version made from it, over a restart of Home Assistant too, where names and ids are often the
# same for several designs ("ha_page_1" is every one without a title).
MARK = re.compile(r"(.*)__([0-9a-f]{8})r(\d*)", re.S)


def _token(kind: str, screen_id: str) -> str:
    return hashlib.sha256(f"{kind}:{screen_id}".encode()).hexdigest()[:8]


def marked(document: dict[str, Any], ref: dict[str, Any]) -> dict[str, Any]:
    """A copy whose id says which screen it is."""
    return {**document, "id": f"{document['id']}__{_token(ref['kind'], ref['id'])}r{ref.get('rev', '')}"}


def unmarked(hass: HomeAssistant, document: Any) -> tuple[Any, dict[str, Any] | None]:
    """(the document with its own id again, the screen of this home it was made from); None where its id does not say,
    or says one there is no more."""  # @req HA-148
    said = document.get("id") if isinstance(document, dict) else None
    if not isinstance(said, str) or not (found := MARK.fullmatch(said)):
        return document, None
    own, token, rev = found.groups()
    rows = [{"name": stem(f), "kind": FILE, "id": f} for f in hass.data[FILES].screens]
    rows += [{"name": d["name"], "kind": DESIGN, "id": d["id"]} for d in hass.data[DESIGNS].list()]
    meant = [r for r in rows if _token(r["kind"], r["id"]) == token]
    ref = meant[0] if len(meant) == 1 else None
    if ref and ref["kind"] == DESIGN and rev:
        ref["rev"] = int(rev)
    return {**document, "id": own}, ref


def named(hass: HomeAssistant, kind: str, screen_id: str) -> dict[str, Any] | None:
    """The screen a person picked, as `read` names it, without the revision a version was made from."""
    if kind == FILE:
        known = screen_id in hass.data[FILES].screens
        return {"name": stem(screen_id), "kind": FILE, "id": screen_id} if known else None
    design = hass.data[DESIGNS].get(screen_id)
    return {"name": design["name"], "kind": DESIGN, "id": screen_id} if design else None


def _panels(hass: HomeAssistant) -> Iterator[tuple[str, str | None, str | None]]:
    """(name, file, design id) of every panel."""
    from .websocket import panels  # here: websocket's imports reach link.py, which imports this

    for panel in panels(hass):
        yield str(panel["name"]), panel["file"], panel["design_id"]


def screens(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Every screen: its name, its kind and the panels that show it."""
    shown: dict[tuple[str, str], list[str]] = {}
    for panel, file, design in _panels(hass):
        if ref := ((FILE, file) if file else (DESIGN, design) if design else None):
            shown.setdefault(ref, []).append(panel)
    rows = [{"name": stem(f), "kind": FILE, "id": f} for f in sorted(hass.data[FILES].screens)]
    rows += [{"name": d["name"], "kind": DESIGN, "id": d["id"]} for d in hass.data[DESIGNS].list()]
    return [{**r, "panels": shown.get((r["kind"], r["id"]), [])} for r in rows[:MAX_LISTED]]


def _origin(hass: HomeAssistant, file: str) -> str | None:
    """`<design>@<rev>` a screen file was saved from, None for any other."""
    claim = (hass.data[FILES].screens[file].sidecar or {}).get("claim")
    return claim.get("origin") if isinstance(claim, dict) else None


def _rev(hass: HomeAssistant, design_id: str) -> Any:
    return (hass.data[DESIGNS].get(design_id) or {}).get("rev")


def find(hass: HomeAssistant, name: str) -> list[dict[str, Any]]:
    """The screens `name` means: those called so, else what the panel called so shows."""
    wanted, rows = _key(name), screens(hass)
    named = [r for r in rows if wanted in (_key(r["name"]), _key(r["id"]))]
    # A screen saved from a design that has not changed since is the newer of the two: the name means it.
    saved = {_origin(hass, r["id"]) for r in named if r["kind"] == FILE}
    named = [r for r in named if r["kind"] != DESIGN or f"{r['id']}@{_rev(hass, r['id'])}" not in saved]
    return named or [r for r in rows if wanted in map(_key, r["panels"])]


async def source(hass: HomeAssistant, ref: dict[str, Any] | None) -> dict[str, Any]:
    """{bindings, actions, state} Home Assistant itself holds for the screen an edit started from (`ref`, as `read`
    names it): the person's own sidecar or design, never anything the cloud sent. Empty once it is gone or changed."""
    out: dict[str, Any] = {"bindings": {}, "actions": {}, "state": {}}
    if not ref:
        return out
    if ref["kind"] == FILE:
        screen = hass.data[FILES].screens.get(ref["id"])
        side = (screen.sidecar if screen else None) or {}
        return {k: dict(side.get(k) or {}) for k in out}
    from .link import ASSISTANTS  # here: link imports this

    own = await hass.data[ASSISTANTS].own_sidecar({"id": ref["id"], "rev": ref.get("rev")})
    return {**out, **own, "state": await _design_state(hass, ref["id"]) if own["bindings"] or own["actions"] else {}}


async def _design_state(hass: HomeAssistant, design_id: str) -> dict[str, Any]:
    """The values Home Assistant itself writes into a design's pages (a tile's busy mark): no device's, and known."""
    from .websocket import async_compile  # here: websocket's imports reach link.py, which imports this

    design = hass.data[DESIGNS].get(design_id)
    board = design["board"] or next(iter(CATALOGUE))
    first = await async_compile(hass, design["spec"], board, 0, design.get("area_id"))
    state = dict(first["state"])
    for page in range(1, first["pages"]):
        state |= (await async_compile(hass, design["spec"], board, page, design.get("area_id")))["state"]
    return state


def _plain(binding: Any) -> str | None:
    """The entity (and attribute) a binding shows, for one that only names them; never a template."""
    if templated(binding):
        return None
    if isinstance(binding, str):
        return binding
    if isinstance(binding, dict) and isinstance(entity := binding.get("entity_id"), str):
        attribute = binding.get("attribute")
        return f"{entity}.{attribute}" if isinstance(attribute, str) else entity
    return None


def _ref(hass: HomeAssistant, row: dict[str, Any]) -> dict[str, Any]:
    ref = {"name": row["name"], "kind": row["kind"], "id": row["id"]}
    if row["kind"] == DESIGN and (design := hass.data[DESIGNS].get(row["id"])):
        ref["rev"] = design["rev"]
    return ref


def _declared(state: dict[str, Any], documents: list[dict[str, Any]]) -> dict[str, Any]:
    """`state` with the marks a document draws but no device sets (a tile's `busy`, a sheet's `sheet`) declared as 0, so
    a check that insists every key it reads is declared does not refuse the screen as read."""
    declared = dict(state)
    for document in documents:
        try:
            keys = state_keys(document)
        except (AttributeError, TypeError):  # a document this Home Assistant cannot read keeps what it was given
            continue
        for key in sorted(keys):
            if key.endswith((".busy", ".sheet")):
                declared.setdefault(key, 0)
    return declared


async def read(hass: HomeAssistant, name: str | None) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """(the answer to `screens.read`, what was read, for the edits that follow; None when no one screen was)."""
    listed = [{k: r[k] for k in ("name", "kind", "panels")} for r in screens(hass)]
    if name is None:
        return {"screens": listed}, None
    found = find(hass, name)
    if len(found) != 1:
        problem = "screen_ambiguous" if found else "screen_unknown"
        # the id tells two screens of one name apart: `find` takes it as a name
        which = [{k: r[k] for k in ("name", "kind", "id", "panels")} for r in found]
        return {"problem": problem, "screens": which or listed}, None
    row = found[0]
    answer: dict[str, Any] = {k: row[k] for k in ("name", "kind", "panels")}
    if row["kind"] == DESIGN:
        from .link import ASSISTANTS  # here: link imports this

        pad = await hass.data[ASSISTANTS].pad(row["id"])
        documents = [d["document"] for d in pad["documents"]]
        bindings = (pad.get("sidecar") or {}).get("bindings") or {}
        state = await _design_state(hass, row["id"])
        answer["board"] = hass.data[DESIGNS].get(row["id"])["board"]
    else:
        screen = hass.data[FILES].screens[row["id"]]
        if screen.document is None:  # a YAML spec file: a design in a file, not a document
            return {**answer, "problem": "screen_not_a_document"}, None
        side = screen.sidecar or {}
        documents, bindings, state = [screen.document], side.get("bindings") or {}, side.get("state") or {}
    answer["documents"] = [pictures.blanked(d) for d in documents]
    answer["state"] = _declared(pictures.blanked(state), documents)
    answer["shows"] = {k: e for k, b in bindings.items() if (e := _plain(b))}
    # A key Home Assistant fills from a template (a sensor's reading, formatted for its unit) is linked as well: its key
    # is named so an assistant does not call the tile unlinked, and the template stays here.
    answer["formatted"] = sorted(k for k, b in bindings.items() if templated(b))
    if len(json.dumps(answer)) > MAX_DOCUMENT:
        return {**{k: row[k] for k in ("name", "kind", "panels")}, "problem": "screen_too_large"}, None
    ref = _ref(hass, row)
    answer["documents"] = [marked(d, ref) for d in answer["documents"]]
    return answer, ref
