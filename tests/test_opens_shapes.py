"""An AI answer never by itself adds what opens the home: a valve, or a cover that is no known shade kind (a garage door
may have no device class), by its verbs `open`, `set_position` and `toggle` and as a whole device with its default
controls. Only what the drawing already had stays.  @req HA-174"""

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
import pytest

from custom_components.lumilang import draft
from custom_components.lumilang.const import DOMAIN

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


def test_what_the_drawing_already_has_stays_and_only_a_new_opening_is_refused(covers):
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


def _opening(name):
    return {name: {"entity": "cover.side", "do": "open"}}


async def test_a_corrected_drawing_is_held_to_what_the_person_had_before_the_wish(covers, asking):  # noqa: F811
    """What the AI wrote in an answer that was sent back is not the person's: the second answer may not keep it."""
    first = answer(controls=_opening("openSide"))  # sent back only for the capital letter in the name
    ai = Ai(first, answer(controls=_opening("go")))
    with pytest.raises(draft.Failed) as err:
        await asking(ai, "lamp by the sofa")
    assert err.value.key == "ai_unsafe" and len(ai.asked) == 2
    for more in ({"glass": {"w": 800, "h": 480, "dpi": 133}}, {"glass": None}):
        with pytest.raises(draft.Failed) as err:
            await asking(Ai(first, answer(controls=_opening("go"))), "lamp by the sofa", **more)
        assert err.value.key == "ai_unsafe"


async def test_the_same_holds_over_a_second_wish_and_a_try_again(covers, asking):  # noqa: F811
    screen = (await asking(Ai(answer())))[-1]["made"]["screen"]
    with pytest.raises(draft.Failed) as err:  # a second wish on the draft
        await asking(Ai(answer(controls=_opening("openSide")), answer(controls=_opening("go"))), "more", draft=screen)
    assert err.value.key == "ai_unsafe"
    with pytest.raises(draft.Failed) as err:  # and a try again with the faults the person was shown
        await asking(
            Ai(answer(controls=_opening("go"))), "more", draft=screen, faults=[{"say": "a text is cut", "texts": []}]
        )
    assert err.value.key == "ai_unsafe"


async def test_a_draft_that_already_carries_an_opening_it_was_not_kept_with_holds_nothing(covers, asking):  # noqa: F811
    """A draft made by an earlier release may carry such a key: it is the AI's, the person did not keep it."""
    drafts = covers.data[draft.DRAFTS]
    old = await drafts.async_put(None, "old", answer(controls=_opening("go")))
    with pytest.raises(draft.Failed) as err:
        await asking(Ai(answer(controls=_opening("go"))), "again", draft=old)
    assert err.value.key == "ai_unsafe"
    changed = await drafts.async_put(old, "wish", answer())  # a step that changes it: still no kept screen under it
    with pytest.raises(draft.Failed):
        await asking(Ai(answer(controls=_opening("go"))), "more", draft=changed)


async def test_a_key_the_person_kept_stays_allowed_over_every_wish(covers, asking):  # noqa: F811
    drafts = covers.data[draft.DRAFTS]
    kept = await drafts.async_put(None, "mine", answer(controls=_opening("go")))
    drafts._drafts[kept]["kept"] = True  # the person kept this screen
    drafts.pointed = lambda: {kept}  # and a design names it
    ok = await asking(Ai(answer(controls=_opening("go"))), "lamp", draft=kept)
    changed = ok[-1]["made"]["screen"]
    assert drafts._drafts[changed]["was"] == kept
    again = await asking(Ai(answer(controls=_opening("go"))), "more", draft=changed)  # the change still rests on it
    assert again[-1]["made"]["screen"] != changed
    other = {"go": {"entity": "cover.side", "do": "set_position", "to": 10}}
    with pytest.raises(draft.Failed):  # another verb of that cover was never theirs
        await asking(Ai(answer(controls=other)), "more", draft=kept)


def _faulty_first_answers():
    many = answer(controls={**_opening("go"), **{f"a{i}": {"entity": "light.sofa", "do": "toggle"} for i in range(81)}})
    no_type = {**answer(controls=_opening("go")), "root": {"children": answer()["root"]["children"]}}
    return {
        "a name with a capital": answer(controls=_opening("openSide")),
        "more than 80 controls": many,
        "no type": no_type,
    }


@pytest.mark.parametrize("kind", list(_faulty_first_answers()))
async def test_no_kind_of_faulty_first_answer_makes_its_opening_the_persons(covers, asking, kind):  # noqa: F811
    for more in ({"glass": {"w": 800, "h": 480, "dpi": 133}}, {}):
        ai = Ai(_faulty_first_answers()[kind], answer(controls=_opening("go")))
        with pytest.raises(draft.Failed) as err:
            await asking(ai, "open the garage", **more)
        assert err.value.key == "ai_unsafe"


async def test_a_whole_device_in_a_sent_back_answer_is_not_the_persons_either(covers, asking):  # noqa: F811
    child = {"type": "device", "entity": "cover.side", "size": "main"}
    bad = answer(children=[child, {"type": "device", "entity": "light.sofa"}])  # sent back: a device with no size
    with pytest.raises(draft.Failed) as err:
        await asking(Ai(bad, answer(children=[child])), "with it")
    assert err.value.key == "ai_unsafe"


def _device_card():
    return answer(children=[{"type": "device", "entity": "cover.side", "size": "main"}], inputs={}, controls={})


@pytest.mark.parametrize("kind", ["blinds", "room"])
async def test_what_a_ready_card_started_with_stays_over_the_next_wishes(covers, asking, kind):  # noqa: F811
    drafts = covers.data[draft.DRAFTS]
    first = await asking(Ai(_device_card()), "more", ready=kind, entities=["cover.side"])
    sid = first[-1]["made"]["screen"]
    second = await asking(Ai(_device_card()), "again", draft=sid)
    await asking(Ai(_device_card()), "once more", draft=second[-1]["made"]["screen"])
    redo = await asking(Ai(_device_card()), "x", draft=sid, faults=[{"say": "a text is cut", "texts": []}])
    assert redo[-1]["made"]["screen"]
    with pytest.raises(draft.Failed):  # what the card did not have is still refused
        await asking(Ai(answer(controls=_opening("go"))), "more", draft=sid)
    assert drafts._drafts[sid]["steps"][-1]["held"]


async def test_a_change_goes_on_when_the_screen_it_came_from_is_gone(covers, asking):  # noqa: F811
    drafts = covers.data[draft.DRAFTS]
    kept = await drafts.async_put(None, "mine", answer(controls=_opening("go")), held=frozenset())
    drafts._drafts[kept]["kept"] = True
    drafts.pointed = lambda: {kept}
    changed = (await asking(Ai(answer(controls=_opening("go"))), "lamp", draft=kept))[-1]["made"]["screen"]
    del drafts._drafts[kept]  # the original is deleted, the page it made stays
    await asking(Ai(answer(controls=_opening("go"))), "more", draft=changed)
    drafts._drafts[changed]["steps"][-1]["spec"] = None  # and its build can be made again
    assert drafts.spec(drafts._drafts[changed])


async def test_a_step_back_after_saving_still_holds_what_that_step_was_built_with(covers, asking):  # noqa: F811
    drafts = covers.data[draft.DRAFTS]
    first = await drafts.async_put(
        None, "mine", answer(controls=_opening("go")), held=frozenset({("cover.side", "open")})
    )
    drafts._drafts[first]["kept"] = True
    drafts.pointed = lambda: {first}
    second = (await asking(Ai(answer()), "drop it", draft=first))[-1]["made"]["screen"]
    drafts._drafts[second]["kept"] = True  # saved
    drafts.pointed = lambda: {first, second}
    back = await drafts.async_back(second)
    await asking(Ai(answer(controls=_opening("go"))), "more", draft=back)


async def test_a_replaced_screen_still_holds_what_it_was_built_with(covers, asking):  # noqa: F811
    drafts = covers.data[draft.DRAFTS]
    first = await asking(Ai(_device_card()), "more", ready="blinds", entities=["cover.side"])
    sid = first[-1]["made"]["screen"]
    drafts._drafts[sid]["kept"] = False  # a later change took its place
    await asking(Ai(_device_card()), "again", draft=sid)


async def test_a_step_with_no_record_of_what_was_held_holds_nothing(covers, asking):  # noqa: F811
    drafts = covers.data[draft.DRAFTS]
    old = await drafts.async_put(None, "old", answer(controls=_opening("go")))  # a draft of an earlier release
    assert drafts.held(drafts._drafts[old]) == frozenset()
    with pytest.raises(draft.Failed):
        await asking(Ai(answer(controls=_opening("go"))), "more", draft=old)


async def test_a_ready_card_connects_another_lamp_as_before(covers, asking, ws):  # noqa: F811
    covers.states.async_set("light.other", "on", {"friendly_name": "Other", "supported_color_modes": ["brightness"]})
    card = answer(
        children=[
            {"type": "device", "entity": "cover.side", "size": "main"},
            {"type": "device", "entity": "light.sofa", "size": "half"},
        ],
        inputs={},
        controls={},
    )
    made = await asking(Ai(card), "more", ready="room", entities=["cover.side", "light.sofa"])
    client = await ws()
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/draft/connect",
            "draft": made[-1]["made"]["screen"],
            "old": "light.sofa",
            "new": "light.other",
        }
    )
    reply = await client.receive_json()
    assert not (reply.get("result") or {}).get("unfit")


async def test_what_a_change_removed_is_not_held_again_by_the_next_wish(covers, asking):  # noqa: F811
    drafts = covers.data[draft.DRAFTS]
    kept = await drafts.async_put(None, "mine", answer(controls=_opening("go")))
    drafts._drafts[kept]["kept"] = True
    drafts.pointed = lambda: {kept}
    removed = (await asking(Ai(answer()), "without it", draft=kept))[-1]["made"]["screen"]
    with pytest.raises(draft.Failed):
        await asking(Ai(answer(controls=_opening("go"))), "bigger lamp", draft=removed)
    back = await drafts.async_back(removed)  # a step back brings it back, and then it is held again
    await asking(Ai(answer(controls=_opening("go"))), "bigger lamp", draft=back)


async def test_a_door_a_change_took_off_a_ready_card_is_not_held_again(covers, asking):  # noqa: F811
    first = await asking(Ai(_device_card()), "more", ready="blinds", entities=["cover.side"])
    removed = (await asking(Ai(answer()), "without it", draft=first[-1]["made"]["screen"]))[-1]
    with pytest.raises(draft.Failed):
        await asking(Ai(_device_card()), "bigger lamp", draft=removed["made"]["screen"])
