"""Restart, Identify and Page on each panel's device: what they send, and what they say when it does not work."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import json

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.lumilang import control, identify
from custom_components.lumilang.const import (
    CONF_ANNOUNCE,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    TRANSPORT_VIRTUAL,
)

from .conftest import ANNOUNCE, fire, published

RESTART = "button.kitchen_panel_restart"
IDENTIFY = "button.kitchen_panel_identify"
PAGE = "select.kitchen_panel_page"
PAGES = {"pages": [{"title": "Lights", "tiles": ["light.a"]}, {"tiles": ["light.b"]}, {"title": "Lights", "tiles": []}]}


async def _press(hass, entity_id: str) -> None:
    await hass.services.async_call("button", "press", {"entity_id": entity_id}, blocking=True)


async def _restart_answered(hass, mqtt_mock, *lines: str) -> asyncio.Task:
    """Press Restart; the panel answers the tagged line with `lines` (`{tag}` filled)."""
    press = hass.async_create_task(_press(hass, RESTART))
    for _ in range(20):
        await asyncio.sleep(0)
        if sent := published(mqtt_mock, "dn/ctrl"):
            break
    (line, retain), *_ = sent
    tag, verb, board = line.split(" ")
    assert tag.startswith("#") and verb == "RESTART" and board == "disp-b2" and retain is False
    for reply in lines:
        fire(hass, "up/ctrl", reply.format(tag=tag[1:]))
    return press


async def test_restart_sends_the_firmwares_verb_naming_the_board(hass, mqtt_mock, panel_entry):
    press = await _restart_answered(
        hass, mqtt_mock, "@@BEGIN {tag}", "@@OK RESTART disp-b2", '@@RESTART {{"id":"disp-b2","in_ms":1500}}'
    )
    await press  # no error


async def test_a_refused_restart_says_the_panels_reason(hass, mqtt_mock, panel_entry):
    why = "this image (1.2.0) has not confirmed itself, so a restart is a rollback"
    press = await _restart_answered(hass, mqtt_mock, "@@ERR unrelated line", "@@BEGIN {tag}", f"@@ERR {why}")
    with pytest.raises(HomeAssistantError) as err:
        await press
    assert err.value.translation_key == "control_refused"
    assert err.value.translation_placeholders["why"] == why  # not the line outside its bracket


async def test_a_restart_nobody_answers_is_an_error_not_silence(hass, mqtt_mock, panel_entry, monkeypatch):
    monkeypatch.setattr(control, "ANSWER_WITHIN", 0.05)
    with pytest.raises(HomeAssistantError) as err:
        await _press(hass, RESTART)
    assert err.value.translation_key == "control_no_answer"
    assert published(mqtt_mock, "dn/ctrl")


async def test_an_offline_panel_is_told_nothing(hass, mqtt_mock, panel_entry):
    fire(hass, "up/status", "offline", retain=True)
    await hass.async_block_till_done()
    for button in (RESTART, IDENTIFY):
        with pytest.raises(HomeAssistantError) as err:
            await _press(hass, button)
        assert err.value.translation_key == "panel_offline"
    assert published(mqtt_mock, "dn/ctrl") == [] and published(mqtt_mock, "dn/lumilang/doc") == []


async def test_a_browser_panel_has_no_restart(hass, mqtt_mock):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="virt-1",
        title="Kitchen panel",
        data={CONF_PANEL_ID: "virt-1", CONF_TRANSPORT: TRANSPORT_VIRTUAL, CONF_ANNOUNCE: {**ANNOUNCE, "id": "virt-1"}},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(RESTART) is None
    assert hass.states.get(IDENTIFY) is not None


def _identify_states(mqtt_mock) -> list[int]:
    return [
        json.loads(p)[identify.LAYER]
        for p, _ in published(mqtt_mock, "dn/lumilang/patch")
        if identify.LAYER in json.loads(p)
    ]


async def _after(hass, seconds: float) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def _at(hass, freezer, moment) -> None:
    freezer.move_to(moment)
    async_fire_time_changed(hass, moment)
    await hass.async_block_till_done()


async def test_identify_flashes_the_glass_then_puts_the_screen_back(hass, mqtt_mock, panel_entry, freezer):
    panel = panel_entry.runtime_data
    hass.states.async_set("light.a", "on")
    await panel.async_show_spec({"tiles": ["light.a"]})
    screen = panel.screen
    start = dt_util.utcnow()  # the clock stands still: each step moves it to one flash, however slow the runner
    freezer.move_to(start)
    await _press(hass, IDENTIFY)
    doc = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    (lay,) = [lay for lay in doc["layers"] if lay["id"] == identify.LAYER]
    assert lay["anchor"] == "fill"
    texts = [c.get("text") for c in lay["root"]["children"][0]["children"]]
    assert "Kitchen panel" in texts and "Tap to close" in texts
    for at, _shown in identify.FLASHES:
        await _at(hass, freezer, start + timedelta(seconds=at))
    assert _identify_states(mqtt_mock) == [1, 0, 1, 0, 1, 0, 1]  # up, then three flashes
    await _at(hass, freezer, start + timedelta(seconds=identify.HOLD + 1))
    assert _identify_states(mqtt_mock)[-1] == 0
    assert panel.screen is screen  # the screen underneath was never replaced


async def test_a_tap_ends_identify_and_a_panel_with_no_screen_gets_its_placeholder(hass, mqtt_mock, panel_entry):
    await _press(hass, IDENTIFY)
    assert json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0]) == {identify.LAYER: 1}
    fire(hass, "up/lumilang/emit", {"doc": "df_alert", "v": identify.VERB})
    await hass.async_block_till_done()
    assert published(mqtt_mock, "dn/lumilang/doc")[-1] == ("", True)  # cleared: its own placeholder again


async def test_identify_on_e_paper_holds_without_flashing(hass, mqtt_mock, entry):
    paper = {**ANNOUNCE, "display": {**ANNOUNCE["display"], "color": "bw"}}
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_ANNOUNCE: paper})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    panel = entry.runtime_data
    assert panel.display.paper
    hass.states.async_set("light.a", "on")
    await panel.async_show_spec({"tiles": ["light.a"]})
    await _press(hass, IDENTIFY)
    await _after(hass, identify.HOLD + 1)
    assert _identify_states(mqtt_mock) == [1]  # still up: e-paper holds it longer, and never flashes
    await _after(hass, identify.HOLD_PAPER + 1)
    assert _identify_states(mqtt_mock) == [1, 0]


async def test_the_page_select_names_the_specs_pages_and_turns_them(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    assert hass.states.get(PAGE).state == "unavailable"  # nothing of HA's on the glass
    await panel.async_show_spec(PAGES)
    await hass.async_block_till_done()
    state = hass.states.get(PAGE)
    assert state.attributes["options"] == ["Lights", "Page 2", "Lights (3)"]
    assert state.state == "Lights"
    await hass.services.async_call("select", "select_option", {"entity_id": PAGE, "option": "Page 2"}, blocking=True)
    await hass.async_block_till_done()
    assert panel.current_page == 1 and hass.states.get(PAGE).state == "Page 2"
    fire(hass, "up/lumilang/emit", {"doc": "ha_lights", "v": "page.show", "from": "page", "value": 2})
    await hass.async_block_till_done()
    assert hass.states.get(PAGE).state == "Lights (3)"  # the panel's own turn shows too


async def test_the_page_select_is_unavailable_for_a_document(hass, mqtt_mock, panel_entry):
    await panel_entry.runtime_data.async_show({"lumilang": 1, "id": "d", "root": {"type": "label", "text": "x"}})
    await hass.async_block_till_done()
    assert hass.states.get(PAGE).state == "unavailable"


async def test_a_reply_that_comes_at_once_is_heard(hass, mqtt_mock, entry, monkeypatch):
    """C7: HA's MQTT client reaches the broker with a new subscription a moment late; a reply made in that moment
    reaches only a subscription that was there before the command."""
    from custom_components.lumilang.transport import WsTransport

    real = WsTransport.async_subscribe

    async def late(self, topic, cb):
        live_at = hass.loop.time() + 0.3
        return await real(self, topic, lambda t, p, r: hass.loop.time() >= live_at and cb(t, p, r))

    monkeypatch.setattr(WsTransport, "async_subscribe", late)
    monkeypatch.setattr(control, "ANSWER_WITHIN", 1.0)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await asyncio.sleep(0.35)  # the subscriptions made at setup are at the broker now
    press = await _restart_answered(hass, mqtt_mock, "@@BEGIN {tag}", "@@OK RESTART disp-b2", "@@DONE {tag}")
    await press  # answered, not "did not answer within 8 s"


async def test_the_device_page_and_configure_point_into_displays(hass, mqtt_mock, panel_entry):  # @req HA-153
    [device] = dr.async_entries_for_config_entry(dr.async_get(hass), panel_entry.entry_id)
    assert device.configuration_url == "homeassistant://lumilang/panels/disp-b2"
    menu = await hass.config_entries.options.async_init(panel_entry.entry_id)
    assert menu["description_placeholders"] == {
        "device": f"/config/devices/device/{device.id}",
        "panel": "/lumilang/panels/disp-b2",
        "settings": "/lumilang/settings",
    }
