"""What goes with a screen file that a glass shows, a panel (panel.py) or a dashboard card (card.py): what the person
agreed to when they kept or connected it, and how a part whose device is gone looks. One place, so that a card allows
nothing a panel would not."""  # @req HA-82 @req HA-145 @req HA-305

from __future__ import annotations

from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CoreState, HomeAssistant

from . import connect_hints, controls, drawn_for
from .bindings import Binding, Shape, shape_of
from .files import ScreenFile
from .lumilang import emit_verbs
from .spec import PAGE_VERBS
from .store_ports import unmapped_state


def state_of(screen: ScreenFile) -> dict[str, Any]:
    """The values a screen file starts with."""
    side = screen.sidecar or {}
    return {**(side.get("state") or {}), **unmapped_state(side, screen.document or {})}


def marks(hass: HomeAssistant, screen: ScreenFile) -> dict[str, Any]:
    """What a glass has to keep to while it shows this file."""
    side = screen.sidecar or {}
    claim, connect = side.get("claim") or {}, side.get("connect") or {}
    return {
        "assistant": "claim" in side,
        **({"pictures": side.get("pictures", [])} if "store" in side or "connect" in side else {}),
        "store": "store" in side,
        "controls": claim.get("controls"),
        "runs": claim.get("runs"),
        "connect": connect.get("controls"),
        "unbound": sorted(set(connect.get("inputs") or []) - set(side.get("bindings") or {})),
        **({"colours": worn} if (worn := drawn_for.colours(hass, screen)) else {}),
    }


def connected(marked: dict[str, Any]) -> bool:
    """A screen connected to this home's devices, or a studio's whose buttons still wait."""
    return isinstance(marked.get("connect"), dict) or "studio_mapping" in marked


def starting(hass: HomeAssistant) -> bool:
    return hass.state in (CoreState.not_running, CoreState.starting)


def gone(hass: HomeAssistant, marked: dict[str, Any], bindings: list[Binding], texts: dict[str, str]) -> dict[str, str]:
    """For each key of a connected screen whose device has nothing to show: the line that names it (HA-11)."""
    if not connected(marked) or starting(hass):
        return {}  # while HA starts, other integrations have not brought their entities yet
    out = {}
    for b in bindings:
        if not b.entity_id or b.as_type == "state":
            continue
        st = hass.states.get(b.entity_id)
        if st is None:
            out[b.key] = texts["not_found"]
            continue
        nothing = (STATE_UNAVAILABLE,) if b.attribute else (STATE_UNAVAILABLE, STATE_UNKNOWN)
        if st.state in nothing and st.state not in (b.mapping or {}):
            name = st.name.replace("{", "").replace("}", "")  # braces would read as a value of the screen
            out[b.key] = f"{name}: {texts[st.state]}"
    return out


def buttons(hass: HomeAssistant, allowed: Any) -> tuple[dict[str, tuple[str, dict[str, str], Shape | None]], list[str]]:
    """A connected screen's buttons the person allowed (R77): ({verb: (control, the device it was allowed with, its
    value's shape)}, [the verbs whose device changed or went away], which run nothing)."""
    runs, stopped = {}, []
    for verb, it in (allowed if isinstance(allowed, dict) else {}).items():
        entity = ".".join(it["control"].split(".", 2)[:2])
        if hass.states.get(entity) is None or controls.identity(hass, entity) != it["device"]:
            stopped.append(verb)
        else:
            runs[verb] = (it["control"], it["device"], shape_of(it))
    return runs, stopped


def agreed_verbs(marked: dict[str, Any], doc: dict[str, Any], state: dict[str, Any] | None) -> set[str]:
    """The verbs that name a control the person agreed to when they kept the screen (HA-82)."""
    agreed = marked.get("controls")
    if not isinstance(agreed, dict):
        return set()
    return {verb for verb, name in controls.names_in(doc, state).items() if name in agreed}


def waiting(hass: HomeAssistant, screen: ScreenFile) -> int:
    """How many buttons of a screen file nobody allowed yet, whether or not a panel shows it."""  # @req HA-144
    if screen.document is None:
        return 0
    actions = set((screen.sidecar or {}).get("actions") or {})
    return len(dimmed(hass, screen.document, marks(hass, screen), actions, {}, state_of(screen))[1])


def dimmed(
    hass: HomeAssistant,
    doc: dict[str, Any],
    marked: dict[str, Any],
    acting: set[str],
    lines: dict[str, str],
    state: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], set[str]]:
    """A connected screen, or a studio's whose buttons still wait, with what does nothing shown as off, so that it shows
    (HA-144, HA-145); and the verbs of those controls. Of a screen file never connected, the buttons that name a
    control nobody allowed; its other verbs may be an automation's. Any other screen as it is."""
    live = {*PAGE_VERBS, *acting, *buttons(hass, marked.get("connect"))[0], *agreed_verbs(marked, doc, state)}
    if not connected(marked):
        if "controls" not in marked or marked.get("store"):  # not a file, or one with a sheet of its own
            return doc, set()
        verbs = emit_verbs(doc)
        if not (named := {verb for verb in verbs if controls.is_name(verb)} - live):
            return doc, set()
        live |= verbs - named
    return connect_hints.mark(doc, live, set(marked.get("unbound") or ()), lines)
