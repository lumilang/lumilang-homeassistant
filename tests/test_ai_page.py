"""A saved AI screen is a page of a design, and a drawing in it can be changed with AI: the page the editor adds, the
design format that carries where a tile came from, and the answer that never opens, unlocks or disarms.  @req HA-174"""

import copy
import json
import sys
import types
from unittest.mock import patch

import pytest
import voluptuous as vol

from custom_components.lumilang import draft
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS, FORMAT, migrate
from custom_components.lumilang.spec import SPEC_SCHEMA, compile_spec

from .test_draft import Ai, answer, asking, home, ws  # noqa: F401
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
    assert (plain["format"], made["format"]) == (FORMAT, 4)
    again = await store.async_update(made["id"], {"name": "Made 2"}, made["rev"])
    assert again["spec"]["pages"][1]["tiles"][0]["made"] == drawn["made"]
    assert "made" not in json.dumps(plain["spec"])


def test_every_older_design_is_taken_to_format_4_without_a_change():
    for old in (1, 2, 3):
        design = {"name": "K", "format": old, "spec": {"pages": [{"tiles": [{"entity": "light.a", "uid": "p:1"}]}]}}
        before = copy.deepcopy(design["spec"])
        migrate(design, {}.get, lambda _d, _u: None)
        assert (design["format"], design["spec"]) == (4, before)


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
