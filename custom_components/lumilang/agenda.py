"""A calendar's coming events as the arrays an agenda tile draws (display-fleet HA-69).

A binding `{"calendar": "calendar.family", "part": "titles", "count": 4, "within_hours": 48}` is one of PARTS for the
next `count` events (at most MAX_COUNT) that start or run within `within_hours` from now, sorted by start: each part an
array of exactly `count` short texts, blank where the calendar has fewer. A calendar entity states only its next event;
the rest is `calendar.get_events`, read when the screen starts, when the entity changes (an event starting or ending
moves its state) at most once a minute, and every 15 minutes, since an event added later moves nothing. The panel never
asks, and no description, attendee or link is ever sent: a title and a place are all a wall shows.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .forecast import DASH, drawable
from .sources import Source, refuse_options

if TYPE_CHECKING:
    from .bindings import Binding

_LOGGER = logging.getLogger(__name__)

PARTS = ("titles", "starts", "ends", "places")
MAX_COUNT = 8  # a row is three texts a repeat holds 16 of; more would not fit a 7 inch glass either
DEFAULT_COUNT = 4
MAX_HOURS = 720
DEFAULT_HOURS = 48
CUT = 48  # characters of a title or a place


def empty(part: str, count: int) -> list[str]:
    """A part's value before the first read: blank rows."""
    return [""] * count


def clean(text: Any) -> str:
    """One line of what the panel's faces draw, cut with an ellipsis past CUT characters."""
    line = " ".join("".join(ch if drawable(ch) else " " for ch in str(text or "").split("\n")[0]).split())
    return line if len(line) <= CUT else line[: CUT - 1].rstrip() + "…"


def _when(v: Any) -> tuple[datetime, bool] | None:
    """A service answer's start or end as local time and whether it is a whole day, None when it is no time."""
    if not isinstance(v, str):
        return None
    try:
        if (day := dt_util.parse_date(v)) is not None:  # first: parse_datetime takes a bare date for midnight
            return dt_util.start_of_local_day(day), True
        if (at := dt_util.parse_datetime(v)) is not None:
            return dt_util.as_local(at), False
    except ValueError:
        pass
    return None


@dataclass(frozen=True)
class Row:
    start_at: datetime
    timed: bool
    title: str
    start: str
    end: str
    place: str


def _prefix(day: date, base: date, names: list[str]) -> str:
    """The weekday that names `day`, none when it is `base`."""
    return "" if day == base else names[day.weekday()]


def _row(e: Any, now: datetime, today: date, texts: dict[str, str]) -> Row | None:
    if not isinstance(e, dict) or (begin := _when(e.get("start"))) is None:
        return None
    s, whole = begin
    over = (_when(e.get("end")) or begin)[0]
    if over <= now:
        return None
    names = texts["weekdays"].split()
    title, place = clean(e.get("summary")) or DASH, clean(e.get("location"))
    if whole:
        return Row(s, False, title, texts["all_day"] if s.date() <= today else names[s.weekday()], "", place)
    start = f"{_prefix(s.date(), today, names)} {s:%H:%M}".strip()
    return Row(s, True, title, start, f"{_prefix(over.date(), s.date(), names)} {over:%H:%M}".strip(), place)


def parts(events: Any, count: int, now: datetime, texts: dict[str, str]) -> dict[str, list[str]]:
    """Every part for the first `count` events that have not ended at `now`, in order of start.

    A timed event reads `HH:MM`, with its weekday before it when it is not today's; a whole-day event reads the weekday,
    or "All day" while it is on; an event that began earlier shows its start. `ends` is the end's `HH:MM`, with the
    weekday when it is another day than the start's, and blank for a whole-day event. The first row says so when there
    is nothing to show."""
    today = dt_util.as_local(now).date()
    rows = [r for e in events if (r := _row(e, now, today, texts))] if isinstance(events, list) else []
    rows.sort(key=lambda r: (r.start_at, r.timed, r.title))
    out = {p: empty(p, count) for p in PARTS}
    for i, r in enumerate(rows[:count]):
        out["titles"][i], out["starts"][i], out["ends"][i], out["places"][i] = r.title, r.start, r.end, r.place
    if not rows:
        out["titles"][0] = texts["no_events"]
    return out


def options(key: str, spec: dict[str, Any]) -> dict[str, Any]:
    refuse_options(key, "a calendar", spec, ("count", "within_hours"))
    count, hours = spec.get("count", DEFAULT_COUNT), spec.get("within_hours", DEFAULT_HOURS)
    if not 1 <= count <= MAX_COUNT:
        raise vol.Invalid(f"binding {key}: a calendar shows 1 to {MAX_COUNT} events, not {count}")
    if not 1 <= hours <= MAX_HOURS:
        raise vol.Invalid(f"binding {key}: a calendar looks 1 to {MAX_HOURS} hours ahead, not {hours}")
    return {"count": count, "within_hours": hours}


async def read(hass: HomeAssistant, eid: str, bindings: list[Binding], texts: dict[str, str]) -> dict[str, Any] | None:
    """The bindings' values from one `calendar.get_events` a distinct look-ahead; None when the service fails."""
    state, now, values = hass.states.get(eid), dt_util.now(), {}
    gone = state is None or state.state == STATE_UNAVAILABLE
    for hours in {b.args["within_hours"] for b in bindings}:
        events: Any = None
        if not gone:
            try:
                got = await hass.services.async_call(
                    "calendar",
                    "get_events",
                    {"entity_id": eid, "duration": {"hours": hours}},
                    blocking=True,
                    return_response=True,
                )
            except (HomeAssistantError, vol.Invalid, ValueError) as err:
                _LOGGER.debug("%s: no events this time: %s", eid, err)
                return None
            events = ((got or {}).get(eid) or {}).get("events")
        for b in bindings:
            if b.args["within_hours"] == hours:
                shown = parts(events, b.args["count"], now, texts)
                if gone:
                    shown["titles"][0] = texts["unavailable" if state is not None else "not_found"]
                values[b.key] = shown[b.part]
    return values


SOURCE = Source(
    "calendar",
    ("calendar",),
    PARTS,
    timedelta(minutes=15),
    timedelta(minutes=1),
    options,
    lambda part, args: empty(part, args["count"]),
    read,
)
