"""A screen the AI draws for a panel's glass looks as good as a designed one: the room it is told of, its own faces, the
locks and checks in code, short names.  @req HA-257"""

import json
import math
from pathlib import Path
from unittest.mock import patch

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import draft
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.display import BOARDS, Display
from custom_components.lumilang.spec import HEADERS, Grid

from .test_draft import KEY, LABEL, Ai, allowed, answer, asking, home, tile_of, ws  # noqa: F401

DLC = {"w": 480, "h": 320, "dpi": 165}
TAB = {"w": 800, "h": 480, "dpi": 133}
ROUND = {"w": 466, "h": 466, "dpi": 326, "shape": "round"}
HERE = Path(draft.__file__).parent


def test_the_room_is_the_one_the_panel_lays_a_page_out_in():
    room = draft.glass_room(DLC)
    assert (room["w"], room["h"]) == (447, 266)  # edge, dots' band and the header every panel shows by default
    assert room["touch"] == {6.5: 43, 9: 59, 10: 65}  # a touch size is never a pixel short
    wide = draft.glass_room(TAB)
    assert (wide["w"], wide["h"], wide["touch"][6.5]) == (773, 435, 35)  # 6.5 mm of another density
    cut = draft.glass_room(ROUND)
    assert cut["round"] and cut["w"] == cut["h"] < 466 * 0.71  # the square inside the circle


def test_a_design_with_a_header_leaves_its_pages_less_room():
    plain, headed = draft.glass_room(DLC), draft.glass_room({**DLC, "header": "status"})
    assert plain == headed  # a design that names none has the panel's default one, the status
    bare = draft.glass_room({**DLC, "header": "none"})
    assert bare["h"] == 278 and plain["h"] == 266 and bare["w"] == plain["w"]  # the strip over the grid


@pytest.mark.parametrize("header", [None, "status", "title", "none"])
@pytest.mark.parametrize("name", sorted(BOARDS))
def test_the_room_is_what_the_panels_own_grid_gives_on_every_supported_size(name, header):
    """No second formula: what the AI is told is the same Grid the panel lays out with, from its own header default."""
    board = BOARDS[name]
    glass = {"w": board.w, "h": board.h, "dpi": board.dpi, "shape": board.shape} | (
        {"header": header} if header else {}
    )
    grid = Grid.for_display(Display(board.w, board.h, board.dpi, board.shape), header or HEADERS[0]).focused()
    room = draft.glass_room(glass)
    assert room["h"] == math.floor(grid.room_mm * board.dpi / 25.4 + 1e-6)
    assert room["w"] == math.floor(grid.width(grid.columns) * board.dpi / 25.4 + 1e-6)


async def test_the_request_names_the_room_in_px_and_mm_for_that_panel(home):  # noqa: F811
    text = draft.prompt("GUIDE", home, "lamp", 400, "de", glass=TAB)
    assert "773 x 435 px" in text and "at 133 dpi" in text and "6.5 mm = 35 px" in text and "`de`" in text
    assert "The card is" not in text
    assert "The card is 400 px wide" in draft.prompt("GUIDE", home, "lamp", 400, "de")  # a card says what it said


async def test_a_page_is_asked_with_the_page_guide_and_a_card_with_the_card_guide(asking):  # noqa: F811
    async def sees(**more):
        ai = Ai(answer())
        await asking(ai, **more)
        return ai.asked[0]

    page, card = await sees(glass=DLC), await sees()
    assert "drawing area is 447 x 266 px" in page and "The card is 400 px wide" in card
    assert page.startswith("# How to make a screen (style)") and card.startswith("# How to make a screen (style)")
    assert "Here: a page, the whole glass of one panel" in page and "Here: a card on a Home Assistant dashboard" in card


def test_the_page_guide_leaves_the_look_to_the_wish_and_the_locks_to_the_code():
    guide = (HERE / "draft_page_guide.md").read_text()  # generated: lumilang/private-mcp instructions/
    assert '"border-radius":12' not in guide and "surface-1` card with one" not in guide  # no recipe to copy
    assert 'hidden":"{busy}"' not in guide and "{!busy}" not in guide  # the code locks, the answer need not
    assert "2 to 4 words" in guide and "camera" not in guide  # a drawing has no camera input here
    assert "Shapes: what is only looked at" in guide  # a page is told how to draw, as the website's AI is
    assert len(guide.encode()) < 21_100  # the whole style and the drawing part; the card's text leaves them out


def test_the_page_guide_says_when_a_page_becomes_several_and_a_card_stays_one():
    page, card = ((HERE / name).read_text() for name in ("draft_page_guide.md", "draft_guide.md"))
    assert "## One page or several" in page and '"set":{"page":1}' in page and "lie in one `box`" in page
    assert "One job stays one page:" in page and "must work at once" in page
    assert "A card is one page" in card and "## One page or several" not in card


async def test_pages_in_one_box_are_built_and_reckoned_one_at_a_time(home):  # noqa: F811
    def page(n):
        key = {**KEY, "id": f"go{n}", "height": 180}
        size = {"at": [50, 50], "width": "100%", "height": "100%"}
        return {"type": "col", **size, "hidden": f"{{page != {n}}}", "children": [LABEL, key]}

    box = {"type": "box", "width": "fill", "height": "fill", "children": [page(0), page(1)]}
    keys = [{**KEY, "id": f"to{n}", "on": {"tap": {"set": {"page": n}}}} for n in (0, 1)]
    bar = {"type": "row", "width": "fill", "children": keys}
    pages = answer(children=[box, bar], state={"page": 0})
    built = draft.build(home, pages, allowed(home), glass=DLC)
    assert draft.overflow(tile_of(built)["node"], DLC) == 0  # two pages of 180 px: only one shows
    both = answer(children=[{**KEY, "id": f"go{n}", "height": 180} for n in (0, 1)])
    assert draft.overflow(tile_of(draft.build(home, both, allowed(home), glass=DLC))["node"], DLC) > 0  # on one page
    text = json.dumps(built)
    assert '"{page != 1}"' in text and '"page": 1' in text  # the pages and their keys reach the document


async def test_a_page_keeps_the_faces_the_panel_draws_and_a_card_does_not(home):  # noqa: F811
    big = {**LABEL, "font": "numeral", "text": "{level} %"}
    given = answer(children=[big, KEY])
    face = lambda spec: tile_of(spec)["node"]["children"][0]["style"]["font"]  # noqa: E731
    assert face(draft.build(home, given, allowed(home), glass=DLC)) == "numeral"
    assert face(draft.build(home, given, allowed(home))) == "title"


async def test_a_slider_is_6_5_mm_high_on_the_glass_it_is_drawn_for(home):  # noqa: F811
    slider = {"type": "slider", "id": "s", "bind": {"$": "level", "min": 0, "max": 100}, "on": {"change": "go"}}
    given = answer(children=[LABEL, slider], controls={"go": {"entity": "light.sofa", "do": "set_brightness"}})
    height = lambda spec: tile_of(spec)["node"]["children"][1]["height"]  # noqa: E731
    assert height(draft.build(home, given, allowed(home), glass=TAB)) == 35
    assert height(draft.build(home, given, allowed(home), glass=DLC)) == 43
    assert height(draft.build(home, given, allowed(home))) == draft.SLIDER_PX


@pytest.fixture
async def printer(home):  # noqa: F811
    """A printer that is one device: a status that says it prints, buttons that move it and one that stops it."""
    entry = MockConfigEntry(domain="test_printer")
    entry.add_to_hass(home)
    device = dr.async_get(home).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("test_printer", "1")}, name="Printer"
    )
    states = {
        "sensor.printer_status": ("printing", {"friendly_name": "Printer status", "options": ["idle", "printing"]}),
        "sensor.printer_nozzle": ("212", {"friendly_name": "Printer nozzle"}),
        "button.printer_home": ("unknown", {"friendly_name": "Printer home"}),
        "button.printer_x_plus": ("unknown", {"friendly_name": "Printer x plus"}),
        "button.printer_stop": ("unknown", {"friendly_name": "Printer stop"}),
    }
    for entity in states:  # registered before it has a state, or Home Assistant takes its id as another's
        domain, _, name = entity.partition(".")
        er.async_get(home).async_get_or_create(
            domain, "test_printer", name, suggested_object_id=name, config_entry=entry, device_id=device.id
        )
    for entity, (state, attributes) in states.items():
        home.states.async_set(entity, state, attributes)
        async_expose_entity(home, "conversation", entity, True)
    return home


def _keys(*names):
    return [{**KEY, "id": n, "on": {"tap": {"emit": n}}, "children": [{**LABEL, "text": n}]} for n in names], {
        n: {"entity": f"button.printer_{n}", "do": "press"} for n in names
    }


def _built(printer, *names, glass=DLC, **more):
    keys, controls = _keys(*names)
    given = answer(inputs={}, controls=controls, children=keys, **more)
    return draft.build(printer, given, allowed(printer), glass=glass)


async def test_a_key_that_moves_a_printer_is_drawn_locked_while_it_prints(printer):
    spec = _built(printer, "home", "stop")
    tile = tile_of(spec)
    kids = tile["node"]["children"]
    live, dim = (
        [k for k in kids if k.get("hidden") == "{home_works==1}"],
        [k for k in kids if k.get("hidden") == "{home_works==0}"],
    )
    assert len(live) == len(dim) == 1 and live[0]["on"] == {"tap": {"emit": "home"}}
    assert "on" not in dim[0] and "id" not in dim[0] and dim[0]["style"]["opacity"] == 40  # it cannot be pressed
    assert tile["bindings"]["home_works"] == {
        "template": "{{ 1 if states('sensor.printer_status') | lower in ['cleaning', 'closing', 'homing', 'moving', "
        "'opening', 'printing', 'returning', 'running'] else 0 }}"
    }
    stop = [k for k in kids if k.get("id") == "stop"]
    assert len(stop) == 1 and "hidden" not in stop[0]  # stop and pause stay live
    assert "stop_works" not in tile["bindings"]


async def test_the_lock_follows_the_device_and_asks_nothing_of_the_answer(printer):
    printer.states.async_set(
        "sensor.printer_status", "idle", {"friendly_name": "Printer status", "options": ["idle", "printing"]}
    )
    spec = _built(printer, "home")  # it still gets its twin: the live key is shown while the state is idle
    assert "home_works" in tile_of(spec)["bindings"]
    async_expose_entity(printer, "conversation", "sensor.printer_status", False)
    assert "home_works" not in tile_of(_built(printer, "home"))["bindings"]  # a device not shared tells nothing


async def test_a_screen_drawn_while_the_printer_is_idle_still_locks_when_a_print_starts(printer):
    printer.states.async_set("sensor.printer_status", "idle", {"friendly_name": "Printer status"})  # no `options`
    assert "home_works" in tile_of(_built(printer, "home"))["bindings"]


async def test_a_key_drawn_away_for_good_is_left_alone(printer):
    keys, controls = _keys("home")
    keys[0]["hidden"] = True
    given = answer(inputs={}, controls=controls, children=keys)
    kids = tile_of(draft.build(printer, given, allowed(printer), glass=DLC))["node"]["children"]
    assert [k.get("hidden") for k in kids if k.get("id") == "home"] == [True]


async def test_a_locked_key_that_shows_only_sometimes_stays_hidden_while_the_printer_works(printer):
    keys, controls = _keys("home")
    keys[0]["hidden"] = "{tab!=1}"
    given = answer(inputs={}, controls=controls, children=keys, state={"tab": 0})
    kids = tile_of(draft.build(printer, given, allowed(printer), glass=DLC))["node"]["children"]
    assert [k["hidden"] for k in kids if "hidden" in k] == [
        "{(tab!=1) || home_works==1}",
        "{(tab!=1) || home_works==0}",
    ]


def test_a_title_keeps_a_word_that_ends_at_the_limit():
    word = "x" * (draft.TITLE_MOST - 5)
    assert draft.title_of({"title": f"{word} four more"}) == f"{word} four"


async def test_a_button_of_no_device_is_not_locked(home):  # noqa: F811
    home.states.async_set("button.lone", "unknown", {"friendly_name": "Lone"})
    async_expose_entity(home, "conversation", "button.lone", True)
    keys, _ = _keys("lone")
    given = answer(inputs={}, controls={"lone": {"entity": "button.lone", "do": "press"}}, children=keys)
    assert all(
        "hidden" not in k for k in tile_of(draft.build(home, given, allowed(home), glass=DLC))["node"]["children"]
    )


async def test_a_card_is_not_locked_by_this_code(printer):
    assert "home_works" not in tile_of(_built(printer, "home", glass=None))["bindings"]


async def test_a_text_that_holds_a_template_is_refused_and_a_plain_bar_is_not(home):  # noqa: F811
    for text in ("{{ states('sensor.x') }}", "{% if a %}x{% endif %}", "now states('light.sofa')", "{level | round} %"):
        with pytest.raises(draft.Faults, match="holds a template"):
            draft.build(home, answer(children=[{**LABEL, "text": text}, KEY]), allowed(home), glass=DLC)
    for text in ("Mon | Tue", "{level>5||level<1?'a':'b'}", "United states (US) map"):
        draft.build(home, answer(children=[{**LABEL, "text": text}, KEY]), allowed(home), glass=DLC)


def test_a_screen_name_is_kept_to_a_few_words():
    assert draft.title_of({"title": "Living room lights and heating and music"}) == "Living room lights and heating"
    assert draft.title_of({"title": "Bedtime"}) == "Bedtime" and draft.title_of({}) == "Screen"
    assert draft.title_of({"title": "x" * 60}) == "x" * draft.TITLE_MOST


async def test_the_glass_is_kept_with_the_draft_and_a_rebuild_uses_it(home, asking):  # noqa: F811
    said = await asking(Ai(answer(children=[{**LABEL, "font": "numeral"}, KEY])), glass=TAB)
    drafts = home.hass.data[draft.DRAFTS] if hasattr(home, "hass") else home.data[draft.DRAFTS]
    stored = drafts._drafts[said[-1]["made"]["screen"]]
    assert stored["steps"][-1]["glass"] == TAB
    stored["steps"][-1]["spec"] = None  # a draft kept without its judged spec is built again, for the same glass
    assert tile_of(drafts.spec(stored))["node"]["children"][0]["style"]["font"] == "numeral"


async def test_the_command_takes_a_glass_and_refuses_one_that_is_none(home, ws):  # noqa: F811
    client = await ws()
    with patch.object(draft, "async_make") as make:
        for glass, ok in ((TAB, True), ({"w": 10, "h": 320, "dpi": 165}, False), ({**DLC, "shape": "star"}, False)):
            await client.send_json_auto_id(
                {"type": f"{DOMAIN}/draft/make", "wish": "lamp", "width": 400, "glass": glass}
            )
            assert (await client.receive_json())["success"] is ok
    assert make.call_count <= 1


async def test_a_bar_written_with_its_percent_outside_the_braces_still_fills(home):  # noqa: F811
    bar = {"type": "box", "width": "{clamp(level,0,100)}%", "height": 12, "background-color": "accent"}
    node = tile_of(draft.build(home, answer(children=[bar, LABEL, KEY]), allowed(home), glass=DLC))["node"]
    assert node["children"][0]["width"] == "{(clamp(level,0,100))*1%}"
    whole = {
        **bar,
        "width": "{clamp(level,0,100)*1%}",
        "height": "50%",
    }  # a right one, and a plain share, stay as written
    kids = tile_of(draft.build(home, answer(children=[whole, LABEL, KEY]), allowed(home), glass=DLC))["node"][
        "children"
    ]
    assert kids[0]["width"] == "{clamp(level,0,100)*1%}" and kids[0]["height"] == "50%"


def tall(n=8):
    keys = [{**KEY, "id": f"k{i}", "children": [{**LABEL, "text": f"Key {i}"}]} for i in range(n)]
    return answer(children=[LABEL, *keys])


def test_the_overflow_is_the_height_past_the_glass_and_a_card_has_none(home):  # noqa: F811
    over = lambda node, glass: draft.overflow(node, glass)  # noqa: E731
    node = lambda spec: tile_of(spec)["node"]  # noqa: E731
    assert over(node(draft.build(home, tall(), allowed(home), glass=DLC)), DLC) > 0
    assert over(node(draft.build(home, answer(), allowed(home), glass=DLC)), DLC) == 0  # a short one fits
    assert over(node(draft.build(home, tall(5), allowed(home), glass=TAB)), TAB) == 0  # five keys fit a taller glass


async def test_a_page_taller_than_its_glass_is_sent_back_once_to_fit(asking):  # noqa: F811
    ai = Ai(tall(), answer())
    said = await asking(ai, glass=DLC)
    assert len(ai.asked) == 2 and "nothing scrolls. Make it fit" in ai.asked[1] and "Make it fit" not in ai.asked[0]
    made = next(e for e in said if "made" in e)["made"]
    assert made["mended"] is True and "scrolls" not in made  # the second one fits


async def test_a_page_still_too_tall_after_it_was_told_is_kept_and_says_it_scrolls(asking):  # noqa: F811
    ai = Ai(tall(), tall(9))  # the second is taller: the first stands
    said = await asking(ai, glass=DLC)
    made = next(e for e in said if "made" in e)["made"]
    assert len(ai.asked) == 2 and made["scrolls"] > 0


class Then(Ai):
    """Answers from its list; the provider fails once the list is spent."""

    async def __call__(self, hass, agent, instructions, context):
        if not self.answers:
            raise draft.Failed("ai_failed")
        return await super().__call__(hass, agent, instructions, context)


BAD = answer(controls={"x": {"entity": "light.nope", "do": "toggle"}})


@pytest.mark.parametrize("second", ["not json at all", BAD, None])
async def test_a_faulty_or_missing_second_answer_leaves_the_first_valid_drawing(asking, second):  # noqa: F811
    """The retry is a try, not a loss: a first drawing that was valid is never thrown away for it."""
    ai = Then(tall(), *([second] if second is not None else []))
    said = await asking(ai, glass=DLC)
    made = next(e for e in said if "made" in e)["made"]
    assert made["scrolls"] > 0 and not any("failed" in e for e in said)  # it is there, with the word that it scrolls


async def test_a_better_second_answer_replaces_the_first(asking, home):  # noqa: F811
    said = await asking(Ai(tall(9), tall(7)), glass=DLC)  # still too tall, but less
    made = next(e for e in said if "made" in e)["made"]
    first = draft.overflow(tile_of(draft.build(home, tall(9), allowed(home), glass=DLC))["node"], DLC)
    assert 0 < made["scrolls"] < first


def test_a_max_or_min_of_three_values_is_written_as_pairs():
    assert draft._fold("max(solar,house,1)") == "max(max(solar, house), 1)"
    assert (
        draft._fold("clamp(a/min(b,max(c,d,e),f)*100,0,100)") == "clamp(a/min(min(b, max(max(c, d), e)), f)*100,0,100)"
    )
    for fine in ("max(a,b)", "min(a, max(b, c))", "maxx(1,2,3)", "fixed(max(a,b),1)", "max(a,b,"):
        assert draft._fold(fine) == fine  # two values, another name, or not closed: as written


async def test_a_bar_that_takes_the_max_of_three_values_is_mended_where_a_text_may_hold_it_too(home):  # noqa: F811
    # The engine's max takes two: a bar written `max(solar, house, 1)` drew empty in a real browser, and checked clean.
    width = "{clamp(level/max(level,50,1)*100,0,100)}%"
    bar = {"type": "box", "width": width, "height": 12, "background-color": "accent"}
    text = {**LABEL, "text": "{min(level,100,200)} %", "hidden": "{max(level,1,2)>5}"}
    spec = draft.build(home, answer(children=[bar, text, KEY]), allowed(home), glass=DLC)
    kids = tile_of(spec)["node"]["children"]
    assert kids[0]["width"] == "{(clamp(level/max(max(level, 50), 1)*100,0,100))*1%}"  # and its percent put inside
    assert kids[1]["text"] == "{min(min(level, 100), 200)} %" and kids[1]["hidden"] == "{max(max(level, 1), 2)>5}"


async def test_a_locked_key_takes_the_room_of_one_key_not_two(printer):
    keys, controls = _keys("home", "x_plus", "stop")  # two keys are drawn twice (live and dimmed); stop stays one
    text = {**LABEL, "text": "Printer"}
    given = answer(inputs={}, controls=controls, children=[text, text, text, *keys])
    node = tile_of(draft.build(printer, given, allowed(printer), glass=DLC))["node"]  # about 230 px; 320 if all counted
    assert len(node["children"]) == 8 and draft.overflow(node, DLC) == 0


async def test_the_dimmed_copy_of_a_key_hides_wherever_the_key_itself_is_hidden(printer):
    """A key of another tab, or hidden by a condition of its own, shows no dimmed copy while the machine works."""
    keys, controls = _keys("home")
    inner = {**keys[0], "hidden": "{level>5}"}
    deep = {"type": "col", "id": "box", "children": [inner]}
    given = answer(inputs={"level": {"entity": "sensor.printer_nozzle"}}, controls=controls, children=[deep, LABEL])
    node = tile_of(draft.build(printer, given, allowed(printer), glass=DLC))["node"]
    live, dim = node["children"][0]["children"]
    assert live["hidden"] == "{(level>5) || home_works==1}" and dim["hidden"] == "{(level>5) || home_works==0}"
    assert dim["style"]["opacity"] == 40 and "on" not in dim


async def _locked_by(printer, entity, state, attributes):
    """The integration's test for "this machine works", for an entity under test as the only one of its device."""
    printer.states.async_set(entity, state, attributes)
    async_expose_entity(printer, "conversation", entity, True)
    for name in ("sensor.printer_status", "sensor.printer_nozzle"):
        if name != entity:
            printer.states.async_remove(name)  # only the entity under test tells what the machine does
    spec = _built(printer, "home")
    return json.dumps(spec) if "home_works" in json.dumps(spec) else ""


async def test_a_sensor_that_lists_working_states_locks_by_its_options_alone(printer):
    """Its name says nothing of a status: only the `options` give the machine away, and without them nothing locks."""
    assert await _locked_by(printer, "sensor.printer_nozzle", "idle", {"options": ["idle", "printing"]})
    assert not await _locked_by(printer, "sensor.printer_nozzle", "idle", {})


async def test_a_machine_whose_normal_state_is_running_is_not_locked_for_good(printer):
    """A server or a pump says "running" all day: that word does not lock its keys; where the sensor lists states
    that show it is a phase, it does. A machine with no state list that was running when drawn is not locked."""
    steady = await _locked_by(printer, "sensor.printer_status", "running", {"friendly_name": "Server status"})
    assert "running" not in steady  # it may still lock on a word that is only ever work, like printing
    assert "running" not in await _locked_by(printer, "sensor.printer_nozzle", "running", {})
    rests = await _locked_by(printer, "sensor.printer_status", "idle", {"options": ["idle", "running"]})
    assert "running" in rests


def test_no_guide_and_no_docstring_keeps_a_touch_size_other_than_the_one_floor():
    for name in ("draft_page_guide.md", "draft_look_guide.md"):
        text = (HERE / name).read_text()
        assert "7 mm" not in text and "7, 9, 10" not in text, name
    assert "6.5, 9, 10" in (draft.glass_room.__doc__ or "")


async def test_children_that_are_no_list_and_a_root_of_unknown_type_are_refused(home):  # noqa: F811
    for root in (
        {"type": "col", "children": {"type": "label"}},
        {"type": "nonsense", "children": []},
        {"children": []},
    ):
        with pytest.raises(draft.Faults, match="root"):
            draft.build(home, {**answer(), "root": root}, allowed(home), glass=DLC)
