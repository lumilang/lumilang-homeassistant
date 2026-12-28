"""What a press on a dashboard card may do, what it asks before, and what is left of it (HA-110)."""

from __future__ import annotations

import asyncio
import gc
import json
from typing import Any

from homeassistant.auth.models import User
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.lumilang import asking, card
from custom_components.lumilang.designs import DESIGNS
from custom_components.lumilang.draft import DRAFTS

from .test_card import BLIND, GLASS, SESSION, Card, home, limit  # noqa: F401

KEY = {"type": "row", "id": "k", "height": 44, "width": "fill", "on": {"tap": {"emit": "go"}}, "children": []}
NODE = {"type": "col", "width": "fill", "height": "fill", "children": [KEY]}
SOFA = {"entity_id": "light.sofa"}


async def screen(hass: HomeAssistant, actions: list[Any], bindings: Any = None, node: Any = None) -> str:
    tile = {"tile": "lumilang", "node": node or NODE, "bindings": bindings or {}, "actions": {"go": actions}}
    spec = {"header": "none", "theme": "ha", "pages": [{"layout": "focus", "tiles": [tile]}]}
    made = await hass.data[DESIGNS].async_create({"name": "T", "spec": spec})
    return made.get("id") or made["design_id"]


def verbs(node: Any) -> list[str]:
    if isinstance(node, list):
        return [v for x in node for v in verbs(x)]
    if not isinstance(node, dict):
        return []
    own = [node["emit"]] if isinstance(node.get("emit"), str) else []
    return own + [v for x in node.values() for v in verbs(x)]


async def shown(hass: HomeAssistant, client: Any, actions: list[Any], bindings: Any = None) -> tuple[Card, str]:
    c = Card(client)
    await c.open(screen=await screen(hass, actions, bindings))
    go = next(v for v in verbs(await c.leaf("dn/lumilang/doc")) if v.endswith("go"))
    await c.leaf("dn/lumilang/state")
    return c, go


GARAGE = {"entity_id": "cover.garage"}
WAYS = {
    "plain": {"action": "cover.open_cover", "target": GARAGE},
    "in capitals": {"action": "cover.open_cover", "target": {"entity_id": "COVER.Garage"}},
    "a group": {"action": "cover.open_cover", "target": {"entity_id": "cover.all_doors"}},
    "data beside a target": {"action": "cover.open_cover", "target": {"area_id": "nowhere"}, "data": GARAGE},
    "on the step, as it was written before": {"service": "cover.open_cover", **GARAGE},
    "a script": {"action": "script.turn_on", "target": {"entity_id": "script.open_garage"}},
    "a script's own service": {"action": "script.open_garage"},
    "everything": {"action": "cover.toggle", "target": {"entity_id": "all"}},
    "a scene": {"scene": "scene.leaving"},
    "a template": {"action": "cover.open_cover", "target": {"entity_id": "{{ 'cover.' ~ 'garage' }}"}},
}


async def _ways(hass: HomeAssistant) -> None:
    script = {"open_garage": {"alias": "Open garage", "sequence": [WAYS["plain"]]}}
    assert await async_setup_component(hass, "script", {"script": script})
    hass.states.async_set("cover.all_doors", "closed", {"friendly_name": "All", "entity_id": ["cover.garage"]})
    hass.states.async_set("scene.leaving", "2026-01-01", {"friendly_name": "Leaving", "entity_id": ["cover.garage"]})


@pytest.mark.parametrize("way", WAYS)
async def test_the_garage_asks_however_it_is_named(home: HomeAssistant, hass_ws_client: Any, way: str) -> None:  # noqa: F811
    await _ways(home)
    calls = [async_mock_service(home, *s.split(".")) for s in ("cover.open_cover", "cover.toggle", "scene.turn_on")]
    c, go = await shown(home, await hass_ws_client(home), [WAYS[way]])
    await c.press(go)
    named = set()
    while not any(calls):
        asked = (await c.until(lambda e: "confirm" in e))["confirm"]
        named |= {asked["name"], *asked["also"]}
        await c.yes(asked["id"])
        await asyncio.sleep(0.1)  # not until all is done: the next question would run out of time
    assert "Garage door" in named and sum(map(len, calls)) == 1


@pytest.mark.parametrize("way", WAYS)
async def test_who_may_not_open_the_garage_does_not(
    home: HomeAssistant,  # noqa: F811
    hass_ws_client: Any,
    hass_admin_user: User,
    way: str,
) -> None:
    await _ways(home)
    calls = [async_mock_service(home, *s.split(".")) for s in ("cover.open_cover", "cover.toggle", "scene.turn_on")]
    limit(hass_admin_user, {"entities": {"entity_ids": {"light.sofa": True}}})
    c, go = await shown(home, await hass_ws_client(home), [WAYS[way]])
    await c.press(go)
    assert (await c.until(lambda e: "say" in e))["say"] in ("not_allowed", "not_allowed_here")
    await home.async_block_till_done()
    assert not any(calls)


async def test_a_step_that_names_a_device_asks(home: HomeAssistant, hass_ws_client: Any) -> None:  # noqa: F811
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(home)
    device = dr.async_get(home).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", "1")})
    made = er.async_get(home).async_get_or_create("cover", "test", "g", device_id=device.id, config_entry=entry)
    home.states.async_set(made.entity_id, "closed", {**BLIND, "device_class": "garage", "friendly_name": "Side door"})
    assert await async_setup_component(home, "cover", {})
    opened = async_mock_service(home, "cover", "open_cover")
    step = {"device_id": device.id, "domain": "cover", "type": "open", "entity_id": made.id}
    c, go = await shown(home, await hass_ws_client(home), [step])
    await c.press(go)
    asked = (await c.until(lambda e: "confirm" in e))["confirm"]
    assert asked["name"] == "Side door" and not opened


async def test_a_no_ends_the_rest_of_the_press(home: HomeAssistant, hass_ws_client: Any) -> None:  # noqa: F811
    """What follows a refused call in the same press does not run, `continue_on_error` or not."""
    opened, lit = async_mock_service(home, "cover", "open_cover"), async_mock_service(home, "light", "turn_on")
    steps = [{**WAYS["plain"], "continue_on_error": True}, {"action": "light.turn_on", "target": SOFA}]
    c, go = await shown(home, await hass_ws_client(home), steps)
    for _ in range(2):  # the next press asks again
        await c.press(go)
        await c.send(decline=(await c.until(lambda e: "confirm" in e))["confirm"]["id"])
        await home.async_block_till_done()
    assert not opened and not lit


async def test_a_no_does_not_keep_a_door_from_stopping(home: HomeAssistant, hass_ws_client: Any) -> None:  # noqa: F811
    """One press opens the garage for a moment and unlocks: the yes to the garage holds for its stop."""
    assert await async_setup_component(home, "cover", {})
    home.states.async_set("lock.front", "locked", {"friendly_name": "Front lock"})
    opened, unlocked = async_mock_service(home, "cover", "open_cover"), async_mock_service(home, "lock", "unlock")
    stopped = async_mock_service(home, "cover", "stop_cover")
    unlock = {"action": "lock.unlock", "target": {"entity_id": "lock.front"}, "continue_on_error": True}
    steps = [WAYS["plain"], unlock, {"action": "cover.stop_cover", "target": GARAGE}]
    c, go = await shown(home, await hass_ws_client(home), steps)
    await c.press(go)
    await c.yes((await c.until(lambda e: "confirm" in e))["confirm"]["id"])
    await c.send(decline=(await c.until(lambda e: "confirm" in e))["confirm"]["id"])
    await home.async_block_till_done()
    assert (len(opened), len(unlocked), len(stopped)) == (1, 0, 1)


async def test_a_call_without_a_context_is_refused_alone(home: HomeAssistant, hass_ws_client: Any) -> None:  # noqa: F811
    opened = async_mock_service(home, "cover", "open_cover")
    c, _go = await shown(home, await hass_ws_client(home), [WAYS["plain"]])
    asks = next(iter(home.data[card.CARDS].values())).asks
    for answer in ("decline", "confirm"):
        running = asyncio.create_task(asks.async_check("cover.open_cover", dict(GARAGE), None, None))
        asked = (await c.until(lambda e: "confirm" in e))["confirm"]
        await c.send(**{answer: asked["id"]})
        [said] = await asyncio.gather(running, return_exceptions=True)
        assert isinstance(said, asking.Unconfirmed) == (answer == "decline")
    assert not opened


async def test_a_question_says_what_would_happen(home: HomeAssistant, hass_ws_client: Any) -> None:  # noqa: F811
    """An action without a sentence of its own is named as Home Assistant names it."""
    assert await async_setup_component(home, "cover", {})
    c, go = await shown(home, await hass_ws_client(home), [{"action": "cover.toggle", "target": GARAGE}])
    await c.press(go)
    asked = (await c.until(lambda e: "confirm" in e))["confirm"]
    assert (asked["does"], asked["name"]) == ("other", "Garage door")
    assert asked["what"] and asked["what"] != "cover.toggle"


async def test_a_second_press_is_dropped_while_the_question_is_put_together(
    home: HomeAssistant,  # noqa: F811
    hass_ws_client: Any,
    monkeypatch: Any,
) -> None:
    assert await async_setup_component(home, "cover", {})
    toggled, named = async_mock_service(home, "cover", "toggle"), asyncio.Event()

    async def slowly(_hass: HomeAssistant, _service: str) -> str:
        await named.wait()
        return "Toggle"

    monkeypatch.setattr(asking, "async_service_name", slowly)
    c, go = await shown(home, await hass_ws_client(home), [{"action": "cover.toggle", "target": GARAGE}])
    await c.press(go)
    await asyncio.sleep(0.05)
    await c.press(go)
    [session] = home.data[card.CARDS].values()
    assert len(session._running) == 1
    named.set()
    await c.yes((await c.until(lambda e: "confirm" in e))["confirm"]["id"])
    await home.async_block_till_done()
    assert len(toggled) == 1 and not session.asks.up


async def test_a_question_has_its_whole_time_after_a_slow_name(
    home: HomeAssistant,  # noqa: F811
    hass_ws_client: Any,
    monkeypatch: Any,
) -> None:
    """The time to answer starts when the page shows the question, not while the service's name is looked up."""
    assert await async_setup_component(home, "cover", {})
    toggled = async_mock_service(home, "cover", "toggle")

    async def slowly(_hass: HomeAssistant, _service: str) -> str:
        await asyncio.sleep(0.3)
        return "Toggle"

    monkeypatch.setattr(asking, "async_service_name", slowly)
    monkeypatch.setattr(asking, "ASK_FOR", 0.5)
    c, go = await shown(home, await hass_ws_client(home), [{"action": "cover.toggle", "target": GARAGE}])
    await c.press(go)
    asked = (await c.until(lambda e: "confirm" in e))["confirm"]
    await asyncio.sleep(0.35)  # past the half second counted from the press, inside the one counted from the question
    await c.yes(asked["id"])
    await home.async_block_till_done()
    assert len(toggled) == 1


async def test_a_name_that_does_not_come_still_asks(
    home: HomeAssistant,  # noqa: F811
    hass_ws_client: Any,
    monkeypatch: Any,
) -> None:
    """A lookup that hangs names the service itself after a while; the press is asked, not dropped without a word."""
    assert await async_setup_component(home, "cover", {})
    toggled, never = async_mock_service(home, "cover", "toggle"), asyncio.Event()

    async def hangs(_hass: HomeAssistant, _service: str) -> str:
        await never.wait()
        return "Toggle"

    monkeypatch.setattr(asking, "async_service_name", hangs)
    monkeypatch.setattr(card, "NAME_FOR", 0.05)
    c, go = await shown(home, await hass_ws_client(home), [{"action": "cover.toggle", "target": GARAGE}])
    await c.press(go)
    asked = (await c.until(lambda e: "confirm" in e))["confirm"]
    assert asked["what"] == "cover.toggle"
    await c.yes(asked["id"])
    await home.async_block_till_done()
    assert len(toggled) == 1


async def test_a_touch_taken_away_puts_the_values_back(home: HomeAssistant, hass_ws_client: Any) -> None:  # noqa: F811
    c = Card(await hass_ws_client(home))
    await c.open(ready="blinds", entities=["cover.front"])
    await c.leaf("dn/lumilang/state")
    await c.send(again=True)
    assert json.loads((await c.until(lambda e: "true" in e))["true"])["t0.lvl"] == 40


async def test_a_deleted_screen_does_nothing_until_it_is_back(home: HomeAssistant, hass_ws_client: Any) -> None:  # noqa: F811
    design_id = await screen(home, [WAYS["plain"]])
    c = Card(await hass_ws_client(home))
    await c.open(screen=design_id)
    await c.leaf("dn/lumilang/state")
    designs, [session] = home.data[DESIGNS], home.data[card.CARDS].values()
    was = {k: designs.get(design_id)[k] for k in ("name", "spec")}
    await designs.async_delete(design_id)
    await c.until(lambda e: e.get("deleted"))
    assert not session._actions and session._bindings is None and not session._watch
    await designs.async_create(was, design_id)
    await c.leaf("dn/lumilang/doc")
    assert session._actions


async def test_a_screen_deleted_while_it_compiles_does_not_come_back(home: HomeAssistant, hass_ws_client: Any) -> None:  # noqa: F811
    design_id = await screen(home, [WAYS["plain"]])
    c = Card(await hass_ws_client(home))
    await c.open(screen=design_id)
    await c.leaf("dn/lumilang/state")
    [session] = home.data[card.CARDS].values()
    ready, compiled = asyncio.Event(), session._compiled

    async def slowly(*args: Any) -> Any:
        await ready.wait()
        return await compiled(*args)

    session._compiled = slowly
    session.show_again()
    await home.data[DESIGNS].async_delete(design_id)
    ready.set()
    await home.async_block_till_done()
    assert session.stopped and not session._actions and session._bindings is None and not session._watch
    await c.send(again=True)
    assert (await c.until(lambda e: "leaf" in e or e.get("deleted"))).get("deleted")


async def test_a_screen_a_change_replaced_goes_on_where_it_is_open(home: HomeAssistant, hass_ws_client: Any) -> None:  # noqa: F811
    """The dashboard on the wall names it until the page is loaded anew."""
    design_id = await screen(home, [WAYS["plain"]])
    c = Card(await hass_ws_client(home))
    await c.open(screen=design_id)
    await c.leaf("dn/lumilang/state")
    [session] = home.data[card.CARDS].values()
    home.data[DRAFTS]._drafts[design_id] = {"steps": [], "at": "2026-01-01", "kept": False}
    await home.data[DESIGNS].async_delete(design_id)
    await home.async_block_till_done()
    assert session._actions and not session.stopped


async def test_one_yes_is_for_what_it_names(home: HomeAssistant, hass_ws_client: Any) -> None:  # noqa: F811
    home.states.async_set("lock.front", "locked", {"friendly_name": "Front lock"})
    opened, unlocked = async_mock_service(home, "cover", "open_cover"), async_mock_service(home, "lock", "unlock")
    steps = [WAYS["plain"], {"action": "lock.unlock", "target": {"entity_id": "lock.front"}}]
    c, go = await shown(home, await hass_ws_client(home), steps)
    await c.press(go)
    first = (await c.until(lambda e: "confirm" in e))["confirm"]
    assert first["name"] == "Garage door"
    await c.yes(first["id"])
    second = (await c.until(lambda e: "confirm" in e))["confirm"]
    assert second["name"] == "Front lock" and (len(opened), len(unlocked)) == (1, 0)
    await c.send(decline=second["id"])
    await home.async_block_till_done()
    assert (len(opened), len(unlocked)) == (1, 0)


async def test_a_yes_does_not_carry_over_to_what_joined_meanwhile(home: HomeAssistant, hass_ws_client: Any) -> None:  # noqa: F811
    opened = async_mock_service(home, "cover", "open_cover")
    await _ways(home)
    c, go = await shown(home, await hass_ws_client(home), [WAYS["a group"]])
    await c.press(go)
    asked = (await c.until(lambda e: "confirm" in e))["confirm"]
    home.states.async_set("cover.gate", "closed", {"device_class": "gate", "friendly_name": "Gate"})
    more = {"friendly_name": "All", "entity_id": ["cover.garage", "cover.gate"]}
    home.states.async_set("cover.all_doors", "closed", more)
    await c.yes(asked["id"])
    assert (await c.until(lambda e: "say" in e))["say"] == "changed_meanwhile"
    assert not opened


async def test_a_device_named_in_a_payload_is_no_device_of_the_action(
    home: HomeAssistant,  # noqa: F811
    hass_ws_client: Any,
    hass_admin_user: User,
) -> None:
    """A message to the broker is about whatever it says, and that is an administrator's to send."""
    sent = async_mock_service(home, "mqtt", "publish")
    er.async_get(home).async_get_or_create("light", "mqtt", "one", suggested_object_id="one")
    c, go = await shown(
        home, await hass_ws_client(home), [{"action": "mqtt.publish", "data": {"topic": "x", "payload": "light.one"}}]
    )
    limit(hass_admin_user, {"entities": {"all": True}})
    await c.press(go)
    assert (await c.until(lambda e: "say" in e))["say"] == "not_allowed_here"
    await home.async_block_till_done()
    assert not sent


@pytest.mark.parametrize("step", [{"action": "shell_command.wipe"}, {"event": "wipe"}])
async def test_an_action_without_a_device_is_an_administrators(
    home: HomeAssistant,  # noqa: F811
    hass_ws_client: Any,
    hass_admin_user: User,
    step: dict[str, Any],
) -> None:
    ran: list[Any] = async_mock_service(home, "shell_command", "wipe")
    home.bus.async_listen("wipe", ran.append)
    c, go = await shown(home, await hass_ws_client(home), [step])
    await c.press(go)
    await home.async_block_till_done()
    assert len(ran) == 1
    limit(hass_admin_user, {"entities": {"all": True}})
    await c.press(go)
    assert (await c.until(lambda e: "say" in e))["say"] == "not_allowed_here"
    await home.async_block_till_done()
    assert len(ran) == 1


STEPS = [
    {"action": "light.turn_on", "target": SOFA},
    {"delay": {"milliseconds": 2500}},
    {"action": "light.turn_off", "target": SOFA},
]


@pytest.mark.parametrize("how", ["leaves", "redraws"])
async def test_a_press_goes_on_to_its_end(home: HomeAssistant, hass_ws_client: Any, how: str) -> None:  # noqa: F811
    on, off = (async_mock_service(home, "light", s) for s in ("turn_on", "turn_off"))
    c, go = await shown(home, await hass_ws_client(home), STEPS, {"b": {"entity_id": "light.sofa"}})
    await c.press(go)
    await asyncio.sleep(0.1)
    if how == "leaves":
        await c.client.close()
    else:
        home.states.async_set("light.sofa", "unavailable", home.states.get("light.sofa").attributes)
        await c.leaf("dn/lumilang/doc")
    assert (len(on), len(off)) == (1, 0)
    await asyncio.sleep(2.8)
    assert (len(on), len(off)) == (1, 1)


async def test_a_movement_a_press_began_ends_without_the_page(home: HomeAssistant, hass_ws_client: Any) -> None:  # noqa: F811
    """Open the garage, wait, stop: the yes was to all of it."""
    opened, halted = (async_mock_service(home, "cover", s) for s in ("open_cover", "stop_cover"))
    steps = [WAYS["plain"], {"delay": {"milliseconds": 300}}, {"action": "cover.stop_cover", "target": GARAGE}]
    c, go = await shown(home, await hass_ws_client(home), steps)
    await c.press(go)
    await c.yes((await c.until(lambda e: "confirm" in e))["confirm"]["id"])
    await asyncio.sleep(0.1)
    await c.client.close()
    await asyncio.sleep(0.6)
    assert (len(opened), len(halted)) == (1, 1)


async def test_after_a_refused_press_the_card_shows_the_devices_again(
    home: HomeAssistant,  # noqa: F811
    hass_ws_client: Any,
    hass_admin_user: User,
) -> None:
    limit(hass_admin_user, {"entities": {"entity_ids": {"light.sofa": {"read": True}}}})
    c = Card(await hass_ws_client(home))
    await c.open(ready="lights", entities=["light.sofa"])
    state = await c.leaf("dn/lumilang/state")
    await c.press("t0.lvl", value=90)
    again = json.loads((await c.until(lambda e: "true" in e))["true"])
    assert again["t0.lvl"] == state["t0.lvl"]


def _held(hass: HomeAssistant) -> int:
    gc.collect()
    return sum(isinstance(o, card.CardSession) and o.hass is hass for o in gc.get_objects())


async def test_leaving_while_it_compiles_leaves_nothing(
    home: HomeAssistant,  # noqa: F811
    hass_ws_client: Any,
    monkeypatch: Any,
) -> None:
    real = card.async_compile

    async def slow(*a: Any, **k: Any) -> Any:
        await asyncio.sleep(0.2)
        return await real(*a, **k)

    monkeypatch.setattr(card, "async_compile", slow)
    client = await hass_ws_client(home)
    for i in range(5):
        what = {"session": f"session-{i}", "glass": GLASS, "ready": "blinds", "entities": ["cover.front"]}
        await client.send_json_auto_id({"type": "lumilang/card/open", **what})
        assert (await client.receive_json())["success"]
    await client.close()
    await asyncio.sleep(1)
    await home.async_block_till_done()
    assert _held(home) == 0 and not home.data[card.CARDS]


async def test_opening_again_leaves_no_listener_and_no_script(home: HomeAssistant, hass_ws_client: Any) -> None:  # noqa: F811
    made = await screen(home, STEPS)
    before = len(home.data[DESIGNS]._listeners), len(home.data.get("helpers.script", {}))
    client = await hass_ws_client(home)
    for _ in range(20):
        await client.send_json_auto_id(
            {"type": "lumilang/card/open", "session": SESSION, "glass": GLASS, "screen": made}
        )
    for _ in range(20):
        while (await client.receive_json()).get("type") != "result":
            pass
    await home.async_block_till_done()
    await client.close()
    await asyncio.sleep(1)  # what the last opening still draws ends
    await home.async_block_till_done()
    scripts = home.data["helpers.script"]  # a list in 2026.2, whose last one stays
    assert len(home.data[DESIGNS]._listeners) == before[0]
    assert len(scripts) <= max(before[1], isinstance(scripts, list))
    assert _held(home) <= 1  # the last one may stand in a cache of one; twenty do not


async def test_a_press_is_its_own_pages(home: HomeAssistant, hass_ws_client: Any) -> None:  # noqa: F811
    turned = async_mock_service(home, "light", "turn_off")
    a, b = Card(await hass_ws_client(home)), await hass_ws_client(home)
    await a.open(ready="lights", entities=["light.sofa"])
    await a.leaf("dn/lumilang/state")
    press = json.dumps({"doc": "x", "v": "t0.tap", "value": 0})
    await b.send_json_auto_id({"type": "lumilang/card/press", "session": SESSION, "payload": press})
    assert not (await b.receive_json())["success"]
    await home.async_block_till_done()
    assert not turned


async def test_a_yes_from_another_page_opens_nothing(
    home: HomeAssistant,  # noqa: F811
    hass_ws_client: Any,
    monkeypatch: Any,
) -> None:
    """Only the page that pressed can say yes: the question's own token, sent over another connection, is refused."""
    monkeypatch.setattr(asking, "ASK_FOR", 0.5)
    assert await async_setup_component(home, "cover", {})
    toggled = async_mock_service(home, "cover", "toggle")
    c, go = await shown(home, await hass_ws_client(home), [{"action": "cover.toggle", "target": GARAGE}])
    other = await hass_ws_client(home)
    await c.press(go)
    token = (await c.until(lambda e: "confirm" in e))["confirm"]["id"]
    await other.send_json_auto_id({"type": "lumilang/card/press", "session": SESSION, "confirm": token})
    assert not (await other.receive_json())["success"]
    await home.async_block_till_done()  # the question runs out with no yes
    assert not toggled
