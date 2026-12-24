"""A to-do list's first items as the arrays a list tile draws, and what a tap on one writes back (display-fleet HA-70).

A binding `{"todo": "todo.shopping", "part": "titles", "count": 5}` is one of PARTS for the first `count` items (at most
MAX_COUNT), open ones first: each part an array of exactly `count`, blank where the list is shorter. `ids` is each
item's uid, which the tile's tap sends back to `todo.update_item` and which is never drawn. Read when the screen
starts, 2 seconds after the list's open count changes (a tap, or someone else's) and every 5 minutes, since a rename
moves no state.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .agenda import clean
from .forecast import DASH
from .sources import Source, refuse_options

if TYPE_CHECKING:
    from .bindings import Binding

_LOGGER = logging.getLogger(__name__)

PARTS = ("titles", "due", "done", "ids")
MAX_COUNT = 8
DEFAULT_COUNT = 5
UPDATE_ITEM = 4  # TodoListEntityFeature.UPDATE_TODO_ITEM: a list that cannot update its items has no tap
ID_LENGTH = 64
WEEK = 6  # a due date this many days ahead or fewer is a weekday's name


def empty(part: str, count: int) -> list[Any]:
    """A part's value before the first read: blank rows."""
    return [0] * count if part == "done" else [""] * count


def _due(v: Any, today: date, texts: dict[str, str]) -> str:
    if not isinstance(v, str):
        return ""
    try:
        if (day := dt_util.parse_date(v)) is not None:
            at = None
        elif (stamp := dt_util.parse_datetime(v)) is not None:
            at = dt_util.as_local(stamp) if stamp.tzinfo else stamp.replace(tzinfo=dt_util.get_default_time_zone())
            day = at.date()
        else:
            return ""
    except ValueError:
        return ""
    ahead = (day - today).days
    if ahead == 0:
        return f"{at:%H:%M}" if at else texts["today"]
    name = texts["weekdays"].split()[day.weekday()]
    label = name if 0 < ahead <= WEEK else datetime(day.year, day.month, day.day).strftime(texts["date_format"])
    return f"{label} {at:%H:%M}" if at else label


def parts(items: Any, count: int, today: date, texts: dict[str, str]) -> dict[str, list[Any]]:
    """Every part for the first `count` items, the open ones first; the first row says so when there is nothing."""
    rows = [i for i in items if isinstance(i, dict) and clean(i.get("summary"))] if isinstance(items, list) else []
    rows.sort(key=lambda i: i.get("status") == "completed")  # stable: HA's own order within each
    out = {p: empty(p, count) for p in PARTS}
    for n, item in enumerate(rows[:count]):
        out["titles"][n] = clean(item.get("summary")) or DASH
        out["due"][n] = _due(item.get("due"), today, texts)
        out["done"][n] = 1 if item.get("status") == "completed" else 0
        uid = item.get("uid")
        out["ids"][n] = uid if isinstance(uid, str) and len(uid) <= ID_LENGTH else ""
    if not rows:
        out["titles"][0] = texts["list_empty"]
    return out


def options(key: str, spec: dict[str, Any]) -> dict[str, Any]:
    refuse_options(key, "a to-do list", spec, ("count",))
    count = spec.get("count", DEFAULT_COUNT)
    if not 1 <= count <= MAX_COUNT:
        raise vol.Invalid(f"binding {key}: a to-do list shows 1 to {MAX_COUNT} items, not {count}")
    return {"count": count}


async def read(hass: HomeAssistant, eid: str, bindings: list[Binding], texts: dict[str, str]) -> dict[str, Any] | None:
    """The bindings' values from one `todo.get_items`; None when the service fails (the rows stay)."""
    state, items = hass.states.get(eid), None
    gone = state is None or state.state == STATE_UNAVAILABLE
    if not gone:
        try:
            got = await hass.services.async_call(
                "todo",
                "get_items",
                {"entity_id": eid, "status": ["needs_action", "completed"]},
                blocking=True,
                return_response=True,
            )
        except (HomeAssistantError, vol.Invalid, ValueError) as err:
            _LOGGER.debug("%s: no items this time: %s", eid, err)
            return None
        items = ((got or {}).get(eid) or {}).get("items")
    today, values = dt_util.now().date(), {}
    for b in bindings:
        shown = parts(items, b.args["count"], today, texts)
        if gone:
            shown["titles"][0] = texts["unavailable" if state is not None else "not_found"]
        values[b.key] = shown[b.part]
    return values


SOURCE = Source(
    "todo",
    ("todo",),
    PARTS,
    timedelta(minutes=5),
    timedelta(seconds=2),
    options,
    lambda part, args: empty(part, args["count"]),
    read,
)
