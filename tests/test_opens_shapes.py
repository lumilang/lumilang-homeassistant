"""An AI answer never by itself adds what opens the home: a valve, or a cover that is no known shade kind (a garage door
may have no device class), by its verbs `open`, `set_position` and `toggle` and as a whole device with its default
controls. Only what the drawing already had stays.  @req HA-174"""

import pytest

from custom_components.lumilang import draft
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

from .test_draft import Ai, answer, asking, home, ws  # noqa: F401

ODD = {"friendly_name": "Side door", "supported_features": 15}  # a cover with no device class
SHAPES = [
    ("cover.side", "open"),
    ("cover.side", "set_position"),
    ("cover.side", "toggle"),
    ("cover.window", "open"),  # a class that is no shade
    ("valve.water", "open"),
    ("valve.water", "toggle"),
]


@pytest.fixture
def covers(home):  # noqa: F811
    st = home.states.async_set
    st("cover.side", "closed", ODD)
    st("cover.window", "closed", {"friendly_name": "Window", "device_class": "window", "supported_features": 15})
    st("cover.blind", "closed", {"friendly_name": "Blind", "device_class": "blind", "supported_features": 15})
    st("valve.water", "closed", {"friendly_name": "Water", "supported_features": 15})
    for e in ("cover.side", "cover.window", "cover.blind", "valve.water"):
        async_expose_entity(home, "conversation", e, True)
    return home


@pytest.mark.parametrize(("entity", "do"), SHAPES)
async def test_a_new_opening_verb_is_refused_at_once(covers, asking, entity, do):  # noqa: F811
    screen = (await asking(Ai(answer())))[-1]["made"]["screen"]
    ai = Ai(answer(controls={"go": {"entity": entity, "do": do, "to": 50}}), answer())
    with pytest.raises(draft.Failed) as err:
        await asking(ai, "open it", draft=screen)
    assert err.value.key == "ai_unsafe" and len(ai.asked) == 1


async def test_a_cover_without_a_shade_class_is_refused_as_a_whole_device(covers, asking):  # noqa: F811
    screen = (await asking(Ai(answer())))[-1]["made"]["screen"]
    for entity in ("cover.side", "cover.window"):
        child = {"type": "device", "entity": entity, "size": "main"}
        with pytest.raises(draft.Failed) as err:
            await asking(Ai(answer(children=[child])), "with it", draft=screen)
        assert err.value.key == "ai_unsafe"


async def test_a_shade_is_still_drawn_with_its_controls(covers, asking):  # noqa: F811
    screen = (await asking(Ai(answer())))[-1]["made"]["screen"]
    ok = await asking(Ai(answer(controls={"go": {"entity": "cover.blind", "do": "open"}})), "blind", draft=screen)
    assert ok[-1]["made"]["screen"] != screen


def test_what_the_drawing_already_has_stays_and_only_a_new_opening_is_refused(covers):  # noqa: F811
    held = draft._held({"controls": {"go": {"entity": "cover.side", "do": "open"}}})
    assert ("cover.side", "open") in held
    allowed = {"cover.side", "light.sofa"}
    again = answer(controls={"go": {"entity": "cover.side", "do": "open"}})
    assert draft.build(covers, again, allowed, held)  # already there: stays
    with pytest.raises(draft.Forbidden):
        draft.build(covers, again, allowed)  # new: refused
    other = answer(controls={"go": {"entity": "cover.side", "do": "set_position", "to": 10}})
    with pytest.raises(draft.Forbidden):
        draft.build(covers, other, allowed, held)  # another verb of the same cover is new
