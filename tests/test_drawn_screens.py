"""HA-147: only a screen of the person's own reaches their automations; what reads give out; the save notification."""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

import json

from homeassistant.components import persistent_notification
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.lumilang import _first_screen, alerts, identify, relay_protocol as proto
from custom_components.lumilang.const import EVENT_ASSISTANT_EMIT, EVENT_EMIT
from custom_components.lumilang.files import FILES

from .conftest import fire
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
    sent = {"id": SCREEN, "version": 1, "document": json.dumps(DRAWN), "state": {}, "values": {}, "theme": None}
    serve(cloud, lambda: {**sent, "board": {"size": "480x480", "dpi": 170}})
    await ok(ws, type="lumilang/studio/allow", allowed=True, consent={"domains": ["sensor"]})
    await cloud.connected.wait()
    assert (await show(cloud, hass, mqtt_mock))["ok"]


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


async def test_a_screen_stored_without_saying_whose_it_is_is_not_the_persons(hass, panel_entry, heard):
    panel = panel_entry.runtime_data
    await panel.async_show(DRAWN)  # as one kept by an earlier version is put back
    assert await tapped(hass, heard) == (0, 1)


async def test_the_persons_own_action_reaches_their_automations_and_after_a_reload(hass, panel_entry, heard):
    await hass.services.async_call(
        "lumilang", "show", {"device_id": panel_entry.runtime_data.device_id, "document": DRAWN}, blocking=True
    )
    assert await tapped(hass, heard) == (1, 0)
    assert await hass.config_entries.async_reload(panel_entry.entry_id)
    await hass.async_block_till_done()
    assert await tapped(hass, heard) == (1, 0)


async def test_an_assistants_screen_stays_drawn_after_a_reload(ws, hass, cloud, panel_entry, home, calls, heard):
    entry = await entry_of(ws, cloud, screen(press("lock.front_1.unlock", "a"), press("open_the_door", "b")))
    _, file = await keep(ws, entry["entry_id"])
    await panel_entry.runtime_data.async_show_file(file)
    assert await hass.config_entries.async_reload(panel_entry.entry_id)
    await hass.async_block_till_done()
    assert await tapped(hass, heard, "s") == (0, 1)
    await tap(hass, "lock.front_1.unlock")
    assert not ran(calls)


async def test_only_the_alerts_own_buttons_are_home_assistants_on_a_drawn_screen(
    ws, hass, cloud, panel_entry, home, calls, heard
):
    entry = await entry_of(ws, cloud, screen(press("alert.anything", "a"), press("alert.ok", "b")))
    _, file = await keep(ws, entry["entry_id"])
    panel = panel_entry.runtime_data
    await panel.async_show_file(file)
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


async def test_a_spec_an_assistant_showed_stays_drawn_wherever_it_is_shown_again(hass, panel_entry, heard):
    panel = panel_entry.runtime_data
    await panel.async_show_spec({"area": "this"}, own=False)
    spec = panel.screen["spec"]
    await panel.async_try_show_spec(spec, 0)
    assert panel.screen["own"] is False
    assert await hass.config_entries.async_reload(panel_entry.entry_id)
    await hass.async_block_till_done()
    assert panel_entry.runtime_data.screen["own"] is False
    await panel_entry.runtime_data.async_show_spec(spec)  # the person picks it themselves
    assert panel_entry.runtime_data.screen["own"] is True


async def test_identify_still_ends_on_a_drawn_screen(hass, panel_entry, heard):
    panel = panel_entry.runtime_data
    await panel.async_show(DRAWN)
    await identify.async_identify(hass, panel, "hint")
    await hass.async_block_till_done()
    assert await tapped(hass, heard, identify.LAYER, identify.VERB) == (1, 0)
    assert not hass.data[identify.IDENTIFIES][panel.panel_id].up


async def test_a_new_panels_first_screen_is_the_persons_own(hass, panel_entry, heard):
    panel = panel_entry.runtime_data
    await panel.async_clear()
    hass.config_entries.async_update_entry(panel_entry, data={**panel_entry.data, "area": None})
    await _first_screen(hass, panel_entry, dr.async_get(hass).async_get(panel.device_id))
    await hass.async_block_till_done()
    assert panel.screen["spec"] == {"area": "this"} and panel.screen["own"] is True


async def test_a_verb_a_drawn_screen_takes_from_state_is_never_an_alerts(
    ws, hass, cloud, panel_entry, home, calls, heard
):
    bound = {"type": "button", "id": "c", "text": "x", "on": {"tap": {"emit": {"$": "v"}}}}
    entry = await entry_of(ws, cloud, screen(bound), state={"v": "alert.dismissed"})
    _, file = await keep(ws, entry["entry_id"])
    panel = panel_entry.runtime_data
    await panel.async_show_file(file)
    await alerts._alert(hass, panel).async_show(alerts.CONTENT_SCHEMA({"title": "Hi"}))
    await hass.async_block_till_done()
    assert await tapped(hass, heard, "s", "alert.dismissed") == (0, 1)
