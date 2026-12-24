"""The to-do list (display-fleet HA-70): its items as arrays, the binding, the 2x2 tile and the tap that writes back."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import json
import os
from pathlib import Path

from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
import voluptuous as vol

from custom_components.lumilang import display as displays, todo
from custom_components.lumilang.bindings import SOURCES, BindingSet, parse_bindings
from custom_components.lumilang.panel import ACTIONS_SCHEMA, action_scripts
from custom_components.lumilang.spec import compile_spec
from custom_components.lumilang.tiles import TEXTS, Entity

from .test_spec import CTX, _ok

GOLDEN = Path(__file__).parent / "golden" / "todo.shopping.2x2.json"
TODAY = date(2026, 10, 9)  # a Friday
NOW = datetime(2026, 10, 9, 12, 20, tzinfo=UTC)
EID = "todo.shopping"


@pytest.fixture(autouse=True)
def berlin():
    dt_util.set_default_time_zone(dt_util.get_time_zone("Europe/Berlin"))
    yield
    dt_util.set_default_time_zone(UTC)


def _item(summary, status="needs_action", uid=None, due=None):
    return {"summary": summary, "status": status, "uid": uid or summary.lower()} | ({"due": due} if due else {})


MILK, BREAD, CARD = _item("Milk", due="2026-10-09"), _item("Bread"), _item("Card", due="2026-10-12")
BATTERIES = _item("Batteries", "completed")


def test_open_items_come_first_then_done_ones_in_the_lists_own_order():  # @req HA-70
    p = todo.parts([BATTERIES, MILK, BREAD, _item("Stamps", "completed")], 4, TODAY, TEXTS)
    assert p["titles"] == ["Milk", "Bread", "Batteries", "Stamps"]
    assert p["done"] == [0, 0, 1, 1] and p["ids"] == ["milk", "bread", "batteries", "stamps"]
    assert all(len(v) == 4 for v in p.values())


def test_a_short_list_is_blank_below_and_a_long_one_is_cut_to_count():  # @req HA-70
    assert todo.parts([MILK], 3, TODAY, TEXTS)["titles"] == ["Milk", "", ""]
    assert todo.parts([MILK, BREAD, CARD], 2, TODAY, TEXTS)["titles"] == ["Milk", "Bread"]
    assert todo.parts([MILK], 3, TODAY, TEXTS)["done"] == [0, 0, 0]  # a number in every row, for the tile's look


def test_an_empty_list_says_so_in_its_first_row_only():  # @req HA-70
    p = todo.parts([], 3, TODAY, TEXTS)
    assert p["titles"] == [TEXTS["list_empty"], "", ""] and p["ids"] == ["", "", ""]
    assert todo.parts(None, 2, TODAY, TEXTS)["titles"][0] == TEXTS["list_empty"]


@pytest.mark.parametrize(
    ("due", "text"),
    [
        ("2026-10-09", "Today"),
        ("2026-10-12", "Mon"),
        ("2026-10-15", "Thu"),
        ("2026-10-16", "Fri Oct 16"),  # past a week: the date
        ("2026-10-02", "Fri Oct 2"),  # overdue: the date too
        ("2026-10-09T15:30:00+02:00", "15:30"),
        ("2026-10-10T07:00:00+02:00", "Sat 07:00"),
        ("2026-10-10T07:00:00", "Sat 07:00"),  # no zone: the house's
        ("soon", ""),
        (None, ""),
        (5, ""),
    ],
)
def test_a_due_date_reads_as_a_glance_needs(due, text):  # @req HA-70
    assert todo._due(due, TODAY, TEXTS) == text


def test_an_item_with_no_title_is_skipped_a_long_title_cut_and_an_odd_uid_has_no_id():  # @req HA-70
    p = todo.parts(
        [_item(" "), _item("x" * 80), {"summary": "Odd", "uid": 5}, {"summary": "Long", "uid": "u" * 99}],
        4,
        TODAY,
        TEXTS,
    )
    assert p["titles"][0].endswith("…") and len(p["titles"][0]) == 48 and p["titles"][1:3] == ["Odd", "Long"]
    assert p["ids"][1:3] == ["", ""]  # never an id the service could not take


def _service(hass, answer):
    calls = []

    async def get_items(call):
        calls.append(dict(call.data))
        if isinstance(answer, Exception):
            raise answer
        return {call.data["entity_id"]: {"items": answer}}

    hass.services.async_register("todo", "get_items", get_items, supports_response=SupportsResponse.ONLY)
    return calls


def _bindings(hass, count=3, parts=todo.PARTS):
    return parse_bindings(hass, {f"l.{p}": {"todo": EID, "part": p, "count": count} for p in parts})


async def test_the_binding_asks_for_both_statuses_once_for_every_part(hass, freezer):  # @req HA-70
    freezer.move_to(NOW)
    hass.states.async_set(EID, "2")
    calls = _service(hass, [BATTERIES, MILK, BREAD])
    bs = BindingSet(hass, _bindings(hass), lambda _d: None)
    assert bs.async_start()["l.titles"] == ["", "", ""]  # the declared default, at once
    await hass.async_block_till_done()
    assert calls == [{"entity_id": EID, "status": ["needs_action", "completed"]}]
    assert bs.values["l.titles"] == ["Milk", "Bread", "Batteries"] and bs.values["l.done"] == [0, 0, 1]
    assert bs.values["l.ids"] == ["milk", "bread", "batteries"] and bs.values["l.due"][0] == "Today"
    bs.async_stop()


async def test_a_change_of_the_open_count_reads_again_after_two_seconds_and_the_interval_every_five_minutes(
    hass, freezer
):  # @req HA-70
    freezer.move_to(NOW)
    hass.states.async_set(EID, "2")
    calls = _service(hass, [MILK])
    bs = BindingSet(hass, _bindings(hass, parts=("titles",)), lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    hass.states.async_set(EID, "1")  # a tick: within 2 seconds nothing more is asked
    await hass.async_block_till_done()
    assert len(calls) == 1
    freezer.tick(timedelta(seconds=3))
    hass.states.async_set(EID, "2")
    await hass.async_block_till_done()
    assert len(calls) == 2
    freezer.tick(timedelta(minutes=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(calls) == 3
    bs.async_stop()


@pytest.mark.parametrize("error", [HomeAssistantError("boom"), vol.Invalid("bad"), ValueError("x")])
async def test_a_failed_read_keeps_the_rows_as_they_were(hass, freezer, error):  # @req HA-70
    freezer.move_to(NOW)
    hass.states.async_set(EID, "1")
    _service(hass, [MILK])
    bs = BindingSet(hass, _bindings(hass, parts=("titles",)), lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    good, sent = dict(bs.values), []
    hass.services.async_remove("todo", "get_items")
    _service(hass, error)
    bs.on_change = sent.append
    await bs._fetch_source(SOURCES["todo"], EID, bs.bindings)
    assert bs.values == good and sent == []
    bs.async_stop()


@pytest.mark.parametrize("state", [None, "unavailable"])
async def test_a_list_that_is_gone_says_so_in_home_assistants_words_and_asks_nothing(
    hass, freezer, state
):  # @req HA-70
    freezer.move_to(NOW)
    if state:
        hass.states.async_set(EID, state)
    calls = _service(hass, [MILK])
    bs = BindingSet(hass, _bindings(hass, parts=("titles", "ids")), lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    assert (
        bs.values["l.titles"] == [TEXTS["not_found" if state is None else state], "", ""]
        and bs.values["l.ids"] == ["", "", ""]
        and calls == []
    )
    bs.async_stop()


def test_a_binding_says_in_plain_words_what_is_wrong():  # @req HA-70
    def bad(spec):
        with pytest.raises(vol.Invalid) as err:
            parse_bindings(None, {"l.x": {"todo": EID, **spec}})
        return str(err.value)

    assert bad({"count": 9}) == "binding l.x: a to-do list shows 1 to 8 items, not 9"
    assert bad({"within_hours": 4}) == "binding l.x: a to-do list takes count, not within_hours"
    assert "has no part 'places'" in bad({"part": "places"}) or "places" in bad({"part": "places"})
    with pytest.raises(vol.Invalid):
        parse_bindings(None, {"l.x": {"todo": "light.kitchen"}})


# --- the tile and its tap -------------------------------------------------------------------------------------

LIST = {EID: Entity(EID, "Shopping", attributes={"friendly_name": "Shopping", "supported_features": 15})}
READ_ONLY = {EID: Entity(EID, "Shopping", attributes={"friendly_name": "Shopping", "supported_features": 0})}
GLASSES = [
    displays.Display(480, 320, 165, nodes=200),
    displays.Display(800, 480, 133, nodes=200),
    displays.Display(320, 240, 167),
    displays.Display(466, 466, 326, "round", nodes=200),
    displays.Display(400, 300, 119, color="bwr"),
]


def _compile(entities, glass, **tile):
    ctx = type(CTX)(CTX.entities | entities, CTX.translations, CTX.temp_unit)
    return compile_spec({"tiles": [{"entity": EID, "size": "2x2", **tile}]}, glass, ctx)


@pytest.mark.parametrize("glass", GLASSES)
def test_a_lists_2x2_tile_is_a_list_with_a_tap_a_row_on_every_touch_glass(glass):  # @req HA-70
    screen = _compile(LIST, glass)
    _ok(screen)
    verbs = {k for k in screen["actions"] if k.startswith("t0.r")}
    shown = len(screen["bindings"]["t0.titles"]["default"])
    assert shown in (2, 5) and verbs == ({f"t0.r{k}" for k in range(shown)} if glass.touch else set())
    assert set(screen["bindings"]) >= {f"t0.{p}" for p in todo.PARTS}


def test_a_list_that_cannot_update_items_or_a_glass_without_touch_draws_rows_with_no_tap():  # @req HA-70
    glass = displays.Display(480, 320, 165, nodes=200)
    assert not _compile(READ_ONLY, glass)["actions"]
    assert not _compile(LIST, displays.Display(400, 300, 119, touch=False, color="bwr"))["actions"]
    assert not _compile(LIST, glass, tap="none")["actions"]


def test_a_small_list_tile_or_an_unticked_feature_stays_a_reading():  # @req HA-70
    glass = displays.Display(480, 320, 165, nodes=200)
    for tile in ({"size": "1x1"}, {"features": []}):
        assert "todo_" not in json.dumps(_compile(LIST, glass, **tile)["document"]["root"])


async def _tap(hass, screen, k, ids, done):
    """Row k's actions as the panel's state says, and what todo.update_item was asked."""
    asked = []

    async def update_item(call):
        asked.append(dict(call.data))

    hass.services.async_register("todo", "update_item", update_item)
    run = action_scripts(hass, ACTIONS_SCHEMA(screen["actions"]), "test")[f"t0.r{k}"]
    await run.async_run({"state": {"t0.ids": ids, "t0.done": done}})
    await hass.async_block_till_done()
    return asked


async def test_a_tap_completes_an_open_item_and_reopens_a_done_one(hass):  # @req HA-70
    screen = _compile(LIST, displays.Display(480, 320, 165, nodes=200))
    hass.states.async_set(EID, "2")
    ids, done = ["milk", "bread", "batteries", "", ""], [0, 0, 1, 0, 0]
    assert await _tap(hass, screen, 0, ids, done) == [{"entity_id": [EID], "item": "milk", "status": "completed"}]
    assert (await _tap(hass, screen, 2, ids, done))[0]["status"] == "needs_action"
    assert (await _tap(hass, screen, 2, ids, done))[0]["item"] == "batteries"


async def test_a_tap_on_an_empty_row_or_before_the_first_read_does_nothing(hass):  # @req HA-70
    screen = _compile(LIST, displays.Display(480, 320, 165, nodes=200))
    assert await _tap(hass, screen, 3, ["milk", "", "", "", ""], [0] * 5) == []
    assert await _tap(hass, screen, 0, [], []) == []
    assert await _tap(hass, screen, 4, ["a"], [0]) == []  # the arrays shorter than the row


def test_the_templates_ask_the_panel_state_and_nothing_a_tap_can_forge():  # @req HA-70
    screen = _compile(LIST, displays.Display(480, 320, 165, nodes=200))
    text = json.dumps(screen["actions"])
    assert text.count("todo.update_item") == len(screen["actions"]) and "value" not in text.replace(
        "value_template", ""
    )


def test_todo_golden():
    """The 3.5" 2x2 to-do tile; UPDATE_GOLDEN=1 rewrites it after a deliberate change."""
    screen = _compile(LIST, displays.Display(480, 320, 165, nodes=200))
    got = {k: screen[k] for k in ("document", "bindings", "actions", "state")}
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(got, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    assert got == json.loads(GOLDEN.read_text())


def test_every_rows_verb_is_declared_by_the_document_so_a_panel_may_emit_it():  # @req HA-70
    from custom_components.lumilang.lumilang import declared_verbs

    screen = _compile(LIST, displays.Display(480, 320, 165, nodes=200))
    verbs = declared_verbs(screen["document"])
    assert verbs is not None and set(screen["actions"]) <= verbs  # none is bound to state: HA-26 still checks them all
