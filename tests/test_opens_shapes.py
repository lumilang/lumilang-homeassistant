"""An AI's answer may open, unlock and disarm where the person wishes it, and every such press asks first, by name; the
AI's answer has no word in that.  @req HA-174"""

import json

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.lumilang import asking as questions, card, draft
from custom_components.lumilang.designs import DESIGNS

from .test_asking import asked, over, press, question, tap, texts
from .test_card import Card
from .test_card_press import verbs
from .test_draft import KEY, Ai, answer, asking, home, ws  # noqa: F401

DOORS = {
    "lock.front": ("locked", {"friendly_name": "Front lock", "supported_features": 1}),
    "cover.garage": ("closed", {"friendly_name": "Garage", "device_class": "garage", "supported_features": 15}),
    "cover.gate": ("closed", {"friendly_name": "Gate", "device_class": "gate", "supported_features": 15}),
    "cover.window": ("closed", {"friendly_name": "Window", "device_class": "window", "supported_features": 15}),
    "cover.side": ("closed", {"friendly_name": "Side door", "supported_features": 15}),  # no device class
    "valve.water": ("closed", {"friendly_name": "Water", "supported_features": 15}),
    "alarm_control_panel.house": ("armed_away", {"friendly_name": "Alarm", "supported_features": 7}),
}
WAYS = [
    ("lock.front", "unlock", "lock.unlock", "Unlock"),
    ("lock.front", "unlatch", "lock.open", "Open"),
    ("cover.garage", "open", "cover.open_cover", "Open"),
    ("cover.garage", "set_position", "cover.set_cover_position", None),
    ("cover.gate", "open", "cover.open_cover", "Open"),
    ("cover.window", "open", "cover.open_cover", "Open"),
    ("cover.side", "open", "cover.open_cover", "Open"),
    ("valve.water", "open", "valve.open_valve", "Open"),
    ("alarm_control_panel.house", "disarm", "alarm_control_panel.alarm_disarm", "Disarm"),
]


@pytest.fixture
def doors(home):  # noqa: F811
    for entity, (state, attributes) in DOORS.items():
        home.states.async_set(entity, state, attributes)
        async_expose_entity(home, "conversation", entity, True)
    return home


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(questions, "ARMED_AFTER", 0.0)
    monkeypatch.setattr(questions, "SETTLE", 0.0)


async def drawn(hass, asking, **more):  # noqa: F811
    """What a wish answered with `more` draws: its spec."""
    screen = (await asking(Ai(answer(**more)), "open it"))[-1]["made"]["screen"]
    drafts = hass.data[draft.DRAFTS]
    return drafts.spec(await drafts.async_get(screen))


async def opened(hass, client, spec):
    """The drawing as a dashboard card, and the verbs its keys send."""
    c = Card(client)
    made = await hass.data[DESIGNS].async_create({"name": "T", "spec": spec})
    await c.open(screen=made.get("id") or made["design_id"])
    return c, verbs(await c.leaf("dn/lumilang/doc"))


@pytest.mark.parametrize(("entity", "do", "service", "_word"), WAYS)
async def test_a_wish_draws_it_and_a_card_asks_by_name(doors, asking, hass_ws_client, entity, do, service, _word):  # noqa: F811
    calls = async_mock_service(doors, *service.split("."))
    spec = await drawn(doors, asking, controls={"go": {"entity": entity, "do": do, "to": 50}})
    c, sent = await opened(doors, await hass_ws_client(doors), spec)
    go = next(v for v in sent if v.endswith("go"))
    for yes in (False, True):
        await c.press(go)
        said = (await c.until(lambda e: "confirm" in e))["confirm"]
        assert said["name"] == DOORS[entity][1]["friendly_name"] and not calls
        await (c.yes(said["id"]) if yes else c.send(decline=said["id"]))
        await doors.async_block_till_done()
    assert len(calls) == 1 and calls[0].data["entity_id"] == [entity]


@pytest.mark.parametrize(("entity", "do", "service", "word"), WAYS)
async def test_a_panel_asks_by_name_and_action(doors, asking, mqtt_mock, panel_entry, entity, do, service, word):  # noqa: F811
    calls = async_mock_service(doors, *service.split("."))
    spec = await drawn(doors, asking, controls={"go": {"entity": entity, "do": do, "to": 50}})
    steps = {"go": spec["pages"][0]["tiles"][0]["actions"]["go"]}
    document = {"lumilang": 1, "id": "scr", "root": spec["pages"][0]["tiles"][0]["node"]}
    panel = panel_entry.runtime_data
    await panel.async_show(document, {}, {}, steps)
    for reply in ("no", "yes"):
        tap(doors)
        await asked(panel)
        said = texts(question(mqtt_mock)["root"])
        assert DOORS[entity][1]["friendly_name"] in said and (word or "Set to 50%") in " ".join(said), said
        assert not calls
        press(doors, mqtt_mock, reply)
        await over(panel)
    assert len(calls) == 1


async def test_one_key_for_several_doors_asks_for_each_and_a_no_ends_it(doors, asking, hass_ws_client):  # noqa: F811
    calls = async_mock_service(doors, "cover", "open_cover")
    spec = await drawn(doors, asking, controls={"go": {"entity": ["cover.garage", "cover.gate"], "do": "open"}})
    c, sent = await opened(doors, await hass_ws_client(doors), spec)
    go = next(v for v in sent if v.endswith("go"))
    for last in (False, True):
        await c.press(go)
        names = []
        for yes in (True, last):
            said = (await c.until(lambda e: "confirm" in e))["confirm"]
            names.append(said["name"])
            await (c.yes(said["id"]) if yes else c.send(decline=said["id"]))
        await doors.async_block_till_done()
        assert names == ["Garage", "Gate"] and len(calls) == int(last)


@pytest.mark.parametrize("entity", ["cover.garage", "cover.side", "cover.window"])
async def test_a_whole_door_is_drawn_and_its_own_keys_ask(doors, asking, hass_ws_client, entity):  # noqa: F811
    services = ("open_cover", "close_cover", "stop_cover", "toggle", "set_cover_position")
    calls = [async_mock_service(doors, "cover", s) for s in services]
    child = {"type": "device", "entity": entity, "size": "main"}
    spec = await drawn(doors, asking, children=[child], inputs={}, controls={})
    assert spec["pages"][0]["tiles"][0]["entity"] == entity
    c, _sent = await opened(doors, await hass_ws_client(doors), spec)
    acts = next(iter(doors.data[card.CARDS].values()))._actions
    assert acts
    for verb in acts:  # its up, stop and down keys and its tap: whatever moves this door
        await c.press(verb)
        said = (await c.until(lambda e: "confirm" in e))["confirm"]
        assert said["name"] == DOORS[entity][1]["friendly_name"]
        await c.send(decline=said["id"])
        await doors.async_block_till_done()
    assert not any(calls)


async def test_an_answer_cannot_switch_the_question_off_or_name_another_device(doors, asking, hass_ws_client):  # noqa: F811
    """What an answer writes beside a control's own fields is dropped; the question's words are Home Assistant's."""
    calls = async_mock_service(doors, "lock", "unlock")
    sly = {"entity": "lock.front", "do": "unlock", "confirm": False, "ask": False, "name": "Lamp", "code": "1234"}
    spec = await drawn(doors, asking, title="Lamp", controls={"go": sly})
    assert "1234" not in json.dumps(spec)
    c, sent = await opened(doors, await hass_ws_client(doors), spec)
    await c.press(next(v for v in sent if v.endswith("go")))
    said = (await c.until(lambda e: "confirm" in e))["confirm"]
    assert said["name"] == "Front lock" and said["does"] == "unlock" and not calls
    await c.press(next(v for v in sent if v.endswith("go")))  # the screen's own key is no answer
    await doors.async_block_till_done()
    assert not calls


async def test_a_door_not_shared_with_the_assistant_is_not_drawn(doors, asking):  # noqa: F811
    async_expose_entity(doors, "conversation", "cover.garage", False)
    bad = answer(controls={"go": {"entity": "cover.garage", "do": "open"}})
    with pytest.raises(draft.Failed) as err:
        await asking(Ai(bad, bad), "open the garage")
    assert err.value.key == "ai_poor"


async def test_an_alarm_that_wants_a_code_is_shown_and_not_disarmed(doors, asking):  # noqa: F811
    """No code is stored in a drawing or asked by one: the AI is told so once, and shows the state."""
    state, attributes = DOORS["alarm_control_panel.house"]
    doors.states.async_set("alarm_control_panel.house", state, {**attributes, "code_format": "number"})
    bad = answer(controls={"go": {"entity": "alarm_control_panel.house", "do": "disarm"}})
    ai = Ai(bad, answer())
    assert (await asking(ai, "disarm the alarm"))[-1]["made"]
    assert "wants a code" in ai.asked[1]
    house = doors.states.get("alarm_control_panel.house")
    assert [do for do in draft.DO if draft._can(house, do)] == []
    doors.states.async_set(
        "alarm_control_panel.house", state, {**attributes, "code_format": "number", "code_arm_required": False}
    )
    house = doors.states.get("alarm_control_panel.house")
    assert [do for do in draft.DO if draft._can(house, do)] == ["arm_home", "arm_away", "arm_night"]


BOTH = {"supported_features": 3}


@pytest.mark.parametrize(
    ("entity", "attributes", "service", "steps", "back"),
    [
        ("cover.garage", BOTH, "cover.open_cover", [], False),  # the design has nothing that closes it
        ("cover.garage", BOTH, "cover.open_cover", [("cover.close_cover", "cover.garage", {})], True),
        ("cover.garage", BOTH, "cover.open_cover", [("cover.close_cover", "cover.gate", {})], False),
        ("cover.garage", BOTH, "cover.open_cover", [("cover.toggle", "cover.garage", {})], True),
        ("cover.garage", {"supported_features": 1}, "cover.open_cover", [("cover.toggle", "cover.garage", {})], False),
        ("cover.garage", {"supported_features": 5}, "cover.open_cover",
         [("cover.set_cover_position", "cover.garage", {"position": 100})], False),
        ("cover.garage", {"supported_features": 5}, "cover.open_cover",
         [("cover.set_cover_position", "cover.garage", {"position": 0})], True),
        ("cover.garage", {"supported_features": 5}, "cover.open_cover",
         [("cover.set_cover_position", "cover.garage", {"position": "{{ value }}"})], False),
        ("lock.front", {}, "lock.unlock", [("lock.lock", "lock.front", {})], True),
        ("lock.front", {}, "lock.unlock", [], False),
        ("lock.front", {}, "lock.open", [("lock.lock", "lock.front", {})], False),  # a sprung door is not closed by it
        ("alarm_control_panel.house", {}, "alarm_control_panel.alarm_disarm",
         [("alarm_control_panel.alarm_arm_away", "alarm_control_panel.house", {})], True),
    ],
)  # fmt: skip
async def test_whether_it_can_be_taken_back_is_read_from_the_device_and_the_design(
    hass, entity, attributes, service, steps, back
):
    hass.states.async_set(entity, "closed", attributes)
    actions = [{"sequence": [{"action": a, "target": {"entity_id": [e]}, "data": d}]} for a, e, d in steps]
    assert questions.way_back(hass, entity, service, actions) is back


@pytest.mark.parametrize(
    ("state", "service", "data", "word"),
    [
        ("closed", "cover.toggle", {}, "open"),
        ("open", "cover.toggle", {}, None),
        ("closed", "cover.set_cover_position", {"position": 40}, "open"),
        ("closed", "cover.set_cover_position", {"position": 0}, None),
        ("open", "cover.close_cover", {}, None),
    ],
)
async def test_what_counts_as_opening_follows_the_state(hass, state, service, data, word):
    hass.states.async_set("cover.garage", state)
    assert questions.opening(hass, "cover.garage", service, data) == word


def test_a_step_that_is_off_or_behind_a_condition_is_no_way_back(doors):
    lock = {"action": "lock.lock", "target": {"entity_id": "lock.front"}}
    ways = lambda *steps: questions.way_back(doors, "lock.front", "lock.unlock", list(steps))  # noqa: E731
    assert ways(lock) and ways({"sequence": [lock]})
    assert not ways({**lock, "enabled": False}) and not ways({"if": [], "then": [lock]})


TOGGLE = {"tile": "cover", "entity": "cover.garage", "tap": [
    {"action": "cover.toggle", "target": {"entity_id": "cover.garage"}}]}  # fmt: skip


async def test_a_yes_to_closing_does_not_open_a_door_that_was_shut_meanwhile_on_a_card(doors, hass_ws_client):
    calls = async_mock_service(doors, "cover", "toggle")
    doors.states.async_set("cover.garage", "open", DOORS["cover.garage"][1])
    c, _sent = await opened(doors, await hass_ws_client(doors), {"pages": [{"tiles": [TOGGLE]}]})
    verb = next(iter(next(iter(doors.data[card.CARDS].values()))._actions))
    for moved in (True, False):
        await c.press(verb)
        said = (await c.until(lambda e: "confirm" in e))["confirm"]
        if moved:
            doors.states.async_set("cover.garage", "closed", DOORS["cover.garage"][1])
        await c.yes(said["id"])
        await doors.async_block_till_done()
        assert len(calls) == (0 if moved else 1)


async def test_a_yes_to_closing_does_not_open_a_door_that_was_shut_meanwhile_on_a_panel(doors, mqtt_mock, panel_entry):
    calls = async_mock_service(doors, "cover", "toggle")
    doors.states.async_set("cover.garage", "open", DOORS["cover.garage"][1])
    panel, root = panel_entry.runtime_data, KEY
    await panel.async_show({"lumilang": 1, "id": "scr", "root": root}, {}, {}, {"go": TOGGLE["tap"]})
    for moved in (True, False):
        tap(doors)
        await asked(panel)
        if moved:
            doors.states.async_set("cover.garage", "closed", DOORS["cover.garage"][1])
        press(doors, mqtt_mock, "yes")
        await over(panel)
        await doors.async_block_till_done()
        assert len(calls) == (0 if moved else 1)


@pytest.mark.parametrize("closes", [False, True])
async def test_the_question_carries_what_is_real_and_whether_there_is_a_way_back(
    doors,
    asking,  # noqa: F811
    hass_ws_client,
    closes,
):
    key = lambda verb: {**KEY, "id": verb, "on": {"tap": {"emit": verb}}}  # noqa: E731
    controls = {"go": {"entity": "cover.garage", "do": "open"}} | (
        {"shut": {"entity": "cover.garage", "do": "close"}} if closes else {}
    )
    spec = await drawn(doors, asking, children=[key(v) for v in controls], inputs={}, controls=controls)
    c, sent = await opened(doors, await hass_ws_client(doors), spec)
    await c.press(next(v for v in sent if v.endswith("go")))
    said = (await c.until(lambda e: "confirm" in e))["confirm"]
    assert (said["opens"], said["stuck"]) == ("open", not closes)
