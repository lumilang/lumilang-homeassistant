"""The hero calendar screen (display-fleet UI-117): the next day with events of a calendar entity beside the weather.

The document is display-fleet's hero-calendar example, copied unchanged at a pinned commit (REG-7;
scripts/hero_calendar.py holds its sha256). `state_for` is that example's own function
(lumilang/examples/hero-calendar/generate.py); it reads no clock, file or entity, so a test can pin it to the example's
scenarios. The events are the calendar's, read at each slot: Home Assistant holds no date of its own. @req HA-93
"""

from __future__ import annotations

import copy
import datetime
import functools
import json
import logging
from pathlib import Path
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, UnitOfSpeed, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import SpeedConverter, TemperatureConverter
import voluptuous as vol

from .agenda import clean
from .forecast import DASH
from .lumilang import parse_document

_LOGGER = logging.getLogger(__name__)

DOCUMENT = Path(__file__).parent / "hero_calendar" / "hero-calendar.lumi.json"

BIN, BUNDLE, BOX, SACK, NEUTRAL, NOTHING = 1, 2, 3, 4, 5, 9  # picture codes
PICTURE_CODE = {"bin": BIN, "bundle": BUNDLE, "box": BOX, "sack": SACK}  # what a keyword table may name
MARK = {BIN: 1, BUNDLE: 2, BOX: 2, SACK: 3, NEUTRAL: 1}  # the 14-day strip: solid square, outlined square, disc
WEEKDAY_LONG = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
WEEKDAY_SHORT = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
HORIZON = 14  # days the hero and the strip look ahead
LOOKAHEAD = 60  # days of events read: the list's reach, so a monthly collection always shows
LIST_ROWS = 4
HERO_TITLES = 3  # titles the hero names before "N weitere"
ROW_TITLES = 2
CONDITION_CODE = {
    "unknown": 0,
    "sunny": 1,
    "partlycloudy": 2,
    "cloudy": 3,
    "rainy": 4,
    "pouring": 5,
    "snowy": 6,
    "fog": 7,
    "lightning": 8,
    "lightning-rainy": 8,
    "clear-night": 9,
}
CONDITION_WORD = {
    0: "Unbekannt",
    1: "Sonnig",
    2: "Wolkig",
    3: "Bewölkt",
    4: "Regen",
    5: "Starkregen",
    6: "Schnee",
    7: "Nebel",
    8: "Gewitter",
    9: "Klar",
}

ICONS_SCHEMA = vol.Schema({vol.All(str, vol.Length(min=1)): vol.In(list(PICTURE_CODE))})


@functools.cache
def document() -> dict[str, Any]:
    return json.loads(DOCUMENT.read_text(encoding="utf-8"))


def short_date(day: datetime.date) -> str:
    return f"{day.day}.{day.month}."


def due_words(days: int) -> str:
    return "Heute" if days == 0 else "Morgen" if days == 1 else f"in {days} Tagen"


def picture_of(title: str, icons: dict[str, str]) -> int:
    """The picture of the first keyword of `icons` that `title` contains (case-insensitive), else the neutral one."""
    for keyword, name in icons.items():
        if keyword.casefold() in title.casefold():
            return PICTURE_CODE[name]
    return NEUTRAL


def titles_by_day(events: list[dict[str, Any]], today: datetime.date) -> dict[datetime.date, list[str]]:
    """day -> the titles of the events on that day, in the order given, from `today` to LOOKAHEAD days on.

    An event is {"title", "start": "YYYY-MM-DD", "days": how many days it covers, default 1}.
    """
    out: dict[datetime.date, list[str]] = {}
    for event in events:
        start = datetime.date.fromisoformat(event["start"])
        first = max(0, (today - start).days)  # only the days that lie on the screen are walked, however long the event
        for offset in range(first, min(event.get("days", 1), (today - start).days + LOOKAHEAD + 1)):
            out.setdefault(start + datetime.timedelta(offset), []).append(event["title"])
    return out


def joined_titles(titles: list[str], limit: int) -> str:
    """Up to `limit` titles as "A / B / C", then "N weitere" in the last place."""
    return " / ".join(titles[:limit] + ([f"{len(titles) - limit} weitere"] if len(titles) > limit else []))


HERO_NOTHING: dict[str, Any] = {
    "h_state": 0,
    "h_soon": 0,
    "h_n": 0,
    "h_n1": 0,
    "h_n10": 0,
    "h_cnt": 1,
    "h_t": [NOTHING, 0],
    "h_wdl": "",
    "h_wds": "",
    "h_date": "",
    "h_name": f"Keine Termine in den nächsten {HORIZON} Tagen",
    "h_cap": "",
}
HERO_UNREACHABLE = {
    **HERO_NOTHING,
    "h_state": 4,
    "h_t": [NEUTRAL, 0],
    "h_name": "Kalender nicht erreichbar",
}  # state 4 draws no word


def hero_for(
    today: datetime.date,
    hero_day: datetime.date | None,
    days: dict[datetime.date, list[str]],
    icons: dict[str, str],
) -> dict[str, Any]:
    """The big card: picture, days off, weekday, date and titles of the first day with events (HERO_NOTHING if none)."""
    if hero_day is None or (hero_day - today).days >= HORIZON:
        return HERO_NOTHING
    days_off = (hero_day - today).days
    titles = days[hero_day]
    pictures = [picture_of(title, icons) for title in titles[:2]]
    return {
        "h_state": 3 if days_off == 0 else 2 if days_off == 1 else 1,
        "h_soon": int(days_off < 2),
        "h_n": days_off,
        "h_n1": days_off % 10,
        "h_n10": days_off // 10,
        "h_cnt": len(pictures),
        "h_t": (pictures + [0])[:2],
        "h_wdl": WEEKDAY_LONG[hero_day.weekday()],
        "h_wds": WEEKDAY_SHORT[hero_day.weekday()],
        "h_date": short_date(hero_day),
        "h_name": joined_titles(titles, HERO_TITLES),
        "h_cap": "Nächster Termin",
    }


def list_for(
    today: datetime.date,
    days: dict[datetime.date, list[str]],
    hero_day: datetime.date | None,
    icons: dict[str, str],
    readable: bool = True,
) -> dict[str, list[Any]]:
    """Up to LIST_ROWS rows, a day each after the hero's: first event's picture, titles, day, how far off."""
    rows: list[tuple[int, str, str, str]] = []
    for day in [day for day in sorted(days) if day != hero_day][:LIST_ROWS]:
        rows.append(
            (
                picture_of(days[day][0], icons),
                joined_titles(days[day], ROW_TITLES),
                f"{WEEKDAY_SHORT[day.weekday()]} {short_date(day)}",
                due_words((day - today).days),
            )
        )
    if not rows and readable:
        rows = [(0, f"Nichts weiter in {LOOKAHEAD} Tagen", "", "")]
    rows += [(0, "", "", "")] * (LIST_ROWS - len(rows))
    return {
        "l_t1": [row[0] for row in rows],
        "l_top": [row[1] for row in rows],
        "l_sub": [row[2] for row in rows],
        "l_due": [row[3] for row in rows],
        "l_on": [1 if row[1] else 0 for row in rows],
    }


def weather_for(weather: dict[str, Any] | None) -> dict[str, Any]:
    if weather is None:
        return {"w_cond": 0, "w_temp": "--", "w_word": CONDITION_WORD[0], "w_detail": "Wetter fehlt"}
    code = CONDITION_CODE.get(weather["condition"], 0)
    detail = [f"{weather['humidity']} %"] if weather.get("humidity") is not None else []
    detail += [f"{round(weather['wind'])} km/h"] if weather.get("wind") is not None else []
    return {
        "w_cond": code,
        "w_temp": f"{round(weather['temperature'])}°",
        "w_word": CONDITION_WORD[code],
        "w_detail": "  ".join(detail),
    }


def state_for(
    today: datetime.date,
    events: list[dict[str, Any]] | None,
    weather: dict[str, Any] | None,
    icons: dict[str, str],
    calendar_name: str,
) -> dict[str, Any]:
    """The screen's whole state (26 keys) for the date `today`.

    `events` is a list of {"title", "start": "YYYY-MM-DD", "days": 1 or more}, or None when the calendar cannot be read;
    `icons` maps a keyword of a title to a picture name (bin, bundle, box, sack); `weather` is None or
    {"condition": a weather state, "temperature": C, "humidity": % or None, "wind": km/h or None};
    `calendar_name` is the small label at the top right.
    """
    for name in icons.values():
        if name not in PICTURE_CODE:
            raise ValueError(f"icons: {name!r} is not a picture; use one of {', '.join(PICTURE_CODE)}")
    days = titles_by_day(events or [], today)
    hero_day = min(days) if days else None
    hero = HERO_UNREACHABLE if events is None else hero_for(today, hero_day, days, icons)
    horizon = [today + datetime.timedelta(offset) for offset in range(HORIZON)]
    return {
        "today": f"{WEEKDAY_SHORT[today.weekday()]} {short_date(today)}",
        "cal": calendar_name,
        **hero,
        "d_wd": [WEEKDAY_SHORT[day.weekday()][0] for day in horizon],
        "d_num": [day.day for day in horizon],
        "d_mark": [(MARK[picture_of(days[day][0], icons)] if day in days else 0) for day in horizon],
        **list_for(today, days, hero_day if hero["h_state"] in (1, 2, 3) else None, icons, events is not None),
        **weather_for(weather),
    }


def _when(value: Any) -> tuple[datetime.datetime, bool] | None:
    """A service answer's start or end as local time and whether it is a whole day; None when it is no time."""
    if not isinstance(value, str):
        return None
    try:
        if (day := dt_util.parse_date(value)) is not None:  # first: parse_datetime takes a bare date for midnight
            return dt_util.start_of_local_day(day), True
        if (moment := dt_util.parse_datetime(value)) is not None:
            return dt_util.as_local(moment), False
    except ValueError:
        pass
    return None


def events_from(answer: Any) -> list[dict[str, Any]]:
    """`calendar.get_events`' events as state_for's: a title, the first local day and the days it covers.

    A whole-day event's end is the day after its last; a timed one covers the day it ends on unless it ends at midnight,
    so an event over midnight is two days. Sorted by start, whole-day events first, so a day lists its titles in order.
    """
    rows: list[tuple[datetime.datetime, bool, dict[str, Any]]] = []
    for event in answer if isinstance(answer, list) else []:
        if not isinstance(event, dict) or (begin := _when(event.get("start"))) is None:
            continue
        start, whole = begin
        finish = (_when(event.get("end")) or begin)[0]
        last = finish.date() - datetime.timedelta(1) if whole or finish.time() == datetime.time() else finish.date()
        days = max(1, (last - start.date()).days + 1)
        rows.append(
            (
                start,
                not whole,
                {"title": clean(event.get("summary")) or DASH, "start": start.date().isoformat(), "days": days},
            )
        )
    rows.sort(key=lambda row: (row[0], row[1], row[2]["title"]))
    return [row[2] for row in rows]


async def async_events(hass: HomeAssistant, entity_id: str, today: datetime.date) -> list[dict[str, Any]] | None:
    """The calendar's events from `today` for LOOKAHEAD days; None when the entity is gone or the read fails."""
    state = hass.states.get(entity_id)
    if state is None or state.state == STATE_UNAVAILABLE:
        return None
    begin = dt_util.start_of_local_day(today)
    try:
        answer = await hass.services.async_call(
            "calendar",
            "get_events",
            {
                "entity_id": entity_id,
                "start_date_time": begin.isoformat(),
                "end_date_time": dt_util.start_of_local_day(today + datetime.timedelta(LOOKAHEAD + 1)).isoformat(),
            },
            blocking=True,
            return_response=True,
        )
    except (HomeAssistantError, vol.Invalid, ValueError) as err:
        _LOGGER.debug("%s: no events this time: %s", entity_id, err)
        return None
    return events_from(((answer or {}).get(entity_id) or {}).get("events"))


def reading(hass: HomeAssistant, entity_id: str | None) -> dict[str, Any] | None:
    """The weather entity's condition, in °C, % and km/h; None while it has no temperature."""
    state = hass.states.get(entity_id) if entity_id else None
    if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
        return None
    attributes = state.attributes
    temperature = attributes.get("temperature")
    if temperature is None:
        return None
    wind = attributes.get("wind_speed")
    return {
        "condition": state.state,
        "temperature": TemperatureConverter.convert(
            temperature, attributes.get("temperature_unit", UnitOfTemperature.CELSIUS), UnitOfTemperature.CELSIUS
        ),
        "humidity": attributes.get("humidity"),
        "wind": None
        if wind is None
        else SpeedConverter.convert(
            wind,
            attributes.get("wind_speed_unit", UnitOfSpeed.KILOMETERS_PER_HOUR),
            UnitOfSpeed.KILOMETERS_PER_HOUR,
        ),
    }


async def async_build(
    hass: HomeAssistant, step: dict[str, Any], at: float
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """The document, no bindings and the state of the calendar `step` names, for the slot holding `at` (epoch s)."""
    await hass.async_add_executor_job(document)
    today = dt_util.as_local(dt_util.utc_from_timestamp(at)).date()
    entity_id = step["entity_id"]
    calendar = hass.states.get(entity_id)
    name = clean((calendar.attributes.get("friendly_name") if calendar else None) or entity_id.split(".", 1)[1])
    state = state_for(
        today,
        await async_events(hass, entity_id, today),
        reading(hass, step.get("weather")),
        step.get("icons", {}),
        name,
    )
    parsed = copy.deepcopy(document())
    parse_document(parsed)
    # The pictures were `h_t1` and `h_t2` up to 0.4.7. A panel takes the state before the document, so for one release
    # the old keys go along: a panel still holding the old design draws its pictures until the new document arrives.
    # Remove with 0.6.
    return parsed, {}, {**state, "h_t1": state["h_t"][0], "h_t2": state["h_t"][1]}
