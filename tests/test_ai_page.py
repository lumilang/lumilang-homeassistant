"""A saved AI screen is a page of a design, and a drawing in it can be changed with AI: the page the editor adds, the
design format that carries where a tile came from, and the answer that never opens, unlocks or disarms.  @req HA-174"""

import copy
import json
import sys
import types
from unittest.mock import patch

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
import pytest
import voluptuous as vol

from custom_components.lumilang import draft
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS, FORMAT, migrate
from custom_components.lumilang.spec import SPEC_SCHEMA, compile_spec

from .test_draft import Ai, answer, asking, dashboard, home, ws  # noqa: F401
from .test_spec import CTX, SIZES


async def _page(client, screen):
    await client.send_json_auto_id({"type": f"{DOMAIN}/draft/page", "draft": screen})
    return (await client.receive_json())["result"]


async def test_a_drawn_screen_comes_as_a_page_whose_tiles_say_where_they_came_from(home, asking, ws):  # noqa: F811
    screen = (await asking(Ai(answer())))[-1]["made"]["screen"]
    got = (await _page(await ws(), screen))["page"]
    assert got["title"] == "Sofa" and got["layout"] == "focus"
    assert [t["tile"] for t in got["tiles"]] == ["lumilang"]
    assert all(t["made"]["draft"] == screen for t in got["tiles"])
    # It is a page like any other: the design takes it, with a page of the person's own before it, and compiles.
    spec = SPEC_SCHEMA(
        {"pages": [{"tiles": ["light.sofa"]}, {k: v for k, v in got.items() if k != "title"} | {"title": "Sofa"}]}
    )
    screens = compile_spec(spec, SIZES["480x320"], CTX)
    assert screens["pages"] == 2 and "made" not in json.dumps(screens["document"])  # the panel is told nothing of it


async def test_no_screen_and_a_gone_device_are_said(home, asking, ws):  # noqa: F811
    client = await ws()
    assert await _page(client, "d" + "0" * 16) is None
    screen = (await asking(Ai(answer())))[-1]["made"]["screen"]
    home.states.async_remove("light.sofa")
    assert "faults" in await _page(client, screen)


@pytest.mark.parametrize(
    "made", [{"draft": "light.sofa"}, {"draft": "d0123"}, {"at": "now"}, {"draft": "d" + "a" * 16, "x": 1}]
)
def test_a_made_that_names_no_drawn_screen_is_refused(made):
    with pytest.raises(vol.Invalid):
        SPEC_SCHEMA({"tiles": [{"entity": "light.a", "made": made}]})


async def test_a_design_keeps_made_and_one_without_it_is_as_before(hass, home):  # noqa: F811
    store = home.data[DESIGNS]
    plain = await store.async_create({"name": "Plain", "spec": {"tiles": ["light.sofa"]}})
    drawn = {"tile": "lumilang", "node": {"type": "label", "text": "x"}, "made": {"draft": "d" + "b" * 16, "at": "t"}}
    made = await store.async_create(
        {"name": "Made", "spec": {"pages": [{"tiles": ["light.sofa"]}, {"tiles": [drawn]}]}}
    )
    assert (plain["format"], made["format"]) == (
        3,
        4,
    )  # a design with no AI drawing stays where an older release opens it
    again = await store.async_update(made["id"], {"name": "Made 2"}, made["rev"])
    assert again["spec"]["pages"][1]["tiles"][0]["made"] == drawn["made"]
    assert "made" not in json.dumps(plain["spec"])


def test_every_older_design_is_taken_to_format_3_and_one_with_an_ai_drawing_to_4_without_a_change():
    for old in (1, 2, 3):
        design = {"name": "K", "format": old, "spec": {"pages": [{"tiles": [{"entity": "light.a", "uid": "p:1"}]}]}}
        before = copy.deepcopy(design["spec"])
        migrate(design, {}.get, lambda _d, _u: None)
        assert (design["format"], design["spec"]) == (3, before)
        drawn = {"tile": "lumilang", "node": {"type": "label", "text": "x"}, "made": {"draft": "d" + "b" * 16}}
        design = {"name": "K", "format": old, "spec": {"pages": [{"tiles": [drawn]}]}}
        migrate(design, {}.get, lambda _d, _u: None)
        assert design["format"] == 4 and design["spec"]["pages"][0]["tiles"][0]["made"] == drawn["made"]
    newer = {"name": "K", "format": FORMAT + 1, "spec": {"tiles": []}}
    with pytest.raises(Exception, match="newer release"):
        migrate(newer, {}.get, lambda _d, _u: None)


async def test_a_design_goes_back_to_format_3_when_its_last_ai_drawing_is_taken_out(hass, home):  # noqa: F811
    store = home.data[DESIGNS]
    drawn = {"tile": "lumilang", "node": {"type": "label", "text": "x"}, "made": {"draft": "d" + "b" * 16}}
    made = await store.async_create(
        {"name": "Made", "spec": {"pages": [{"tiles": ["light.sofa"]}, {"tiles": [drawn]}]}}
    )
    assert made["format"] == 4
    plain = await store.async_update(made["id"], {"spec": {"pages": [{"tiles": ["light.sofa"]}]}}, made["rev"])
    assert plain["format"] == 3


def _made_from(screen):
    return {
        "pages": [{"tiles": [{"tile": "lumilang", "node": {"type": "label", "text": "x"}, "made": {"draft": screen}}]}]
    }


async def test_the_history_a_design_points_to_is_not_purged_after_a_week(home, asking):  # noqa: F811
    """After the first change the page points to an unkept draft; a week later the purge dropped it, and
    "Change with AI" drew an unrelated screen in its place."""
    drafts = home.data[draft.DRAFTS]
    first = (await asking(Ai(answer(title="Reading nook"))))[-1]["made"]["screen"]
    changed = (await asking(Ai(answer(title="Bigger page")), "bigger", draft=first))[-1]["made"]["screen"]
    await home.data[DESIGNS].async_create({"name": "Mine", "spec": _made_from(changed)})
    other = (await asking(Ai(answer(title="Unrelated"))))[-1]["made"]["screen"]
    for d in (changed, other):
        drafts._drafts[d]["at"] = "2020-01-01"
    await drafts.async_keep()
    assert changed in drafts._drafts and other not in drafts._drafts
    ai = Ai(answer(title="Bigger still"))
    assert (await asking(ai, "bigger", draft=changed))[-1]["made"]["title"] == "Bigger still"
    assert "Bigger page" in ai.asked[0]  # it was shown the drawing the page has


async def test_a_page_made_from_a_saved_screen_can_still_be_changed_when_the_saved_screen_is_deleted(home, asking):  # noqa: F811
    drafts, designs = home.data[draft.DRAFTS], home.data[DESIGNS]
    kept = (await asking(Ai(answer(title="Reading nook"))))[-1]["made"]["screen"]
    dashboard(home, kept)
    await drafts.async_keep()
    await designs.async_create({"name": "Mine", "spec": _made_from(kept)})
    await designs.async_delete(kept)
    await drafts.async_keep()
    ai = Ai(answer(title="Bigger"))
    assert (await asking(ai, "bigger", draft=kept))[-1]["made"]["title"] == "Bigger"
    assert "Reading nook" in ai.asked[0]  # it was shown the drawing it goes on from


async def test_change_with_ai_on_a_drawing_whose_history_is_gone_draws_nothing(home, asking, ws):  # noqa: F811
    gone = "d" + "0" * 16
    ai = Ai(answer())
    with pytest.raises(draft.Failed) as err:
        await asking(ai, "bigger", draft=gone)
    assert err.value.key == "ai_gone" and ai.asked == []  # the AI was not asked, nothing is made
    # the same for a saved screen that was deleted with nothing pointing to it
    kept = (await asking(Ai(answer())))[-1]["made"]["screen"]
    dashboard(home, kept)
    await home.data[draft.DRAFTS].async_keep()
    await home.data[DESIGNS].async_delete(kept)
    with pytest.raises(draft.Failed) as err:
        await asking(ai, "bigger", draft=kept)
    assert err.value.key == "ai_gone" and ai.asked == []


async def test_a_wish_that_unlocks_or_opens_is_refused_at_once_and_says_so(home, asking):  # noqa: F811
    """Even where the lock or the garage is shared with the assistant, a drawn screen never unlocks or opens them."""
    st = home.states.async_set
    st("lock.front", "locked", {"friendly_name": "Front lock"})
    st("cover.garage", "closed", {"friendly_name": "Garage door", "device_class": "garage", "supported_features": 15})
    st("cover.blind", "closed", {"friendly_name": "Blind", "device_class": "blind", "supported_features": 15})
    for e in ("lock.front", "cover.garage", "cover.blind"):
        async_expose_entity(home, "conversation", e, True)
    screen = (await asking(Ai(answer())))[-1]["made"]["screen"]
    for bad in (
        {"entity": "lock.front", "do": "unlock"},
        {"entity": "cover.garage", "do": "open"},
        {"entity": "cover.garage", "do": "set_position", "to": 100},
    ):
        ai = Ai(answer(controls={"go": bad}), answer())
        with pytest.raises(draft.Failed) as err:
            await asking(ai, "open it", draft=screen)
        assert err.value.key == "ai_unsafe" and len(ai.asked) == 1  # not sent back for a second try
    st("alarm_control_panel.house", "armed_away", {"friendly_name": "House alarm"})
    async_expose_entity(home, "conversation", "alarm_control_panel.house", True)
    with pytest.raises(draft.Failed) as err:
        disarm = {"go": {"entity": "alarm_control_panel.house", "do": "toggle"}}
        await asking(Ai(answer(controls=disarm)), "disarm", draft=screen)
    assert err.value.key == "ai_unsafe"
    ok = await asking(
        Ai(answer(controls={"go": {"entity": "cover.blind", "do": "open"}})), "open the blind", draft=screen
    )
    assert ok[-1]["made"]["screen"] != screen
    with pytest.raises(draft.Failed) as err:
        await asking(
            Ai(answer(children=[{"type": "device", "entity": "cover.garage", "size": "main"}])),
            "with the garage",
            draft=screen,
        )
    assert err.value.key == "ai_unsafe"


async def test_change_with_ai_goes_on_from_the_drawing_and_never_adds_what_opens_the_home(home, asking, ws):  # noqa: F811
    first = (await asking(Ai(answer())))[-1]["made"]["screen"]
    ai = Ai(answer(title="Bigger"))
    second = (await asking(ai, "bigger", draft=first))[-1]["made"]["screen"]
    assert second != first and "<card>" in ai.asked[0] and "Sofa" in ai.asked[0]  # it was shown the drawing
    client = await ws()
    tile = (await _page(client, second))["page"]["tiles"][0]
    assert tile["made"]["draft"] == second
    # An answer that unlocks the front door, opens the garage or runs a script is a fault, twice over: no draft.
    for bad in (
        {"entity": "lock.front", "do": "unlock"},
        {"entity": "cover.garage", "do": "open"},
        {"action": "script.turn_on", "target": {"entity_id": "script.x"}},
    ):
        with pytest.raises(draft.Failed) as err:
            await asking(Ai(answer(controls={"go": bad}), answer(controls={"go": bad})), "open it", draft=second)
        assert err.value.key == "ai_poor"


async def test_the_ai_is_asked_on_a_home_assistant_whose_task_takes_no_context(hass):
    """2026.2.0's async_generate_data has no `context`; passing it failed every wish on the oldest release we run on."""
    seen = {}

    async def oldest(hass, *, task_name, entity_id=None, instructions, structure=None, attachments=None, llm_api=None):
        seen.update(entity_id=entity_id, instructions=instructions)
        return type("Result", (), {"data": '{"title": "T", "note": "", "root": {"type": "col"}}'})()

    # The component itself is not importable in every test environment (it needs the speech libraries).
    fake = types.SimpleNamespace(async_generate_data=oldest)
    with patch.dict(sys.modules, {"homeassistant.components.ai_task": fake}):
        got = await draft._ask(hass, "ai_task.one", "draw", object())
    assert got["title"] == "T" and seen == {"entity_id": "ai_task.one", "instructions": "draw"}
