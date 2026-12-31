"""HA-147: an unconfirmed screen reaches no automation of the person's; what reads give out; the save notification."""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

import json

from homeassistant.components import persistent_notification
from homeassistant.core import Context
from homeassistant.helpers import llm
import pytest
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.lumilang import alerts, identify, relay_protocol as proto
from custom_components.lumilang.const import EVENT_ASSISTANT_EMIT, EVENT_EMIT
from custom_components.lumilang.device_trigger import async_get_triggers
from custom_components.lumilang.files import FILES

from .conftest import fire
from .test_ai import _applied, ai  # noqa: F401 - the fixture
from .test_controls import calls, entry_of, home, keep, press, ran, screen, tap  # noqa: F401
from .test_relay import T, cloud, ok, ws  # noqa: F401 - the fixtures
from .test_studio import SCREEN, serve, show

BUTTON = {"type": "button", "id": "b", "text": "Light", "on": {"tap": "open_the_door"}}
DRAWN = {"lumilang": 1, "id": "hall", "root": BUTTON}


@pytest.fixture
def heard(hass):
    """(what reached the person's automations, what was told apart from it), emptied by each tap."""
    return async_capture_events(hass, EVENT_EMIT), async_capture_events(hass, EVENT_ASSISTANT_EMIT)


async def tapped(hass, heard, doc: str = "hall", verb: str = "open_the_door") -> tuple[int, int]:
    for events in heard:
        events.clear()
    fire(hass, "up/lumilang/emit", {"doc": doc, "v": verb})
    await hass.async_block_till_done()
    return len(heard[0]), len(heard[1])


async def studio_up(ws, hass, cloud, mqtt_mock) -> None:
    sent = {"id": SCREEN, "document": json.dumps(DRAWN), "state": {}, "values": {}, "theme": None}
    board = {"size": "480x480", "dpi": 170}
    asked = serve(cloud, lambda: {**sent, "board": board, "version": asked[-1]["version"]})
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()
    await show(ws, cloud, hass, mqtt_mock)


async def test_a_studio_screen_stays_drawn_after_a_reload(ws, hass, cloud, mqtt_mock, panel_entry, heard):
    await studio_up(ws, hass, cloud, mqtt_mock)
    assert await tapped(hass, heard) == (0, 1)
    assert await hass.config_entries.async_reload(panel_entry.entry_id)
    await hass.async_block_till_done()
    assert await tapped(hass, heard) == (0, 1)


async def test_a_studio_screen_stays_drawn_when_the_permission_ends(ws, hass, cloud, mqtt_mock, panel_entry, heard):
    await studio_up(ws, hass, cloud, mqtt_mock)
    await ok(ws, type="lumilang/studio/allow", allowed=False)
    await hass.async_block_till_done()
    assert await tapped(hass, heard) == (0, 1)


async def test_a_studio_screen_stays_drawn_when_it_is_put_back(ws, hass, cloud, mqtt_mock, panel_entry, heard):
    await studio_up(ws, hass, cloud, mqtt_mock)
    panel = panel_entry.runtime_data
    await panel.async_restore_glass()
    assert await tapped(hass, heard) == (0, 1)
    await panel._async_restore(dict(panel.screen))
    assert await tapped(hass, heard) == (0, 1)


async def test_an_entity_rename_keeps_who_drew_the_screen(ws, hass, cloud, mqtt_mock, panel_entry, heard):
    await studio_up(ws, hass, cloud, mqtt_mock)
    await panel_entry.runtime_data.async_replace_entity("sensor.a", "sensor.b")
    await hass.async_block_till_done()
    assert await tapped(hass, heard) == (0, 1)


async def test_only_the_alerts_own_buttons_are_home_assistants_on_a_drawn_screen(
    ws, hass, cloud, panel_entry, home, calls, heard
):
    entry = await entry_of(ws, cloud, screen(press("alert.anything", "a"), press("alert.ok", "b")))
    _, file = await keep(ws, entry["entry_id"])
    panel = panel_entry.runtime_data
    await panel.async_show_file(file)
    await panel.async_show({**panel.screen["document"]}, state=panel.screen["state"], extra={"unconfirmed": True})
    button = {"title": "Yes", "action": "yes"}
    await alerts._alert(hass, panel).async_show(alerts.CONTENT_SCHEMA({"title": "Hi", "buttons": [button]}))
    await hass.async_block_till_done()
    assert await tapped(hass, heard, "s", "alert.anything") == (0, 1)
    assert await tapped(hass, heard, "s", "alert.ok") == (0, 1)
    assert await tapped(hass, heard, "s", "alert.yes") == (1, 0)


async def connect_all(ws) -> str:
    shown = await ok(ws, type=f"{T}/preview", consent={"all": True})
    made = await ok(ws, type=f"{T}/create", kind="trial", accepted=shown["sha"], consent=shown["consent"])
    return made["link_id"]


async def test_passwords_places_and_templates_are_not_read(ws, hass, cloud, home):
    folder = hass.data[FILES].folder
    folder.mkdir(parents=True, exist_ok=True)
    document = {"lumilang": 1, "id": "t", "root": {"type": "label", "text": "{note}"}}
    (folder / "tp.lumi.json").write_text(json.dumps(document))
    (folder / "tp.lumi.yaml").write_text("bindings:\n  note: \"{{ 'PRIVATE-IN-TEMPLATE' }}\"\n")
    await hass.data[FILES].async_poll()
    hass.states.async_set("input_text.safe_code", "4711", {"mode": "password"})
    hass.states.async_set("sensor.phone_geocoded_location", "1 Made Up Street", {"Location": "52.00,4.00"})
    hass.states.async_set("sensor.where", "1 Made Up Street", {"address": "1 Made Up Street", "gps": [52.0, 4.0]})
    link = await connect_all(ws)
    catalog = (await cloud.ask(proto.BINDINGS_LIST, link_id=link))["result"]
    got = (await cloud.ask(proto.SCREENS_READ, link_id=link, name="tp"))["result"]
    said = json.dumps([catalog, got])
    for secret in ("4711", "Made Up Street", "52.0", "PRIVATE-IN-TEMPLATE"):
        assert secret not in said
    assert "input_text.safe_code" in said  # it can still be bound: the panel shows it, the assistant never reads it


async def test_a_name_given_with_a_save_request_makes_no_link_or_picture(ws, hass, cloud, home):
    name = "![x](https://evil.example/p) [Sign in](https://evil.example) www.evil.example <img src=x>"
    await entry_of(ws, cloud, screen(press("light.sofa.toggle")), save={"name": name})
    (note,) = [n["message"] for n in persistent_notification._async_get_or_create_notifications(hass).values()]
    said = note.split("](/lumilang/ai)")[0]
    for mark in ("![", "://", "www.", "<", "evil.example"):
        assert mark not in said


async def test_identify_still_ends_on_a_drawn_screen(hass, panel_entry, heard):
    panel = panel_entry.runtime_data
    await panel.async_show(DRAWN, extra={"unconfirmed": True})
    await identify.async_identify(hass, panel, "hint")
    await hass.async_block_till_done()
    assert await tapped(hass, heard, identify.LAYER, identify.VERB) == (1, 0)
    assert not hass.data[identify.IDENTIFIES][panel.panel_id].up


async def test_a_verb_a_drawn_screen_takes_from_state_is_never_an_alerts(
    ws, hass, cloud, panel_entry, home, calls, heard
):
    bound = {"type": "button", "id": "c", "text": "x", "on": {"tap": {"emit": {"$": "v"}}}}
    entry = await entry_of(ws, cloud, screen(bound), state={"v": "alert.dismissed"})
    _, file = await keep(ws, entry["entry_id"])
    panel = panel_entry.runtime_data
    await panel.async_show_file(file)
    await panel.async_show({**panel.screen["document"]}, state=panel.screen["state"], extra={"unconfirmed": True})
    await alerts._alert(hass, panel).async_show(alerts.CONTENT_SCHEMA({"title": "Hi"}))
    await hass.async_block_till_done()
    assert await tapped(hass, heard, "s", "alert.dismissed") == (0, 1)


async def test_a_screen_stored_before_this_version_is_approved(hass, panel_entry, heard):
    await panel_entry.runtime_data.async_show(DRAWN, extra={"assistant": True, "studio": "s"})
    assert await tapped(hass, heard) == (1, 0)


async def test_keeping_a_screen_confirms_it_lock_and_all(ws, hass, cloud, panel_entry, home, calls, heard):
    entry = await entry_of(ws, cloud, screen(press("lock.front_1.unlock", "a"), press("open_the_door", "b")))
    _, file = await keep(ws, entry["entry_id"])
    assert "lock.front_1.unlock" in hass.data[FILES].screens[file].sidecar["claim"]["controls"]
    await panel_entry.runtime_data.async_show_file(file)
    assert await tapped(hass, heard, "s") == (1, 0)


NODE = {"type": "button", "id": "n", "text": "Light", "on": {"tap": "open_the_door"}}
TILES = [{"tile": "lumilang", "node": NODE}, {"entity": "sensor.outside"}]
PAGES = {"pages": [{"tiles": TILES}, {"tiles": [{"tile": "lumilang", "node": {**NODE, "id": "m"}}]}]}


async def assist_applies(hass, panel) -> None:
    hass.states.async_set("sensor.outside", "1")
    hass.states.async_set("sensor.b", "2")
    await _applied(hass, spec=PAGES)


async def still_drawn(hass, heard, panel) -> None:
    await hass.async_block_till_done()
    assert panel.screen["spec"] and panel.screen["unconfirmed"] is True
    assert await tapped(hass, heard, panel.screen["document"]["id"]) == (0, 1)
    assert not [t for t in await async_get_triggers(hass, panel.device_id) if t["type"] in ("emit", "tile_used")]


async def reload(hass, entry, panel):
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data


async def rename(hass, entry, panel):
    await panel.async_replace_entity("sensor.outside", "sensor.b")
    assert "sensor.b" in json.dumps(panel.screen["spec"])  # compiled again
    return panel


async def page_service(hass, entry, panel):
    panel.screen.pop("local", None)  # as for pages HA sends one at a time
    await panel.async_page("next")
    return panel


async def page_named(hass, entry, panel):
    panel.screen.pop("local", None)
    await panel.async_page(1)
    return panel


async def rotation(hass, entry, panel):
    panel.screen.pop("local", None)
    panel._rotate(None)  # also what a page tap and a recompile call: async_try_show_spec
    return panel


@pytest.mark.parametrize("path", [reload, rename, page_service, page_named, rotation])
async def test_what_assist_applied_from_tiles_stays_unconfirmed(hass, ai, mqtt_mock, panel_entry, heard, path):
    panel = panel_entry.runtime_data
    await assist_applies(hass, panel)
    await still_drawn(hass, heard, panel)
    await still_drawn(hass, heard, await path(hass, panel_entry, panel))


async def test_reverting_to_what_assist_applied_keeps_it_unconfirmed(hass, ai, mqtt_mock, panel_entry, heard):
    panel = panel_entry.runtime_data
    await assist_applies(hass, panel)
    await _applied(hass, spec={"tiles": [{"tile": "clock"}]})
    await panel.async_revert_ai()
    await still_drawn(hass, heard, panel)


async def test_the_same_tiles_shown_by_the_person_are_theirs(hass, ai, mqtt_mock, panel_entry, heard):
    panel = panel_entry.runtime_data
    await assist_applies(hass, panel)
    await panel.async_show_spec(panel.screen["spec"])
    assert await tapped(hass, heard, panel.screen["document"]["id"]) == (1, 0)


async def keep_screen(client, panel, screen: str | None = None) -> dict:
    await client.send_json_auto_id(
        {"type": "lumilang/panels/keep_screen", "panel_id": panel.panel_id, "screen": screen or panel.unconfirmed}
    )
    return await client.receive_json()


@pytest.mark.parametrize("spec", [True, False], ids=["tiles", "document"])
async def test_keeping_what_assist_applied_makes_it_the_persons(
    hass, ai, mqtt_mock, panel_entry, hass_ws_client, heard, spec
):
    panel = panel_entry.runtime_data
    hass.states.async_set("sensor.outside", "1")
    await _applied(hass, **({"spec": PAGES} if spec else {"document": DRAWN}))
    client = await hass_ws_client(hass)
    listed = await ok(client, type="lumilang/panels/list")
    assert next(p for p in listed["panels"] if p["panel_id"] == panel.panel_id)["unconfirmed"] == panel.unconfirmed
    assert (await keep_screen(client, panel))["success"]
    assert panel.unconfirmed is None
    assert await tapped(hass, heard, panel.screen["document"]["id"]) == (1, 0)
    reloaded = await reload(hass, panel_entry, panel)
    assert reloaded.unconfirmed is None
    assert await tapped(hass, heard, reloaded.screen["document"]["id"]) == (1, 0)


async def test_keeping_a_studio_screen_holds_until_its_next_version(
    ws, hass, cloud, mqtt_mock, panel_entry, hass_ws_client, heard
):
    await studio_up(ws, hass, cloud, mqtt_mock)
    panel = panel_entry.runtime_data
    client = await hass_ws_client(hass)
    assert (await keep_screen(client, panel))["success"]
    assert await tapped(hass, heard) == (1, 0)
    await show(ws, cloud, hass, mqtt_mock, version=2)
    assert await tapped(hass, heard) == (0, 1)


async def test_a_keep_meant_for_another_screen_does_nothing(hass, ai, mqtt_mock, panel_entry, hass_ws_client, heard):
    panel = panel_entry.runtime_data
    await _applied(hass, document=DRAWN)
    seen = panel.unconfirmed
    other = {**DRAWN, "id": "other"}
    await _applied(hass, document=other)
    client = await hass_ws_client(hass)
    assert not (await keep_screen(client, panel, seen))["success"]
    assert await tapped(hass, heard, "other") == (0, 1)


@pytest.mark.parametrize("part", [{"state": {"label": "Lamp"}}, {"bindings": {"label": "sensor.outside"}}])
async def test_a_keep_covers_the_state_and_bindings_that_were_seen(
    hass, ai, mqtt_mock, panel_entry, hass_ws_client, heard, part
):
    panel = panel_entry.runtime_data
    await _applied(hass, document=DRAWN)
    seen = panel.unconfirmed
    await _applied(hass, document=DRAWN, **part)
    client = await hass_ws_client(hass)
    assert not (await keep_screen(client, panel, seen))["success"]
    assert panel.unconfirmed is not None


async def test_only_an_administrators_command_keeps_a_screen(
    ws, hass, ai, cloud, mqtt_mock, panel_entry, home, hass_ws_client, hass_read_only_access_token, heard
):
    panel = panel_entry.runtime_data
    await _applied(hass, document=DRAWN)
    seen = panel.unconfirmed
    reader = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await keep_screen(reader, panel))["error"]["code"] == "unauthorized"
    # what an automation or Assist can reach: services and the panel's buttons
    assert not [name for name in hass.services.async_services()["lumilang"] if "keep" in name or "confirm" in name]
    for button in hass.states.async_entity_ids("button"):
        if "restart" in button or "revert" in button:  # no panel to restart; a revert takes the screen off
            continue
        await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    await hass.async_block_till_done()
    context = llm.LLMContext(
        platform="test", context=Context(), language="en", assistant="conversation", device_id=None
    )
    tools = (await llm.async_get_api(hass, "lumilang", context)).tools
    assert tools
    assert not [t.name for t in tools if "keep" in t.name or "confirm" in t.name]
    # an assistant's relay connection
    link = await connect_all(ws)
    for op in ("panels/keep_screen", "panels.keep_screen", "screens.keep", "screens.confirm"):
        assert not (await cloud.ask(op, link_id=link, panel_id=panel.panel_id, screen=seen))["ok"]
    assert panel.unconfirmed == seen
