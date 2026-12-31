"""R77, HA-145: a screen made anywhere names its needs; Home Assistant alone keeps which device fills each, fits the
device's number to the screen's unit and range, runs only the buttons the person allowed, never picks a lock by itself,
and stops a button whose device changed."""

from __future__ import annotations

from datetime import timedelta
import json
from pathlib import Path
import time

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, State
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import dump, parse_yaml
import pytest
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)
import voluptuous as vol

from custom_components.lumilang import connect_hints, controls, screen_connect, screen_samples, studio
from custom_components.lumilang.bindings import BindingSet, Shape, async_values, parse_bindings, shape_of
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.files import FILES, SCREENS_DIR
from custom_components.lumilang.lumilang import LumiLangError, check_document
from custom_components.lumilang.relay import RelayError

from .conftest import fire, published

NEEDS = {
    "format": 1,
    "ports": [
        {"key": "lamp_level", "domain": "light", "attribute": "brightness", "range": [0, 100], "unit": "%"},
        {"key": "temp", "domain": "climate", "attribute": "temperature", "unit": "°F"},
        {"key": "door", "domain": "lock", "required": False},
        {"key": "lamp", "direction": "out", "domain": "light", "control": "toggle"},
        {"key": "lamp_set", "direction": "out", "domain": "light", "control": "brightness", "range": [0, 100]},
    ],
}
SLIDER = {"type": "slider", "id": "s", "value": {"$": "lamp_level"}, "min": 0, "max": 100, "on": {"change": "lamp_set"}}
DOC = {
    "lumilang": 1,
    "id": "night",
    "_needs": NEEDS,
    "root": {
        "type": "col",
        "children": [
            {"type": "label", "id": "t", "text": "{temp}"},
            {"type": "label", "id": "d", "text": "{door}"},
            {"type": "button", "id": "b", "text": "Lamp", "on": {"tap": "lamp"}},
            {"type": "button", "id": "c", "text": "Other", "on": {"tap": "other"}},
            SLIDER,
        ],
    },
}
TEXT = json.dumps(DOC)
VALUES = {"lamp_level": "light.bedroom.brightness", "temp": "climate.bedroom.temperature"}


@pytest.fixture
def house(hass):
    reg = er.async_get(hass)
    reg.async_get_or_create("light", "test", "bed-1", suggested_object_id="bedroom")
    hass.states.async_set("light.bedroom", "on", {"brightness": 128, "supported_color_modes": ["brightness"]})
    hass.states.async_set(
        "climate.bedroom",
        "heat",
        {"supported_features": 1, "temperature": 20.0, "min_temp": 7, "max_temp": 30, "target_temp_step": 0.5},
    )
    hass.states.async_set("lock.front", "locked", {})


@pytest.fixture
def calls(hass):
    for service in ("light.turn_on", "light.toggle", "light.turn_off"):
        hass.services.async_register(*service.split("."), lambda call: None)
    return async_capture_events(hass, "call_service")


@pytest.fixture
async def client(hass, panel_entry, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})
    return await hass_ws_client(hass)


async def ws(client, type_: str, **kw) -> dict:
    await client.send_json_auto_id({"type": f"{DOMAIN}/screens/{type_}", **kw})
    return await client.receive_json()


def ran(calls) -> list[tuple[str, dict]]:
    return [(f"{c.data['domain']}.{c.data['service']}", c.data["service_data"]) for c in calls]


async def tap(hass, verb: str, **more) -> None:
    fire(hass, "up/lumilang/emit", {"doc": "night", "v": verb, **more})
    await hass.async_block_till_done()


def test_a_shape_scales_clamps_steps_and_converts_both_ways():
    brightness = Shape((0, 255, 0, 100), 1)
    assert [brightness.forward(v, None) for v in (0, 128, 255, 300)] == [0, 50, 100, 100]
    assert [brightness.back(v, None) for v in (0, 50, 100, 120)] == [0, 128, 255, 255]
    assert Shape(unit="°F").forward(20, "°C") == 68 and Shape(unit="°F").back(68, "°C") == 20
    assert Shape(unit="°F", step=0.5).forward(20.4, "°C") == 68.5
    assert Shape(unit="km").forward(3, "°C") == 3, "units no converter joins are left as they are"
    with pytest.raises(vol.Invalid):
        shape_of({"scale": [5, 5, 0, 100]})


async def test_a_binding_shows_the_entity_on_the_screens_scale_and_unit(hass, house):
    bindings = parse_bindings(
        hass,
        {
            "lvl": {"entity_id": "light.bedroom", "attribute": "brightness", "scale": [0, 255, 0, 100], "step": 1},
            "t": {"entity_id": "climate.bedroom", "attribute": "temperature", "unit": "°F"},
            "plain": "light.bedroom.brightness",
        },
    )
    assert async_values(hass, bindings) == {"lvl": 50, "t": 68, "plain": 128}
    hass.states.async_set("light.bedroom", "unavailable", {})
    assert async_values(hass, bindings)["lvl"] is None, "a missing value is never a scaled sample"


async def test_needs_come_from_the_file_else_from_its_keys_and_verbs(hass):
    document, ports, source = screen_connect.read(TEXT)
    assert source == "needs" and "_needs" not in document, "a note: never sent to a panel"
    assert [p["key"] for p in ports] == ["lamp_level", "temp", "door", "lamp", "lamp_set"]
    assert ports[0]["range"] == [0.0, 100.0] and ports[4]["control"] == "brightness"
    _, legacy, source = screen_connect.read(json.dumps({k: v for k, v in DOC.items() if k != "_needs"}))
    assert source == "document"
    assert {(p["key"], p["direction"]) for p in legacy} == {
        ("door", "in"),
        ("lamp_level", "in"),
        ("temp", "in"),
        ("lamp", "out"),
        ("lamp_set", "out"),
        ("other", "out"),
    }
    with pytest.raises(screen_connect.ConnectError) as err:
        screen_connect.read('{"lumilang": 1, "id": "x"}')
    assert err.value.code == "bad_document" and "root" in err.value.detail
    with pytest.raises(screen_connect.ConnectError) as err:
        screen_connect.read(json.dumps({**DOC, "_needs": {"format": 1, "ports": [{"key": "Bad", "domain": "x"}]}}))
    assert err.value.code == "bad_needs" and err.value.detail == "/_needs/ports/0/key"


async def test_the_sheet_fills_what_it_can_but_never_a_lock(hass, house, client):
    got = (await ws(client, "connect_check", document=TEXT, panel_id="disp-b2"))["result"]
    mapping = got["mapping"]
    assert mapping["values"] == {
        "lamp_level": {
            "entity_id": "light.bedroom",
            "attribute": "brightness",
            "scale": [0, 255, 0.0, 100.0],
            "step": 1,
        },
        "temp": {"entity_id": "climate.bedroom", "attribute": "temperature", "unit": "°F"},
    }
    assert "door" not in mapping["values"], "a lock is chosen by hand only"
    (door,) = [n for n in got["needs"] if n["key"] == "door"]
    assert door["safety"] is True and [c["entity_id"] for c in door["candidates"]] == ["lock.front"]
    assert mapping["controls"] == {}, "a button is offered its control, never given it"
    assert {b["key"]: b.get("suggested") for b in got["buttons"]} == {
        "lamp": "light.bedroom.toggle",
        "lamp_set": "light.bedroom.brightness",
    }
    assert got["values"] == {"lamp_level": 50, "temp": 68}, "the preview's live values, as the screen shows them"


async def test_what_was_left_empty_stays_so_when_it_is_opened_again(hass, house, client):
    mapping = {"values": {"temp": VALUES["temp"]}, "controls": {}}
    ports = [{**p, **({"required": False} if p.get("direction") != "out" else {})} for p in NEEDS["ports"]]
    text = json.dumps({**DOC, "_needs": {"format": 1, "ports": ports}})
    assert (await ws(client, "connect_check", document=text))["result"]["guessed"], "Home Assistant could fill it"
    await ws(client, "connect", document=text, panel_id="disp-b2", name="Night", mapping=mapping, allow=[])
    again = (await ws(client, "connect_check", file="night.lumi.json", panel_id="disp-b2"))["result"]
    assert set(again["mapping"]["values"]) == {"temp"} and again["guessed"] == []


async def test_live_values_come_without_matching(hass, house, client, monkeypatch):
    monkeypatch.setattr(screen_connect.connect_match, "suggest", None)
    got = await ws(client, "connect_check", document=TEXT, panel_id="disp-b2", mapping={"values": VALUES}, live=True)
    assert got["result"] == {"values": {"lamp_level": 128, "temp": 20.0}}


async def test_what_the_person_left_out_stays_out_and_a_pick_gets_its_fit(hass, house, client):
    picked = {"values": {"lamp_level": "light.bedroom"}, "controls": {"lamp_set": "light.bedroom.brightness"}}
    got = (await ws(client, "connect_check", document=TEXT, panel_id="disp-b2", mapping=picked, propose=False))[
        "result"
    ]
    assert got["mapping"] == {
        "values": {
            "lamp_level": {
                "entity_id": "light.bedroom",
                "attribute": "brightness",
                "scale": [0, 255, 0.0, 100.0],
                "step": 1,
            }
        },
        "controls": {"lamp_set": {"control": "light.bedroom.brightness", "scale": [0, 255, 0.0, 100.0]}},
    }, "nothing proposed for temp or lamp; the picked light reads its brightness on the screen's 0..100"
    again = await ws(client, "connect_check", document=TEXT, panel_id="disp-b2", mapping=got["mapping"], propose=False)
    assert again["result"]["mapping"] == got["mapping"], "the sheet's answer is stable"


async def test_a_press_before_the_sheet_answered_saves_the_fitted_value(hass, house, client, mqtt_mock):  # HA-145
    picked = {
        "values": {"lamp_level": "light.bedroom", "temp": "climate.bedroom"},
        "controls": {"lamp_set": "light.bedroom.brightness"},
    }  # as the sheet holds a choice until connect_check has answered
    got = await ws(
        client, "connect", document=TEXT, panel_id="disp-b2", name="Night", mapping=picked, allow=["lamp_set"]
    )
    assert got["success"], got
    side = parse_yaml((Path(hass.config.path(*SCREENS_DIR)) / "night.lumi.yaml").read_text())
    assert side["bindings"]["lamp_level"]["scale"] == [0, 255, 0, 100]
    assert side["bindings"]["temp"]["unit"] == "°F"
    assert side["connect"]["controls"]["lamp_set"]["scale"] == [0, 255, 0, 100]
    sent = json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])
    assert (sent["lamp_level"], sent["temp"]) == (50, 68)


async def test_a_device_that_is_gone_is_named_on_the_panel_until_it_is_back(hass, house, client, mqtt_mock):  # HA-11
    hass.states.async_set(
        "light.bedroom", "on", {**hass.states.get("light.bedroom").attributes, "friendly_name": "Bed"}
    )
    mapping = {"values": VALUES, "controls": {"lamp_set": "light.bedroom.brightness"}}
    await ws(client, "connect", document=TEXT, panel_id="disp-b2", name="Night", mapping=mapping, allow=["lamp_set"])

    async def texts(state: str) -> dict:
        hass.states.async_set("light.bedroom", state, {**hass.states.get("light.bedroom").attributes})
        await hass.async_block_till_done()
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))  # past the recompiler's cooldown
        await hass.async_block_till_done()
        doc = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
        return {n["id"]: n for n in doc["root"]["children"]}

    assert (await texts("on"))["s"].get("style") is None
    nodes = await texts("unavailable")
    assert nodes["s"]["style"] == {"opacity": 40}, "the bar that reads it has no words: dimmed"
    assert nodes["t"]["text"] == "{temp}", "what reads another device is as it was"
    assert (await texts("on"))["s"].get("style") is None


async def test_nothing_is_called_gone_until_home_assistant_has_started(hass, house, client, mqtt_mock):  # HA-11
    hass.states.async_set("light.bedroom", "unavailable", {**hass.states.get("light.bedroom").attributes})
    hass.set_state(CoreState.starting)
    mapping = {"values": VALUES, "controls": {"lamp_set": "light.bedroom.brightness"}}
    await ws(client, "connect", document=TEXT, panel_id="disp-b2", name="Night", mapping=mapping, allow=["lamp_set"])

    async def bar() -> dict:
        await hass.async_block_till_done()
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))  # past the recompiler's cooldown
        await hass.async_block_till_done()
        doc = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
        return next(n for n in doc["root"]["children"] if n["id"] == "s")

    assert (await bar()).get("style") is None
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    assert (await bar())["style"] == {"opacity": 40}


def test_a_text_that_reads_a_gone_device_names_it():  # HA-11
    label = {"type": "label", "id": "a", "text": "Level {lvl} %"}
    both = {"type": "label", "id": "b", "text": "{lvl} and {temp}"}
    document = {"root": {"type": "col", "children": [label, both]}}
    out, _ = connect_hints.mark(document, set(), set(), {"lvl": "Bed: Unavailable"})
    assert [n["text"] for n in out["root"]["children"]] == ["Bed: Unavailable", "{lvl} and {temp} · Bed: Unavailable"]
    assert label["text"] == "Level {lvl} %"


async def test_a_button_the_sheet_does_not_list_is_never_allowed(hass, house, client):
    sneaky = {"values": VALUES, "controls": {"lamp": "light.bedroom.toggle", "other": "light.bedroom.turn_on"}}
    got = (await ws(client, "connect_check", document=TEXT, panel_id="disp-b2", mapping=sneaky, propose=False))[
        "result"
    ]
    assert set(got["mapping"]["controls"]) == {"lamp"}, "a verb no need lists as a button is left out of the sheet"
    assert any(f["code"] == "not_a_button" for f in got["findings"])
    refused = await ws(
        client, "connect", document=TEXT, panel_id="disp-b2", name="Sneaky", mapping=sneaky, allow=["lamp", "other"]
    )
    assert refused["error"]["code"] == "bad_mapping"
    bad_scale = {
        "values": VALUES,
        "controls": {"lamp_set": {"control": "light.bedroom.brightness", "scale": [5, 5, 0, 100]}},
    }
    refused = await ws(
        client, "connect", document=TEXT, panel_id="disp-b2", name="Scale", mapping=bad_scale, allow=["lamp_set"]
    )
    assert refused["error"]["code"] == "bad_mapping", "a scale that cannot run is refused before anything is written"
    assert not (Path(hass.config.path(*SCREENS_DIR)) / "scale.lumi.json").exists()


async def test_allowed_buttons_run_shaped_and_nothing_else_runs(hass, house, client, calls, mqtt_mock):
    first = (await ws(client, "connect_check", document=TEXT, panel_id="disp-b2"))["result"]["mapping"]
    first["controls"] = {"lamp": "light.bedroom.toggle", "lamp_set": "light.bedroom.brightness"}  # as the person picks
    wrong = await ws(client, "connect", document=TEXT, panel_id="disp-b2", name="Night", mapping=first, allow=["lamp"])
    assert wrong["error"]["code"] == "bad_mapping", "each listed button is allowed, or none"
    asked = {"values": first["values"], "controls": {"lamp_set": first["controls"]["lamp_set"]}}
    got = await ws(
        client,
        "connect",
        document=TEXT,
        panel_id="disp-b2",
        name="Night",
        mapping=asked,
        allow=["lamp_set"],
        state={"door": "open", "lamp_level": 99},  # the author's samples
    )
    assert got["success"], got
    result = got["result"]
    assert result["file"] == "night.lumi.json" and result["buttons"] == ["lamp_set"] and result["unmapped"] == ["door"]
    folder = Path(hass.config.path(*SCREENS_DIR))
    assert "_needs" in json.loads((folder / "night.lumi.json").read_text()), "the file keeps its needs"
    assert "light.bedroom" not in (folder / "night.lumi.json").read_text(), "and never a device"
    side = parse_yaml((folder / "night.lumi.yaml").read_text())
    registry = er.async_get(hass).async_get("light.bedroom").id
    assert side["connect"]["controls"] == {
        "lamp_set": {
            "control": "light.bedroom.brightness",
            "scale": [0, 255, 0, 100],
            "device": {"entity_id": "light.bedroom", "registry": registry},
        }
    }
    sent = json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])
    assert sent["lamp_level"] == 50
    assert side["connect"]["inputs"] == ["door", "lamp_level", "temp"]
    assert "door" in sent and sent["door"] is None, "a need left unconnected is missing, never its sample"
    await tap(hass, "lamp")  # shown, not allowed: the panel says so
    hass.config_entries.async_entries(DOMAIN)[0].runtime_data.asks.end()
    await hass.async_block_till_done()
    await tap(hass, "other")
    await tap(hass, "lamp_set", value=40)
    assert ran(calls) == [("light.turn_on", {"entity_id": "light.bedroom", "brightness": 102})]


async def test_a_changed_device_stops_its_button_and_raises_a_repair(hass, house, client, calls, panel_entry):
    mapping = {"values": VALUES, "controls": {"lamp": "light.bedroom.toggle"}}
    await ws(client, "connect", document=TEXT, panel_id="disp-b2", name="Night", mapping=mapping, allow=["lamp"])
    await tap(hass, "lamp")
    assert ran(calls) == [("light.toggle", {"entity_id": "light.bedroom"})]
    calls.clear()
    reg = er.async_get(hass)
    reg.async_remove("light.bedroom")
    reg.async_get_or_create("light", "test", "another-bulb", suggested_object_id="bedroom")
    await panel_entry.runtime_data.async_show_file("night.lumi.json")
    await tap(hass, "lamp")
    assert not ran(calls)
    panel_entry.runtime_data.asks.end()
    await hass.async_block_till_done()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"buttons_stopped.{panel_entry.entry_id}")
    assert issue is not None and issue.translation_placeholders["buttons"] == "lamp"
    again = (await ws(client, "connect_check", file="night.lumi.json", panel_id="disp-b2"))["result"]
    assert again["mapping"]["controls"] == {"lamp": "light.bedroom.toggle"}, "connect again: kept choices come back"
    done = await ws(
        client, "connect", file="night.lumi.json", panel_id="disp-b2", mapping=again["mapping"], allow=["lamp"]
    )
    assert done.get("result", {}).get("shown") is True, done
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"buttons_stopped.{panel_entry.entry_id}") is None
    await tap(hass, "lamp")
    assert ran(calls) == [("light.toggle", {"entity_id": "light.bedroom"})]


async def test_a_name_another_screen_holds_is_refused(hass, house, client):
    folder = Path(hass.config.path(*SCREENS_DIR))

    def held() -> None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "night.yaml").write_text("pages: []\n")

    await hass.async_add_executor_job(held)
    mapping = {"values": VALUES}
    got = await ws(client, "connect", document=TEXT, panel_id="disp-b2", name="Night", mapping=mapping, allow=[])
    assert got["error"]["code"] == "name_taken"


async def test_the_studio_binds_attributes_of_shared_entities_only(hass, house):
    shared = {"light.bedroom": ("light", None)}
    assert studio.shared_value("light.bedroom.brightness", shared) == {
        "entity_id": "light.bedroom",
        "attribute": "brightness",
    }
    scaled = {"entity_id": "light.bedroom", "attribute": "brightness", "scale": [0, 255, 0, 100]}
    assert studio.shared_value(scaled, shared) == scaled
    for refused in ("lock.front", {"entity_id": "light.bedroom", "template": "{{ 1 }}"}, "light.bedroom.access_token"):
        with pytest.raises(RelayError):
            studio.shared_value(refused, shared)


async def test_devices_tell_their_ranges(hass, house):
    told = controls.described(hass.states.get("light.bedroom"))
    assert told["ranges"]["brightness"] == [0, 255, 26]
    assert controls.described(hass.states.get("climate.bedroom"))["ranges"]["temperature"] == [7, 30, 0.5]


# A screen that names no needs, the path a person took: whole lists, a level and a target temperature read.
LOUNGE = {
    "lumilang": 1,
    "id": "lounge",
    "root": {
        "type": "col",
        "children": [
            {
                "type": "row",
                "children": [
                    {"type": "label", "text": "Dim"},
                    {
                        "type": "slider",
                        "id": "dim",
                        "value": {"$": "lamp_level", "min": 0, "max": 100},
                        "on": {"change": "lamp.dim"},
                    },
                    {"type": "label", "text": "{lamp_level} %"},
                ],
            },
            {
                "type": "row",
                "children": [
                    {"type": "label", "text": "Heating {set_temp} °C"},
                    {"type": "button", "id": "more", "text": "+", "on": {"tap": "heat.up"}},
                ],
            },
            {"type": "row", "children": [{"type": "label", "text": "{lamp_on == 1 ? 'Lamp on' : 'Lamp off'}"}]},
            {
                "type": "row",
                "children": [
                    {"type": "label", "text": "Front door"},
                    {"type": "button", "id": "door", "text": "Unlock", "on": {"tap": "entrance.unlock"}},
                ],
            },
        ],
    },
}
LOUNGE_TEXT = json.dumps(LOUNGE)


@pytest.fixture
def full_home(hass):
    """More devices than the list once held, the ones meant last by name."""
    for i in range(60):
        hass.states.async_set(f"cover.a{i:02}", "open", {"supported_features": 15, "current_position": 100})
    er.async_get(hass).async_get_or_create("light", "test", "k-1", suggested_object_id="kitchen")
    hass.states.async_set("light.kitchen", "off", {"supported_color_modes": ["brightness"], "brightness": None})
    hass.states.async_set("switch.zz_coffee", "off", {})
    hass.states.async_set("lock.zz_front", "locked", {})
    hass.states.async_set(
        "climate.living",
        "heat",
        {"supported_features": 1, "temperature": 21.0, "current_temperature": 19.0, "min_temp": 7, "max_temp": 30},
    )


async def test_every_button_lists_every_device_that_could_run_it(hass, full_home, client):
    got = (await ws(client, "connect_check", document=LOUNGE_TEXT, panel_id="disp-b2"))["result"]
    buttons = {b["key"]: b for b in got["buttons"]}
    listed = {c["entity_id"] for c in buttons["entrance.unlock"]["candidates"]}
    assert {"switch.zz_coffee", "lock.zz_front", "light.kitchen"} <= listed and len(listed) > 60
    assert buttons["entrance.unlock"]["candidates"][0]["entity_id"] == "lock.zz_front", "the likely one first"
    tapped = [c for b in ("entrance.unlock", "heat.up") for x in buttons[b]["candidates"] for c in x["controls"]]
    assert not any(c.endswith((".brightness", ".temperature", ".position")) for c in tapped), "a tap has no value"
    assert buttons["lamp.dim"]["candidates"][0]["controls"][0] == "light.kitchen.brightness"
    assert got["mapping"]["controls"] == {}, "nothing is allowed that was not picked"
    assert buttons["entrance.unlock"]["text"] == "Unlock"
    assert buttons["entrance.unlock"]["near"] == "Front door" and buttons["heat.up"]["near"] == "Heating"
    needs = {n["key"]: n for n in got["needs"]}
    assert needs["lamp_level"]["near"] == "Dim" and needs["lamp_on"]["near"] == "Lamp on / Lamp off"


async def test_a_lamps_level_and_a_target_temperature_are_read_and_half_sends_half(
    hass, full_home, client, calls, mqtt_mock
):
    picks = {
        "values": {"lamp_level": "light.kitchen", "set_temp": "climate.living", "lamp_on": "light.kitchen"},
        "controls": {"lamp.dim": "light.kitchen.brightness"},
    }
    got = (await ws(client, "connect_check", document=LOUNGE_TEXT, panel_id="disp-b2", mapping=picks, propose=False))[
        "result"
    ]
    assert got["values"]["set_temp"] == 21 and got["values"]["lamp_level"] == 0, "off is 0 %"
    assert got["mapping"]["values"]["set_temp"] == "climate.living.temperature"
    assert got["mapping"]["values"]["lamp_on"] == "light.kitchen", "on or off stays the state"
    hass.states.async_set("light.kitchen", "on", {"supported_color_modes": ["brightness"], "brightness": 128})
    again = await ws(
        client, "connect_check", document=LOUNGE_TEXT, panel_id="disp-b2", mapping=got["mapping"], propose=False
    )
    assert again["result"]["values"]["lamp_level"] == 50 and again["result"]["mapping"] == got["mapping"]
    chosen = {**got["mapping"]["values"], "set_temp": {"entity_id": "climate.living"}}
    kept = await ws(
        client,
        "connect_check",
        document=LOUNGE_TEXT,
        panel_id="disp-b2",
        mapping={**got["mapping"], "values": chosen},
        propose=False,
    )
    assert kept["result"]["values"]["set_temp"] == "heat", "the state, when the person asks for it"
    sent = await ws(
        client,
        "connect",
        document=LOUNGE_TEXT,
        panel_id="disp-b2",
        name="Lounge",
        mapping=got["mapping"],
        allow=["lamp.dim"],
    )
    assert sent["success"], sent
    fire(hass, "up/lumilang/emit", {"doc": "lounge", "v": "lamp.dim", "value": 50})
    await hass.async_block_till_done()
    assert ran(calls)[-1] == ("light.turn_on", {"brightness": 127.5, "entity_id": "light.kitchen"})  # HA rounds it


async def test_a_choice_is_never_picked_by_itself(hass, house, client):  # HA-145
    hass.states.async_set("climate.office", "heat", {"hvac_modes": ["off", "heat"], "preset_modes": ["eco"]})
    need = {"key": "mode", "direction": "out", "domain": "climate", "control": "hvac_mode"}
    root = {"type": "button", "id": "mode", "text": "Mode", "on": {"tap": {"emit": "mode"}}}
    document = {"lumilang": 1, "id": "office", "root": root}
    document["_needs"] = {"format": 1, "ports": [need]}
    got = await ws(client, "connect_check", document=json.dumps(document), panel_id="disp-b2")
    assert got["success"], got
    result = got["result"]
    assert result["buttons"][0]["candidates"][0]["controls"], "the person can choose"
    assert result["mapping"]["controls"] == {}, "and Home Assistant does not"


async def test_only_a_value_in_degrees_reads_a_temperature(hass):  # HA-145
    attrs = {"temperature": 20, "current_temperature": 19, "humidity": 50, "current_humidity": 45}
    climate, weather = State("climate.a", "heat", attrs), State("weather.a", "sunny", attrs)

    def of(st, key, **more):
        return connect_hints.attribute_for({"key": key, **more}, st, True)

    assert of(climate, "set_temp") == "temperature" and of(climate, "room_temp") == "current_temperature"
    assert of(climate, "room_humidity", unit="%") == "current_humidity"
    assert of(weather, "outside_humidity", unit="%") == "humidity"
    assert of(climate, "heating") is None and of(weather, "rain") is None


async def test_a_long_row_of_labels_is_read_at_once(hass):  # HA-145
    labels = [{"type": "label", "text": f"Room {n} {{t{n}}}"} for n in range(8000)]
    started = time.process_time()
    keys, _ = connect_hints.read({"lumilang": 1, "root": {"type": "col", "children": labels}})
    assert time.process_time() - started < 2 and keys["t1"]["near"] == "Room 1"


async def test_a_lamp_that_is_off_reads_zero_without_a_scale(hass):  # HA-145
    hass.states.async_set("light.a", "off", {"supported_color_modes": ["brightness"]})
    bound = BindingSet(hass, parse_bindings(hass, {"level": "light.a.brightness"}), lambda _c: None, (480, 480))
    assert bound.async_start()["level"] == 0
    bound.async_stop()


async def test_what_does_nothing_is_dimmed_and_says_so_when_tapped(  # HA-144
    hass, full_home, client, calls, mqtt_mock
):
    mapping = {"values": {"lamp_level": "light.kitchen"}, "controls": {"lamp.dim": "light.kitchen.brightness"}}
    sent = await ws(
        client, "connect", document=LOUNGE_TEXT, panel_id="disp-b2", name="Lounge", mapping=mapping, allow=["lamp.dim"]
    )
    assert sent["success"], sent
    doc = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    nodes = {n.get("id") or n.get("text"): n for row in doc["root"]["children"] for n in row["children"]}
    faded = {"opacity": 40}
    assert nodes["door"]["style"] == nodes["more"]["style"] == connect_hints.OFF, "a button nobody allowed"
    assert nodes["Heating {set_temp} °C"]["style"] == faded, "a value nothing feeds"
    assert "style" not in nodes["dim"] and "style" not in nodes["{lamp_level} %"], "what is connected is as designed"
    before = len(ran(calls))
    await tap(hass, "entrance.unlock", doc="lounge")
    asked = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    assert asked["id"] == "ha.ask" and "Allow it in Home Assistant" in json.dumps(asked) and len(ran(calls)) == before
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/list"})
    (row,) = [r for r in (await client.receive_json())["result"]["panels"] if r["panel_id"] == "disp-b2"]
    assert row["connect"] == {"waiting": 0, "idle": 2}, "Displays counts the buttons shown dimmed"


async def test_a_long_label_is_read(hass):  # HA-145
    text = "Rooms " + " ".join(f"{{t{n}}} °C" for n in range(8000))
    started = time.process_time()
    keys, _ = connect_hints.read({"lumilang": 1, "root": {"type": "label", "id": "all", "text": text}})
    assert time.process_time() - started < 2
    root = {"type": "col", "children": [{"type": "label", "text": text}]}
    keys, _ = connect_hints.read({"lumilang": 1, "root": root})
    assert time.process_time() - started < 4 and keys["t7999"]["unit"] == "°C"


def test_only_what_does_nothing_is_dimmed():  # HA-145
    def button(nid, action):
        return {"type": "button", "id": nid, "on": {"tap": action}}

    kids = [button("a", {"nav": "settings"}), button("b", {"emit": {"$": ".verb"}}), button("c", {"emit": "no"})]
    kids += [{"type": "key", "id": "k1"}, {"type": "key", "id": "k2"}, {"type": "key", "id": "k3"}]
    key = {"root": {"type": "button", "text": "Go", "on": {"tap": {"emit": "go"}}}}
    document = {"components": {"key": key}, "root": {"type": "col", "children": kids}}
    out, dead = connect_hints.mark(document, {"k2.go"}, set())
    drawn = out["root"]["children"]
    assert ["style" in n for n in drawn[:3]] == [False, False, True]
    assert dead == {"no", "k1.go", "k3.go"}
    assert drawn[4]["type"] == "key" and drawn[3]["type"] == drawn[5]["type"] != "key", "alike share a copy"
    assert out["components"][drawn[3]["type"]]["root"]["style"] == connect_hints.OFF
    assert document["components"] == {"key": key} and "style" not in key["root"]


@pytest.mark.parametrize("held", [1, 12])
def test_components_nest_only_so_far(held):  # HA-145
    parts = [{"type": "again", "id": f"c{n}"} for n in range(held)]
    again = {"root": {"type": "col", "children": parts}}
    document = {"lumilang": 1, "id": "d", "components": {"again": again}, "root": parts[0]}
    started = time.process_time()
    with pytest.raises(LumiLangError, match="nest deeper"):
        check_document(document)
    assert time.process_time() - started < 1


def test_components_are_written_out_only_so_often():  # HA-145
    comps = {}
    for n in range(6):
        parts = [{"type": f"c{n + 1}", "id": f"i{k}"} for k in range(12)]
        comps[f"c{n}"] = {"root": {"type": "col", "children": parts}}
    comps["c6"] = {"root": {"type": "box"}}
    document = {"lumilang": 1, "id": "d", "components": comps, "root": {"type": "c0", "id": "top"}}
    with pytest.raises(LumiLangError, match="written out"):
        check_document(document)


@pytest.mark.parametrize(
    ("body", "instances", "ids", "why"),
    [(1, 2001, False, "more than 2000 times"), (200, 2000, True, "too large"), (1, 2001, True, "more than 2000 times")],
)
def test_what_components_write_out_is_bounded(body, instances, ids, why):  # HA-145
    part = {"root": {"type": "col", "children": [{"type": "label", "text": "x"}] * body}}
    parts = [{"type": "part", **({"id": f"i{n}"} if ids else {})} for n in range(instances)]
    document = {"lumilang": 1, "id": "d", "components": {"part": part}, "root": {"type": "col", "children": parts}}
    with pytest.raises(LumiLangError, match=why):
        check_document(document)


def test_copies_of_a_dimmed_component_add_only_so_much():  # HA-145
    buttons = [{"type": "button", "id": f"k{n}", "on": {"tap": {"emit": f"v{n}"}}} for n in range(20)]
    comps = {"keys": {"root": {"type": "col", "children": buttons}}}
    parts = [{"type": "keys", "id": f"b{n}"} for n in range(200)]
    document = {"lumilang": 1, "id": "d", "components": comps, "root": {"type": "col", "children": parts}}
    live = {f"b{i}.v{j}" for i in range(200) for j in range(20) if (i >> j) & 1}  # every instance differs
    out, dead = connect_hints.mark(document, live, set())
    assert len(json.dumps(out)) < len(json.dumps(document)) + 2 * connect_hints.COPIES
    assert all(n["type"] == "keys" or n["type"] in out["components"] for n in out["root"]["children"])
    assert "b199.v19" in dead


DIAL = {
    "lumilang": 1,
    "id": "living_room",
    "root": {
        "type": "arc",
        "id": "dial",
        "bind": {"$": "t", "min": 16, "max": 28, "step": 0.5},
        "text": "{fixed(t, 1)}°",
        "children": [{"type": "col", "children": [{"type": "label", "text": "Living room"}]}],
    },
}


def test_what_nothing_fills_gets_a_sample_for_the_preview():  # @req HA-166
    assert screen_samples.samples(DIAL) == {"t": 22}
    level = {"type": "col", "children": [{"type": "box", "checked": "{lamp > 0}"}, {"type": "box", "checked": "{fan}"}]}
    assert screen_samples.samples(level) == {"lamp": 20, "fan": 1}, "a level held against a bound is no on/off"
    listed = {
        "type": "col",
        "children": [
            {
                "type": "col",
                "id": "l",
                "each": {"$": "rooms", "limit": 2},
                "children": [{"type": "label", "text": "{.name}"}],
            },
            {"type": "repeat", "count": 3, "binding": {"kwh": {"$": "week"}}, "children": []},
            {"type": "label", "text": "{hum} %"},
            {"type": "label", "text": "{title}", "hidden": "{off}"},
        ],
    }
    assert screen_samples.samples({"root": listed}) == {
        "hum": 60,
        "title": "Title",
        "rooms": [{"name": "Name 1"}, {"name": "Name 2"}],
        "week": [15, 30, 45],
    }


def test_digits_and_a_tiles_note_get_a_sample_too():  # @req HA-166, R-ha-defects (3)
    """The marble thermostat's drum, the aquarium's figure and a tile's note show a value: empty before this."""
    page = {
        "type": "col",
        "children": [
            {"type": "drum", "id": "ten", "shows": "{room}", "place": 10},
            {"type": "figure", "id": "f", "v": "{round(temp*10)}", "dot": 1},
            {"type": "tile", "id": "fan", "name": "Fan", "note": "{fan_state}"},
            {"type": "box", "hidden": "{sun > 3}"},
        ],
    }
    assert screen_samples.samples({"root": page}) == {"room": 20, "temp": 20, "fan_state": "Fan state"}


def test_a_screen_with_drawn_shapes_is_read():  # @req HA-166
    shapes = {"type": "shapes", "children": [{"type": "path", "view": [0, 0, 10, 10], "d": "M0 0L9 9Z"}]}
    screen_connect.read(json.dumps({"lumilang": 1, "id": "a", "root": shapes}))
    with pytest.raises(screen_connect.ConnectError):
        screen_connect.read(json.dumps({"lumilang": 1, "id": "a", "root": {"type": "path"}}))


async def test_the_sheet_offers_samples_and_names_a_value_by_the_screens_words(hass, house, client):  # @req HA-166
    got = (await ws(client, "connect_check", document=json.dumps(DIAL), panel_id="disp-b2"))["result"]
    assert got["samples"] == {"t": 22} and got["values"] == {}, "a sample is no value: nothing sends it"
    (need,) = got["needs"]
    assert need["near"] == "Living room" and need["degrees"] is True and need["control"] == "arc"
    picked = {"values": {"t": "climate.bedroom"}, "controls": {}}
    got = (await ws(client, "connect_check", document=json.dumps(DIAL), panel_id="disp-b2", mapping=picked))["result"]
    assert got["samples"] == {}, "a connected value shows its own"


def _big(labels: int) -> dict:
    kids = [{"type": "label", "id": f"l{n}", "text": f"Row number {n}"} for n in range(labels)]
    return {"lumilang": 1, "id": "big", "root": {"type": "col", "children": kids}}


def test_a_design_is_measured_without_its_white_space():  # @req HA-145, R-ha-defects (3)
    """The website's house is 254,932 B compact and 459,253 B pretty-printed: both are the same design."""
    document = _big(4500)
    compact = len(json.dumps(document, separators=(",", ":")).encode())
    pretty = json.dumps(document, indent=2)
    assert compact < screen_connect.MAX_TEXT < len(pretty.encode()), "a case the old check refused"
    read, _ports, _source = screen_connect.read(pretty)
    assert read["id"] == "big"


def test_a_design_too_large_without_white_space_says_how_large_and_the_limit():  # @req HA-145
    text = json.dumps(_big(9000), indent=2)
    with pytest.raises(screen_connect.ConnectError) as err:
        screen_connect.read(text)
    assert err.value.code == "bad_document"
    assert "KB without white space, the limit is 256 KB" in err.value.detail and err.value.detail[0].isdigit()


def test_a_huge_paste_is_refused_before_it_is_parsed():  # @req HA-145
    with pytest.raises(screen_connect.ConnectError) as err:
        screen_connect.read(" " * (screen_connect.MAX_PASTE + 1))
    assert "KB pasted, the most read is 2048 KB" in err.value.detail


async def test_a_paste_over_two_megabytes_gets_the_plain_sentence_not_the_validators(hass, client):  # @req HA-240
    """Home Assistant's schema refused the field first, with a message that held the first characters of the paste."""
    text = '{"lumilang":1,"id":"big","pad":"' + "x" * screen_connect.MAX_PASTE + '"}'
    error = (await ws(client, "connect_check", document=text))["error"]
    assert error["code"] == "bad_document" and error["translation_key"] == "connect_pasted_big"
    assert "xxxx" not in str(error)


async def test_a_refusal_is_sent_as_a_key_with_its_numbers_for_the_page_to_say(hass, client):  # @req HA-145
    """R-ha-defects: the page words it in the person's language (German too) from the key, not from English text."""
    text = json.dumps(_big(9000), indent=2)
    got = await ws(client, "connect_check", document=text)
    error = got["error"]
    assert error["code"] == "bad_document" and error["translation_key"] == "connect_too_big"
    assert error["translation_placeholders"]["limit"] == "256" and int(error["translation_placeholders"]["kb"]) > 256
    for lang, word in (
        ("en", "Remove what the design does not need"),
        ("de", "Entferne, was das Design nicht braucht"),
    ):
        said = json.loads((Path(screen_connect.__file__).parent / "translations" / f"{lang}.json").read_text("utf-8"))
        assert word in said["exceptions"]["connect_too_big"]["message"]
    bad = await ws(client, "connect_check", document='{"lumilang": 1,\n "id": }')
    assert bad["error"]["translation_key"] == "connect_not_json"
    assert bad["error"]["translation_placeholders"] == {"line": "2", "col": "8"}
    gone = await ws(client, "connect_check", panel_id="nobody")
    assert gone["error"]["translation_key"] == "connect_no_panel"
    assert gone["error"]["translation_placeholders"] == {"panel": "nobody"}


# --- a button that names its control itself ----------------------------------------------------

NAMED = {
    "lumilang": 1,
    "id": "printer",
    "root": {
        "type": "col",
        "children": [
            {"type": "button", "id": "pause", "text": "Pause", "on": {"tap": "button.k2_pause.press"},
             "style": {"color": "on-accent", "background-color": "accent", "font": "title"},
             "while": [{"state": "pressed", "background-color": "accent"}]},
            {"type": "button", "id": "door", "text": "Open", "on": {"tap": "lock.k2_door.unlock"}},
            {"type": "button", "id": "bell", "text": "Bell", "on": {"tap": "ring"}},
        ],
    },
}  # fmt: skip
CLAIM = {"source": "link", "at": "2026-01-01T00:00:00", "actions": "design"}


async def put(hass, sidecar: dict | None = None) -> None:
    hass.states.async_set("button.k2_pause", "unknown", {"friendly_name": "K2 pause"})
    hass.states.async_set("lock.k2_door", "locked", {"friendly_name": "K2 door"})
    folder = Path(hass.config.path("lumilang", "screens"))

    def write() -> None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "printer.lumi.json").write_text(json.dumps(NAMED), encoding="utf-8")
        if sidecar:
            (folder / "printer.lumi.yaml").write_text(json.dumps(sidecar), encoding="utf-8")

    await hass.async_add_executor_job(write)
    await hass.data[FILES].async_poll()


@pytest.mark.parametrize("claimed", [False, True])
async def test_a_button_that_names_its_control_waits_for_the_person(  # @req HA-144
    hass, full_home, client, mqtt_mock, claimed
):
    presses = async_mock_service(hass, "button", "press")
    await put(hass, {"claim": {**CLAIM, "controls": {}}} if claimed else None)
    panel = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    await panel.async_show_file("printer.lumi.json")
    # It looks off and stays readable; a verb of the design's own may be an automation's.
    pause, door, bell = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])["root"]["children"]
    assert pause["style"] == {"font": "title", **connect_hints.OFF} and "while" not in pause
    assert door["style"] == connect_hints.OFF and "style" not in bell
    await tap(hass, "button.k2_pause.press", doc="printer")
    assert "Allow and show" in published(mqtt_mock, "dn/lumilang/doc")[-1][0] and not presses
    # Displays, the designs and the editor count the same.
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/list"})
    rows = (await client.receive_json())["result"]["panels"]
    assert [r["connect"]["idle"] for r in rows if r["panel_id"] == "disp-b2"] == [2]
    assert (await ws(client, "list"))["result"]["screens"][0]["idle"] == 2
    assert (await ws(client, "edit", file="printer.lumi.json"))["result"]["idle"] == 2
    # The sheet offers what the name says, for the lock too, and fills in neither.
    sheet = (await ws(client, "connect_check", file="printer.lumi.json", panel_id="disp-b2"))["result"]
    offered = {b["key"]: b.get("suggested") for b in sheet["buttons"]}
    assert offered["button.k2_pause.press"] == "button.k2_pause.press"
    assert offered["lock.k2_door.unlock"] == "lock.k2_door.unlock"
    assert {b["key"]: b.get("careful") for b in sheet["buttons"] if b.get("suggested")} == {
        "button.k2_pause.press": False,
        "lock.k2_door.unlock": True,
    }
    assert sheet["mapping"]["controls"] == {}
    allow = {"button.k2_pause.press": "button.k2_pause.press"}
    sent = await ws(
        client, "connect", file="printer.lumi.json", panel_id="disp-b2", name="printer",
        mapping={"values": {}, "controls": allow}, allow=list(allow),
    )  # fmt: skip
    assert sent["success"], sent
    await tap(hass, "button.k2_pause.press", doc="printer")
    assert [c.data["entity_id"] for c in presses] in (["button.k2_pause"], [["button.k2_pause"]])
    assert panel.idle == {"lock.k2_door.unlock", "ring"}


@pytest.mark.parametrize(
    ("control", "said", "careful"),
    [
        ("button.k2_pause.press", "Pause", False),
        ("light.k2.toggle", "Licht", False),
        ("fan.k2.toggle", "Fan", False),
        ("button.k2_stop_print.press", "Print", True),
        ("button.k2_x.press", "Druck abbrechen", True),
        ("button.k2_x.press", "Zurücksetzen", True),
        ("button.k2_boot.press", "K2", True),  # its device class is `restart`
        ("lock.k2_door.unlock", "Door", True),
        ("button.garage_door.press", "Go", True),
        ("switch.gate_opener.toggle", "Go", True),
        ("switch.x.toggle", "Garagentor", True),
        ("switch.x.toggle", "Hoftor", True),
        ("switch.x.toggle", "Haustür", True),
        ("switch.x.toggle", "Alarmanlage", True),
        ("switch.x.toggle", "Neu starten", True),
        ("switch.x.toggle", "Zuru\u0308cksetzen", True),  # its umlaut in two characters
        ("light.outdoor.toggle", "Outdoor light", False),
        ("switch.motor.toggle", "Motor", False),
        ("cover.blind.open", "Blind", True),
        ("script.night.run", "Night", True),
        ("alarm_control_panel.home.arm_away", "Away", True),
    ],
)
def test_what_can_do_harm_is_not_among_all_suggestions(hass, control, said, careful):  # @req HA-144
    hass.states.async_set("button.k2_boot", "unknown", {"device_class": "restart"})
    assert screen_connect._careful(hass, control, said) is careful


async def test_a_helper_that_sets_off_a_lock_is_not_among_all_suggestions(hass):  # @req HA-144
    hass.states.async_set("lock.front", "locked")
    hass.states.async_set("input_button.ok", "unknown", {"friendly_name": "OK"})
    hass.states.async_set("input_button.lamp", "unknown", {"friendly_name": "Reading"})
    made = [
        {"alias": name, "triggers": [{"trigger": "state", "entity_id": f"input_button.{name}"}], "actions": [step]}
        for name, step in (
            ("ok", {"action": "lock.unlock", "target": {"entity_id": "lock.front"}}),
            ("lamp", {"action": "light.toggle", "target": {"entity_id": "light.lamp"}}),
        )
    ]
    assert await async_setup_component(hass, "automation", {"automation": made})
    assert screen_connect._careful(hass, "input_button.ok.press", "ok")
    assert not screen_connect._careful(hass, "input_button.lamp.press", "lamp")


@pytest.mark.parametrize(
    ("name", "careful"),
    [
        ("Druck stoppen", True),
        ("Stopptaste", True),
        ("Stopping", True),
        ("Unlocking", True),
        ("Entriegeln", True),
        ("Tor1", True),
        ("Tor 2", True),
        ("Gate2", True),
        ("Garage1", True),
        ("Door2", True),
        ("Druck lo\u0308schen", True),
        ("Clock", False),
        ("Monitor", False),
    ],
)
def test_a_devices_name_alone_keeps_it_out_of_all_suggestions(hass, name, careful):  # @req HA-144
    hass.states.async_set("button.k2_ok", "unknown", {"friendly_name": name})
    assert screen_connect._careful(hass, "button.k2_ok.press", "k2_ok", "OK") is careful


async def test_what_was_agreed_on_keeping_is_listed_and_can_be_taken_back(hass, full_home, client, mqtt_mock):
    """@req HA-144 @req HA-82"""
    presses = async_mock_service(hass, "button", "press")
    agreed = {"button.k2_pause.press": {"entity_id": "button.k2_pause"}}
    await put(hass, {"claim": {**CLAIM, "controls": agreed}})
    panel = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    await panel.async_show_file("printer.lumi.json")
    assert panel.idle == {"lock.k2_door.unlock"}
    sheet = (await ws(client, "connect_check", file="printer.lumi.json", panel_id="disp-b2"))["result"]
    assert sheet["mapping"]["controls"] == {"button.k2_pause.press": "button.k2_pause.press"}
    sent = await ws(
        client, "connect", file="printer.lumi.json", panel_id="disp-b2", name="printer",
        mapping={"values": {}, "controls": {}}, allow=[],
    )  # fmt: skip
    assert sent["success"], sent
    await tap(hass, "button.k2_pause.press", doc="printer")
    assert not presses and "button.k2_pause.press" in panel.idle


async def test_a_named_control_this_home_lacks_is_not_suggested(hass, full_home, client):  # @req HA-144
    await put(hass)
    hass.states.async_remove("button.k2_pause")
    sheet = (await ws(client, "connect_check", file="printer.lumi.json", panel_id="disp-b2"))["result"]
    assert {b["key"]: b.get("suggested") for b in sheet["buttons"]}["button.k2_pause.press"] is None


OWN = {
    "door": {"template": "{{ 'Open' if is_state('lock.front', 'unlocked') else 'Shut' }}"},
    "temp": {"entity_id": "climate.bedroom", "attribute": "temperature", "unit": "°F", "default": "none yet"},
}


async def _keep(hass, client, bindings: dict, text: str = TEXT, values: dict = VALUES) -> None:
    """The screen connected once, then these of its bindings written as an earlier version or a kept design has them."""
    mapping = {"values": values, "controls": {}}
    await ws(client, "connect", document=text, panel_id="disp-b2", name="Night", mapping=mapping, allow=[])
    path = Path(hass.config.path(*SCREENS_DIR, "night.lumi.yaml"))

    def write() -> None:
        side = parse_yaml(path.read_text("utf-8"))
        side["bindings"] |= bindings
        path.write_text(dump(side), "utf-8")

    await hass.async_add_executor_job(write)
    await hass.data[FILES].async_poll()


def _bound(hass) -> dict:
    return hass.data[FILES].screens["night.lumi.json"].sidecar["bindings"]


async def test_a_value_with_a_source_of_its_own_keeps_it_when_connected_again(hass, house, client):  # @req HA-145
    await _keep(hass, client, OWN)
    sheet = (await ws(client, "connect_check", file="night.lumi.json", panel_id="disp-b2"))["result"]
    needs = {n["key"]: n for n in sheet["needs"]}
    assert needs["door"].get("own_source") and "door" not in sheet["mapping"]["values"]
    assert not needs["lamp_level"].get("own_source") and "door" not in sheet["samples"]
    assert sheet["values"]["door"] == "Shut"
    mapping = sheet["mapping"] | {"controls": {"lamp": "light.bedroom.toggle"}}
    done = await ws(client, "connect", file="night.lumi.json", panel_id="disp-b2", mapping=mapping, allow=["lamp"])
    assert done["result"]["shown"] and "door" not in done["result"]["unmapped"]
    assert _bound(hass)["door"] == OWN["door"] | {k: v for k, v in _bound(hass)["door"].items() if k in ("as", "fit")}
    assert _bound(hass)["temp"]["default"] == "none yet", "a value left as it was keeps all it had"


async def test_a_device_picked_for_a_value_takes_the_place_of_its_own_source(hass, house, client):
    await _keep(hass, client, OWN)
    hass.states.async_set("sensor.word", "Hello")
    mapping = {"values": {**VALUES, "door": "sensor.word"}, "controls": {}}
    sheet = (await ws(client, "connect_check", file="night.lumi.json", panel_id="disp-b2", mapping=mapping))["result"]
    assert not {n["key"]: n for n in sheet["needs"]}["door"].get("own_source")
    await ws(client, "connect", file="night.lumi.json", panel_id="disp-b2", mapping=mapping, allow=[])
    assert _bound(hass)["door"]["entity_id"] == "sensor.word" and "template" not in _bound(hass)["door"]


async def test_a_link_to_an_unavailable_device_stays(hass, house, client):
    await ws(client, "connect", document=TEXT, panel_id="disp-b2", name="Night", mapping={"values": VALUES}, allow=[])
    hass.states.async_set("climate.bedroom", "unavailable", {})
    sheet = (await ws(client, "connect_check", file="night.lumi.json", panel_id="disp-b2"))["result"]
    assert screen_connect._entity_of(sheet["mapping"]["values"]["temp"]) == "climate.bedroom"


async def test_connecting_again_puts_an_old_binding_right_and_keeps_its_default(hass, house, client):
    parts = [
        {"type": "label", "id": "b", "text": "{on > 0 ? 'Moving' : 'Still'}"},
        {"type": "image", "id": "i", "src": "{cam}", "width": "20mm", "height": "20mm"},
    ]
    text = json.dumps({"lumilang": 1, "id": "n", "root": {"type": "col", "children": parts}})
    hass.states.async_set("binary_sensor.move", "on", {"device_class": "motion"})
    hass.states.async_set("camera.door", "idle", {"entity_picture": "/api/camera_proxy/camera.door?token=x"})
    old = {"on": {"entity_id": "binary_sensor.move", "default": 0}, "cam": {"entity_id": "camera.door"}}
    await _keep(hass, client, old, text, {"on": "binary_sensor.move", "cam": "camera.door"})
    sheet = (await ws(client, "connect_check", file="night.lumi.json", panel_id="disp-b2"))["result"]
    await ws(client, "connect", file="night.lumi.json", panel_id="disp-b2", mapping=sheet["mapping"], allow=[])
    assert _bound(hass)["cam"]["attribute"] == "entity_picture", "a camera is shown as its picture"
    assert _bound(hass)["on"]["map"] and _bound(hass)["on"]["default"] == 0
