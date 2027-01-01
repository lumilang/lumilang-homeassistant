"""Try it in the editor on the person's real devices (HA-34): nothing before their yes, nothing without a tap, nothing
beyond their rights, and what guards the home asks each time."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from homeassistant.auth.models import User
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import async_capture_events, async_mock_service

from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.trying import TRYING
from custom_components.lumilang.websocket import TRIES

from .test_card import home, limit  # noqa: F401
from .test_card_press import KEY, NODE, WAYS, _ways, verbs

T = f"{DOMAIN}/designs"
SOFA = {"action": "light.turn_on", "target": {"entity_id": "light.sofa"}}
UNLOCK = {"action": "lock.unlock", "target": {"entity_id": "lock.front"}}


class Try:
    """One Try it over a real WebSocket connection."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.early: list[dict[str, Any]] = []
        self.go = ""

    async def open(self, *steps: Any, bindings: Any = None, **more: Any) -> Try:
        tile = {"tile": "lumilang", "node": NODE, "bindings": bindings or {}, "actions": {"go": list(steps)}}
        design = {"header": "none", "theme": "ha", "pages": [{"layout": "focus", "tiles": [tile]}]}
        await self.client.send_json_auto_id({"type": f"{T}/try", "design": design, "session": "s", **more})
        assert (await self.client.receive_json())["success"]
        doc = json.loads((await self.until(lambda e: e.get("leaf") == "dn/lumilang/doc"))["payload"])
        self.go = next(v for v in verbs(doc) if v.endswith("go"))
        await self.until(lambda e: e.get("leaf") == "dn/lumilang/state")
        return self

    async def until(self, want: Any) -> dict[str, Any]:
        seen = []
        for _ in range(15):
            event = self.early.pop(0) if self.early else (await self.client.receive_json(timeout=5))["event"]
            seen.append(event)
            if want(event):
                return event
        raise AssertionError(seen)

    async def get(self, key: str) -> Any:
        return (await self.until(lambda e: key in e))[key]

    async def send(self, what: str, **msg: Any) -> Any:
        await self.client.send_json_auto_id({"type": f"{T}/{what}", "session": "s", **msg})
        while "event" in (got := await self.client.receive_json(timeout=5)):
            self.early.append(got["event"])
        return got

    async def tap(self) -> None:
        payload = json.dumps({"doc": "x", "v": self.go})
        assert (await self.send("try_emit", leaf="up/lumilang/emit", payload=payload))["success"]

    async def act(self, **what: Any) -> None:
        assert (await self.send("try_act", **what))["success"]


@pytest.fixture
async def tried(home: HomeAssistant, hass_ws_client: Any) -> Try:  # noqa: F811
    home.states.async_set("lock.front", "locked", {"friendly_name": "Front lock"})
    home.states.async_set("siren.hall", "off", {"friendly_name": "Hall siren"})
    return Try(await hass_ws_client(home))


async def test_nothing_reaches_a_device_before_the_yes(home: HomeAssistant, tried: Try) -> None:  # noqa: F811
    calls = async_mock_service(home, "light", "turn_on")
    await tried.open(SOFA)
    await tried.tap()
    assert await tried.get("would_run") == ["light.turn_on · Sofa"]
    await tried.act(on=True)
    await home.async_block_till_done()
    assert not calls  # the tap that asked is not carried out afterwards
    await tried.tap()
    assert await tried.get("ran") == {"devices": ["Sofa"], "away": []}
    assert len(calls) == 1 and calls[0].context.user_id


async def test_looking_only_again_ends_what_waits(home: HomeAssistant, tried: Try) -> None:  # noqa: F811
    lit, unlocked = async_mock_service(home, "light", "turn_on"), async_mock_service(home, "lock", "unlock")
    await tried.open(UNLOCK, SOFA, acts=True)
    await tried.tap()
    asked = await tried.get("ask")
    await tried.act(on=False)
    await tried.act(confirm=asked["token"])
    assert await tried.get("say") == "too_late"
    await tried.tap()
    assert await tried.get("would_run")
    await home.async_block_till_done()
    assert not lit and not unlocked


async def test_the_rest_of_a_press_ends_when_the_person_only_looks(home: HomeAssistant, tried: Try) -> None:  # noqa: F811
    lit = async_mock_service(home, "light", "turn_on")
    await tried.open({"delay": {"milliseconds": 300}}, SOFA, acts=True)
    await tried.tap()
    await asyncio.sleep(0.05)
    await tried.act(on=False)
    await asyncio.sleep(0.5)
    await home.async_block_till_done()
    assert not lit


async def test_opening_drawing_and_a_changed_value_run_nothing(home: HomeAssistant, tried: Try) -> None:  # noqa: F811
    ran = async_capture_events(home, "call_service")
    for service in ("light.turn_on", "lock.unlock"):
        async_mock_service(home, *service.split("."))
    await tried.open(SOFA, UNLOCK, bindings={"b": {"entity_id": "light.sofa"}}, acts=True)
    home.states.async_set("light.sofa", "off", {"friendly_name": "Sofa"})
    await tried.until(lambda e: e.get("leaf") == "dn/lumilang/patch")
    # What a glass says beside a tap starts nothing either.
    for leaf in ("up/lumilang/report", "up/announce"):
        assert (await tried.send("try_emit", leaf=leaf, payload=json.dumps({"v": tried.go})))["success"]
    await home.async_block_till_done()
    assert not ran


@pytest.mark.parametrize("way", WAYS)
async def test_the_garage_asks_each_time_however_it_is_named(home: HomeAssistant, tried: Try, way: str) -> None:  # noqa: F811
    await _ways(home)
    calls = [async_mock_service(home, *s.split(".")) for s in ("cover.open_cover", "cover.toggle", "scene.turn_on")]
    await tried.open(WAYS[way], acts=True)
    for _ in range(2):  # a no; the next press asks again
        await tried.tap()
        asked = await tried.get("ask")
        assert "Garage door" in {asked["device"], *asked["also"]}
        await tried.act(decline=asked["token"])
        await home.async_block_till_done()
    assert not any(calls)


@pytest.mark.parametrize("entity", ["lock.front", "siren.hall"])
async def test_a_yes_is_for_one_press(home: HomeAssistant, tried: Try, entity: str) -> None:  # noqa: F811
    domain = entity.partition(".")[0]
    service = {"lock": "unlock", "siren": "turn_on"}[domain]
    calls = async_mock_service(home, domain, service)
    await tried.open({"action": f"{domain}.{service}", "target": {"entity_id": entity}}, acts=True)
    await tried.tap()
    asked = await tried.get("ask")
    assert not calls
    await tried.act(confirm=asked["token"])
    assert await tried.get("ran")
    await tried.act(confirm=asked["token"])
    assert await tried.get("say") == "too_late"
    await tried.tap()
    assert (await tried.get("ask"))["token"] != asked["token"]
    assert len(calls) == 1


async def test_what_the_person_may_not_do_home_assistant_refuses(
    home: HomeAssistant,  # noqa: F811
    tried: Try,
    hass_admin_user: User,
) -> None:
    lit, unlocked = async_mock_service(home, "light", "turn_on"), async_mock_service(home, "lock", "unlock")
    await tried.open(UNLOCK, SOFA, acts=True)
    # Their rights are read at the tap. The command itself is an administrator's, so the session alone is asked here.
    session = next(iter(home.data[TRIES].values()))
    limit(hass_admin_user, {"entities": {"entity_ids": {"light.sofa": True}}})
    await session.async_emit(json.dumps({"v": tried.go}))
    assert await tried.until(lambda e: e.get("say") == "not_allowed")
    await home.async_block_till_done()
    assert not lit and not unlocked
    refused = await tried.send("try_act", on=True)
    assert refused["error"]["code"] == "unauthorized"


async def test_another_connection_cannot_turn_it_on(home: HomeAssistant, tried: Try, hass_ws_client: Any) -> None:  # noqa: F811
    await tried.open(SOFA)
    assert (await Try(await hass_ws_client(home)).send("try_act", on=True))["error"]["code"] == "not_found"


async def test_a_failed_tap_says_why_and_the_glass_shows_the_device_again(home: HomeAssistant, tried: Try) -> None:  # noqa: F811
    async def broken(_call: ServiceCall) -> None:
        raise HomeAssistantError("the bridge does not answer")

    home.services.async_register("light", "turn_on", broken)
    await tried.open(SOFA, bindings={"b": {"entity_id": "light.sofa"}}, acts=True)
    await tried.tap()
    said = await tried.until(lambda e: "say" in e)
    assert (said["say"], said["with"]) == ("press_failed", {"why": "the bridge does not answer"})
    assert "on" in json.loads(await tried.get("true")).values()


async def test_a_device_that_is_away_is_said(home: HomeAssistant, tried: Try) -> None:  # noqa: F811
    lit = async_mock_service(home, "light", "turn_on")
    await tried.open(SOFA, acts=True)
    home.states.async_set("light.sofa", "unavailable", {"friendly_name": "Sofa"})
    await tried.tap()
    said = await tried.until(lambda e: "say" in e)
    assert (said["say"], said["with"]) == ("unavailable", {"name": "Sofa"}) and not lit


async def test_a_tap_that_calls_nothing_is_neither_named_nor_asked(home: HomeAssistant, tried: Try) -> None:  # noqa: F811
    """A locked lock's tile opens its own question on the glass: that tap runs nothing."""
    locked = {"condition": "template", "value_template": "{{ not is_state('lock.front', 'locked') }}"}
    await tried.open({"if": [locked], "then": [{"action": "lock.lock", "target": {"entity_id": "lock.front"}}]})
    await tried.tap()
    assert await tried.get("would_run") == []
    await tried.act(on=True)
    await tried.tap()
    await home.async_block_till_done()
    assert not [e for e in tried.early if {"ran", "say", "ask"} & set(e)]
    home.states.async_set("lock.front", "unlocked", {"friendly_name": "Front lock"})
    await tried.act(on=False)
    await tried.tap()
    assert await tried.get("would_run") == ["lock.lock · Front lock"]


PUMP = {"target": {"entity_id": "switch.pump"}}


@pytest.mark.parametrize("way", ["marked", "group", "script", "not_begun", "more_than_begun", "mixed"])
async def test_looking_only_still_switches_off_what_the_press_switched_on(
    home: HomeAssistant,  # noqa: F811
    tried: Try,
    way: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home.states.async_set("switch.pump", "off", {"friendly_name": "Pump"})
    home.states.async_set("group.water", "off", {"entity_id": ["switch.pump"]})
    home.states.async_set("switch.freezer", "on", {"friendly_name": "Freezer"})
    if way in ("marked", "mixed"):
        monkeypatch.setattr("custom_components.lumilang.asking._marked", lambda _hass: {"switch.pump"})
    sequence = [{"action": "switch.turn_on", **PUMP}]
    assert await async_setup_component(home, "script", {"script": {"water": {"sequence": sequence}}})
    async_mock_service(home, "homeassistant", "turn_on")
    async_mock_service(home, "switch", "turn_on")
    off = async_mock_service(home, "switch", "turn_off")
    first = {
        "marked": {"action": "switch.turn_on", **PUMP},
        "group": {"action": "homeassistant.turn_on", "target": {"entity_id": "group.water"}},
        "script": {"action": "script.turn_on", "target": {"entity_id": "script.water"}},
        "not_begun": SOFA,
        "more_than_begun": {"action": "switch.turn_on", **PUMP},
        "mixed": {"action": "switch.turn_on", **PUMP},
    }[way]
    async_mock_service(home, "light", "turn_on")
    end = (
        PUMP
        if way not in ("more_than_begun", "mixed")
        else {"target": {"entity_id": ["switch.pump", "switch.freezer"]}}
    )
    await tried.open(first, {"delay": {"milliseconds": 300}}, {"action": "switch.turn_off", **end}, acts=True)
    await tried.tap()
    if way in ("marked", "mixed"):
        await tried.act(confirm=(await tried.get("ask"))["token"])
    await asyncio.sleep(0.1)
    await tried.act(on=False)
    await asyncio.sleep(0.5)
    await home.async_block_till_done()
    assert len(off) == (way in ("marked", "group", "script"))


BLIND = {"target": {"entity_id": "cover.blind"}}


def _blind(home: HomeAssistant, kind: str) -> dict[str, list[ServiceCall]]:  # noqa: F811
    home.states.async_set("cover.blind", "closed", {"friendly_name": "Blind", "device_class": kind})
    return {
        s: async_mock_service(home, *s.split(".")) for s in ("cover.open_cover", "cover.stop_cover", "light.turn_on")
    }


@pytest.mark.parametrize("kind", ["shutter", "garage"])
async def test_looking_only_leaves_nothing_moving(home: HomeAssistant, tried: Try, kind: str) -> None:  # noqa: F811
    """What a press began it still stops, past the steps that are left out; one that asks only after its yes."""
    calls = _blind(home, kind)
    wait = {"delay": {"milliseconds": 200}}
    await tried.open(
        {"action": "cover.open_cover", **BLIND}, wait, SOFA, wait, {"action": "cover.stop_cover", **BLIND}, acts=True
    )
    await tried.tap()
    if kind == "garage":
        await tried.act(confirm=(await tried.get("ask"))["token"])
    await asyncio.sleep(0.1)
    await tried.act(on=False)
    await asyncio.sleep(0.6)
    await home.async_block_till_done()
    assert {s: len(c) for s, c in calls.items()} == {"cover.open_cover": 1, "cover.stop_cover": 1, "light.turn_on": 0}


async def test_a_press_that_was_ended_stays_ended(home: HomeAssistant, tried: Try) -> None:  # noqa: F811
    lit, fired = async_mock_service(home, "light", "turn_on"), async_capture_events(home, "my_event")
    await tried.open({"delay": {"milliseconds": 300}}, SOFA, {"event": "my_event"}, acts=True)
    await tried.tap()
    await asyncio.sleep(0.05)
    await tried.act(on=False)
    await tried.act(on=True)
    await asyncio.sleep(0.6)
    await home.async_block_till_done()
    assert not lit and not fired


@pytest.mark.parametrize("how", ["choice", "opened"])
async def test_looking_only_ends_a_press_of_a_page_that_was_left(home: HomeAssistant, tried: Try, how: str) -> None:  # noqa: F811
    lit = async_mock_service(home, "light", "turn_on")
    await tried.open({"delay": {"milliseconds": 500}}, SOFA, acts=True)
    await tried.tap()
    await asyncio.sleep(0.05)
    first = next(iter(home.data[TRIES]))
    home.data[TRIES][first].async_close()
    home.data[TRIES].pop(first)
    await tried.open(SOFA, acts=how == "choice")
    if how == "choice":
        await tried.act(on=False)
    await asyncio.sleep(0.8)
    await home.async_block_till_done()
    assert len(lit) == (how == "opened")  # a design that is only opened, perhaps on another device, ends nothing


async def test_looking_only_while_the_question_is_put_together_asks_nothing(
    home: HomeAssistant,  # noqa: F811
    tried: Try,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    looked, go = asyncio.Event(), asyncio.Event()

    async def slow(_hass: HomeAssistant, service: str) -> str:
        looked.set()
        await go.wait()
        return service

    monkeypatch.setattr("custom_components.lumilang.asking.async_service_name", slow)
    monkeypatch.setattr("custom_components.lumilang.asking.word_of", lambda _service: None)
    unlocked = async_mock_service(home, "lock", "unlock")
    await tried.open(UNLOCK, acts=True)
    await tried.tap()
    await looked.wait()
    await tried.act(on=False)
    go.set()
    await home.async_block_till_done()
    await tried.act(on=False)
    assert not unlocked and not [e for e in tried.early if "ask" in e]


async def test_an_ended_press_that_repeats_comes_to_an_end(home: HomeAssistant, tried: Try) -> None:  # noqa: F811
    lit = async_mock_service(home, "light", "turn_on")
    until = [{"condition": "state", "entity_id": "light.sofa", "state": "never"}]
    await tried.open({"delay": {"milliseconds": 200}}, {"repeat": {"sequence": [SOFA], "until": until}}, acts=True)
    await tried.tap()
    await asyncio.sleep(0.05)
    await tried.act(on=False)
    await asyncio.sleep(0.5)
    await home.async_block_till_done()
    assert not lit and not home.data[TRYING]


async def test_rights_are_read_at_each_step(home: HomeAssistant, tried: Try, hass_admin_user: User) -> None:  # noqa: F811
    lit = async_mock_service(home, "light", "turn_on")
    await tried.open({"delay": {"milliseconds": 200}}, SOFA, acts=True)
    await tried.tap()
    await asyncio.sleep(0.05)
    limit(hass_admin_user, {"entities": {"entity_ids": {"lock.front": True}}})
    assert await tried.until(lambda e: e.get("say") == "not_allowed")
    assert not lit


async def test_only_the_devices_reached_are_named(home: HomeAssistant, tried: Try) -> None:  # noqa: F811
    async_mock_service(home, "light", "turn_on")
    home.states.async_set("light.hall", "unavailable", {"friendly_name": "Hall"})
    await tried.open({**SOFA, "target": {"entity_id": ["light.sofa", "light.hall"]}}, acts=True)
    await tried.tap()
    assert await tried.get("ran") == {"devices": ["Sofa"], "away": ["Hall"]}


async def test_a_script_named_like_a_stop_is_no_stop(home: HomeAssistant, tried: Try) -> None:  # noqa: F811
    ran = async_mock_service(home, "script", "stop_cover")
    await tried.open({"delay": {"milliseconds": 200}}, {"action": "script.stop_cover"}, acts=True)
    await tried.tap()
    await asyncio.sleep(0.05)
    await tried.act(on=False)
    await asyncio.sleep(0.4)
    await home.async_block_till_done()
    assert not ran


WIDE = {
    "restart": {"action": "homeassistant.restart"},
    "shell": {"action": "shell_command.wipe"},
    "python": {"action": "python_script.clean"},
    "backup": {"action": "backup.create"},
    "update": {"action": "update.install", "target": {"entity_id": "update.core"}},
    "reload": {"action": "automation.reload"},
    "delete": {"action": "todo.remove_item", "target": {"entity_id": "todo.list"}},
    "everything": {"action": "light.turn_off", "target": {"entity_id": "all"}},
    "a room": {"action": "light.turn_off", "target": {"area_id": "kitchen"}},
    "a floor": {"action": "light.turn_off", "target": {"floor_id": "ground"}},
    "a label": {"action": "light.turn_off", "target": {"label_id": "night"}},
    "a room in the data": {"action": "light.turn_off", "data": {"area_id": "kitchen"}},
    "in a script": {"action": "script.turn_on", "target": {"entity_id": "script.nightly"}},
    "a script's own service": {"action": "script.nightly"},
    "a script named stop": {"action": "script.stop"},
    "a room handed to a script": {"action": "script.room_off", "data": {"room": "kitchen"}},
    "a target a script writes": {"action": "script.target_off", "data": {"to": {"area_id": "kitchen"}}},
    "everything handed to a script": {"action": "script.one_off", "data": {"which": "all"}},
    "a room's devices in a script": {"action": "script.every_off"},
    "devices in a group a script opens": {"action": "script.group_off"},
    "a restart key": {"action": "button.press", "target": {"entity_id": "button.router"}},
    "a factory reset key": {"action": "button.press", "target": {"entity_id": "button.plug_factory_reset"}},
}
OFF = "light.turn_off"
SCRIPTS = {
    "nightly": [{"choose": [{"conditions": "{{ true }}", "sequence": [{"action": "homeassistant.restart"}]}]}],
    "stop": [{"action": "shell_command.wipe"}],
    "room_off": [{"action": OFF, "target": {"area_id": "{{ room }}"}}],
    "target_off": [{"action": OFF, "target": "{{ to }}"}],
    "every_off": [{"action": OFF, "target": {"entity_id": "{{ area_entities('kitchen') }}"}}],
    "group_off": [{"action": OFF, "target": {"entity_id": "{{ expand('group.x') | list }}"}}],
    "one_off": [{"action": OFF, "target": {"entity_id": "{{ which }}"}}],
}


@pytest.mark.parametrize("way", WIDE)
async def test_what_reaches_the_whole_home_asks_each_time(home: HomeAssistant, tried: Try, way: str) -> None:  # noqa: F811
    scripts = {name: {"sequence": steps} for name, steps in SCRIPTS.items()}
    assert await async_setup_component(home, "script", {"script": scripts})
    for entity in ("update.core", "todo.list", "button.plug_factory_reset"):
        home.states.async_set(entity, "on")
    home.states.async_set("button.router", "on", {"device_class": "restart"})
    calls = async_mock_service(home, *WIDE[way]["action"].split("."))
    await tried.open(WIDE[way], acts=True)
    for _ in range(2):
        await tried.tap()
        asked = await tried.get("ask")
        assert asked["wide"]["all"] is ("everything" in way or "devices in" in way) and asked["action"]
        await tried.act(decline=asked["token"])
    await home.async_block_till_done()
    assert not calls
    await tried.tap()
    await tried.act(confirm=(await tried.get("ask"))["token"])
    assert await tried.get("ran")
    assert len(calls) == 1


async def test_one_device_or_an_own_script_does_not_ask(home: HomeAssistant, tried: Try) -> None:  # noqa: F811
    templated = {"action": "light.turn_on", "target": {"entity_id": "{{ which }}"}}
    scripts = {"calm": {"sequence": [SOFA]}, "named": {"sequence": [templated]}}
    assert await async_setup_component(home, "script", {"script": scripts})
    lit = async_mock_service(home, "light", "turn_on")
    named = {"action": "script.named", "data": {"which": "light.sofa"}}
    await tried.open(SOFA, {"action": "script.calm"}, named, acts=True)
    await tried.tap()
    assert await tried.get("ran")
    assert len(lit) == 3 and not [e for e in tried.early if "ask" in e]


async def test_a_press_is_tried_as_a_tap(home: HomeAssistant, tried: Try) -> None:  # noqa: F811
    node = {**NODE, "children": [{**KEY, "on": {"press": KEY["on"]["tap"]}}]}
    tile = {"tile": "lumilang", "node": node, "bindings": {}, "actions": {"go": [SOFA]}}
    design = {"header": "none", "theme": "ha", "pages": [{"layout": "focus", "tiles": [tile]}]}
    assert (await tried.send("try", design=design))["success"]
    doc = (await tried.until(lambda e: e.get("leaf") == "dn/lumilang/doc"))["payload"]
    assert '"tap"' in doc and '"press"' not in doc
