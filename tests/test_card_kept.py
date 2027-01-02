"""A screen file on a dashboard card (HA-305): what the person kept, with the limits they kept it with."""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.files import FILES, SCREENS_DIR

from .test_card import Card, home, limit  # noqa: F401 - the fixture

NAME = "evening.lumi.json"
COLOURS = {"mode": "dark", "colors": {"bg": "#102030", "fg": "#ffeedd", "surface-1": "#203040", "accent": "#ff8800"}}


def button(verb: str, node: str = "b") -> dict[str, Any]:
    return {"type": "button", "id": node, "text": "Go", "on": {"tap": verb}}


def screen(*children: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"lumilang": 1, "id": "s", "root": {"type": "col", "children": list(children)}, **more}


def agreed(*names: str) -> dict[str, Any]:
    return {n: {"entity_id": ".".join(n.split(".")[:2])} for n in names}


async def save(hass: HomeAssistant, document: dict[str, Any], side: dict[str, Any] | None = None) -> None:
    folder = Path(hass.config.path(*SCREENS_DIR))

    def write() -> None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / NAME).write_text(json.dumps(document))
        (folder / "evening.lumi.yaml").write_text(json.dumps(side or {}))

    await hass.async_add_executor_job(write)
    hass.data[FILES]._mtimes.pop(NAME, None)
    await hass.data[FILES].async_poll()
    await hass.data[FILES].async_checked()


def claim(*names: str, **more: Any) -> dict[str, Any]:
    pin = {"source": "link", "at": "2026-01-01T00:00:00", "actions": "design", "controls": agreed(*names)}
    return {"claim": {**pin, **more}}


async def test_it_shows_and_runs_what_was_agreed_and_nothing_else(home: HomeAssistant, hass_ws_client: Any) -> None:
    on, off = async_mock_service(home, "light", "toggle"), async_mock_service(home, "cover", "open_cover")
    document = screen(
        {"type": "label", "id": "l", "text": "{sofa}"}, button("light.sofa.toggle"), button("cover.front.open", "c")
    )
    side = {**claim("light.sofa.toggle"), "bindings": {"sofa": "light.sofa"}}
    await save(home, document, side)
    c = Card(await hass_ws_client(home))
    await c.open(file=NAME)
    assert (await c.leaf("dn/lumilang/doc"))["id"] == "s"
    assert (await c.leaf("dn/lumilang/state"))["sofa"] == "on"
    await c.press("light.sofa.toggle")
    await c.press("cover.front.open")  # drawn on it, and not what the person agreed to
    await c.press("light.secret.toggle")  # not on it at all
    await home.async_block_till_done()
    assert [call.data["entity_id"] for call in on] == ["light.sofa"] and not off
    assert on[0].context.user_id  # the person's own


async def test_what_opens_the_home_still_asks(home: HomeAssistant, hass_ws_client: Any) -> None:
    opened = async_mock_service(home, "cover", "open_cover")
    await save(home, screen(button("cover.garage.open")), claim("cover.garage.open"))
    c = Card(await hass_ws_client(home))
    await c.open(file=NAME)
    await c.leaf("dn/lumilang/state")
    await c.press("cover.garage.open")
    asked = (await c.until(lambda e: "confirm" in e))["confirm"]
    assert (asked["does"], asked["name"]) == ("open", "Garage door") and not opened
    await c.yes(asked["id"])
    await home.async_block_till_done()
    assert len(opened) == 1


async def test_a_lock_and_an_alarm_ask_too(home: HomeAssistant, hass_ws_client: Any) -> None:
    home.states.async_set("lock.front", "locked", {"friendly_name": "Front door"})
    home.states.async_set("alarm_control_panel.home", "armed_away", {"friendly_name": "Alarm"})
    unlocked = async_mock_service(home, "lock", "unlock")
    disarmed = async_mock_service(home, "alarm_control_panel", "alarm_disarm")
    side = claim("lock.front.unlock", runs={"off": [{"entity_id": "alarm_control_panel.home"}]})
    aim = {"entity_id": "alarm_control_panel.home"}
    side["actions"] = {"off": [{"action": "alarm_control_panel.alarm_disarm", "target": aim}]}
    await save(home, screen(button("lock.front.unlock"), button("off", "o")), side)
    c = Card(await hass_ws_client(home))
    await c.open(file=NAME)
    await c.leaf("dn/lumilang/state")
    for verb, name in (("lock.front.unlock", "Front door"), ("off", "Alarm")):
        await c.press(verb)
        asked = (await c.until(lambda e: "confirm" in e))["confirm"]
        assert asked["name"] == name
        await c.send(decline=asked["id"])
        await home.async_block_till_done()
    assert not unlocked and not disarmed


async def test_a_camera_the_viewer_may_not_see_leaves_no_link(
    home: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str, hass_read_only_user: Any
) -> None:
    home.states.async_set("camera.yard", "idle", {"entity_picture": "/api/camera_proxy/camera.yard?token=x"})
    picture = {"type": "image", "id": "i", "src": {"$": "pic"}, "width": "20mm", "height": "10mm"}
    await save(home, screen(picture), {**claim(), "bindings": {"pic": {"camera": "camera.yard"}}})
    c = Card(await hass_ws_client(home))
    await c.open(file=NAME)
    assert "/camera/" in (await c.leaf("dn/lumilang/state"))["pic"]
    limit(hass_read_only_user, {"entities": {"entity_ids": {"light.sofa": {"read": True}}}})
    c = Card(await hass_ws_client(home, hass_read_only_access_token))
    await c.open(file=NAME)
    assert "Not visible to you" in json.dumps(await c.leaf("dn/lumilang/doc"))
    assert "pic" not in await c.leaf("dn/lumilang/state") and "/camera/" not in json.dumps(c.events)


async def test_a_file_that_does_not_load_is_not_called_deleted(home: HomeAssistant, hass_ws_client: Any) -> None:
    await save(home, {"lumilang": 1})
    c = Card(await hass_ws_client(home))
    await c.open(file=NAME)
    assert "Repairs" in (await c.until(lambda e: "error" in e or "deleted" in e))["error"]


async def test_another_device_under_the_same_name_is_not_moved(home: HomeAssistant, hass_ws_client: Any) -> None:
    on, scene = async_mock_service(home, "light", "toggle"), async_mock_service(home, "light", "turn_on")
    side = claim("light.sofa.toggle", runs={"go": [{"entity_id": "light.sofa"}]})
    side["actions"] = {"go": [{"action": "light.turn_on", "target": {"entity_id": "light.sofa"}}]}
    await save(home, screen(button("light.sofa.toggle"), button("go", "g")), side)
    home.states.async_remove("light.sofa")
    other = er.async_get(home).async_get_or_create("light", "other", "1", suggested_object_id="sofa")
    home.states.async_set(other.entity_id, "on", {"supported_color_modes": ["onoff"]})
    assert other.entity_id == "light.sofa"
    c = Card(await hass_ws_client(home))
    await c.open(file=NAME)
    await c.leaf("dn/lumilang/state")
    for verb in ("light.sofa.toggle", "go"):
        await c.press(verb)
        assert (await c.until(lambda e: "say" in e))["say"] == "press_failed"
    assert not on and not scene


async def test_a_designs_action_runs_only_if_it_was_shown(home: HomeAssistant, hass_ws_client: Any) -> None:
    on = async_mock_service(home, "light", "turn_on")
    step = [{"action": "light.turn_on", "target": {"entity_id": "light.sofa"}}]
    side = {**claim(runs={"go": [{"entity_id": "light.sofa"}]}), "actions": {"go": step, "more": step}}
    await save(home, screen(button("go"), button("more", "m")), side)
    c = Card(await hass_ws_client(home))
    await c.open(file=NAME)
    await c.leaf("dn/lumilang/state")
    await c.press("more")
    await home.async_block_till_done()
    assert not on
    await c.press("go")
    await home.async_block_till_done()
    assert len(on) == 1


async def test_a_viewer_gets_only_what_they_may(
    home: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str, hass_read_only_user: Any
) -> None:
    on = async_mock_service(home, "light", "toggle")
    limit(hass_read_only_user, {"entities": {"entity_ids": {"light.sofa": {"read": True}}}})
    side = {**claim("light.sofa.toggle"), "bindings": {"sofa": "light.sofa"}}
    document = screen({"type": "label", "id": "l", "text": "{sofa} {x}"}, button("light.sofa.toggle"))
    await save(home, document, side)
    c = Card(await hass_ws_client(home, hass_read_only_access_token))
    await c.open(file=NAME)
    await c.leaf("dn/lumilang/state")
    await c.press("light.sofa.toggle")
    assert (await c.until(lambda e: "say" in e))["say"] == "not_allowed" and not on
    side["bindings"]["x"] = "light.secret"
    await save(home, document, side)
    drawn = json.dumps(await c.leaf("dn/lumilang/doc"))
    assert "Not visible to you" in drawn and "light.sofa" not in drawn  # half a drawing would say something false


async def test_it_wears_the_colours_it_was_drawn_in(home: HomeAssistant, hass_ws_client: Any) -> None:
    label = {"type": "label", "id": "l", "text": "Hi", "style": {"color": "fg"}}
    await save(home, screen(label), claim(colours=COLOURS))
    c = Card(await hass_ws_client(home))
    look = {"mode": "light", "vars": {"primary-text-color": "#141414", "card-background-color": "#ffffff"}}
    await c.open(file=NAME, own_colours=True, theme=look)
    assert "#ffeedd" in json.dumps(await c.leaf("dn/lumilang/doc"))
    c = Card(await hass_ws_client(home))
    await c.open(file=NAME, theme=look)
    assert "#141414" in json.dumps(await c.leaf("dn/lumilang/doc"))  # as the dashboard, where the person wants that


async def test_it_says_which_glass_it_was_drawn_for(home: HomeAssistant, hass_ws_client: Any) -> None:
    await save(home, screen(button("x")), claim(board={"w": 800, "h": 480, "dpi": 238}))
    c = Card(await hass_ws_client(home))
    await c.open(file=NAME)
    assert (await c.until(lambda e: "glass" in e))["glass"] == {"w": 800, "h": 480, "dpi": 238}
    (row,) = (await _ok(c, type=f"{DOMAIN}/screens/list"))["screens"]
    assert row["glass"] == {"w": 800, "h": 480}


async def _ok(c: Card, **msg: Any) -> Any:
    await c.client.send_json_auto_id(msg)
    while "event" in (got := await c.client.receive_json(timeout=5)):
        pass
    assert got["success"], got
    return got["result"]


async def test_a_save_shows_and_a_deleted_file_is_said(home: HomeAssistant, hass_ws_client: Any) -> None:
    on = async_mock_service(home, "light", "toggle")
    c = Card(await hass_ws_client(home))
    await c.open(file=NAME)  # nothing by this name yet: its folder may still be read
    await c.until(lambda e: "deleted" in e)
    await save(home, screen(button("light.sofa.toggle")), claim("light.sofa.toggle"))
    assert (await c.leaf("dn/lumilang/doc"))["root"]["children"][0]["id"] == "b"
    path = Path(home.config.path(*SCREENS_DIR)) / NAME
    await home.async_add_executor_job(path.unlink)
    await home.data[FILES].async_poll()
    await c.until(lambda e: "deleted" in e)
    await c.press("light.sofa.toggle")
    await home.async_block_till_done()
    assert not on


async def test_a_yaml_screen_shows_as_a_design_does(home: HomeAssistant, hass_ws_client: Any) -> None:
    path = Path(home.config.path(*SCREENS_DIR)) / "hall.yaml"

    def write() -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("tiles: [cover.front]\n")

    await home.async_add_executor_job(write)
    await home.data[FILES].async_poll()
    c = Card(await hass_ws_client(home))
    await c.open(file="hall.yaml")
    assert "Front blinds" in json.dumps(await c.leaf("dn/lumilang/doc"))


async def test_a_connected_button_runs_its_control_and_its_scale(home: HomeAssistant, hass_ws_client: Any) -> None:
    set_to = async_mock_service(home, "cover", "set_cover_position")
    slider = {"type": "slider", "id": "p", "value": {"$": "pos"}, "min": 0, "max": 10, "on": {"change": "blind_set"}}
    allowed = {"control": "cover.front.position", "device": {"entity_id": "cover.front"}, "scale": [0, 100, 0, 10]}
    side = {
        "connect": {"at": "2026-01-01T00:00:00", "inputs": ["pos"], "controls": {"blind_set": allowed}},
        "bindings": {"pos": {"entity_id": "cover.front", "attribute": "current_position", "scale": [0, 100, 0, 10]}},
    }
    await save(home, screen(slider), side)
    c = Card(await hass_ws_client(home))
    await c.open(file=NAME)
    assert (await c.leaf("dn/lumilang/state"))["pos"] == 4
    await c.press("blind_set", value=7)
    await home.async_block_till_done()
    assert [call.data["position"] for call in set_to] == [70]
    home.states.async_remove("cover.front")  # said by name, as any card says it
    assert (await c.until(lambda e: e.get("gone")))["gone"] == ["Front"]


async def test_a_kept_press_is_a_tap_on_the_card_and_the_file_stays(home: HomeAssistant, hass_ws_client: Any) -> None:
    on = async_mock_service(home, "light", "toggle")
    document = screen({**button("light.sofa.toggle"), "on": {"press": "light.sofa.toggle"}})
    await save(home, document, claim("light.sofa.toggle"))
    c = Card(await hass_ws_client(home))
    await c.open(file=NAME)
    sent = await c.leaf("dn/lumilang/doc")
    assert sent["root"]["children"][0]["on"] == {"tap": "light.sofa.toggle"}
    await c.leaf("dn/lumilang/state")
    await c.press("light.sofa.toggle")
    await home.async_block_till_done()
    assert len(on) == 1
    kept = Path(home.config.path(*SCREENS_DIR)) / NAME
    assert json.loads(await home.async_add_executor_job(kept.read_text)) == document
