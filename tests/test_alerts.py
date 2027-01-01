"""lumilang.alert: a layer over the screen that survives a rebuild (#32) and a restart (#27), a reply event and
an ended event, a timeout, fleet targets, a camera picture, a flash, a notify entity; the blueprint validates."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA, async_validate_config_item
from homeassistant.components.blueprint import models
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import area_registry as ar, device_registry as dr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml_dict
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.lumilang import alerts, camera_feed, control, display as displays, wake
from custom_components.lumilang.alerts import EVENT_ENDED, FLASH, FLASH_CLASS, LAYER, PICTURE, layer
from custom_components.lumilang.const import (
    CONF_ANNOUNCE,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    EVENT_EMIT,
    TRANSPORT_HA,
)
from custom_components.lumilang.lumilang import check_document
from custom_components.lumilang.values import check, cmp, pick

from .conftest import ANNOUNCE, fire, published

DOC = {"lumilang": 1, "id": "d", "root": {"type": "label", "text": "{msg}"}}
OTHER = {"lumilang": 1, "id": "e", "root": {"type": "label", "text": "{msg}"}}
BLUEPRINTS = Path(__file__).parent.parent / "blueprints" / "automation" / "lumilang"
DOOR = {"title": "Someone is at the door", "text": "Front door, 18:02", "icon": "mdi:bell", "timeout": 60}


async def _alert(hass, panel, **data) -> None:
    await hass.services.async_call(DOMAIN, "alert", {"device_id": panel.device_id, **data}, blocking=True)


def _doc(mqtt_mock, panel: str = "disp-b2") -> dict:
    return json.loads(published(mqtt_mock, "dn/lumilang/doc", panel)[-1][0])


def _state(mqtt_mock, panel: str = "disp-b2") -> dict:
    return json.loads(published(mqtt_mock, "dn/lumilang/state", panel)[-1][0])


def _sheet(lay: dict) -> dict:
    """The sheet inside the flash's ring."""
    return lay["root"]["children"][0]


def _buttons(lay: dict) -> list[dict]:
    return _sheet(lay)["children"][-1]["children"]


async def _later(hass, seconds: float) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


@pytest.fixture
async def panel(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    await panel.async_show(DOC, state={"msg": "hi"})
    return panel


@pytest.fixture
def ended(hass):
    return async_capture_events(hass, EVENT_ENDED)


def _labels(node: dict) -> list[dict]:
    found = [node] if node.get("type") == "label" else []
    for child in node.get("children") or []:
        found += _labels(child)
    return found


async def test_alert_is_a_layer_over_the_screen(hass, mqtt_mock, panel):
    await _alert(hass, panel, title="Door", text="Front", icon="mdi:bell", buttons=["Open", "Not now"])
    doc = _doc(mqtt_mock)
    assert doc["root"] == DOC["root"] and doc["id"] == "d"
    (lay,) = doc["layers"]
    assert lay["hidden"] == check(LAYER, "==", 0) and lay["dismiss"] == "button"
    assert [b["on"]["tap"]["emit"] for b in _buttons(lay)] == ["alert.open", "alert.not_now"]
    assert _state(mqtt_mock) == {"msg": "hi", LAYER: 1}
    assert panel.screen["document"] == DOC  # what HA re-shows after a restart has no alert


@pytest.mark.parametrize(("n", "reason"), [(0, "ok"), (1, "button2")])
async def test_a_button_fires_the_emit_and_the_ended_event(hass, mqtt_mock, panel, ended, n, reason):
    emits = async_capture_events(hass, EVENT_EMIT)
    await _alert(hass, panel, title="Door", buttons=[{"title": "Open", "action": "door.open"}, "Ignore"])
    verb = ["alert.door_open", "alert.ignore"][n]
    fire(hass, "up/lumilang/emit", {"v": verb, "doc": "d", "from": LAYER, "value": 0})
    await hass.async_block_till_done()
    assert [e.data["verb"] for e in emits] == [verb]
    assert [e.data for e in ended] == [
        {
            "device_id": panel.device_id,
            "panel_id": "disp-b2",
            "title": "Door",
            "reason": reason,
            "action": verb.removeprefix("alert."),
        }
    ]
    assert _state(mqtt_mock) == {"msg": "hi", LAYER: 0}
    assert panel.screen["document"] == DOC


async def test_without_buttons_ok_and_a_tap_outside_dismiss(hass, mqtt_mock, panel, ended):
    await _alert(hass, panel, title="Washer done")
    lay = _doc(mqtt_mock)["layers"][0]
    assert lay["dismiss"] == "tap-outside" and lay["on"]["dismiss"]["emit"] == "alert.dismissed"
    (ok,) = _buttons(lay)
    assert ok["text"] == "OK" and ok["on"]["tap"]["emit"] == "alert.dismissed"
    fire(hass, "up/lumilang/emit", {"v": "alert.dismissed", "doc": "d"})
    await hass.async_block_till_done()
    assert [e.data["reason"] for e in ended] == ["ok"]


async def test_a_tap_on_the_picture_closes_an_alert_that_asks_nothing(hass, mqtt_mock, panel, ended):  # @req HA-170
    """As a tap on a camera's full-screen picture does. One with buttons of its own waits for its answer."""
    hide = {"set": {LAYER: 0}, "emit": "alert.dismissed"}
    with patch.object(camera_feed, "async_bind", return_value=("http://ha.local/x", lambda: None)):
        await _alert(hass, panel, title="Door", camera="camera.door")
        kids = _doc(mqtt_mock)["layers"][0]["root"]["children"][0]["children"]
        shown = next(k for k in kids if k.get("id") == f"{LAYER}_pic")
        assert shown["on"] == {"tap": hide} and shown["children"][0]["type"] == "image"
        fire(hass, "up/lumilang/emit", {"v": "alert.dismissed", "doc": "d", "from": "df_alert_pic"})
        await hass.async_block_till_done()
        assert [e.data["reason"] for e in ended] == ["ok"]
        await _alert(hass, panel, title="Door", camera="camera.door", buttons=["Open", "Ignore"])
    kids = _doc(mqtt_mock)["layers"][0]["root"]["children"][0]["children"]
    assert any(k["type"] == "image" for k in kids) and not any("on" in k for k in kids)


async def test_timeout_hides_it_and_says_so(hass, mqtt_mock, panel, ended):
    await _alert(hass, panel, title="Door", timeout=5)
    await _later(hass, 6)
    assert _state(mqtt_mock)[LAYER] == 0
    assert [e.data["reason"] for e in ended] == ["timeout"]


async def test_a_screen_rebuilt_meanwhile_keeps_the_alert_and_its_button(hass, mqtt_mock, panel, ended):
    """#32: a room change, a design saved or an AI change rebuilds the screen; the alert stays up and answers."""
    emits = async_capture_events(hass, EVENT_EMIT)
    await _alert(hass, panel, title="Door", buttons=["Open"], timeout=30)
    await panel.async_show(OTHER, state={"msg": "new"})
    doc = _doc(mqtt_mock)
    assert doc["id"] == "e" and [la["id"] for la in doc["layers"]] == [LAYER]
    assert _state(mqtt_mock) == {"msg": "new", LAYER: 1}
    assert panel.screen["document"] == OTHER
    fire(hass, "up/lumilang/emit", {"v": "alert.open", "doc": "e"})
    await hass.async_block_till_done()
    assert [e.data["verb"] for e in emits] == ["alert.open"]  # declared by the new screen's document
    assert [e.data["reason"] for e in ended] == ["ok"]
    assert _state(mqtt_mock) == {"msg": "new", LAYER: 0}


async def test_a_spec_recompiled_meanwhile_keeps_the_alert(hass, mqtt_mock, panel):
    hass.states.async_set("light.kitchen", "on")
    await panel.async_show_spec({"title": "Kitchen", "tiles": ["light.kitchen"]})
    await _alert(hass, panel, title="Door", timeout=30)
    await panel._recompile_now()
    await panel.async_show_spec({"title": "Hall", "tiles": ["light.kitchen"]})
    assert LAYER in [la["id"] for la in _doc(mqtt_mock)["layers"]] and _state(mqtt_mock)[LAYER] == 1


async def test_a_hidden_layer_left_on_the_glass_stays_hidden(hass, mqtt_mock, panel):
    """The same document again after the alert went (no resend): its layer is still on the glass, so its key is 0."""
    await _alert(hass, panel, title="Door", timeout=5)
    await _later(hass, 6)
    sent = len(published(mqtt_mock, "dn/lumilang/doc"))
    await panel.async_show(DOC, state={"msg": "again"}, republish=False)
    assert len(published(mqtt_mock, "dn/lumilang/doc")) == sent
    assert _state(mqtt_mock) == {"msg": "again", LAYER: 0}
    await panel.async_show(OTHER, state={"msg": "x"})
    assert "layers" not in _doc(mqtt_mock) and _state(mqtt_mock) == {"msg": "x"}


async def test_a_second_alert_replaces_the_first(hass, mqtt_mock, panel, ended):
    await _alert(hass, panel, title="One")
    await _alert(hass, panel, title="Two")
    (lay,) = _doc(mqtt_mock)["layers"]
    assert _sheet(lay)["children"][0]["text"] == "Two"
    assert [(e.data["title"], e.data["reason"]) for e in ended] == [("One", "replaced")]


@pytest.mark.parametrize("answer", ["tap", "timeout"])
async def test_on_no_screen_it_shows_and_the_placeholder_returns(hass, mqtt_mock, panel, answer):
    await panel.async_clear()
    await _alert(hass, panel, title="Door", buttons=["Open"], timeout=5)
    doc = _doc(mqtt_mock)
    assert doc["id"] == LAYER and doc["layers"][0]["id"] == LAYER and _state(mqtt_mock) == {LAYER: 1}
    if answer == "tap":
        fire(hass, "up/lumilang/emit", {"v": "alert.open", "doc": LAYER})
    else:
        await _later(hass, 6)
    await hass.async_block_till_done()
    assert published(mqtt_mock, "dn/lumilang/doc")[-1] == ("", True)  # retained empty: the placeholder
    assert published(mqtt_mock, "dn/lumilang/state")[-1] == ("", True)
    assert panel.screen is None


async def test_a_screen_shown_over_a_bare_alert_carries_it(hass, mqtt_mock, panel):
    await panel.async_clear()
    await _alert(hass, panel, title="Door", timeout=5)
    await panel.async_show(DOC, state={"msg": "new"})
    assert _doc(mqtt_mock)["root"] == DOC["root"] and _state(mqtt_mock) == {"msg": "new", LAYER: 1}
    await _later(hass, 6)
    assert _state(mqtt_mock) == {"msg": "new", LAYER: 0} and panel.screen["document"] == DOC


async def test_clearing_the_screen_keeps_the_alert_on_a_bare_document(hass, mqtt_mock, panel):
    await _alert(hass, panel, title="Door", timeout=5)
    await panel.async_clear()
    assert _doc(mqtt_mock)["id"] == LAYER and _state(mqtt_mock) == {LAYER: 1}


async def test_refused_without_room_for_a_layer(hass, mqtt_mock, panel):
    full = {**DOC, "layers": [{"id": f"l{n}", "dismiss": "none", "root": {"type": "box"}} for n in range(4)]}
    await panel.async_show(full)
    with pytest.raises(ServiceValidationError, match="4 layers"):
        await _alert(hass, panel, title="Door")


async def test_a_new_screen_without_room_ends_the_alert(hass, mqtt_mock, panel, ended, caplog):
    await _alert(hass, panel, title="Door", timeout=30)
    full = {**DOC, "layers": [{"id": f"l{n}", "dismiss": "none", "root": {"type": "box"}} for n in range(4)]}
    await panel.async_show(full)
    await hass.async_block_till_done()
    assert [la["id"] for la in _doc(mqtt_mock)["layers"]] == ["l0", "l1", "l2", "l3"]
    assert [e.data["reason"] for e in ended] == ["replaced"]
    assert "no room for the alert" in caplog.text
    assert panel.alert_kept is None


async def test_unload_cancels_the_timeout(hass, mqtt_mock, panel, panel_entry):
    await _alert(hass, panel, title="Door", timeout=5)
    assert await hass.config_entries.async_unload(panel_entry.entry_id)
    count = len(published(mqtt_mock, "dn/lumilang/state"))
    await _later(hass, 6)
    assert len(published(mqtt_mock, "dn/lumilang/state")) == count


@pytest.mark.parametrize("bare", [False, True])
async def test_a_restart_puts_it_back_for_the_rest_of_its_timeout(
    hass, mqtt_mock, panel, panel_entry, ended, monkeypatch, bare
):
    """#27: the alert is kept over a restart and goes up again until its timeout, then away."""
    now = [1000.0]
    monkeypatch.setattr(alerts, "_now", lambda: now[0])
    if bare:
        await panel.async_clear()
    await _alert(hass, panel, title="Door", buttons=["Open"], timeout=20)
    now[0] += 5
    assert await hass.config_entries.async_reload(panel_entry.entry_id)
    await hass.async_block_till_done()
    panel = panel_entry.runtime_data
    assert panel.overlay is not None and _state(mqtt_mock)[LAYER] == 1
    assert LAYER in [la["id"] for la in _doc(mqtt_mock)["layers"]]
    await _later(hass, 14)
    assert ended == []
    await _later(hass, 16)
    assert [e.data["reason"] for e in ended] == ["timeout"]
    if bare:
        assert published(mqtt_mock, "dn/lumilang/doc")[-1] == ("", True)
    else:
        assert _state(mqtt_mock) == {"msg": "hi", LAYER: 0}


@pytest.mark.parametrize("bare", [False, True])
async def test_after_a_restart_past_its_timeout_it_is_taken_off(
    hass, mqtt_mock, panel, panel_entry, ended, monkeypatch, bare
):
    """#27: an alert on a blank panel whose timeout passed while HA was down no longer stays until tapped."""
    now = [1000.0]
    monkeypatch.setattr(alerts, "_now", lambda: now[0])
    if bare:
        await panel.async_clear()
    await _alert(hass, panel, title="Door", timeout=20)
    assert await hass.config_entries.async_unload(panel_entry.entry_id)
    now[0] += 60
    assert await hass.config_entries.async_setup(panel_entry.entry_id)
    await hass.async_block_till_done()
    assert [e.data["reason"] for e in ended] == ["timeout"]
    assert panel_entry.runtime_data.overlay is None and panel_entry.runtime_data.alert_kept is None
    if bare:
        assert published(mqtt_mock, "dn/lumilang/doc")[-1] == ("", True)
    else:
        assert _state(mqtt_mock) == {"msg": "hi", LAYER: 0}  # the layer still in the retained document stays down


# --- the fleet ---------------------------------------------------------------------------------------------------


@pytest.fixture
async def second(hass, mqtt_mock, panel):
    announce = {**ANNOUNCE, "id": "disp-c3", "name": "Hall panel"}
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="disp-c3",
        title="Hall panel",
        data={CONF_PANEL_ID: "disp-c3", CONF_TRANSPORT: TRANSPORT_HA, CONF_ANNOUNCE: announce},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data


async def test_all_panels(hass, mqtt_mock, panel, second):
    await hass.services.async_call(DOMAIN, "alert", {"device_id": "all", "title": "Fire"}, blocking=True)
    assert _state(mqtt_mock)[LAYER] == 1 and _state(mqtt_mock, "disp-c3")[LAYER] == 1


async def test_an_area_and_a_notify_entity(hass, mqtt_mock, panel, second):
    hall = ar.async_get(hass).async_create("Hall")
    dr.async_get(hass).async_update_device(second.device_id, area_id=hall.id)
    await hass.services.async_call(DOMAIN, "alert", {"area_id": hall.id, "title": "Door"}, blocking=True)
    assert _state(mqtt_mock, "disp-c3")[LAYER] == 1
    assert LAYER not in _state(mqtt_mock)
    await hass.services.async_call(
        DOMAIN, "alert", {"entity_id": "notify.kitchen_panel_alert", "title": "Tea"}, blocking=True
    )
    assert _state(mqtt_mock)[LAYER] == 1


async def test_a_target_without_panels_is_refused(hass, mqtt_mock, panel):
    empty = ar.async_get(hass).async_create("Attic")
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "alert", {"area_id": empty.id, "title": "Door"}, blocking=True)
    assert err.value.translation_key == "no_panel_in_target"
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "alert", {"device_id": ["nope"], "title": "Door"}, blocking=True)
    assert err.value.translation_key == "unknown_panel"


async def test_one_panel_that_cannot_take_it_does_not_stop_the_others(hass, mqtt_mock, panel, second):
    full = {**DOC, "layers": [{"id": f"l{n}", "dismiss": "none", "root": {"type": "box"}} for n in range(4)]}
    await panel.async_show(full)
    with pytest.raises(ServiceValidationError, match="Kitchen panel"):
        await hass.services.async_call(DOMAIN, "alert", {"device_id": "all", "title": "Fire"}, blocking=True)
    assert _state(mqtt_mock, "disp-c3")[LAYER] == 1


async def test_notify_send_message(hass, mqtt_mock, panel):
    data = {"entity_id": "notify.kitchen_panel_alert", "title": "Laundry", "message": "The washer is done"}
    await hass.services.async_call("notify", "send_message", data, blocking=True)
    sheet = _sheet(_doc(mqtt_mock)["layers"][0])
    assert [k["text"] for k in sheet["children"][:2]] == ["Laundry", "The washer is done"]
    await hass.services.async_call(
        "notify", "send_message", {"entity_id": "notify.kitchen_panel_alert", "message": "Bye"}, blocking=True
    )
    assert _sheet(_doc(mqtt_mock)["layers"][0])["children"][0]["text"] == "Bye"


# --- picture, flash and the glass ------------------------------------------------------------------------------------


async def test_a_camera_picture(hass, mqtt_mock, panel, hass_client_no_auth):
    await hass.config.async_update(internal_url="https://ha.local:8123")
    await _alert(hass, panel, title="Door", camera="camera.door")
    lay = _doc(mqtt_mock)["layers"][0]
    (shown,) = [k for k in _sheet(lay)["children"] if k.get("id") == f"{LAYER}_pic"]
    (image,) = [k for k in shown["children"] if k["type"] == "image"]
    assert image["src"] == {"$": PICTURE} and image["fit"] == "cover"
    link = _state(mqtt_mock)[PICTURE]
    assert link.startswith("https://ha.local:8123" + camera_feed.PATH)
    feed = camera_feed.async_feed(hass)
    assert [(s.entity_id, s.box) for s in feed.slots.values()] == [("camera.door", (image["width"], image["height"]))]
    await _alert(hass, panel, title="Gone")
    assert not feed.slots  # the picture's link goes with its alert


async def test_flash_turns_its_key_then_stays_lit(hass, mqtt_mock, panel):
    await _alert(hass, panel, title="Door", flash=True, timeout=0)
    doc = _doc(mqtt_mock)
    assert doc["classes"][FLASH_CLASS]["background-color"] == "accent"
    assert doc["layers"][0]["root"]["class"] == pick(cmp(FLASH, "==", 1), FLASH_CLASS)
    seen = []
    for _ in range(alerts.FLASH_TURNS + 2):
        await _later(hass, alerts.FLASH_EVERY + 0.01)
        seen.append(panel._state[FLASH])
    assert 0 in seen and seen[-1] == 1 and seen[-1] == seen[-2]


@pytest.mark.parametrize("board", [b["id"] for b in displays.catalogue()])
def test_readable_on_every_board(board):
    """Each board of the catalogue: a valid document; small and round glass give it all of the screen; no touch, no
    buttons (it goes after its timeout); a round one drops the icon and the picture; a picture fits the glass."""
    glass = displays.BOARDS[board]
    data = {**DOOR, "buttons": [{"title": "Open", "action": "open"}], "camera": "camera.door", "flash": True}
    lay = layer(data, glass, "OK")
    check_document({**DOC, "layers": [lay]})
    small = glass.shape == "round" or min(glass.mm) < alerts.FULL_MM
    assert lay["anchor"] == ("fill" if small else "center")
    kids = _sheet(lay)["children"]
    kinds = [k["type"] for k in kids]
    assert ("row" in kinds) == glass.touch
    assert lay["dismiss"] == ("button" if glass.touch else "none")
    if glass.shape == "round":
        assert kinds[0] == "label" and "image" not in kinds
        assert _sheet(lay)["style"]["padding"] >= glass.w * 0.14
    box = alerts.picture_box(glass, data)
    if box:
        assert box[0] <= glass.w and box[1] <= glass.h // 2 and box[1] >= glass.h // 4
    if glass.paper:
        assert "class" not in lay["root"]  # no flash on e-paper: one refresh holds it for seconds


@pytest.mark.parametrize(("w", "h", "dpi"), [(390, 844, 96), (480, 800, 133), (320, 480, 165), (800, 1280, 96)])
def test_an_upright_glass_shows_the_doors_picture(w, h, dpi):  # @req HA-306
    """16:9 across a phone held upright is less than a quarter of its height, and was left out without a word."""
    glass = displays.Display(w, h, dpi)
    data = {**DOOR, "buttons": [{"title": "Open", "action": "open"}], "camera": "camera.door"}
    lay = layer(data, glass, "OK")
    check_document({**DOC, "layers": [lay]})
    assert {"image", "row"} <= {k["type"] for k in _sheet(lay)["children"]}
    wide, high = alerts.picture_box(glass, data)
    assert wide <= w and high == pytest.approx(wide * 9 / 16, abs=1)


async def test_epaper_gets_no_flash_and_no_buttons(hass, mqtt_mock, panel):
    with patch.object(type(panel), "display", replace(displays.BOARDS["nm-epd-420"], caps=frozenset())):
        await _alert(hass, panel, title="Door", buttons=["Open"], flash=True)
        doc = _doc(mqtt_mock)
    assert FLASH_CLASS not in doc.get("classes", {}) and FLASH not in _state(mqtt_mock)
    assert doc["layers"][0]["dismiss"] == "none"


async def test_emoji_are_left_out_and_long_text_ends_in_an_ellipsis(hass, mqtt_mock, panel):
    """The face has no emoji (they drew as boxes); text past its lines was cut with no sign of more."""
    await _alert(hass, panel, title="🔔 Door", text="Someone 🚪 is at the door " * 20, buttons=["👍 Open"])
    lay = _doc(mqtt_mock)["layers"][0]
    labels = _labels(_sheet(lay))
    assert [n["text"].split()[0] for n in labels[:2]] == ["Door", "Someone"]
    assert labels[1]["text-overflow"] == "ellipsis" and labels[1]["text"].startswith("Someone is at the door Someone")
    assert _buttons(lay)[0]["text"] == "Open"


async def test_alert_ok_is_in_the_language(hass, mqtt_mock, panel):
    with patch.object(alerts, "async_texts", AsyncMock(return_value={"alert_ok": "Gut"})):
        await _alert(hass, panel, title="Tür")
    assert _buttons(_doc(mqtt_mock)["layers"][0])[0]["text"] == "Gut"


async def test_an_alerts_camera_that_stops_shows_no_old_picture(hass, mqtt_mock, panel):  # @req HA-170
    with patch.object(camera_feed, "async_bind", return_value=("http://ha.local/x", lambda: None)) as bind:
        await _alert(hass, panel, title="Door", camera="camera.door")
    assert bind.call_args.kwargs["fault"] is True
    kids = _doc(mqtt_mock)["layers"][0]["root"]["children"][0]["children"]
    kids = next(k for k in kids if k.get("id") == f"{LAYER}_pic")["children"]
    image = next(k for k in kids if k["type"] == "image")
    assert image["hidden"] == "{df_alert_cam == '' || df_alert_age > 30}" and image["age"] == "df_alert_age"
    assert len(image["age"]) <= 15  # what lumilang takes as a key (lumilang.py KEY_MAX)
    said = next(k for k in kids if k.get("hidden") == "{df_alert_cam != '' && df_alert_age <= 30}")
    since, why, old = (line["text"] for line in said["children"])
    assert since == "{df_alert_cam_since}" and why == "Camera sends no picture"
    assert old.startswith("No new picture for {df_alert_age < 120")


def _display_lines(mqtt_mock) -> list[str]:
    return [line.split(" ", 1)[1] for line, _retain in published(mqtt_mock, "dn/ctrl") if " DISPLAY" in line]


async def _takes_display(hass) -> None:
    fire(hass, "up/health", {"version": "0.1.3", "present": "off", "timeouts": [60, 180, 0]}, retain=True)
    await hass.async_block_till_done()


@pytest.mark.parametrize(("lasts", "hold"), [(60, 60), (3600, 1800), (0, 1800)])
async def test_an_alert_lights_the_screen_for_its_time(hass, mqtt_mock, panel, monkeypatch, lasts, hold):
    monkeypatch.setattr(control, "ANSWER_WITHIN", 0.01)  # @req HA-131
    await _takes_display(hass)
    await _alert(hass, panel, title="Door", timeout=lasts)
    assert _display_lines(mqtt_mock) == [f"DISPLAY ON {hold}"]


async def test_an_answered_alert_lets_the_screen_go(hass, mqtt_mock, panel, monkeypatch):  # @req HA-131
    monkeypatch.setattr(control, "ANSWER_WITHIN", 0.01)
    await _takes_display(hass)
    await _alert(hass, panel, title="Door")
    fire(hass, "up/lumilang/emit", {"v": "alert.dismissed", "doc": "d"})
    await hass.async_block_till_done()
    assert _display_lines(mqtt_mock) == ["DISPLAY ON 60", "DISPLAY ON 0"]


async def test_an_alert_that_runs_out_leaves_the_screen_be(hass, mqtt_mock, panel, monkeypatch):  # @req HA-131
    monkeypatch.setattr(control, "ANSWER_WITHIN", 0.01)
    await _takes_display(hass)
    await _alert(hass, panel, title="Door")
    await _later(hass, 61)
    assert _display_lines(mqtt_mock) == ["DISPLAY ON 60"]


async def test_presence_does_not_cut_an_alerts_hold_short(hass, mqtt_mock, panel, monkeypatch):  # @req HA-131
    monkeypatch.setattr(control, "ANSWER_WITHIN", 0.01)
    monkeypatch.setattr(alerts, "_now", lambda: 1000.0)
    await _takes_display(hass)
    await _alert(hass, panel, title="Door", timeout=600)
    wake.async_light(hass, panel, 90)  # what a presence sensor's renewal sends
    await hass.async_block_till_done()
    assert _display_lines(mqtt_mock) == ["DISPLAY ON 600", "DISPLAY ON 600"]


async def test_an_alert_answered_while_going_up_holds_nothing(hass, mqtt_mock, panel, monkeypatch):  # @req HA-131
    monkeypatch.setattr(control, "ANSWER_WITHIN", 0.01)
    await _takes_display(hass)
    keep = panel.async_keep_alert

    async def answered_first(kept):
        monkeypatch.setattr(panel, "async_keep_alert", keep)
        await panel.overlay.async_end("ok")
        await keep(kept)

    monkeypatch.setattr(panel, "async_keep_alert", answered_first)
    await _alert(hass, panel, title="Door", timeout=0)
    assert _display_lines(mqtt_mock) == ["DISPLAY ON 0"]


async def test_a_dropped_alert_lets_the_screen_go(hass, mqtt_mock, panel, monkeypatch):  # @req HA-131
    monkeypatch.setattr(control, "ANSWER_WITHIN", 0.01)
    await _takes_display(hass)
    await _alert(hass, panel, title="Door", timeout=0)
    panel.overlay.dropped()
    await hass.async_block_till_done()
    assert _display_lines(mqtt_mock) == ["DISPLAY ON 1800", "DISPLAY ON 0"]


async def test_an_alert_raised_while_the_panel_is_away_lights_it_when_it_is_back(
    hass, mqtt_mock, panel, monkeypatch
):  # @req HA-283
    monkeypatch.setattr(control, "ANSWER_WITHIN", 0.01)
    monkeypatch.setattr(alerts, "_now", lambda: 1000.0)
    await _takes_display(hass)
    fire(hass, "up/status", "offline")
    await hass.async_block_till_done()
    await _alert(hass, panel, title="Door", timeout=60)
    assert _display_lines(mqtt_mock) == []
    fire(hass, "up/status", "online")
    await hass.async_block_till_done()
    assert _display_lines(mqtt_mock) == ["DISPLAY ON 60"]
    fire(hass, "up/status", "online")  # it restarted: the hold is gone with it
    await hass.async_block_till_done()
    assert _display_lines(mqtt_mock) == ["DISPLAY ON 60", "DISPLAY ON 60"]


async def test_an_alert_before_the_first_health_lights_on_it(hass, mqtt_mock, panel, monkeypatch):  # @req HA-283
    monkeypatch.setattr(control, "ANSWER_WITHIN", 0.01)
    await _alert(hass, panel, title="Door", timeout=0)
    assert _display_lines(mqtt_mock) == []
    await _takes_display(hass)
    await _takes_display(hass)  # once
    assert _display_lines(mqtt_mock) == ["DISPLAY ON 1800"]


async def test_a_kept_alert_lights_the_screen_after_a_restart(hass, mqtt_mock, panel, panel_entry, monkeypatch):
    monkeypatch.setattr(control, "ANSWER_WITHIN", 0.01)  # @req HA-283
    await _alert(hass, panel, title="Door", timeout=0)
    assert await hass.config_entries.async_reload(panel_entry.entry_id)
    await hass.async_block_till_done()
    mqtt_mock.async_publish.reset_mock()
    await _takes_display(hass)
    assert _display_lines(mqtt_mock) == ["DISPLAY ON 1800"]


async def test_firmware_without_display_gets_the_alert_only(hass, mqtt_mock, panel):  # @req HA-131
    fire(hass, "up/health", {"version": "0.1.2", "present": "off"}, retain=True)
    await hass.async_block_till_done()
    await _alert(hass, panel, title="Door")
    assert _state(mqtt_mock)[LAYER] == 1 and _display_lines(mqtt_mock) == []


# --- blueprints ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "inputs"),
    [
        ("doorbell_alert.yaml", {"doorbell": "event.front_door", "panels": ["abc"], "lock": ""}),
        ("doorbell_alert.yaml", {"doorbell": "event.front_door", "panels": ["abc"], "lock": "lock.front"}),
        (
            "doorbell_alert.yaml",
            {"doorbell": "event.front_door", "panels": ["abc"], "lock": "", "camera": "camera.door", "flash": True},
        ),
    ],
)
async def test_blueprints_validate(hass, name, inputs):
    path = BLUEPRINTS / name
    blueprint = models.Blueprint(
        load_yaml_dict(path), expected_domain="automation", path=str(path), schema=AUTOMATION_BLUEPRINT_SCHEMA
    )
    config = {"use_blueprint": {"path": path.name, "input": inputs}}
    substituted = models.BlueprintInputs(blueprint, config).async_substitute()
    assert await async_validate_config_item(hass, "blueprint_test", substituted)


@pytest.mark.parametrize("board", ["dlc35010r", "esp32_8048s070c"])
def test_long_words_leave_the_buttons_on_the_glass(board):  # @req HA-160
    """The picture gives up height for a second line of title or text, or the words are cut to one line each."""
    glass = displays.BOARDS[board]
    short = {"title": "Door", "text": "07:42", "icon": "mdi:doorbell", "camera": "camera.door", "buttons": []}
    long = {**short, "title": "Someone is waiting at the front door of the house " * 2, "text": "A parcel. " * 20}
    _, height = alerts.picture_box(glass, short)
    box = alerts.picture_box(glass, long)
    assert box, "the picture is the point of a doorbell alert"
    kids = _sheet(layer(long, glass, "OK"))["children"]
    words = [k for k in kids if k["type"] == "label" and "max-lines" in k["style"]]
    lines = [k["style"]["max-lines"] for k in words]
    assert lines == [1, 1] or box[1] <= height - alerts.TITLE_PX - alerts.BODY_PX
    assert lines != [1, 1] or words[0]["text-overflow"] == "ellipsis"


@pytest.mark.parametrize(
    ("entity", "before", "after", "rings"),
    [
        ("event.front_door", "unknown", "now", True),  # the first ring ever of a new doorbell
        ("event.front_door", "2020-01-01T00:00:00.000+00:00", "now", True),
        ("event.front_door", "unavailable", "now", False),  # a restart brings the last ring back
        ("event.front_door", "unknown", "2020-01-01T00:00:00.000+00:00", False),
        ("binary_sensor.front_door", "off", "on", True),
        ("binary_sensor.front_door", "unknown", "on", False),
        ("binary_sensor.front_door", "unavailable", "on", False),
    ],
)
async def test_the_doorbell_blueprint_rings_on_a_ring_only(hass, mqtt_mock, entity, before, after, rings):
    calls = async_mock_service(hass, DOMAIN, "alert")
    hass.states.async_set(entity, before)
    path = BLUEPRINTS / "doorbell_alert.yaml"
    blueprint = models.Blueprint(
        load_yaml_dict(path), expected_domain="automation", path=str(path), schema=AUTOMATION_BLUEPRINT_SCHEMA
    )
    inputs = {"use_blueprint": {"path": path.name, "input": {"doorbell": entity, "panels": ["abc"]}}}
    config = models.BlueprintInputs(blueprint, inputs).async_substitute()
    assert await async_setup_component(hass, "automation", {"automation": {"alias": "bell", **config}})
    await hass.async_block_till_done()
    hass.states.async_set(entity, dt_util.utcnow().isoformat() if after == "now" else after)
    await hass.async_block_till_done()
    assert len(calls) == rings


@pytest.mark.parametrize(
    ("chosen", "sent"),
    [
        ({}, {}),
        ({"camera_fit": "cover", "camera_position": "center"}, {}),
        ({"camera_fit": "contain"}, {"camera_fit": "contain"}),
        ({"camera_position": "top"}, {"camera_position": "top"}),
        ({"camera_fit": "fill", "camera_position": "left"}, {"camera_fit": "fill", "camera_position": "left"}),
    ],
)
async def test_the_doorbell_blueprint_sends_a_picture_choice_only_off_its_default(hass, mqtt_mock, chosen, sent):
    calls = async_mock_service(hass, DOMAIN, "alert")
    hass.states.async_set("binary_sensor.front_door", "off")
    path = BLUEPRINTS / "doorbell_alert.yaml"
    blueprint = models.Blueprint(
        load_yaml_dict(path), expected_domain="automation", path=str(path), schema=AUTOMATION_BLUEPRINT_SCHEMA
    )
    given = {"doorbell": "binary_sensor.front_door", "panels": ["abc"], **chosen}
    config = models.BlueprintInputs(
        blueprint, {"use_blueprint": {"path": path.name, "input": given}}
    ).async_substitute()
    assert await async_setup_component(hass, "automation", {"automation": {"alias": "bell", **config}})
    await hass.async_block_till_done()
    hass.states.async_set("binary_sensor.front_door", "on")
    await hass.async_block_till_done()
    assert len(calls) == 1
    assert {k: v for k, v in calls[0].data.items() if k in ("camera_fit", "camera_position")} == sent
