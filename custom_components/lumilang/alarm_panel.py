"""An alarm panel's state and who changed it as two short texts (display-fleet HA-74).

A binding `{"alarm": "alarm_control_panel.home", "part": "state"}` is one of PARTS: the state in Home Assistant's own
words, or `changed_by` (a dash where there is none). Both are read from the state machine, so a state event reads at
once; the interval only catches a missed one. Nothing here arms or disarms, and no code ever reaches the panel.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant

from .agenda import clean
from .forecast import DASH
from .sources import Source, refuse_options

if TYPE_CHECKING:
    from .bindings import Binding

PARTS = ("state", "by")


def parts(hass: HomeAssistant, eid: str, texts: dict[str, str]) -> dict[str, str]:
    from .bindings import state_words  # bindings imports this module

    st = hass.states.get(eid)
    if st is None or st.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):  # in HA's words, as a tile says them
        word = "not_found" if st is None else st.state
        return {"state": texts[word], "by": DASH}
    word = state_words(hass, "alarm_control_panel").get(st.state) or st.state.replace("_", " ").capitalize()
    return {"state": clean(word), "by": clean(st.attributes.get("changed_by")) or DASH}


def options(key: str, spec: dict[str, Any]) -> dict[str, Any]:
    refuse_options(key, "an alarm panel", spec, ())
    return {}


async def read(hass: HomeAssistant, eid: str, bindings: list[Binding], texts: dict[str, str]) -> dict[str, Any]:
    shown = parts(hass, eid, texts)
    return {b.key: shown[b.part] for b in bindings}


SOURCE = Source(
    "alarm",
    ("alarm_control_panel",),
    PARTS,
    timedelta(minutes=5),
    timedelta(0),
    options,
    lambda part, args: DASH,
    read,
)
