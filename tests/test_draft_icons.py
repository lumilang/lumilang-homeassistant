"""An icon named by a value, as an AI writes it: what the entity can show is drawn, and no answer fails for an icon.
@req HA-270"""

import json

import pytest

from custom_components.lumilang import draft, draft_read
from custom_components.lumilang.bindings import convert, parse_bindings
from custom_components.lumilang.vector_icons import names_sent

from .test_draft import KEY, LABEL, allowed, answer, asking, home, tile_of, ws  # noqa: F401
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
        await draft._async_symbols(home, given)
        ids = {*allowed(home), *(i["entity"] for i in (inputs or {}).values())}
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
