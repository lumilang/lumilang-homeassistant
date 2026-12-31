"""A spec on a panel: taps call the right service, pages switch, and it survives a restart."""

from __future__ import annotations

from datetime import timedelta
import json
from unittest.mock import AsyncMock, patch

from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.lumilang import icons, spec, tiles
from custom_components.lumilang.diagnostics import async_get_config_entry_diagnostics
from custom_components.lumilang.display import Display
from custom_components.lumilang.spec import Grid

from .conftest import ANNOUNCE, fire, published

pytestmark = pytest.mark.usefixtures("confirmed", "instant_setpoints")  # what asks first is test_asking.py's

SPEC = {
    "tiles": [
        "light.kitchen",
        "cover.blind",
        "climate.living",
        "scene.evening",
        "lock.door",
        "media_player.speaker",
        {"entity": "switch.fan", "tap": [{"action": "script.turn_on", "target": {"entity_id": "script.x"}}]},
    ]
}


def _t0(doc: dict) -> dict:
    """The first tile's node, wherever the page's grid puts it."""

    def walk(n):
        if isinstance(n, dict):
            yield n
            for k in n.get("children") or []:
                yield from walk(k)

    return next(n for n in walk(doc["root"]) if n.get("id") == "t0")


async def _on_seven_inch(hass, panel_entry) -> None:
    """A glass that shows every tile of these screens on one page (a page's tiles are the ones it answers)."""
    glass = {"w": 800, "h": 480, "dpi": 133}
    hass.config_entries.async_update_entry(panel_entry, options={**panel_entry.options, "display": glass})
    await hass.async_block_till_done()


async def test_taps_call_the_right_service(hass, mqtt_mock, panel_entry):
    # On the 3.5" these tiles take several pages; a tap is answered whichever page it came from.
    hass.states.async_set("light.kitchen", "off")
    hass.states.async_set("climate.living", "heat", {"temperature": 20})
    calls = {
        s: async_mock_service(hass, *s.split("."))
        for s in (
            "light.turn_on",
            "light.turn_off",
            "cover.open_cover",
            "climate.set_temperature",
            "scene.turn_on",
            "lock.lock",
            "media_player.media_play_pause",
            "script.turn_on",
        )
    }
    await panel_entry.runtime_data.async_show_spec(SPEC)
    assert panel_entry.runtime_data.screen["pages"] > 1 and panel_entry.runtime_data.screen["page"] == 0
    for verb, value in (
        ("t0.tap", 1),
        ("t0.tap", 0),
        ("t1.tap", 1),
        ("t2.sp", 21.5),
        ("t3.tap", 1),
        ("t4.tap", 1),  # lock.door is not locked: the tap locks
        ("t5.pp", None),
        ("t6.tap", 1),
    ):
        fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": verb, "from": "", "value": value})
        await hass.async_block_till_done()
    assert {s: len(c) for s, c in calls.items()} == dict.fromkeys(calls, 1)
    assert calls["climate.set_temperature"][0].data["temperature"] == 21.5
    assert calls["light.turn_on"][0].data["entity_id"] == ["light.kitchen"]


async def test_a_tap_without_a_value_keeps_what_it_does_not_change(hass, mqtt_mock, panel_entry):
    """An old panel or `emit` without a value: flip the toggle, keep brightness and setpoint."""
    hass.states.async_set("light.kitchen", "off", {"brightness": 128})
    hass.states.async_set("climate.living", "heat", {"temperature": 20})
    on = async_mock_service(hass, "light", "turn_on")
    off = async_mock_service(hass, "light", "turn_off")
    sp = async_mock_service(hass, "climate", "set_temperature")
    spec = {"tiles": [{"entity": "light.kitchen", "size": "2x1"}, "climate.living"]}
    await panel_entry.runtime_data.async_show_spec(spec)
    for verb in ("t0.tap", "t0.lvl", "t1.sp"):
        fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": verb, "from": ""})
        await hass.async_block_till_done()
    assert (len(on), len(off)) == (2, 0)
    assert on[1].data["brightness_pct"] == 50
    assert sp[0].data["temperature"] == 20.0


async def test_page_verbs_switch_pages(hass, mqtt_mock, panel_entry):
    spec = {"pages": [{"title": "A", "tiles": ["light.a"]}, {"title": "B", "tiles": ["light.b"]}]}
    panel = panel_entry.runtime_data
    await panel.async_show_spec(spec)
    docs = published(mqtt_mock, "dn/lumilang/doc")
    assert "t1.on" in json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])  # page 2's tile, live from the start
    # The panel turned the page itself (its `set` reported `from` the key): HA notes it and sends nothing at all.
    sent = len(mqtt_mock.async_publish.mock_calls)
    fire(hass, "up/lumilang/emit", {"doc": "ha_a", "v": "page.next", "from": "page", "value": 1})
    await hass.async_block_till_done()
    assert panel.screen["page"] == 1 and len(mqtt_mock.async_publish.mock_calls) == sent
    # A tap whose report went missing: the panel has turned already, so HA must not turn it again.
    fire(hass, "up/lumilang/emit", {"doc": "ha_a", "v": "page.next", "from": "next"})
    await hass.async_block_till_done()
    assert panel.screen["page"] == 1 and len(mqtt_mock.async_publish.mock_calls) == sent
    # A swipe that only emits (firmware from before display-fleet #1447): never a round trip, HA turns nothing.
    for verb in ("page.next", "page.prev"):
        fire(hass, "up/lumilang/emit", {"doc": "ha_a", "v": verb, "from": "swipe.left"})
        await hass.async_block_till_done()
    assert panel.screen["page"] == 1 and len(mqtt_mock.async_publish.mock_calls) == sent
    assert published(mqtt_mock, "dn/lumilang/doc") == docs


async def test_a_local_swipe_is_a_report_never_a_step(hass, mqtt_mock, panel_entry):
    """A panel announcing swipe_set turns the page on a swipe itself; its page.show is noted, never answered."""
    panel = panel_entry.runtime_data
    fire(hass, "up/announce", {**ANNOUNCE, "caps": ["swipe_set"]})
    await hass.async_block_till_done()
    spec = {"pages": [{"title": "A", "tiles": ["light.a"]}, {"title": "B", "tiles": ["light.b"]}]}
    await panel.async_show_spec(spec)
    assert panel.screen["document"]["on"]["swipe"]["left"]["emit"] == "page.show"
    sent = len(mqtt_mock.async_publish.mock_calls)
    for page in (1, 0, 1):
        fire(hass, "up/lumilang/emit", {"doc": "ha_a", "v": "page.show", "from": "page", "value": page})
        await hass.async_block_till_done()
    fire(
        hass, "up/lumilang/emit", {"doc": "ha_a", "v": "page.show", "from": "swipe.left"}
    )  # a report without its value
    await hass.async_block_till_done()
    assert panel.screen["page"] == 1 and len(mqtt_mock.async_publish.mock_calls) == sent


async def test_only_ha_turning_a_page_itself_sends_the_page_key(hass, mqtt_mock, panel_entry):
    """The reported case: taps at 1-2 a second, then stop. The panel keeps the page it was tapped to: no echo, and no
    later state (an entity's change, a recompile) carries a page key HA did not itself turn to."""
    hass.states.async_set("light.a", "off")
    spec = {"pages": [{"title": "A", "tiles": ["light.a"]}, {"title": "B", "tiles": ["light.b"]}]}
    panel = panel_entry.runtime_data
    await panel.async_show_spec(spec)
    sent = len(mqtt_mock.async_publish.mock_calls)
    for page in (1, 0, 1, 0, 1):
        fire(hass, "up/lumilang/emit", {"doc": "ha_a", "v": "page.next", "from": "page", "value": page})
        await hass.async_block_till_done()
    assert panel.screen["page"] == 1 and len(mqtt_mock.async_publish.mock_calls) == sent
    hass.states.async_set("light.a", "on")  # an unrelated entity on the page not shown
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert "page" not in json.loads(published(mqtt_mock, "dn/lumilang/patch")[-1][0])
    assert json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])["page"] == 0  # as HA last sent it
    docs = published(mqtt_mock, "dn/lumilang/doc")
    await panel._recompile_now()  # a registry change, an option: the same pages again
    await hass.async_block_till_done()
    assert json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])["page"] == 0 and panel.screen["page"] == 1
    assert published(mqtt_mock, "dn/lumilang/doc")[len(docs) :] in ([], docs[-1:])


async def test_spec_is_recompiled_after_a_restart(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen"})
    await panel_entry.runtime_data.async_show_spec({"tiles": ["light.kitchen"]})
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen ceiling"})
    await hass.config_entries.async_reload(panel_entry.entry_id)
    await hass.async_block_till_done()
    doc = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    assert _t0(doc)["name"] == "Kitchen ceiling"
    assert panel_entry.runtime_data.screen["spec"] == {"tiles": ["light.kitchen"]}


async def test_show_service_takes_a_spec(hass, mqtt_mock, panel_entry):
    device = panel_entry.runtime_data.device_id
    await hass.services.async_call(
        "lumilang", "show", {"device_id": device, "spec": {"title": "Hi", "tiles": ["sensor.x"]}}, blocking=True
    )
    doc = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    assert doc["id"] == "ha_hi"


async def test_weather_reads_in_hass_units(hass, mqtt_mock, panel_entry):
    """HA's temperature unit is an enum: its repr in a template broke the weather tile."""
    hass.states.async_set("weather.home", "sunny", {"temperature": 14})
    await panel_entry.runtime_data.async_show_spec({"tiles": ["weather.home"]})
    state = panel_entry.runtime_data._state
    assert state["t0.txt"] == "14 °C" and state["t0.title"].endswith(" · Sunny")


# (entity, state, attributes): its state line, and its tone (1 + index in tiles.TONES; 0 inactive).
READS = [
    ("light.a", "on", {"brightness": 180}, "71%", "71 %", 1),
    ("cover.a", "open", {"current_position": 40}, "Open · 40%", "Geöffnet · 40 %", 7),
    ("cover.b", "closed", {"current_position": 0}, "Closed", "Geschlossen", 0),
    ("climate.a", "heat", {"current_temperature": 25.0}, "Heat · 25 °C", "Heizbetrieb · 25 °C", 2),
    ("climate.b", "heat_cool", {"current_temperature": 21.5}, "Heat/Cool · 21.5 °C", "Heizen/Kühlen · 21,5 °C", 1),
    ("lock.a", "unlocked", {}, "Unlocked", "Aufgeschlossen", 5),
    ("alarm_control_panel.a", "disarmed", {}, "Disarmed", "Deaktiviert", 0),
    ("binary_sensor.a", "on", {"device_class": "motion"}, "Detected", "Erkannt", 1),
    ("sensor.a", "54", {"unit_of_measurement": "%"}, "54%", "54 %", None),
    # A huge or tiny reading keeps its unit: a unit's own steps, then k, M, G or T; a tiny one with an exponent.
    ("sensor.big", "123456789012.345", {"unit_of_measurement": "kWh"}, "123.5 TWh", "123,5 TWh", None),
    ("sensor.steps", "2500000", {"unit_of_measurement": "steps"}, "2.5M steps", "2,5M steps", None),
    ("sensor.tiny", "0.00000123", {"unit_of_measurement": "V"}, "1.23e-06 V", "1,23e-06 V", None),
    ("sensor.small", "0.0000123", {"unit_of_measurement": "V"}, "0.0000123 V", "0,0000123 V", None),
    ("sensor.plain", "1234.5", {"unit_of_measurement": "W"}, "1234.5 W", "1234,5 W", None),
    # A number at its step's decimals, as HA's frontend shows it (it read 30.0% for a step of 1).
    ("input_number.target", "30.0", {"unit_of_measurement": "%", "step": 1, "min": 0, "max": 100}, "30%", "30 %", None),
    (
        "input_number.t",
        "21.0",
        {"unit_of_measurement": "°C", "step": 0.5, "min": 5, "max": 30},
        "21.0 °C",
        "21,0 °C",
        None,
    ),
    ("sensor.share", "54.5", {"unit_of_measurement": "%"}, "54.5%", "54,5 %", None),
    # With no value a tile says why in HA's words on every templated line, never a stale or blank one (HA-11); an
    # entity gone reads as HA's dashboard says it.
    ("light.b", "unavailable", {}, "Unavailable", "Nicht verfügbar", 0),
    ("cover.c", "unavailable", {}, "Unavailable", "Nicht verfügbar", 0),
    ("climate.c", "unavailable", {}, "Unavailable", "Nicht verfügbar", 0),
    ("timer.a", "unavailable", {}, "Unavailable", "Nicht verfügbar", 0),
    ("weather.a", "unavailable", {}, "Unavailable", "Nicht verfügbar", None),
    ("switch.u", "unknown", {}, "Unknown", "Unbekannt", 0),
    ("sensor.u", "unknown", {"unit_of_measurement": "kWh"}, "Unknown", "Unbekannt", None),
    ("lock.u", "unavailable", {}, "Unavailable", "Nicht verfügbar", 0),
    ("switch.gone", None, {}, "Entity not available", "Entität nicht verfügbar", 0),
    ("sensor.gone", None, {}, "Entity not available", "Entität nicht verfügbar", None),
]


@pytest.mark.parametrize("language", ["en", "de"])
async def test_a_tile_reads_as_ha_does(hass, mqtt_mock, panel_entry, language):
    """HA's wording and number format for the language, and HA's colour for the state."""
    hass.config.language = language
    for entity, state, attrs, *_ in READS:
        if state is not None:  # None: an entity Home Assistant does not have
            hass.states.async_set(entity, state, attrs)
    for entity, _, _, en, de, tone in READS:  # one tile a screen: a screen answers the page it shows
        await panel_entry.runtime_data.async_show_spec({"tiles": [entity]})
        got = panel_entry.runtime_data._state
        assert got["t0.txt"] == (en if language == "en" else de), entity
        assert got.get("t0.tone") == tone, entity


@pytest.mark.parametrize(
    ("state", "attrs", "title", "txt"),
    [
        ("playing", {"media_title": "♥♥ Fireplace", "media_artist": "YouTube"}, "Fireplace", "YouTube"),
        ("paused", {"media_title": "Fireplace"}, "Fireplace", "Paused"),
        ("idle", {"media_title": "Fireplace", "media_artist": "YouTube"}, "TV", "Idle"),
    ],
)
@pytest.mark.parametrize("touch", [False, True])
async def test_a_media_tile_shows_what_is_playing(hass, mqtt_mock, panel_entry, state, attrs, title, txt, touch):
    """The track and artist while playing or paused, the player's name when idle (a stale title is wrong)."""
    glass = {"w": 480, "h": 320, "dpi": 165, "touch": touch}
    hass.config_entries.async_update_entry(panel_entry, options={**panel_entry.options, "display": glass})
    await hass.async_block_till_done()
    hass.states.async_set("media_player.tv", state, {"friendly_name": "TV", **attrs})
    await panel_entry.runtime_data.async_show_spec({"tiles": [{"entity": "media_player.tv", "size": "2x1"}]})
    got = panel_entry.runtime_data._state
    assert (got["t0.title"], got["t0.txt"]) == (title, txt)
    tile = _t0(json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0]))
    # Two columns: the touch tile's keys sit beside the title, one row tall.
    grid = Grid.for_display(Display(480, 320, 165, touch=touch))
    row = f"{int((grid.tall(1) - grid.px_mm) * 10) / 10:g}mm"
    assert (tile["type"], tile["height"]) == (("media_row", row) if touch else ("playing", row))


@pytest.mark.parametrize("state", ["playing", "buffering", "paused", "idle", "on", "off", "standby"])
async def test_the_play_key_shows_a_glyph_in_every_state(hass, mqtt_mock, panel_entry, state):
    """A state the key's map lacked was passed through as text: the key read "paused"."""
    hass.states.async_set("media_player.tv", state, {"friendly_name": "TV"})
    await panel_entry.runtime_data.async_show_spec({"tiles": [{"entity": "media_player.tv", "size": "2x1"}]})
    want = icons.glyph("pause" if state in ("playing", "buffering") else "play")
    assert panel_entry.runtime_data._state["t0.pp"] == want


async def test_a_title_drops_what_the_face_lacks(hass, mqtt_mock, panel_entry):
    """HA's demo title `♥♥ …` drew two boxes."""
    hass.states.async_set("media_player.tv", "playing", {"friendly_name": "TV ♥", "media_title": "♥♥ Fireplace"})
    await panel_entry.runtime_data.async_show_spec({"tiles": ["media_player.tv"]})
    assert panel_entry.runtime_data._state["t0.title"] == "Fireplace"
    doc = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    assert _t0(doc)["name"] == "TV"


# Each control C2 adds: (entity, state, attributes), the emit, and the service call it makes.
CONTROL_TAPS = [
    (
        ("select.mode", "eco", {"options": ["eco", "comfort"]}),
        ("t0.o1", 0),
        "select.select_option",
        {"option": "comfort"},
    ),
    (("input_select.s", "a", {"options": ["a", "b"]}), ("t0.o0", 0), "input_select.select_option", {"option": "a"}),
    (("number.vol", "3", {"min": 0, "max": 10, "step": 0.5}), ("t0.lvl", 7.5), "number.set_value", {"value": 7.5}),
    (("input_number.t", "3", {"min": 0, "max": 10}), ("t0.lvl", None), "input_number.set_value", {"value": 3.0}),
    (
        (
            "cover.shade",
            "open",
            _SHADE := {"current_position": 40, "current_tilt_position": 50, "supported_features": 255},
        ),
        ("t0.lvl", 70),
        "cover.set_cover_position",
        {"position": 70},
    ),
    (("cover.shade", "open", _SHADE), ("t0.tilt", None), "cover.set_cover_tilt_position", {"tilt_position": 50}),
    (("fan.ceiling", "on", {"percentage": 33}), ("t0.lvl", 66), "fan.set_percentage", {"percentage": 66}),
    # A three-speed fan snaps to its speeds; the bar's left end is off, not 1 %.
    (
        ("fan.ceiling", "on", {"percentage": 33, "percentage_step": 33.333}),
        ("t0.lvl", 1),
        "fan.set_percentage",
        {"percentage": 0},
    ),
    (
        ("fan.ceiling", "on", {"percentage": 33, "percentage_step": 33.333}),
        ("t0.lvl", 55),
        "fan.set_percentage",
        {"percentage": 67},
    ),
    (("lock.front", "locked", {"supported_features": 1}), ("t0.open", 0), "lock.open", {}),
    # A humidifier's target, clamped to its range: HA refuses one outside it.
    (
        ("humidifier.h", "on", {"humidity": 45, "min_humidity": 30, "max_humidity": 80}),
        ("t0.lvl", 10),
        "humidifier.set_humidity",
        {"humidity": 30},
    ),
    (
        ("valve.v", "open", {"current_position": 40, "supported_features": 15}),
        ("t0.lvl", 70),
        "valve.set_valve_position",
        {"position": 70},
    ),
    (
        ("water_heater.w", "eco", {"temperature": 50}),
        ("t0.sp", 55),
        "water_heater.set_temperature",
        {"temperature": 55},
    ),
    (
        ("water_heater.w", "eco", {"operation_list": ["eco", "performance"]}),
        ("t0.o1", 0),
        "water_heater.set_operation_mode",
        {"operation_mode": "performance"},
    ),
    (("vacuum.robot", "docked", {}), ("t0.go", None), "vacuum.start", {}),
    (("vacuum.robot", "cleaning", {}), ("t0.stop", None), "vacuum.pause", {}),
    (("vacuum.robot", "cleaning", {}), ("t0.dock", None), "vacuum.return_to_base", {}),
    (("timer.t", "idle", {}), ("t0.pp", None), "timer.start", {}),
    (("timer.t", "active", {}), ("t0.pp", None), "timer.pause", {}),
    (("timer.t", "active", {}), ("t0.cancel", None), "timer.cancel", {}),
    (
        ("climate.c", "heat", {"hvac_modes": ["off", "heat"]}),
        ("t0.o0", 0),
        "climate.set_hvac_mode",
        {"hvac_mode": "off"},
    ),
    (
        ("light.l", "on", {"supported_color_modes": ["color_temp", "hs"]}),
        ("t0.c0", 0),
        "light.turn_on",
        {"color_temp_kelvin": 2700},
    ),
    (("light.l", "on", {"supported_color_modes": ["hs"]}), ("t0.c1", 0), "light.turn_on", {"hs_color": [30, 100]}),
    (("lock.front", "locked", {}), ("t0.tap", 0), "lock.unlock", {}),
    (("lock.front", "locked", {"supported_features": 1}), ("t0.unlock", 0), "lock.unlock", {}),
    (("lock.front", "locked", {"supported_features": 1}), ("t0.open", 0), "lock.open", {}),
    # The keypad's number: 1, then the digits typed, negated by the mode key (1 0 0 4 2 is "0042").
    (
        ("alarm_control_panel.a", "disarmed", {"code_format": "number", "supported_features": 3}),
        ("t0.arm_away", -10042),
        "alarm_control_panel.alarm_arm_away",
        {"code": "0042"},
    ),
    (
        ("alarm_control_panel.a", "armed_away", {"supported_features": 3}),
        ("t0.disarm", 0),
        "alarm_control_panel.alarm_disarm",
        {},
    ),
]


@pytest.mark.parametrize(("entity", "emit", "service", "data"), CONTROL_TAPS)
async def test_each_control_calls_its_service(hass, mqtt_mock, panel_entry, entity, emit, service, data):
    entity_id, state, attrs = entity
    hass.states.async_set(entity_id, state, attrs)
    calls = async_mock_service(hass, *service.split("."))
    size = "2x2" if entity_id == "cover.shade" else "2x1"
    await panel_entry.runtime_data.async_show_spec({"tiles": [{"entity": entity_id, "size": size}]})
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": emit[0], "from": "", "value": emit[1]})
    await hass.async_block_till_done()
    assert len(calls) == 1
    assert calls[0].data == {"entity_id": [entity_id], **data}


async def test_an_alarm_code_reaches_the_alarm_and_nothing_that_is_kept(hass, mqtt_mock, panel_entry, caplog):
    """Not the event (the recorder writes it), the event entity, the log or the diagnostics download.  @req HA-74"""
    caplog.set_level("DEBUG")
    hass.states.async_set("alarm_control_panel.a", "armed_away", {"code_format": "number", "supported_features": 3})
    calls = async_mock_service(hass, "alarm_control_panel", "alarm_disarm")
    heard = async_capture_events(hass, "lumilang_emit")
    await panel_entry.runtime_data.async_show_spec({"tiles": [{"entity": "alarm_control_panel.a", "size": "2x1"}]})
    caplog.clear()
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "t0.disarm", "from": "t0s_disarm", "value": -1739462})
    await hass.async_block_till_done()
    assert str(calls[0].data["code"]) == "739462"
    assert heard[0].data["verb"] == "t0.disarm" and "value" not in heard[0].data
    ours = [r.getMessage() for r in caplog.records if "lumilang" in r.name]
    assert not [text for text in ours if "739462" in text]
    assert "739462" not in json.dumps([s.as_dict() for s in hass.states.async_all()], default=str)
    assert "739462" not in json.dumps(await async_get_config_entry_diagnostics(hass, panel_entry), default=str)


def test_a_code_is_found_however_the_action_names_it(hass):
    from homeassistant.helpers.template import Template

    from custom_components.lumilang.panel import sends_code

    assert sends_code([{"action": "script.gate", "data": {"pin": "{{ value }}"}}])
    assert sends_code(
        [{"if": [], "then": [{"action": "lock.unlock", "data": Template("{{ {'code': value} }}", hass)}]}]
    )
    assert not sends_code([{"action": "notify.phone", "data": {"message": "Error code {{ value }}"}}])


async def test_another_taps_value_stays_in_the_event(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.l", "on", {"supported_color_modes": ["color_temp", "hs"]})
    async_mock_service(hass, "light", "turn_on")
    heard = async_capture_events(hass, "lumilang_emit")
    await panel_entry.runtime_data.async_show_spec({"tiles": [{"entity": "light.l", "size": "2x1"}]})
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "t0.c0", "from": "", "value": 40})
    await hass.async_block_till_done()
    assert heard[0].data["value"] == 40


@pytest.mark.parametrize(
    ("state", "service"), [("closing", "stop_cover"), ("opening", "stop_cover"), ("closed", "open_cover")]
)
async def test_a_tap_on_a_moving_cover_stops_it(hass, mqtt_mock, panel_entry, state, service):
    """As HA's own toggle: a moving cover that can stop stops; a tap reversed it before."""
    hass.states.async_set("cover.blind", state, {"current_position": 30, "supported_features": 15})
    calls = async_mock_service(hass, "cover", service)
    await panel_entry.runtime_data.async_show_spec({"tiles": ["cover.blind"]})
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "t0.tap", "from": "", "value": 1})
    await hass.async_block_till_done()
    assert len(calls) == 1


async def test_a_cover_that_cannot_be_positioned_gets_no_bar(hass, mqtt_mock, panel_entry):
    """A garage door reports a position but takes only open and close: its bar's every drag failed."""
    hass.states.async_set("cover.garage", "closed", {"current_position": 0, "supported_features": 3})
    await panel_entry.runtime_data.async_show_spec({"tiles": [{"entity": "cover.garage", "size": "2x1"}]})
    assert set(panel_entry.runtime_data.screen["actions"]) == {"t0.tap"}


@pytest.mark.parametrize(
    ("entity", "state", "attrs", "want"),
    [
        ("humidifier.h", "on", {"humidity": 45}, "On · 45%"),
        ("fan.f", "on", {"percentage": 67, "percentage_step": 33.333}, "On · 67%"),
        ("humidifier.h", "off", {"humidity": 45}, "Off"),
        ("valve.v", "open", {"current_position": 40, "supported_features": 15}, "Open · 40%"),
    ],
)
async def test_a_level_bar_reads_its_level_out(hass, mqtt_mock, panel_entry, entity, state, attrs, want):
    """The bar alone drew the target; no text said it."""
    hass.states.async_set(entity, state, attrs)
    await panel_entry.runtime_data.async_show_spec({"tiles": [entity]})
    assert panel_entry.runtime_data._state["t0.txt"] == want


async def test_a_select_names_its_options_in_has_words(hass, mqtt_mock, panel_entry):
    """It showed the raw option ids ("ridiculous_speed")."""
    er.async_get(hass).async_get_or_create(
        "select", "maker", "s1", suggested_object_id="speed", translation_key="speed"
    )
    hass.states.async_set("select.speed", "ridiculous_speed", {"options": ["light_speed", "ridiculous_speed"]})
    words = {"light_speed": "Light speed", "ridiculous_speed": "Ridiculous speed"}
    names = {f"component.maker.entity.select.speed.state.{k}": v for k, v in words.items()}
    real = spec.async_get_translations

    async def translations(hass, language, category, integrations=None, *args):
        return names if category == "entity" else await real(hass, language, category, integrations, *args)

    with patch.object(spec, "async_get_translations", translations):
        await panel_entry.runtime_data.async_show_spec({"tiles": ["select.speed"]})
    assert panel_entry.runtime_data._state["t0.txt"] == "Ridiculous speed"
    doc = json.dumps(json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0]))
    assert "Light speed" in doc


async def test_an_on_off_light_gets_no_brightness_bar(hass, mqtt_mock, panel_entry):
    """Its bar drew, and every drag only switched it on."""
    hass.states.async_set("light.porch", "on", {"supported_color_modes": ["onoff"]})
    await panel_entry.runtime_data.async_show_spec({"tiles": [{"entity": "light.porch", "size": "2x1"}]})
    assert set(panel_entry.runtime_data.screen["actions"]) == {"t0.tap"}


@pytest.mark.parametrize(
    ("feature", "entity_id", "attrs", "size", "offered"),
    [
        ("brightness", "light.a", {"supported_color_modes": ["brightness"]}, "2x1", True),
        ("brightness", "light.a", {"supported_color_modes": ["onoff"]}, "2x1", False),
        ("brightness", "light.a", {"supported_color_modes": ["brightness"]}, "1x1", False),
        ("color", "light.a", {"supported_color_modes": ["brightness"]}, "2x1", False),
        ("color", "light.a", {"supported_color_modes": ["hs"]}, "2x1", True),
        ("history", "sensor.t", {"unit_of_measurement": "°C"}, "2x2", True),
        ("history", "sensor.t", {}, "2x1", False),
        ("history", "binary_sensor.door", {}, "2x2", False),
        ("robot", "lawn_mower.m", {}, "2x2", True),
        ("forecast", "weather.home", {}, "2x2", True),
        ("forecast", "sensor.t", {}, "2x2", False),
        ("status", "alarm_control_panel.a", {}, "2x2", True),
    ],
)
def test_the_optional_parts_table_says_what_a_tile_can_draw(feature, entity_id, attrs, size, offered):
    assert tiles.part_offered(feature, tiles.Entity(entity_id, "X", attributes=attrs), size) is offered


def test_every_feature_a_spec_may_name_is_a_part_or_always_drawn():
    """The editor ticks only OPTIONAL_PARTS; the rest of FEATURES are drawn whenever the entity supports them."""
    assert set(tiles.OPTIONAL_PARTS) <= set(spec.FEATURES)


async def test_a_valve_that_cannot_be_positioned_gets_no_bar(hass, mqtt_mock, panel_entry):
    hass.states.async_set("valve.main", "open", {"current_position": 100, "supported_features": 3})
    await panel_entry.runtime_data.async_show_spec({"tiles": ["valve.main"]})
    assert set(panel_entry.runtime_data.screen["actions"]) == {"t0.tap"}


async def test_a_water_heater_reads_its_mode_in_has_words(hass, mqtt_mock, panel_entry):
    """It was a read-only tile saying "eco"; now a thermostat, its mode as HA names it."""
    hass.states.async_set("water_heater.w", "eco", {"temperature": 50, "current_temperature": 48.5})
    await panel_entry.runtime_data.async_show_spec({"tiles": ["water_heater.w"]})
    assert panel_entry.runtime_data._state["t0.txt"] == "Eco · 48.5 °C"


async def test_the_play_key_draws_its_binding_not_an_info_glyph(hass, mqtt_mock, panel_entry):
    hass.states.async_set("media_player.tv", "paused", {"friendly_name": "TV"})
    await panel_entry.runtime_data.async_show_spec({"tiles": [{"entity": "media_player.tv", "size": "2x1"}]})
    doc = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    texts = json.dumps(doc["components"], ensure_ascii=False)
    assert '"text": "{pp}"' in texts and icons.glyph("info") not in texts


async def test_a_language_change_reaches_the_glass_at_once(hass, mqtt_mock, panel_entry):
    """It reached the glass only on the next page turn."""
    hass.states.async_set("switch.coffee", "on")
    await panel_entry.runtime_data.async_show_spec({"tiles": ["switch.coffee"]})
    await hass.config.async_update(language="de")
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
    await hass.async_block_till_done()
    assert panel_entry.runtime_data._state["t0.txt"] == "Ein"


async def test_a_locked_lock_is_asked_about_once(hass, mqtt_mock, panel_entry):  # @req HA-302
    """One question, Home Assistant's: the tile put a sheet of its own before it."""
    hass.states.async_set("lock.front", "locked")
    unlock = async_mock_service(hass, "lock", "unlock")
    panel = panel_entry.runtime_data
    await panel.async_show_spec({"tiles": ["lock.front"]})
    assert "t0s" not in {x["id"] for x in panel.screen["document"].get("layers", [])}
    asked = AsyncMock(return_value=False)
    with patch.object(type(panel.asks), "_async_ask", asked):
        fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "t0.tap", "from": "t0", "value": 0})
        await hass.async_block_till_done()
    assert asked.await_count == 1 and not unlock


async def test_a_lock_with_a_latch_chooses_before_it_moves(hass, mqtt_mock, panel_entry):
    hass.states.async_set("lock.front", "locked", {"supported_features": 1})
    lock, unlock = (async_mock_service(hass, "lock", s) for s in ("lock", "unlock"))
    await panel_entry.runtime_data.async_show_spec({"tiles": ["lock.front"]})
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "t0.tap", "from": "t0.sheet", "value": 1})
    await hass.async_block_till_done()
    assert (len(lock), len(unlock)) == (0, 0)  # the panel shows its confirm
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "t0.unlock", "from": "t0.sheet", "value": 0})
    await hass.async_block_till_done()
    assert (len(lock), len(unlock)) == (0, 1)


async def test_a_page_tile_shows_its_page(hass, mqtt_mock, panel_entry):
    spec = {"pages": [{"tiles": [{"tile": "page", "page": 2}]}, {"title": "B", "tiles": ["light.b"]}]}
    panel = panel_entry.runtime_data
    await panel.async_show_spec(spec)
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "t0.tap"})
    await hass.async_block_till_done()
    assert panel.screen["page"] == 1


async def test_a_panel_without_touch_turns_its_pages(hass, mqtt_mock, panel_entry):
    hass.config_entries.async_update_entry(
        panel_entry, options={**panel_entry.options, "display": {"w": 320, "h": 240, "dpi": 167, "touch": False}}
    )
    await hass.async_block_till_done()
    spec = {"pages": [{"title": "A", "tiles": ["light.a"]}, {"title": "B", "tiles": ["light.b"]}]}
    panel = panel_entry.runtime_data
    await panel.async_show_spec(spec)
    assert panel.screen["actions"] == {}
    docs = published(mqtt_mock, "dn/lumilang/doc")
    for page in (1, 0):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=11))
        await hass.async_block_till_done()
        assert panel.screen["page"] == page
        assert int(json.loads(published(mqtt_mock, "dn/lumilang/patch")[-1][0])["page"]) == page
    assert published(mqtt_mock, "dn/lumilang/doc") == docs  # the pages turn by the page key alone
    await panel.async_clear()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=30))
    await hass.async_block_till_done()
    assert panel.screen is None
