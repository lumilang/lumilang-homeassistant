"""A screen control runs any script with its value, and shows while it runs or when it failed."""  # @req HA-25

from __future__ import annotations

from dataclasses import replace

from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.service import async_set_service_schema
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service
import voluptuous as vol

from custom_components.lumilang import calls, wiring
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.files import FILES
from custom_components.lumilang.spec import compile_spec
from custom_components.lumilang.tiles import Entity, field_control

from .conftest import fire
from .test_designs import T, ok, ws  # noqa: F401  # ws: the fixture
from .test_files import _saved
from .test_spec import CTX, SIZES
from .test_waits import _after, _busy, _idle, _patches, announce  # noqa: F401  # announce: the fixture

TEMP = {"name": "Temperature", "default": 21, "selector": {"number": {"min": 16, "max": 30, "step": 0.5}}}
MODE = {"selector": {"select": {"options": ["cool", "heat"]}}}
POWER = {"name": "Power", "selector": {"boolean": {}}}
SOURCE = {"default": "hdmi2", "selector": {"select": {"options": [{"value": "hdmi1", "label": "Console"}, "hdmi2"]}}}
SET_AC = {"service": "script.set_ac", "fields": {"temperature": TEMP, "mode": MODE, "power": POWER, "source": SOURCE}}


def _compiled(tile: dict) -> dict:
    ctx = replace(CTX, entities={"script.set_ac": Entity("script.set_ac", "AC")}, scripts={"script.set_ac": SET_AC})
    return compile_spec({"tiles": [tile]}, SIZES["480x320"], ctx, "panel")


@pytest.mark.parametrize(
    ("field", "control"),
    [
        (TEMP, ("number", {"lo": 16, "hi": 30, "step": 0.5})),
        ({"selector": {"number": {}}}, ("number", {"lo": 0, "hi": 100, "step": 1})),
        ({"selector": {"number": {"min": 5, "max": 5}}}, None),
        ({"selector": {"number": {"min": 0, "max": 9, "step": "any"}}}, ("number", {"lo": 0, "hi": 9, "step": 1})),
        (POWER, ("boolean", {})),
        (MODE, ("select", {"options": ["cool", "heat"], "labels": ["cool", "heat"]})),
        (SOURCE, ("select", {"options": ["hdmi1", "hdmi2"], "labels": ["Console", "hdmi2"]})),
        ({"selector": {"text": {}}}, None),
        ({"required": True}, None),
    ],
    ids=[
        "number",
        "number, HA's range",
        "an empty range",
        "step any",
        "boolean",
        "select",
        "select, labelled",
        "text",
        "none",
    ],
)
def test_a_fields_selector_picks_its_control(field, control):
    assert field_control(field) == control


def test_each_control_calls_the_scripts_own_service_with_its_value():
    slider = _compiled({"entity": "script.set_ac", "field": "temperature", "size": "2x1", "data": {"mode": "cool"}})
    assert slider["tiles"]["t0"] == "script.set_ac"
    node = next(n for n in _nodes(slider["document"]) if n.get("id") == "t0")
    assert node["type"].startswith("run_setting") and (node["lo"], node["hi"], node["step"]) == (16, 30, 0.5)
    assert slider["state"]["t0.lvl"] == 21 and slider["state"]["t0.txt"] == "Temperature"
    assert slider["bindings"]["t0.run"] == {
        "entity_id": "script.set_ac",
        "map": {"on": 1},
        "as": "number",
        "default": 0,
    }
    step = {"action": "script.set_ac", "data": {"mode": "cool", "temperature": "{{ value | float(21) }}"}}
    assert slider["actions"]["t0.lvl"] == [step]

    switch = _compiled({"entity": "script.set_ac", "field": "power"})
    assert switch["actions"]["t0.on"] == [{"action": "script.set_ac", "data": {"power": "{{ (value | int(0)) == 1 }}"}}]
    assert switch["state"]["t0.on"] == 0

    choice = _compiled({"entity": "script.set_ac", "field": "source"})
    assert choice["state"]["t0.sel"] == 1  # its default
    # The key's `set` writes the sheet and the choice, so the panel emits twice: only the choice's runs the script.
    ran = [{"action": "script.set_ac", "data": {"source": "hdmi1"}}]
    same = [{"condition": "template", "value_template": '{{ from == "t0.sel" }}'}]
    assert choice["actions"]["t0.o0"] == [{"if": same, "then": ran}]

    button = _compiled({"entity": "script.set_ac"})  # no field: today's button, by its own service
    assert button["actions"]["t0.tap"] == [{"action": "script.set_ac"}]
    assert "t0.run" in button["bindings"] and button["state"]["t0.busy"] == 0

    text = _compiled({"entity": "script.set_ac", "field": "nothing"})  # a field it lacks: still a button
    assert set(text["actions"]) == {"t0.tap"}


def _nodes(v):
    if isinstance(v, dict):
        yield v
        v = list(v.values())
    if isinstance(v, list):
        for x in v:
            yield from _nodes(x)


def test_the_type_checker_names_a_missing_field_and_an_unfilled_one():
    fields = {"temperature": TEMP, "room": {"required": True}, "note": {"selector": {"text": {}}}}
    world = wiring.World(lambda _e: Entity("script.set_ac", "AC"), lambda _s: None, lambda _e: {"fields": fields})
    got = wiring.check_tile({"entity": "script.set_ac", "field": "note", "data": {"nope": 1}}, world)
    assert [(r["status"], r["message"]) for r in got] == [
        (wiring.MISSING, "script.set_ac has no field nope"),
        (wiring.MISMATCH, "script.set_ac's field note takes nothing a control sends: the tile is a button"),
        (wiring.MISMATCH, "script.set_ac runs without room"),
    ]
    ok_tile = {"entity": "script.set_ac", "field": "temperature", "data": {"room": "den"}}
    assert [r["status"] for r in wiring.check_tile(ok_tile, world)] == [wiring.OK]


# --- the round trip: a real script, the panel's drag, the service call, the looks ------------------------------


async def _scripts(hass, record: list, fail: bool = False) -> None:
    async def recorded(call) -> None:
        record.append(dict(call.data))

    hass.services.async_register("test", "record", recorded)
    sequence = [{"action": "test.record", "data": {"temperature": "{{ temperature }}", "mode": "{{ mode }}"}}]
    sequence += [{"action": "test.missing"}] if fail else [{"delay": {"seconds": 5}}]
    config = {"set_ac": {"fields": {"temperature": TEMP, "mode": MODE}, "sequence": sequence}}
    assert await async_setup_component(hass, "script", {"script": config})
    await hass.async_block_till_done()


async def test_a_drag_runs_the_script_with_its_value_and_the_tile_shows_it_running(hass, mqtt_mock, panel_entry):
    record: list = []
    await _scripts(hass, record)
    tile = {"entity": "script.set_ac", "field": "temperature", "size": "2x1", "data": {"mode": "cool"}}
    await panel_entry.runtime_data.async_show_spec({"tiles": [tile]})
    await _idle(hass)
    assert panel_entry.runtime_data.screen["state"]["t0.lvl"] == 21
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "t0.lvl", "from": "t0.lvl", "value": 23.5})
    await _idle(hass)
    assert record == [{"temperature": 23.5, "mode": "cool"}]
    assert [p["t0.run"] for p in _patches(mqtt_mock) if "t0.run" in p] == [1]
    await _after(hass, 6)
    assert [p["t0.run"] for p in _patches(mqtt_mock) if "t0.run" in p] == [1, 0]
    assert 2 not in _busy(mqtt_mock)  # its run outlived the wait's timeout, and that is no failure


async def test_a_script_that_fails_shows_failed(hass, mqtt_mock, panel_entry):
    await _scripts(hass, [], fail=True)
    tile = {"entity": "script.set_ac", "field": "temperature", "size": "2x1", "data": {"mode": "heat"}}
    await panel_entry.runtime_data.async_show_spec({"tiles": [tile]})
    await _idle(hass)
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "t0.lvl", "from": "t0.lvl", "value": 18})
    await _idle(hass)
    assert _busy(mqtt_mock)[-1] == 2
    await _after(hass, 1.6)
    assert _busy(mqtt_mock)[-1] == 0


async def test_the_editor_is_told_each_scripts_fields(hass, ws):  # noqa: F811
    await _scripts(hass, [])
    got = await ok(ws, type=f"{T}/compiler")
    script = got["scripts"]["script.set_ac"]
    number = script["fields"]["temperature"]["selector"]["number"]
    assert script["service"] == "script.set_ac" and (number["min"], number["max"], number["step"]) == (16, 30, 0.5)


# --- custom screens: a verb's call mapping -------------------------------------------------------------------

DOC = {
    "lumilang": 1,
    "id": "room",
    "root": {
        "type": "col",
        "children": [
            {"type": "button", "id": "ceiling", "text": "C", "on": {"tap": "light.toggle"}},
            {"type": "button", "id": "lamp", "text": "L", "on": {"tap": "light.toggle"}},
            {"type": "box", "id": "blind", "drag": {"x": {"set": "blind.position"}}, "on": {"drag-end": "cover.set"}},
        ],
    },
}
ACTIONS = {
    "cover.set": {"call": "script.set_blind", "field": "position", "data": {"speed": "slow"}},
    "light.toggle": [
        {"from": "ceiling", "call": "test.toggle", "target": {"entity_id": "light.ceiling"}},
        {"from": "lamp", "call": "test.toggle", "target": {"entity_id": "light.lamp"}},
    ],
}


def test_a_call_mapping_is_the_action_sequence_it_stands_for():
    seq = calls.as_sequences(ACTIONS)
    assert seq["cover.set"] == [{"action": "script.set_blind", "data": {"speed": "slow", "position": "{{ value }}"}}]
    ceiling = seq["light.toggle"][0]
    assert ceiling["if"] == [{"condition": "template", "value_template": '{{ from == "ceiling" }}'}]
    assert ceiling["then"] == [{"action": "test.toggle", "target": {"entity_id": "light.ceiling"}}]
    plain = [{"action": "light.turn_on"}]
    assert calls.as_sequences({"x": plain}) == {"x": plain}
    with pytest.raises(vol.Invalid, match=r"actions\.bad"):
        calls.as_sequences({"bad": {"call": "not a service"}})


def test_problems_name_a_missing_script_or_field_and_a_key_lumilang_refuses():
    fields = {"script.set_blind": {"position": {}}, "test.toggle": {}}.get
    long_doc = {**DOC, "root": {"type": "box", "drag": {"x": {"set": "living_room_blind.pos"}}}}
    assert calls.problems(ACTIONS, fields, DOC) == [("missing", "cover.set: script.set_blind has no field speed")]
    assert calls.problems({"a.b": {"call": "script.gone"}}, fields) == [
        ("missing", "a.b: there is no action script.gone")
    ]
    # Another service's description does not list all its schema takes: its fields are HA's to refuse.
    assert (
        calls.problems(
            {"a.b": {"call": "test.toggle", "data": {"media_content_id": "x"}}}, {"test.toggle": {"m": {}}}.get
        )
        == []
    )
    assert calls.problems({}, fields, long_doc) == [
        ("mismatch", "living_room_blind.pos: a key the panel sets, longer than the 15 bytes lumilang takes")
    ]


async def test_a_custom_screens_verb_runs_the_script_for_its_node_with_the_value(hass, mqtt_mock, panel_entry):
    blind = async_mock_service(hass, "script", "set_blind")
    async_set_service_schema(hass, "script", "set_blind", {"fields": {"position": {}, "speed": {}}})
    toggled = async_mock_service(hass, "test", "toggle")  # a core domain's services.yaml needs hassil here
    panel = panel_entry.runtime_data
    await hass.services.async_call(
        DOMAIN, "show", {"device_id": panel.device_id, "document": DOC, "actions": ACTIONS}, blocking=True
    )
    fire(hass, "up/lumilang/emit", {"doc": "room", "v": "cover.set", "from": "blind.position", "value": 40})
    fire(hass, "up/lumilang/emit", {"doc": "room", "v": "light.toggle", "from": "lamp"})
    await _idle(hass)
    assert [c.data for c in blind] == [{"speed": "slow", "position": 40}]
    assert [c.data["entity_id"] for c in toggled] == [["light.lamp"]]


async def test_show_refuses_a_mapping_naming_a_missing_script_or_field(hass, mqtt_mock, panel_entry):
    async_mock_service(hass, "test", "toggle")
    panel = panel_entry.runtime_data
    data = {"device_id": panel.device_id, "document": DOC, "actions": ACTIONS}
    with pytest.raises(ServiceValidationError, match=r"there is no action script\.set_blind"):
        await hass.services.async_call(DOMAIN, "show", data, blocking=True)


async def test_a_screen_file_naming_a_missing_script_raises_a_repair(hass, mqtt_mock, panel_entry):
    await _saved(hass, "room.lumi.yaml", "actions:\n  cover.set: {call: script.gone, field: position}\n")
    await _saved(hass, "room.lumi.json", '{"lumilang": 1, "id": "room", "root": {"type": "label", "text": "x"}}')
    issues = {i for (d, i) in ir.async_get(hass).issues if d == DOMAIN}
    assert "file_broken.room.lumi.json" in issues
    assert "room.lumi.json" not in hass.data[FILES].screens


async def test_a_refused_screen_file_is_read_again_when_its_script_appears(hass, mqtt_mock, panel_entry):
    await _saved(hass, "room.lumi.yaml", "actions:\n  cover.set: {call: script.late, field: position}\n")
    await _saved(hass, "room.lumi.json", '{"lumilang": 1, "id": "room", "root": {"type": "label", "text": "x"}}')
    assert "room.lumi.json" not in hass.data[FILES].screens
    async_mock_service(hass, "script", "late")
    await hass.async_block_till_done()
    await hass.data[FILES].async_poll()
    assert "room.lumi.json" in hass.data[FILES].screens
    assert not {i for (d, i) in ir.async_get(hass).issues if d == DOMAIN}


def test_a_designs_lumilang_tile_gets_a_finding_for_a_bad_mapping():
    world = wiring.World(lambda _e: None, {"script.set_blind": {"position": {}}}.get)
    node = {"type": "box", "id": "b", "drag": {"x": {"set": "living_room_blind.pos"}}, "on": {"drag-end": "b.set"}}
    tile = {"tile": "lumilang", "node": node, "actions": {"b.set": {"call": "script.set_blind", "field": "speed"}}}
    got = [(r["binding"], r["status"], r.get("message")) for r in wiring.check_tile(tile, world)]
    assert got == [
        ("b.set", wiring.OK, None),
        ("b.set", wiring.MISSING, "b.set: script.set_blind has no field speed"),
        (
            "living_room_blind.pos",
            wiring.MISMATCH,
            "living_room_blind.pos: a key the panel sets, longer than the 15 bytes lumilang takes",
        ),
    ]
