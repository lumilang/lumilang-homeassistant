"""An answer is read as it was meant: what has one meaning is put right, what has not is said with its reason, and a
drawing's own ground is the whole glass's.  @req HA-270"""

import contextlib
import json
import time

from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang import draft, draft_read, spec
from custom_components.lumilang.values import texts_named

from .test_draft import KEY, LABEL, Ai, allowed, answer, asking, home, tile_of, ws  # noqa: F401
from .test_draft_page import TAB

R12 = {"border-radius": 12}
WHOLE = {"title": "Sofa", "root": {"type": "col", "children": [LABEL]}, "inputs": {"level": {"entity": "light.sofa"}}}


def test_one_closing_brace_too_many_loses_nothing_of_the_answer():
    # What Haiku wrote in 27 of 199 recorded answers: the object ends after `root`, and `inputs` follow it.
    text = json.dumps(WHOLE)
    broken = text.replace('}, "inputs"', '}}, "inputs"', 1)
    assert broken != text
    assert draft.answer_of(broken) == WHOLE
    assert draft.answer_of(broken.replace('}}, "inputs"', '}}}, "inputs"', 1)) == WHOLE
    assert draft.answer_of(f"Here it is:\n```json\n{broken}\n```") == WHOLE
    assert draft.answer_of(text) == WHOLE


def test_an_answer_that_is_no_object_says_where_it_goes_wrong():
    text = json.dumps(WHOLE).replace('"inputs": ', '"inputs" ')
    with pytest.raises(draft.Faults) as err:
        draft.answer_of(text)
    assert "not one whole JSON object with `root`: Expecting ':' delimiter after" in str(err.value)
    assert '"inputs"' in str(err.value)


async def test_the_second_ask_names_a_card_only_where_there_is_one(home):  # noqa: F811
    lone = draft.prompt("GUIDE", home, "lamp", 400, "en", faults=["x"])
    assert "Your answer had these faults" in lone and "card above" not in lone
    assert "The card above was your answer and has these faults" in draft.prompt(
        "GUIDE", home, "lamp", 400, "en", answer(), ["x"]
    )


async def test_a_name_the_language_keeps_is_another_name_everywhere(home):  # noqa: F811
    read = {**LABEL, "text": "Layer {level} of {total}"}
    given = answer(children=[read, KEY], inputs={**answer()["inputs"], "total": {"entity": "light.sofa"}})
    node = tile_of(draft.build(home, given, allowed(home), glass=TAB))
    assert node["node"]["children"][0]["text"] == "Layer {level} of {total_value}"
    assert "total_value" in node["bindings"] and "total" not in node["bindings"]


PLAYER = {"entity": "media_player.sofa", "attribute": "state_words"}


def said_in_french(entity, state):
    return {"playing": "Lecture", "returning": "Retour à la station d'accueil"}.get(state, state)


def states_read(texts, inputs, said=said_in_french, **more):
    kids = [{"type": "label", "text": t} for t in texts]
    given = {"root": {"type": "col", "children": kids}, "inputs": inputs, **more}
    made, faults = draft_read.put_right(given, None, said)
    assert not faults and draft_read.put_right(made, None, said)[0] == made  # as it is kept, so it is read again
    return [k["text"] for k in made["root"]["children"]], made["inputs"]


def test_a_states_word_compared_with_the_plain_state_reads_the_plain_state():
    # Three of 140 recorded answers, each a music screen: "Paused" while it plays, and a key that never says pause.
    plain = {"entity": "media_player.sofa"}
    texts = ["{st=='playing'?'Playing':'Paused'}", "{'playing' != st ? 'st' : 'no'}"]
    assert states_read(texts, {"st": PLAYER}) == (texts, {"st": plain})  # its word is shown nowhere
    both = [*texts, "{st}"]
    fresh = ["{st_plain=='playing'?'Playing':'Paused'}", "{'playing' != st_plain ? 'st' : 'no'}", "{st}"]
    assert states_read(both, {"st": PLAYER}) == (fresh, {"st": PLAYER, "st_plain": plain})
    taken = states_read(both, {"st": PLAYER}, state={"st_plain": 1})
    assert taken[0][0] == "{st_2=='playing'?'Playing':'Paused'}"
    long = "living_room_media_player_state_1"
    got = states_read([f"{{{long}=='playing'?1:0}}", f"{{{long}}}"], {long: PLAYER})[1]
    assert all(len(n) <= 32 for n in got) and len(got) == 2
    for stay in ("{st=='Lecture'}", "{st=='lecture'}", "st=='playing'", "{other=='playing'}"):
        assert states_read([stay], {"st": PLAYER, "other": plain}) == ([stay], {"st": PLAYER, "other": plain})
    full = "{st=='playing'?a+b+c+d+e+f+g:st}"  # 8 keys, all the panel reads
    assert states_read([full], {"st": PLAYER})[0] == [full]


async def test_the_plain_state_is_told_from_the_word_by_home_assistants_own(home, asking):  # noqa: F811
    assert await async_setup_component(home, "weather", {})
    await home.async_block_till_done()
    home.states.async_set("weather.home", "partlycloudy", {})
    given = answer(
        children=[{**LABEL, "text": "{sky}: {sky=='partlycloudy'?'Dry':'Wet'}"}, KEY],
        inputs={**answer()["inputs"], "sky": {"entity": "weather.home", "attribute": "state_words"}},
    )
    node = tile_of(draft.build(home, given, {*allowed(home), "weather.home"}, glass=TAB))
    assert node["node"]["children"][0]["text"] == "{sky}: {sky_plain=='partlycloudy'?'Dry':'Wet'}"
    assert node["bindings"]["sky_plain"] == {"entity_id": "weather.home", "default": "–"}


def test_words_after_a_whole_answer_do_not_lose_it():
    assert draft.answer_of(json.dumps(WHOLE) + ', "note": the lamp') == WHOLE


def arc_of(spec):
    return next(n for n, _ in draft_read._dicts(tile_of(spec)["node"]) if n.get("type") == "arc")


def ring_in(root):
    made, _ = draft_read.put_right({"root": root}, {"w": 800, "h": 480, "dpi": 133})
    found = [n for n, _ in draft_read._dicts(made["root"]) if n.get("type") == "arc"]
    return found[0]["width"], found[0].get("height")


def test_a_deep_drawing_of_many_views_is_read_in_bounded_time():
    asks = " && ".join(f"page!={n}" for n in range(250))
    node = {"type": "col", "children": [{"type": "label", "text": "x"}] * 400}
    for _ in range(10):
        views = [{**node, "hidden": f"{{{asks}}}"}, {"type": "label", "text": "y", "hidden": "{page!=300}"}]
        node = {"type": "col", "width": "fill", "height": "fill", "children": views}
    began = time.monotonic()
    draft_read.put_right({"root": node}, {"w": 800, "h": 480, "dpi": 133})
    assert time.monotonic() - began < 2


def test_a_ring_given_as_a_share_is_never_wider_than_what_its_box_has():
    fill = {"width": "fill", "height": "fill"}
    ring = lambda **more: {"type": "arc", "value": {"$": "level"}, **{"width": "60%", **more}}  # noqa: E731
    key = {"type": "row", "height": 100, "width": "fill", "children": []}
    left = {"type": "box", **fill, "children": [{**ring(), "at": [50, 50]}]}
    right = {"type": "col", "width": "fill", "children": [key]}
    row = lambda *kids, **more: {"type": "row", **fill, "children": list(kids), **more}  # noqa: E731
    assert ring_in(row(left, right, gap=10)) == (237, 237)  # 60 % of half the row
    assert ring_in(row({**left, "type": "col"}, right, gap=10)) == (237, 237)
    assert ring_in(row(left, {**right, "width": 300}, gap=10, padding=20)) == (270, 270)
    assert ring_in({"type": "box", **fill, "padding": 20, "children": [ring(width="fill")]}) == (440, 440)
    assert ring_in({"type": "col", **fill, "gap": 10, "children": [ring(**fill), key]}) == (370, 370)
    assert ring_in({"type": "box", **fill, "border-width": 20, "children": [ring(width="fill")]}) == (440, 440)
    assert ring_in(row(ring(), ring())) == ("60%", None)  # two of them do not fit
    label = {
        "type": "label",
        "text": "Oven",
    }  # a line of 20 px, as the page's own check takes it; its width is not known
    assert ring_in({"type": "col", **fill, "children": [label, ring(**fill), key]}) == (338, 338)
    # A ring on one of two pages in a column has the page's room, not what the other page leaves.
    pages = [{**ring(**fill), "hidden": "{page != 0}"}, {**key, "height": 400, "hidden": "{page != 1}"}]
    assert ring_in({"type": "col", **fill, "gap": 10, "children": pages}) == (480, 480)
    assert ring_in({"type": "col", **fill, "gap": 10, "children": [*pages, key]}) == (370, 370)
    assert ring_in(row(left, label)) == ("60%", None)  # and is drawn at the size it always had


def test_an_icons_name_chosen_after_its_prefix_is_a_choice_of_whole_names():
    given = [
        "mdi:{st=='playing'?'pause':'play'}",
        "mdi:play",
        "{a?'mdi:play':'mdi:pause'}",
        "/a/{b}.png",
        "mdi:{icon}",
        "mdi:{a>0 ? icon : 'pause'}",
    ]
    kids = [{"type": "image", "src": s} for s in given]
    made, _ = draft_read.put_right({"root": {"type": "col", "children": kids}})
    assert [k["src"] for k in made["root"]["children"]] == [
        "{st=='playing'?'mdi:pause':'mdi:play'}", *given[1:],
    ]  # fmt: skip


def test_a_repeat_keeps_its_own_count_and_a_text_its_words():
    made, _ = draft_read.put_right(
        {
            "root": {
                "type": "box",
                "children": [
                    {"type": "repeat", "count": 4, "children": [{"type": "box", "width": "{i/total*100*1%}"}]},
                    {"type": "label", "text": "{total=='total'?'total':total} total"},
                    {
                        "type": "box",
                        "bind": {"$": "total", "min": 0, "max": 9},
                        "on": {"tap": {"set": {"total": "{total+1}"}}},
                    },
                ],
            },
            "state": {"total": 3, "total_value": 1},
        }
    )
    repeat, label, box = made["root"]["children"]
    assert repeat["children"][0]["width"] == "{i/total*100*1%}"
    assert label["text"] == "{total_now=='total'?'total':total_now} total"
    assert box["bind"] == {"$": "total_now", "min": 0, "max": 9} and box["on"] == {
        "tap": {"set": {"total_now": "{total_now+1}"}}
    }
    assert made["state"] == {"total_now": 3, "total_value": 1}


def test_a_place_with_a_percent_sign_is_that_percent():
    root = {"type": "box", "children": [{**LABEL, "at": ["20.7%", "6.8 %"]}, {**LABEL, "at": [5, "{level}"]}]}
    made, faults = draft_read.put_right({"root": root})
    assert [k["at"] for k in made["root"]["children"]] == [[20.7, 6.8], [5, "{level}"]] and not faults


def test_a_size_written_as_a_text_is_that_many_pixels():
    root = {"type": "col", "gap": "12", "children": [{"type": "row", "height": "150", "width": "80px"}, LABEL]}
    made, _ = draft_read.put_right({"root": root})
    assert made["root"]["gap"] == 12 and made["root"]["children"][0] == {"type": "row", "height": 150, "width": 80}
    part = {"root": {**root, "gap": "6.5", "padding": 6.5, "children": [{"type": "row", "height": "42.2px"}]}}
    made = draft_read.put_right(part)[0]["root"]  # whole px, never a touch size a pixel short
    assert (made["gap"], made["padding"], made["children"][0]["height"]) == (7, 7, 42)
    kept = {"type": "box", "width": "50%", "height": "7mm", "padding": "2mm"}
    assert draft_read.put_right({"root": {**root, "children": [kept]}})[0]["root"]["children"] == [kept]


def test_a_bar_shows_the_value_it_was_bound_to():
    level = {"$": "level", "min": 0, "max": 100}
    kids = [{"type": "bar", "bind": level}, {"type": "slider", "bind": level}]
    made, faults = draft_read.put_right({"root": {"type": "col", "children": kids}})
    assert made["root"]["children"] == [{"type": "bar", "value": level}, kids[1]] and not faults


def test_an_anchor_outside_a_drawn_group_is_reckoned_into_the_place_or_said():
    kids = [
        {**LABEL, "at": [26, 9], "anchor": [100, 50]},
        {"type": "row", "at": [29, 65], "anchor": [0, 50], "width": "40%", "height": 60, "children": []},
        {"type": "box", "at": [0, 50], "anchor": [0, 50], "width": 77, "height": 44, "children": []},
        {"type": "shapes", "at": [50, 50], "width": "100%", "height": "100%",
         "children": [{**LABEL, "at": [5, 5], "anchor": [0, 0]}]},
    ]  # fmt: skip
    made, faults = draft_read.put_right({"root": {"type": "box", "children": kids}}, draft.glass_room(TAB))
    text, row, box, group = made["root"]["children"]
    assert "anchor" not in text and text["at"] == [14, 9] and text["width"] == "24%" and text["text-align"] == "end"
    assert row["at"] == [49, 65] and box["at"] == [round(77 / 773 * 50, 2), 50] and not faults
    assert group["children"][0]["anchor"] == [0, 0]  # there it is what the engine reads
    loose = {"type": "row", "at": [29, 65], "anchor": [0, 50], "children": []}
    _, faults = draft_read.put_right({"root": {"type": "box", "children": [loose]}})
    assert len(faults) == 1 and "`anchor`, which only a child of `shapes` has" in faults[0]


@pytest.mark.parametrize(
    "size", [{"width": "fill"}, {"width": "fill", "height": "fill"}, {"width": "90%"}, {"width": 435}]
)
@pytest.mark.parametrize("edge", [{}, {"gap": "2mm", "padding": "3mm"}, {"style": {"border-width": 20}}])
async def test_a_ring_between_a_title_and_a_key_is_as_large_as_the_room_they_leave(home, size, edge):  # noqa: F811
    title = {"type": "label", "text": "Oven", "width": "fill"}
    arc = {"type": "arc", "value": {"$": "level"}, **size}
    page = answer(children=[title, arc, KEY])
    page["root"] |= edge
    spec = draft.build(home, page, allowed(home), glass=TAB)
    ring = arc_of(spec)
    assert draft.spec_overflow(spec, TAB) == 0 and 200 < ring["width"] == ring["height"]
    small = answer(children=[title, {**arc, "width": 150}, KEY])  # a size that fits is the one written
    small["root"] |= edge
    ring = arc_of(draft.build(home, small, allowed(home), glass=TAB))
    assert ring["width"] == 150


RING = {"type": "arc", "value": {"$": "level"}}


async def test_an_absurd_size_is_no_crash(home):  # noqa: F811
    for size in (1e308, 10**400, float("inf"), "9" * 400 + "%", "9" * 400 + "mm", -(10**400)):
        for ring in ({**RING, "width": "0%"}, {**RING, "width": size}, {**RING, "width": "fill", "height": size}):
            box = {"type": "box", "width": size, "height": size, "padding": size, "children": [ring]}
            kids = [{**LABEL, "height": size, "margin": size}, box, KEY]
            with contextlib.suppress(draft.Faults):  # said to the AI, which gets its second try
                draft.build(home, answer(children=kids), allowed(home), glass=TAB)


async def test_a_slider_above_a_ring_is_reckoned_as_high_as_it_is_drawn(home):  # noqa: F811
    slider = {"type": "slider", "id": "dim", "bind": {"$": "level", "min": 0, "max": 100}, "on": {"change": "dim"}}
    controls = {**answer()["controls"], "dim": {"entity": "light.sofa", "do": "set_brightness"}}
    boxed = {"type": "col", "width": "fill", "gap": 4, "children": [slider]}
    for above in ({**slider, "height": 14}, slider, boxed):
        ring = {**RING, "width": "fill", "height": "fill"}
        spec = draft.build(home, answer(children=[above, ring, KEY], controls=controls), allowed(home), glass=TAB)
        assert draft.spec_overflow(spec, TAB) == 0 and arc_of(spec)["width"] > 200


def test_a_rings_own_height_margin_and_limit_and_its_boxs_count():
    fill = {"width": "fill", "height": "fill"}
    in_box = lambda ring, **more: ring_in({"type": "box", **fill, **more, "children": [{**RING, **ring}]})  # noqa: E731
    assert in_box({"width": "60%", "height": "40mm"}) == (209, 209)  # 40 mm at 133 dpi
    assert in_box({"width": "fill", "margin": 20}) == (440, 440)
    assert in_box({"width": "fill", "margin-top": 30}) == (450, 450)
    assert in_box({"width": "fill", "max-width": 200}) == (200, 200)
    assert in_box({"width": 300, "max-height": "30mm"}) == (157, 157)
    key = {"type": "row", "height": 100, "width": "fill", "margin": 10, "children": []}
    assert ring_in({"type": "col", **fill, "gap": 0, "children": [{**RING, **fill}, key]}) == (360, 360)
    inner = {"type": "box", **fill, "max-height": 250, "margin": 5, "children": [{**RING, "width": "fill"}]}
    assert ring_in({"type": "box", **fill, "children": [inner]}) == (250, 250)


async def test_an_icons_name_that_does_not_exist_is_left_out_also_inside_a_choice(home):  # noqa: F811
    def drawn(src):
        image = {"type": "image", "src": src, "alt": "x", "width": 24, "height": 24}
        spec = draft.build(home, answer(children=[LABEL, image, KEY]), allowed(home), glass=TAB)
        return [n["src"] for n, _ in draft_read._dicts(tile_of(spec)["node"]) if n.get("type") == "image"]

    assert drawn("{level>0?'mdi:zzqq':'mdi:play'}") == ["{level>0?'':'mdi:play'}"]
    assert drawn("mdi:{level>0?'play':'zzqq'}") == ["{level>0?'mdi:play':''}"]
    assert drawn("{level>0?'mdi:zzqq':'mdi:zzqr'}") == [] == drawn("mdi:zzqq")
    kept = "{level=='mdi:zzqq'?'mdi:play':'mdi:pause'}"  # compared with, not drawn
    assert drawn(kept) == [kept] and drawn("{level>0?'':'mdi:play'}") == ["{level>0?'':'mdi:play'}"]


@pytest.mark.parametrize("room", [{"width": "fill", "height": "fill"}, {"width": "fill", "padding": "4mm"}, {}])
@pytest.mark.parametrize("around", ["col", "row", "box"])
async def test_an_anchor_beside_what_only_the_panel_can_measure_is_built(home, room, around):  # noqa: F811
    low = {"type": "box", "at": [10, 20], "anchor": [0, 0], "width": 100, "height": 60, "children": []}
    title = {"type": "label", "text": "Boiler"}
    kids = [title, {"type": "box", **room, "children": [low]}, KEY]
    page = {"type": around, "gap": "2mm", "width": "fill", "height": "fill", "children": kids}
    made, faults = draft_read.put_right({"root": page}, draft.glass_room(TAB))
    kept = made["root"]["children"][1]["children"][0]
    assert not faults and "anchor" not in kept and kept["at"][0] >= 10
    draft.build(home, answer(children=kids), allowed(home), glass=TAB)


async def test_a_value_past_what_the_panel_reads_is_refused_with_its_reason(home):  # noqa: F811
    choice = lambda n: "{" + "".join(f"level=='a{i}'?'b{i}':" for i in range(n)) + "''}"  # noqa: E731
    assert texts_named(choice(4)) == (1, 10) and texts_named("{level}") == (1, 1) and texts_named("a {level}") == (1, 2)
    draft.build(home, answer(children=[{**LABEL, "text": choice(5)}, KEY]), allowed(home))  # 12: the most it reads
    with pytest.raises(draft.Faults) as err:
        draft.build(home, answer(children=[{**LABEL, "text": choice(6)}, KEY]), allowed(home))
    assert "names 14 texts and keys, and the panel reads 12: use `state_words`" in str(err.value)


async def test_a_moment_is_said_as_a_person_says_it(home, freezer):  # noqa: F811
    from custom_components.lumilang.bindings import async_values, parse_bindings

    await home.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to("2026-12-29T10:00:00+00:00")
    home.states.async_set(
        "calendar.room",
        "on",
        {"start_time": "2026-12-29 13:30:00", "end_time": "2026-12-30 09:05:00", "day": "2026-12-31"},
    )
    home.states.async_set("sensor.next", "2026-12-29T11:15:00+00:00", {"device_class": "timestamp"})
    home.states.async_set("sensor.later", "unavailable", {"device_class": "timestamp"})
    home.states.async_set("input_datetime.wake", "07:00:00", {"has_time": True})
    may = {*allowed(home), "calendar.room", "sensor.next", "sensor.later", "input_datetime.wake"}
    specs = {
        "start": {"entity": "calendar.room", "attribute": "start_time"},
        "end": {"entity": "calendar.room", "attribute": "end_time"},
        "day": {"entity": "calendar.room", "attribute": "day"},
        "next": {"entity": "sensor.next"},
        "later": {"entity": "sensor.later"},
        "wake": {"entity": "input_datetime.wake"},
    }
    said = lambda: async_values(  # noqa: E731
        home, parse_bindings(home, {n: draft._input(home, n, s, may) for n, s in specs.items()})
    )
    assert said() == {
        "start": "13:30", "end": "30 Dec 09:05", "day": "31 Dec", "next": "12:15", "later": "–", "wake": "07:00"
    }  # fmt: skip
    home.config.language = "de"
    assert (said()["end"], said()["day"]) == ("30.12. 09:05", "31.12.")


async def test_a_meeting_says_its_day_once_and_not_when_it_is_today(home, freezer):  # noqa: F811
    from custom_components.lumilang.bindings import async_values, parse_bindings

    await home.config.async_set_time_zone("Europe/Berlin")
    times = {"start_time": "2026-12-30 13:30:00", "end_time": "2026-12-30 14:30:00"}
    home.states.async_set("calendar.room", "on", times)
    kids = [{**LABEL, "text": "{start} - {end}"}, KEY]
    both = {
        **answer()["inputs"],
        "start": {"entity": "calendar.room", "attribute": "start_time"},
        "end": {"entity": "calendar.room", "attribute": "end_time"},
    }

    def said(inputs):
        node = tile_of(draft.build(home, answer(children=kids, inputs=inputs), {*allowed(home), "calendar.room"}))
        values = async_values(home, parse_bindings(home, node["bindings"]))
        return values["start"], values["end"]

    freezer.move_to("2026-12-29T10:00:00+00:00")
    assert said(both) == ("30 Dec 13:30", "14:30")
    alone = {**both, "start": {"entity": "light.sofa"}}
    assert said(alone)[1] == "30 Dec 14:30"  # nothing else says the day
    kids[0] = {**LABEL, "text": "until {end}", "text-align": "start"}
    assert said(both)[1] == "30 Dec 14:30"  # the start is read, but not shown
    kids[0] = {**LABEL, "text": "{start} - {end}"}
    freezer.move_to("2026-12-30T10:00:00+00:00")
    assert said(both) == ("13:30", "14:30")
    home.states.async_set("calendar.room", "on", {**times, "end_time": "2026-12-31 01:00:00"})
    assert said(both) == ("13:30", "31 Dec 01:00")


@pytest.mark.parametrize(
    ("entity", "state", "attributes", "attribute"),
    [
        ("sensor.wash", "00:45:10", {"device_class": "duration"}, None),
        ("sensor.wash", "00:45:10", {"unit_of_measurement": "h"}, None),
        ("sensor.wash_time_remaining", "00:45:10", {}, None),
        ("timer.eggs", "active", {"remaining": "00:45:10"}, "remaining"),
        ("sensor.wash", "on", {"duration": "00:45:10"}, "duration"),
        ("sensor.oven", "on", {"cook_time": "00:45:10"}, "cook_time"),
        ("sensor.wash_run_time", "00:45:10", {}, None),
    ],
)
async def test_how_long_something_takes_is_no_time_of_day(home, entity, state, attributes, attribute):  # noqa: F811
    from custom_components.lumilang.bindings import async_values, parse_bindings

    home.states.async_set(entity, state, attributes)
    read = {"entity": entity, **({"attribute": attribute} if attribute else {})}
    got = draft._input(home, "left", read, {entity})
    assert async_values(home, parse_bindings(home, {"left": got})) == {"left": "00:45:10"}


async def test_a_time_of_day_stays_one(home):  # noqa: F811
    for name in ("end_time", "next_start_time", "wake_up_time", "sunset_time", "next_dose_time", "pickup_time", "at"):
        home.states.async_set("sensor.day", "on", {name: "07:30:00"})
        got = draft._input(home, "t", {"entity": "sensor.day", "attribute": name}, {"sensor.day"})
        assert "v[:5]" in got["template"]


async def test_a_slider_has_the_colour_the_answer_names(home):  # noqa: F811
    """All 66 sliders of 50 recorded answers named one, most a hex, and were drawn in the theme's blue."""
    bind = {"$": "level", "min": 0, "max": 100}

    def looks(**more):
        slider = {"type": "slider", "id": "s", "bind": bind, "on": {"change": "go"}, **more}
        given = answer(children=[slider], controls={"go": {"entity": "light.sofa", "do": "set_brightness"}})
        track = tile_of(draft.build(home, given, allowed(home), glass=TAB))["node"]["children"][0]
        filling = track["children"][0]
        grip = filling["children"][0]["style"]["background-color"]
        return track["style"], filling["style"]["background-color"], grip

    assert looks() == ({"background-color": "accent_tint"} | R12, "accent", "surface-1")
    assert looks(color="light") == ({"background-color": "light_tint"} | R12, "light", "surface-1")
    amber = {"background-color": "#ffc465", "background-opacity": 20}
    assert looks(color="#ffc465") == (amber | R12, "#ffc465", "#000000")
    assert looks(style={"color": "#ffc465"}) == looks(color="#ffc465")
    dark = looks(color="#4a1d7a", **{"background-color": "#120c08"})
    assert dark == ({"background-color": "#120c08"} | R12, "#4a1d7a", "#ffffff")
    picked = "{level > 0 ? '#ffc465' : 'muted'}"
    assert looks(color=picked)[1] == picked
    for wrong in ("amber", "{level}", "{level > 0 ? 'amber' : 'muted'}", "#ffc4", 7):
        assert looks(color=wrong)[1] == "accent"


async def test_a_ring_on_a_page_is_the_one_the_answer_draws(home):  # noqa: F811
    own = {"arc-color": "#ff7a2e", "track-color": "#343b44", "arc-width": 22, "from": 270, "to": 270}
    ring = {"type": "arc", "width": 212, "height": 212, "value": {"$": "level", "min": 0, "max": 100}, **own}
    drawn = lambda glass: tile_of(draft.build(home, answer(children=[ring, KEY]), allowed(home), glass=glass))[  # noqa: E731
        "node"
    ]["children"][0]
    page, card = drawn(TAB), drawn(None)
    assert page["width"] == page["height"] == 212 and page["style"] == {**own, "arc-knob": False}
    room = draft.glass_room(TAB)
    for wide, high, px in (
        ("30mm", None, 157), ("212", None, 212), ("20%", None, int(room["w"] * 0.2)),
        ("60%", "40%", int(room["h"] * 0.4)),
        ("fill", None, int(room["h"])),
    ):  # fmt: skip
        ring |= {"width": wide, "height": high, "arc-width": "22"}
        page = drawn(TAB)
        assert (page["width"], page["height"]) == (px, px), wide  # a square: a ring in any other stands in its corner
        assert page["style"]["arc-width"] == 22
    assert card["width"] == 120 and (card["style"]["arc-color"], card["style"]["arc-width"]) == ("#ff7a2e", 10)


async def test_a_page_a_pixel_too_tall_is_made_to_fit_without_a_second_request(home, asking):  # noqa: F811
    room = draft.glass_room(TAB)["h"]
    rows = lambda high: [{"type": "box", "height": high, "children": []}, LABEL, KEY]  # noqa: E731
    tall = lambda high: {**answer()["root"], "type": "col", "gap": 10, "padding": 12, "children": rows(high)}  # noqa: E731
    over = lambda high: draft.overflow(tall(high), TAB)  # noqa: E731
    high = next(h for h in range(100, room) if over(h) == 1)
    ai = Ai({**answer(), "root": tall(high)})
    said = await asking(ai, glass=TAB)
    assert len(ai.asked) == 1 and "scrolls" not in said[-1]["made"] and not said[-1]["made"]["mended"]
    written = {**answer(), "root": {**tall(high), "gap": "10"}}
    ai = Ai(written)
    said = await asking(ai, glass=TAB)
    assert len(ai.asked) == 1 and "scrolls" not in said[-1]["made"]
    ai = Ai({**answer(), "controls": {}}, written)  # the second answer is made to fit as well
    said = await asking(ai, glass=TAB)
    assert len(ai.asked) == 2 and "scrolls" not in said[-1]["made"]
    ai = Ai(*[{**answer(), "root": tall(high + 40)}] * 2)  # more than its gaps hold: the AI is asked, as before
    await asking(ai, glass=TAB)
    assert len(ai.asked) == 2


async def test_a_state_is_readable_as_a_word(home):  # noqa: F811
    from custom_components.lumilang.bindings import async_values, parse_bindings

    assert await async_setup_component(home, "weather", {})
    await home.async_block_till_done()
    home.states.async_set("weather.home", "partlycloudy", {})
    word = {"entity": "weather.home", "attribute": "state_words"}
    got = draft._input(home, "sky", word, {"weather.home"})
    assert async_values(home, parse_bindings(home, {"sky": got})) == {"sky": "Partly cloudy"}
    home.states.async_set("weather.home", "unavailable", {})
    assert async_values(home, parse_bindings(home, {"sky": got})) == {"sky": "–"}


SKY = {
    "type": "box", "width": "fill", "height": "fill",
    "style": {"background-color": "#123456", "gradient-to": "#345678"}, "children": [LABEL],
}  # fmt: skip


@pytest.mark.parametrize(
    ("colour", "ink"),
    [
        ("#123456", "#ffffff"),
        ("#f0f0e0", "#000000"),
        ("surface-1", "fg"),
        ("accent", "on-accent"),
        ("{busy=='on'?'#2e1114':'#0e2a1f'}", "#ffffff"),
        ("{busy == 'on'?'#2e1114':'#ffffff'}", None),
        ("{on==1?'heat':'bg'}", None),
        ("{x}", None),
    ],
)
def test_the_time_over_a_drawing_is_in_a_colour_read_on_its_ground(colour, ink):
    assert spec._ink({"background-color": colour, "gradient-direction": "to-bottom"}) == ink


def test_a_ground_of_the_drawings_own_is_the_whole_glass():
    looks = {"background-color": "#123456", "gradient-to": "#345678"}
    grounded = lambda node, header="none": spec._grounded(  # noqa: E731
        [{"type": "col", "children": [node]}], spec.Lay(header=header)
    )
    content, ground = grounded(SKY)
    assert ground == looks and content[0]["children"][0]["style"] == {}  # painted once, on the glass
    state = {"background-color": "{on==1?'#112233':'bg'}"}  # a ground that follows the house is the glass's too
    assert grounded({**SKY, "style": state})[1] == state
    assert grounded(SKY, "status")[1] == looks  # under the time too, which then takes the colour read on it
    assert SKY["style"] == looks  # the answer itself is not touched
    for node, header in (
        ({**SKY, "style": {**looks, "gradient-to": "#ffffff"}}, "status"),  # no one colour of the time is read on it
        ({**SKY, "style": {"background-color": "heat"}}, "title"),
        ({**SKY, "style": {**looks, "border-radius": 12}}, "none"),  # a card, not a ground
        ({**SKY, "height": 100}, "none"),
        ({**SKY, "style": {"color": "fg"}}, "none"),
    ):
        content, ground = grounded(node, header)
        assert ground is None and content[0]["children"][0] is node


ROW = {"type": "row", "width": "fill", "gap": 8, "children": [LABEL, {**LABEL, "text": "Bed"}]}
NAME, VALUE = {**LABEL, "text": "Nozzle"}, {**LABEL, "text": "{level} °C"}
PICTURE = {"type": "image", "src": "{cam}", "alt": "cam", "width": "fill", "height": "fill"}
GAUGE = {"type": "arc", "width": 120, "height": 120, "value": {"$": "level", "min": 0, "max": 100}}


def read(root):
    return draft_read.put_right({"root": {"type": "col", "children": [root]}}, draft.glass_room(TAB))[0]["root"][
        "children"
    ][0]


def test_texts_that_lie_on_each_other_in_a_box_stand_under_each_other():
    # What Haiku 4.5 drew: five rows in a box, read as one unreadable line.
    rows = [{**ROW, "align": "center", "gap": gap} for gap in (8, 9, 7)]
    box = {"type": "box", "at": [85, 85], "width": 200, "height": 40, "gap": 6, "children": rows}
    got = read(box)
    assert got["type"] == "col" and len(got["children"]) == 3 and got["at"] == [85, 85]
    assert got["height"] == "hug", "as high as all of them, not as one"
    assert read({**box, "height": 200})["height"] == 200
    frame = {"type": "box", "width": "fill", "height": 200, "children": [PICTURE, box]}
    x, y = (kid := read(frame)["children"][1])["at"]
    high = spec.drawn_size(kid, 133)[1]
    assert x == 85 and y < 85 and y / 100 * 200 + high / 2 <= 200.5, "its last line is not cut"
    assert read({**frame, "height": 400})["children"][1]["at"] == [85, 85]
    got = read({"type": "box", "width": 120, "height": 120, "align": "center", "children": [GAUGE, NAME, VALUE]})
    assert [k["type"] for k in got["children"]] == ["arc", "col"], "the ring stays under its texts"
    assert got["children"][1]["align"] == "center" and got["children"][1]["children"] == [NAME, VALUE]


@pytest.mark.parametrize(
    "children",
    [
        [PICTURE, NAME],
        [PICTURE, {**NAME, "at": [50, 90]}, {**VALUE, "at": [10, 10]}],
        [{**ROW, "height": "fill"}, {**VALUE, "at": [95, 5]}],
        [GAUGE, {**VALUE, "at": [50, 50]}, {**NAME, "at": [50, 70]}],
        [GAUGE, VALUE],
        [{"type": "col", "height": "fill", "justify": j, "children": [NAME]} for j in ("start", "end")],
        [{**NAME, "hidden": "{level == 0}"}, {**VALUE, "hidden": "{level != 0}"}],
        [NAME, {**NAME}],
        [{**NAME, "align": "start"}, {**VALUE, "align": "end"}],
        [{"type": "shapes", "width": "100%", "height": "100%", "children": [NAME, VALUE]}, VALUE],
    ],
    ids=["label-on-picture", "two-placed", "badge", "gauge", "ring", "top-and-end", "turns", "shadow", "ends", "drawn"],
)
def test_layers_that_are_meant_stay_layers(children):
    box = {"type": "box", "width": 200, "height": 200, "gap": 4, "children": children}
    assert read(box) == box


def test_the_highest_picture_makes_room_and_keeps_most_of_itself():
    high = lambda h, **more: {**PICTURE, "height": h, **more}  # noqa: E731
    col = lambda *kids: {"type": "col", "children": list(kids)}  # noqa: E731
    less = lambda root, over: draft_read.smaller_picture(root, over, 133)  # noqa: E731
    assert less(col(high(240), high(120), LABEL), 69) == col(high(171), high(120), LABEL)
    assert less(col(high(240), LABEL), 131) is None, "too little of it would stay"
    assert less(col(high(110), LABEL), 20) is None
    assert less(col(high(240, src="mdi:fan"), LABEL), 20) is None, "an icon is no picture"
    frame = {"type": "box", "width": "fill", "height": 240, "children": [PICTURE, {**LABEL, "at": [50, 90]}]}
    assert less(col(frame), 60)["children"][0]["height"] == 180
    same = {**frame, "children": [high(240)]}
    assert less(col(same), 60) == col({**same, "height": 180, "children": [high(180)]}), "a frame and what fills it"
    full = {**frame, "children": [PICTURE, {"type": "box", "height": 200}]}
    assert less(col(full), 60) is None, "a part would be cut"
