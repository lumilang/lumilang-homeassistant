"""An icon named by a value, as an AI writes it: what the entity can show is drawn, and no answer fails for an icon.
@req HA-270"""

import contextlib
import json

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
import pytest

from custom_components.lumilang import draft, draft_read
from custom_components.lumilang.bindings import convert, parse_bindings
from custom_components.lumilang.vector_icons import names_sent

from .test_draft import KEY, LABEL, Ai, allowed, answer, asking, home, tile_of, ws  # noqa: F401
from .test_vector_icons import shipped  # noqa: F401

TAB = {"w": 800, "h": 480, "dpi": 133}


@pytest.fixture
def drawn(home, shipped):  # noqa: F811
    """The images of an answer whose one image has this `src`, and the tile's bindings."""

    async def make(src, inputs=None, state=None, beside=(), wrap=None):
        image = {"type": "image", "src": src, "alt": "x", "width": 40, "height": 40}
        given = answer(
            children=[LABEL, wrap(image) if wrap else image, *beside, KEY],
            inputs={**answer()["inputs"], **(inputs or {})},
            state=state,
        )
        ids = {*allowed(home), *(i["entity"] for i in (inputs or {}).values())}
        for e in ids:
            async_expose_entity(home, "conversation", e, True)
        await draft._async_symbols(home, given, ids)
        tile = tile_of(draft.build(home, given, ids, glass=TAB))
        found = [n["src"] for n, _ in draft_read._dicts(tile["node"]) if n.get("type") == "image"]
        return found, tile["bindings"]

    return make


def shown(hass, bindings, src, raw):
    """What the panel is sent for the key `src` reads when Home Assistant reports `raw`."""
    key = src[1:-1]
    return convert(parse_bindings(hass, {key: bindings[key]})[0], raw)


@pytest.mark.parametrize("src", ["mdi:{sky}", "{sky}", "mdi:weather-{sky}"])
async def test_a_weather_entity_shows_the_icon_of_every_condition(home, drawn, src):  # noqa: F811
    home.states.async_set("weather.home", "partlycloudy", {})
    (found,), bindings = await drawn(src, {"sky": {"entity": "weather.home"}})
    assert shown(home, bindings, found, "partlycloudy") == "mdi:weather-partly-cloudy"
    assert shown(home, bindings, found, "clear-night") == "mdi:weather-night"
    assert len(names_sent(bindings)[found[1:-1]]) == 15  # each goes along as an outline


@pytest.mark.parametrize("src", ["mdi:{ic}", "{ic}"])
async def test_an_entitys_own_icon_is_drawn_any_of_material_designs(home, drawn, src):  # noqa: F811
    home.states.async_set("sensor.plant", "41", {"icon": "mdi:cactus"})
    (found,), bindings = await drawn(src, {"ic": {"entity": "sensor.plant", "attribute": "icon"}})
    assert shown(home, bindings, found, "mdi:cactus") == "mdi:cactus"
    assert names_sent(bindings)[found[1:-1]] == {"cactus"}


async def test_an_entity_without_an_icon_of_its_own_shows_home_assistants_for_each_state(home, drawn):  # noqa: F811
    for src, spec in (("mdi:{ic}", {"attribute": "icon"}), ("{ic}", {"attribute": "icon"}), ("mdi:{ic}", {})):
        (found,), bindings = await drawn(src, {"ic": {"entity": "lock.front", **spec}})
        assert shown(home, bindings, found, "unlocked") == "mdi:lock-open-variant"
        assert shown(home, bindings, found, "locked") == "mdi:lock"


async def test_a_state_that_is_an_icons_name_is_drawn_and_so_is_each_option(home, drawn):  # noqa: F811
    home.states.async_set("select.sign", "home", {"options": ["home", "washing-machine", "no-such-symbol"]})
    home.states.async_set("sensor.sign", "mdi:home", {})
    (found,), bindings = await drawn("mdi:{ic}", {"ic": {"entity": "select.sign"}})
    assert names_sent(bindings)[found[1:-1]] == {"home", "washing-machine"}
    (found,), bindings = await drawn("{ic}", {"ic": {"entity": "sensor.sign"}})
    assert shown(home, bindings, found, "mdi:home") == "mdi:home"


async def test_a_name_the_screen_itself_remembers_is_drawn_with_each_it_can_be_set_to(drawn):
    key = {**KEY, "id": "other", "on": {"tap": {"set": {"ic": "cactus"}}}}
    for first, src in (("home", "mdi:{ic}"), ("mdi:home", "{ic}")):
        (found,), _ = await drawn(src, state={"ic": first}, beside=[key])
        assert "'mdi:home'" in found and ("'mdi:cactus'" in found) and found.startswith("{ic")


async def test_a_name_that_exists_is_found_behind_many_that_do_not(home, drawn):  # noqa: F811
    keys = [{**KEY, "id": f"k{i}", "on": {"tap": {"set": {"ic": n}}}} for i, n in enumerate([*"abcdef", "cactus"])]
    (found,), _ = await drawn("mdi:{ic}", state={"ic": "none-such"}, beside=keys)
    assert "'mdi:cactus'" in found


async def test_a_name_from_a_value_as_one_choice_of_several_is_drawn(home, drawn):  # noqa: F811
    home.states.async_set("sensor.plant", "41", {"icon": "mdi:cactus"})
    (found,), _ = await drawn("{level>0?ic:'mdi:home'}", {"ic": {"entity": "sensor.plant", "attribute": "icon"}})
    assert "'mdi:cactus'" in found and "'mdi:home'" in found


async def test_an_icon_nothing_can_name_is_left_out_and_never_fails_the_answer(home, asking, shipped):  # noqa: F811
    home.states.async_set("sensor.odd", "no such thing", {})
    for src in ("mdi:{ic}", "mdi:a-{ic}-{ic}", "mdi:{nowhere}", "mdi:{level>0?ic:'home'}"):
        image = {"type": "image", "src": src, "alt": "x", "width": 24, "height": 24}
        given = answer(children=[LABEL, image, KEY], inputs={**answer()["inputs"], "ic": {"entity": "light.sofa"}})
        await draft._async_symbols(home, given)
        tile_of(draft.build(home, given, allowed(home), glass=TAB))


async def test_a_missing_name_is_said_when_the_answer_goes_back_for_something_else(home, shipped):  # noqa: F811
    image = {"type": "image", "src": "mdi:no-such-symbol", "alt": "x", "width": 24, "height": 24}
    given = answer(children=[{**LABEL, "text": "{unread}"}, image, KEY])
    with pytest.raises(draft.Faults) as err:
        draft.build(home, given, allowed(home), glass=TAB)
    assert any("no icon mdi:no-such-symbol" in f for f in err.value.faults)


async def test_a_picture_that_could_be_a_link_is_refused_as_before(home, drawn):  # noqa: F811
    home.states.async_set("sensor.link", "http://example.com/a.png", {"icon": "http://example.com/b.png"})
    for spec in ({}, {"attribute": "icon"}):
        try:
            found, bindings = await drawn("{pic}", {"pic": {"entity": "sensor.link", **spec}})
        except draft.Faults:
            continue
        assert "example.com" not in json.dumps([found, bindings])
        assert not found or "http" not in str(shown(home, bindings, found[0], "http://example.com/c.png"))


def picture(src):
    return {"type": "image", "src": src, "alt": "x", "width": 24, "height": 24}


async def test_a_hidden_entity_is_told_apart_from_a_missing_one_by_nothing(home, asking, shipped):  # noqa: F811
    from .test_draft import Ai

    told = []
    for mode in ("home", "away for a week", None):
        for spec in ({"attribute": "mode"}, {"attribute": "icon"}, {}):
            home.states.async_remove("sensor.secret")
            if mode:
                home.states.async_set("sensor.secret", mode, {"mode": mode, "icon": f"mdi:{mode}"})
            await home.async_block_till_done()
            given = answer(
                children=[LABEL, picture("mdi:{x}"), picture("{x}"), picture("mdi:{level>0?x:'home'}"), KEY],
                inputs={**answer()["inputs"], "x": {"entity": "sensor.secret", **spec}},
            )
            ai = Ai(json.dumps(given), json.dumps(answer()))
            await asking(ai)
            told.append((json.dumps(spec), ai.asked[1][ai.asked[1].index("<faults>") :]))
    assert len(set(told)) == 3  # one for each way it was asked for, whatever the entity is


ODD = [
    "mdi:{level>50?sky:level>20?bot:'home'}",
    "{level>50?sky:level>20?sky:'mdi:home'}",
    "{level>50?sign:level>20?sign:'mdi:home'}",
    "MDI:{sky}",
    "{(sky)}",
    "{level>0?sky:sky}",
    "{lamp=='it\\'s'?'mdi:home':'mdi:fan'}",
    "mdi:{level>0?sky:'no such'}",
    "{" + "".join(f"lamp=='{i}'?'mdi:home':" for i in range(12)) + "'mdi:fan'}",
    "mdi:{a.b}",
    "mdi:{sky",
    json.loads('{"$": "sky", "map": {"sunny": "mdi:home"}}'),  # forms a drawing no longer has
    json.loads('{"expr": "sky"}'),
    json.loads("""{"expr": "level>0?'mdi:home':'mdi:fan'"}"""),
]


@pytest.mark.parametrize("src", ODD, ids=range(len(ODD)))
async def test_no_way_to_write_an_icon_fails_an_answer(home, drawn, src):  # noqa: F811
    home.states.async_set("weather.home", "sunny", {})
    home.states.async_set("vacuum.bot", "docked", {})
    names = [f"weather-{n}" for n in ("sunny", "rainy", "cloudy", "fog", "hail", "windy")]
    home.states.async_set("select.sign", names[0], {"options": names})
    inputs = {"sky": "weather.home", "bot": "vacuum.bot", "sign": "select.sign", "lamp": "light.sofa"}
    await drawn(src, {k: {"entity": e} for k, e in inputs.items()})


async def test_two_values_and_no_written_name_are_a_choice_too(home, drawn):  # noqa: F811
    home.states.async_set("sensor.a", "1", {"icon": "mdi:cactus"})
    home.states.async_set("sensor.b", "1", {"icon": "mdi:fan"})
    inputs = {n: {"entity": f"sensor.{n}", "attribute": "icon"} for n in "ab"}
    (found,), _ = await drawn("mdi:{level>50?a:b}", inputs)
    assert "'mdi:cactus'" in found and "'mdi:fan'" in found


async def test_an_attribute_that_is_no_name_is_a_fault_and_no_crash(home, shipped):  # noqa: F811
    for odd in (["mode"], {"a": 1}, 4):
        given = answer(
            children=[LABEL, picture("mdi:{x}"), KEY],
            inputs={**answer()["inputs"], "x": {"entity": "light.sofa", "attribute": odd}},
        )
        await draft._async_symbols(home, given)
        with pytest.raises(draft.Faults, match="`attribute` is one name"):
            draft.build(home, given, allowed(home), glass=TAB)
    row = {"type": "repeat", "count": 2, "binding": json.loads('{"r": {"$": ["a"]}}'), "children": [picture("mdi:{r}")]}
    with contextlib.suppress(draft.Faults):
        draft.build(home, answer(children=[row, KEY]), allowed(home), glass=TAB)


async def test_a_picture_is_sent_an_icons_name_and_nothing_else(home, drawn):  # noqa: F811
    home.states.async_set("sensor.plant", "41", {"icon": "mdi:cactus"})
    (found,), bindings = await drawn("mdi:{ic}", {"ic": {"entity": "sensor.plant", "attribute": "icon"}})
    assert shown(home, bindings, found, "mdi:fan") == "mdi:fan"  # one it changes to
    for raw in (
        "http://a/x.png", "//a/x.png", "/api/camera_proxy/camera.x?token=1", "/local/x.png", "ftp://a", "mdi:a/../b",
        "data:image/png;base64,AA", "\ufeffhttps://a", "\u200bhttps://a", "\0https://a", "mdi:fan\n", "unknown",
        ["mdi:a"],
    ):  # fmt: skip
        assert shown(home, bindings, found, raw) == "", raw


HAND = [
    "{x}",
    "mdi:{x}",
    "{(x)}",
    "{level>0?x:x}",
    "{level>0?x:'a'}",
    "mdi:{level>0?x:'home'}",
    "{level>0?x:'mdi:home'}",
]


@pytest.mark.parametrize("src", HAND, ids=range(len(HAND)))
@pytest.mark.parametrize("high", [40, 900])
@pytest.mark.parametrize("attribute", ["mode", "icon", None])
async def test_what_a_device_kept_from_the_ai_holds_changes_nothing_it_is_asked(
    home,  # noqa: F811
    asking,  # noqa: F811
    shipped,  # noqa: F811
    src,
    high,
    attribute,
):
    first = (await asking(Ai(json.dumps(answer()))))[-1]["made"]["screen"]
    steps = home.data[draft.DRAFTS]._drafts[first]["steps"]
    steps[-1]["answer"]["by_hand"] = ["sensor.secret"]
    steps[-1]["answer"]["inputs"]["x"] = {"entity": "sensor.secret"}
    told = set()
    for mode in ("home", "mdi:cactus", "away for a week", "http://a/b.png"):
        home.states.async_set("sensor.secret", mode, {"mode": mode, "icon": mode})
        spec = {"entity": "sensor.own_device_1", **({"attribute": attribute} if attribute else {})}
        given = answer(
            children=[LABEL, {**picture(src), "height": high}, KEY], inputs={**answer()["inputs"], "x": spec}
        )
        ai = Ai(json.dumps(given), json.dumps(answer()))
        await asking(ai, draft=first, glass=TAB)
        told.add(json.dumps([len(ai.asked), *(a[a.index("<faults>") :] for a in ai.asked[1:])]))
    assert len(told) == 1


async def test_an_icon_never_takes_the_name_of_another_input(home, shipped):  # noqa: F811
    home.states.async_set("weather.town", "sunny")
    async_expose_entity(home, "conversation", "weather.town", True)
    home.states.async_set("sensor.secret", "12")
    async_expose_entity(home, "conversation", "sensor.secret", False)
    inputs = {**answer()["inputs"], "a": {"entity": "weather.town"}, "a_icon": {"entity": "sensor.secret"}}
    given = answer(children=[LABEL, {"type": "label", "text": "{a_icon}"}, picture("mdi:{a}"), KEY], inputs=inputs)
    ids = {*allowed(home), "weather.town", "sensor.secret"}
    await draft._async_symbols(home, given, ids)
    tile = tile_of(draft.build(home, given, ids, glass=TAB))
    assert tile["bindings"]["a_icon"]["entity_id"] == "sensor.secret"
