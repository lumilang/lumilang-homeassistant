"""Adding a panel puts its room on the glass: nothing typed."""

from __future__ import annotations

from datetime import timedelta
import json
import re

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.entity import EntityCategory
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.lumilang import display as displays
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.spec import area_entities, async_context, compile_spec, expand
from custom_components.lumilang.websocket import _device_entities, palette

from .conftest import ANNOUNCE, published
from .pages import shown
from .test_config_flow import info


def _entity(hass, source, domain, key, name, device=None, area=None, **kw) -> str:
    e = er.async_get(hass).async_get_or_create(
        domain, "demo", key, config_entry=source, device_id=device, suggested_object_id=key, **kw
    )
    if area:
        er.async_get(hass).async_update_entity(e.entity_id, area_id=area)
    hass.states.async_set(e.entity_id, "on" if domain == "light" else "21", {"friendly_name": name})
    return e.entity_id


def _kitchen(hass) -> tuple[str, dict[str, str]]:
    """Kitchen: 2 lights and a climate on a device there, a sensor placed by hand; noise around it."""
    areas = ar.async_get(hass)
    kitchen, hall = areas.async_create("Kitchen"), areas.async_create("Hall")
    source = MockConfigEntry(domain="demo")
    source.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=source.entry_id, identifiers={("demo", "hub")})
    dr.async_get(hass).async_update_device(dev.id, area_id=kitchen.id)
    ids = {
        "sensor": _entity(hass, source, "sensor", "kitchen_temp", "Temperature", area=kitchen.id),
        "climate": _entity(hass, source, "climate", "kitchen_ac", "Air", device=dev.id),
        "a": _entity(hass, source, "light", "kitchen_a", "Ceiling", device=dev.id),
        "b": _entity(hass, source, "light", "kitchen_b", "Bench", device=dev.id),  # by name, not id
    }
    _entity(hass, source, "sensor", "kitchen_rssi", "Signal", device=dev.id, entity_category=EntityCategory.DIAGNOSTIC)
    _entity(hass, source, "light", "kitchen_hidden", "Hidden", device=dev.id, hidden_by=er.RegistryEntryHider.USER)
    _entity(hass, source, "light", "hall_light", "Hall", device=dev.id, area=hall.id)
    _entity(hass, source, "update", "kitchen_fw", "Firmware", device=dev.id)
    # A thermostat with a setpoint (TARGET_TEMPERATURE): without one it is wired as a sensor (HA-5).
    hass.states.async_set(ids["climate"], "21", {"friendly_name": "Air", "supported_features": 1})
    return kitchen.id, ids


def _entities_shown(screen: dict) -> list[str]:
    """The entity each tile t0, t1, ... is bound to."""
    out = []
    for i in range(len(screen["bindings"])):
        mine = json.dumps({k: v for k, v in screen["bindings"].items() if k.startswith(f"t{i}.")})
        if not (m := re.search(r"\b(?:light|climate|sensor)\.[a-z0-9_]+", mine)):
            break
        out.append(m.group(0))
    return out


async def test_adding_a_panel_shows_its_room(hass, mqtt_mock):
    kitchen, ids = _kitchen(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_MQTT}, data=info(ANNOUNCE)
    )
    assert result["step_id"] == "confirm"
    # "Kitchen panel": the room is already filled in, so the user only presses Submit.
    suggested = {k.schema: k.description["suggested_value"] for k in result["data_schema"].schema}
    assert suggested == {"area": kitchen, "name": "Kitchen panel"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], suggested)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    entry = hass.config_entries.async_entries(DOMAIN)[0]
    panel = entry.runtime_data
    assert dr.async_get(hass).async_get(panel.device_id).area_id == kitchen
    assert "area" not in entry.data  # applied once; the device's area rules from here on
    assert hass.states.get("binary_sensor.kitchen_panel_online")  # not kitchen_kitchen_panel_online
    assert panel.screen["spec"] == {"area": "this"}
    # The 3.5" shows three rows: the lights, the air conditioner's one-row tile and the sensor, on one page.
    assert _entities_shown(panel.screen) == [ids["b"], ids["a"], ids["climate"], ids["sensor"]]
    assert panel.screen["pages"] == 1
    first = json.dumps(shown(panel.screen, panel.display, 0))
    assert all(f'"id": "t{n}"' in first for n in range(4))
    assert panel.screen["document"]["id"] == "ha_kitchen"
    sent = [p for p, _ in published(mqtt_mock, "dn/lumilang/doc")]
    assert json.loads(sent[-1])["id"] == "ha_kitchen"


async def test_moving_the_panel_shows_the_new_room(hass, mqtt_mock, panel_entry):
    kitchen, ids = _kitchen(hass)
    panel = panel_entry.runtime_data
    await panel.async_show_spec({"area": "this"})
    assert "Pick a room" in _texts(panel.screen["document"])
    dr.async_get(hass).async_update_device(panel.device_id, area_id=kitchen)
    await hass.async_block_till_done()
    assert _entities_shown(panel.screen) == [ids["b"], ids["a"], ids["climate"], ids["sensor"]]


def _texts(doc: dict) -> str:
    return json.dumps(doc["root"], ensure_ascii=False)


async def test_an_empty_room_and_no_room_say_so(hass):
    ar.async_get(hass).async_create("Attic")
    attic = ar.async_get(hass).async_get_area_by_name("Attic").id
    for spec, text in (({"area": attic}, "Attic has no devices yet."), ({"area": "this"}, "Pick a room")):
        full = expand(hass, spec, None)
        screen = compile_spec(full, displays.DEFAULT, await async_context(hass, full))
        assert text in _texts(screen["document"])
        assert "under Displays" in _texts(screen["document"])  # the next step, not a dead end (display-fleet #1237)
        assert screen["bindings"] == {}


async def test_a_big_room_pages_by_what_each_glass_shows(hass):
    areas = ar.async_get(hass)
    big = areas.async_create("Living room")
    source = MockConfigEntry(domain="demo")
    source.add_to_hass(hass)
    for i in range(20):
        _entity(hass, source, "light", f"living_{i:02}", f"Lamp {i:02}", area=big.id)
    full = expand(hass, {"area": big.id}, None)
    assert len(full["tiles"]) == 20
    ctx = await async_context(hass, full)
    # The 2.4" holds two tiles at a time (one column, two rows); the 7" holds all twenty (four by six).
    small = compile_spec(full, displays.BOARDS["esp32_2432s024"], ctx)
    assert small["pages"] == 10
    assert compile_spec(full, displays.BOARDS["esp32_8048s070c"], ctx)["pages"] == 1


async def test_options_can_go_back_to_the_room(hass, mqtt_mock, panel_entry):
    await panel_entry.runtime_data.async_show_spec({"tiles": []})
    result = await hass.config_entries.options.async_init(panel_entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "screen"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"template": "room"})
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["data"]["template"] == "room"
    assert panel_entry.runtime_data.screen["spec"] == {"area": "this"}


async def test_the_room_texts_follow_ha_language(hass, mqtt_mock, panel_entry):
    """The panel's own texts come from the integration's translations in HA's language."""
    hass.config.language = "de"
    ar.async_get(hass).async_create("Dachboden")
    attic = ar.async_get(hass).async_get_area_by_name("Dachboden").id
    panel = panel_entry.runtime_data
    await panel.async_show_spec({"area": attic})
    assert "Dachboden hat noch keine Geräte." in _texts(panel.screen["document"])
    await panel.async_show_spec({"area": "this"})
    assert "Wähle auf der Geräteseite in Home Assistant einen Raum" in _texts(panel.screen["document"])


async def test_a_panels_own_entities_are_never_tile_candidates(hass):
    """LumiLang's entities, and any on a panel's device, are on no room screen, palette or wire of a device."""
    kitchen, ids = _kitchen(hass)
    ours = MockConfigEntry(domain=DOMAIN)
    ours.add_to_hass(hass)
    devices = dr.async_get(hass)
    panel = devices.async_get_or_create(config_entry_id=ours.entry_id, identifiers={(DOMAIN, "kitchen-panel")})
    devices.async_update_device(panel.id, area_id=kitchen)
    revert = er.async_get(hass).async_get_or_create(
        "button", DOMAIN, "kp_revert", config_entry=ours, device_id=panel.id, suggested_object_id="kp_revert"
    )
    hass.states.async_set(revert.entity_id, "unknown", {"friendly_name": "Kitchen panel Revert last AI change"})
    source = hass.config_entries.async_entries("demo")[0]
    screen = _entity(hass, source, "sensor", "kp_screen", "Kitchen panel Screen", device=panel.id)
    near = {revert.entity_id, screen}
    assert near.isdisjoint(area_entities(hass, kitchen))
    assert near.isdisjoint(e["entity_id"] for e in palette(hass))
    assert _device_entities(hass, panel.id) == []
    assert set(ids.values()) <= set(area_entities(hass, kitchen))


async def test_a_device_moved_into_the_room_joins_its_screen(hass, mqtt_mock, panel_entry):
    kitchen, _ids = _kitchen(hass)
    panel = panel_entry.runtime_data
    await panel.async_show_spec({"area": "this"})
    dr.async_get(hass).async_update_device(panel.device_id, area_id=kitchen)
    await hass.async_block_till_done()
    source = MockConfigEntry(domain="demo")
    source.add_to_hass(hass)
    ac = dr.async_get(hass).async_get_or_create(config_entry_id=source.entry_id, identifiers={("demo", "ac")})
    fan = _entity(hass, source, "fan", "ac_fan", "AC", device=ac.id)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))  # the new entity's own rebuild, first
    await hass.async_block_till_done()
    assert fan not in json.dumps(panel.screen["bindings"])
    dr.async_get(hass).async_update_device(ac.id, area_id=kitchen)  # no entity changes: only the device moves
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))  # the recompile's debounce
    await hass.async_block_till_done()
    assert fan in json.dumps(panel.screen["bindings"])


async def test_a_device_renamed_rebuilds_the_screen_that_shows_it(hass, mqtt_mock, panel_entry):
    _kitchen_id, ids = _kitchen(hass)
    panel = panel_entry.runtime_data
    await panel.async_show_spec({"tiles": [ids["a"]]})
    sent = len(published(mqtt_mock, "dn/lumilang/doc"))
    device_id = er.async_get(hass).async_get(ids["a"]).device_id
    hass.states.async_set(ids["a"], "on", {"friendly_name": "Big lamp"})  # HA's own rename of the entity's name
    dr.async_get(hass).async_update_device(device_id, name_by_user="Big lamp")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
    await hass.async_block_till_done()
    assert "Big lamp" in _texts(panel.screen["document"])
    assert len(published(mqtt_mock, "dn/lumilang/doc")) > sent


async def test_the_panel_is_called_what_the_user_named_its_device(hass, mqtt_mock, panel_entry):
    """Repairs, errors and dialogs use the entry's title: it follows the name given on the device page."""
    panel = panel_entry.runtime_data
    dr.async_get(hass).async_update_device(panel.device_id, name_by_user="Hall panel")
    await hass.async_block_till_done()
    assert panel_entry.title == "Hall panel"
