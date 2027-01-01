"""PRO-7 on a panel that announces `state_stamp`: the newest gesture wins, nothing is echoed, late ones are dropped."""

from __future__ import annotations

import json
import random

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import stamps
from custom_components.lumilang.const import CONF_ANNOUNCE, CONF_PANEL_ID, CONF_TRANSPORT, DOMAIN, TRANSPORT_HA

from .conftest import ANNOUNCE, fire, published
from .fake_panel import FakePanel, read_dn

SPEC = {"pages": [{"title": t, "tiles": [f"light.{t.lower()}"]} for t in "ABC"]}


@pytest.fixture
def announce() -> dict:
    return {**ANNOUNCE, "caps": [stamps.STATE_STAMP_CAP]}


@pytest.fixture
async def shown(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.a", "off")
    hass.states.async_set("light.b", "off")
    hass.states.async_set("light.c", "off")
    panel = panel_entry.runtime_data
    await panel.async_show_spec(SPEC)
    await hass.async_block_till_done()
    return panel


def _patch(mqtt_mock, panel: str = "disp-b2") -> dict:
    return json.loads(published(mqtt_mock, "dn/lumilang/patch", panel)[-1][0])


def _fake(mqtt_mock, pages: int = 3) -> FakePanel:
    """A panel that has heard HA's retained state, as every panel has before it is touched: its counter is HA's."""
    fake = FakePanel(pages=pages)
    fake.hear("dn/lumilang/state", published(mqtt_mock, "dn/lumilang/state")[-1][0])
    return fake


async def _deliver(hass, emit: dict) -> None:
    fire(hass, "up/lumilang/emit", emit)
    await hass.async_block_till_done()


async def test_the_document_declares_the_page_shared_and_the_state_carries_ha_s_clock(hass, mqtt_mock, shown):
    doc = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    assert doc["shared"] == ["page"]
    state = json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])
    assert state["~o"] == "h" and isinstance(state["~n"], int) and state["page"] == 0
    assert state["~s"]["page"].startswith(
        "h"
    )  # the page's own stamp: a late copy of this state cannot undo a newer page


async def test_rapid_taps_then_silence_end_on_the_last_gesture_whatever_the_wire_does(hass, mqtt_mock, shown):
    fake, sent = _fake(mqtt_mock), len(mqtt_mock.async_publish.mock_calls)
    emits = [fake.tap_next() for _ in range(13)]  # 13 taps round three pages: the last shows page 1
    wire = emits + emits[3:9]  # QoS 1 delivers some twice
    random.Random(7).shuffle(wire)  # and in any order
    for emit in wire:
        await _deliver(hass, emit)
    assert fake.page == shown.screen["page"] == 1
    assert len(mqtt_mock.async_publish.mock_calls) == sent  # HA answered none of it


async def test_a_late_older_emit_does_not_turn_the_page_back(hass, mqtt_mock, shown):
    fake = _fake(mqtt_mock)
    first, second = fake.tap_next(), fake.tap_next()
    await _deliver(hass, second)
    await _deliver(hass, first)
    assert shown.screen["page"] == 2 and fake.page == 2  # the second tap's page, whichever arrived last


async def test_ha_turning_the_page_is_one_stamped_patch_without_a_nonce(hass, mqtt_mock, shown):
    await shown.async_page("next")
    await hass.async_block_till_done()
    patch = _patch(mqtt_mock)
    assert patch["page"] == 1 and patch["~o"] == "h" and "~n" in patch
    assert set(patch) == {"page", "~o", "~n", "~t", "~r"}  # a shared key's patch holds nothing else


async def test_ha_and_a_finger_at_once_converge_on_the_newer_stamp(hass, mqtt_mock, shown):
    fake = _fake(mqtt_mock)
    await _deliver(hass, fake.tap_next())  # the finger: page 1
    await shown.async_page("prev")  # HA, which has seen that tap, turns to page 0
    await hass.async_block_till_done()
    push = published(mqtt_mock, "dn/lumilang/patch")[-1][0]
    concurrent = fake.tap_next()  # a second tap, to page 2, made before the push reached the glass
    fake.hear("dn/lumilang/patch", push)
    await _deliver(hass, concurrent)
    assert fake.page == shown.screen["page"] == 0  # HA's push was newer than the tap it had seen, and wins on both
    after = fake.tap_next()  # a tap that has heard the push is newer again
    await _deliver(hass, after)
    assert fake.page == shown.screen["page"] == 1


async def test_a_late_copy_of_the_state_does_not_undo_a_newer_page_or_a_tap(hass, mqtt_mock, shown):
    fake = FakePanel(pages=3)
    old_state = published(mqtt_mock, "dn/lumilang/state")[-1][0]  # page 0, as the document was shown
    fake.hear("dn/lumilang/state", old_state)
    await shown.async_page("next")
    await hass.async_block_till_done()
    fake.hear("dn/lumilang/patch", published(mqtt_mock, "dn/lumilang/patch")[-1][0])
    fake.hear("dn/lumilang/state", published(mqtt_mock, "dn/lumilang/state")[-1][0])
    fake.hear("dn/lumilang/state", old_state)  # the first state arrives last
    assert fake.page == 1
    fake.tap_next()
    fake.hear(
        "dn/lumilang/state", published(mqtt_mock, "dn/lumilang/state")[-1][0]
    )  # HA's copy, made before it heard the tap
    assert fake.page == 2


async def test_a_message_never_triggers_another(hass, mqtt_mock, shown):
    """A bounded exchange: every message HA sends is heard by the panel, every emit by HA; only gestures add any."""
    fake = _fake(mqtt_mock)
    heard = len(published(mqtt_mock, "dn/lumilang/patch"))
    await _deliver(hass, fake.tap_next())
    await shown.async_page("prev")
    await _deliver(hass, fake.tap_next())
    for _ in range(3):  # pump until quiet
        for leaf in ("dn/lumilang/patch", "dn/lumilang/state"):
            for payload, _retain in published(mqtt_mock, leaf):
                fake.hear(leaf, payload)
        await hass.async_block_till_done()
    assert len(fake.emitted) == 2  # the two taps, nothing the messages caused
    assert len(published(mqtt_mock, "dn/lumilang/patch")) - heard == 1  # HA's one page change, nothing else


async def test_a_restarted_panel_counts_from_ha_s_clock_and_is_heard_again(hass, mqtt_mock, shown):
    fake = FakePanel(pages=3)
    for _ in range(40):
        await _deliver(hass, fake.tap_next())
    fake.reboot()
    fire(hass, "up/status", "offline")
    fire(hass, "up/status", "online")
    await hass.async_block_till_done()
    await shown.async_resend()
    await hass.async_block_till_done()
    fake.hear("dn/lumilang/state", published(mqtt_mock, "dn/lumilang/state")[-1][0])
    assert fake.clock.n > 40  # the retained state carried HA's counter
    await _deliver(hass, fake.tap_next())
    assert shown.screen["page"] == fake.page


T = f"{DOMAIN}/designs"
DESIGN = {"pages": [{"title": t, "tiles": [f"light.{t.lower()}"]} for t in "ABC"]}


async def _second_panel(hass, announce):
    ann = {**announce, "id": "disp-c3", "name": "Hall panel"}
    data = {CONF_PANEL_ID: "disp-c3", CONF_TRANSPORT: TRANSPORT_HA, CONF_ANNOUNCE: ann}
    entry = MockConfigEntry(domain=DOMAIN, unique_id="disp-c3", title="Hall panel", data=data)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data


async def _result(client) -> dict:
    """The next command result; events that came first (a tap names itself to the editor) are kept in `.seen`."""
    seen = []
    while (msg := await client.receive_json())["type"] != "result":
        seen.append(msg)
    return {**msg, "seen": seen}


async def _preview(client, panel_id="disp-b2", **kw) -> None:
    await client.send_json_auto_id({"type": f"{T}/preview", "panel_id": panel_id, "design": DESIGN, **kw})


async def test_an_edit_keeps_the_page_the_glass_was_turned_to_and_the_editors_own_page_is_a_stamped_gesture(
    hass, mqtt_mock, shown, hass_ws_client
):
    client = await hass_ws_client(hass)
    await _preview(client)
    assert (await _result(client))["success"]
    fake = FakePanel(pages=3)
    await _deliver(hass, fake.tap_next())
    await _deliver(hass, fake.tap_next())  # the glass shows page 2; the editor has not moved
    mqtt_mock.async_publish.reset_mock()
    await client.send_json_auto_id({"type": f"{T}/preview_update", "panel_id": "disp-b2", "design": DESIGN})
    assert (await _result(client))["success"]
    assert "page" not in _patch(mqtt_mock)  # an edit says nothing about the page
    renamed = {"pages": [{"title": t + "2", "tiles": [f"light.{t.lower()}"]} for t in "ABC"]}
    await client.send_json_auto_id({"type": f"{T}/preview_update", "panel_id": "disp-b2", "design": renamed})
    assert (await _result(client))["success"]
    assert (
        json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])["page"] == 2
    )  # a new document starts where it was
    mqtt_mock.async_publish.reset_mock()
    await client.send_json_auto_id({"type": f"{T}/preview_update", "panel_id": "disp-b2", "design": renamed, "page": 1})
    assert (await _result(client))["success"]
    patches = [json.loads(p) for p, _ in published(mqtt_mock, "dn/lumilang/patch")]
    turn = next(p for p in patches if "page" in p)
    assert turn["page"] == 1 and turn["~o"] == "e"
    assert stamps.read(turn, "~o", "~n").beats(fake.table.seen["page"])  # later than the glass's own last tap
    fake.hear("dn/lumilang/patch", json.dumps(turn))
    assert fake.page == 1 and len(fake.emitted) == 2  # the glass followed the editor and said nothing back


async def test_the_preview_follows_the_user_to_another_panel(hass, mqtt_mock, shown, announce, hass_ws_client):
    await _second_panel(hass, announce)
    client = await hass_ws_client(hass)
    await _preview(client)
    first = (await _result(client))["id"]
    fake = FakePanel(pages=3)
    await _deliver(hass, fake.tap_next())
    await _deliver(hass, fake.tap_next())  # on the first panel: page 2
    fire(hass, "up/lumilang/emit", {"v": "x.tap"}, panel="disp-c3")  # and the user's hand is on the second
    await hass.async_block_till_done()
    await _preview(client, "disp-c3")
    assert (await _result(client))["error"]["code"] == "in_use"  # warned: a tap is recent
    mqtt_mock.async_publish.reset_mock()
    await _preview(client, "disp-c3", mine=True, handoff_from="disp-b2")
    reply = await _result(client)
    await hass.async_block_till_done()
    assert reply["success"]
    assert {"ended": "moved"} in [m["event"] for m in reply["seen"] if m["id"] == first]  # told before the answer
    state = json.loads(published(mqtt_mock, "dn/lumilang/state", "disp-c3")[-1][0])
    assert state["page"] == 2 and state["~o"] == "e" and state["~n"] > fake.clock.n  # where it was, on a later count
    assert [retained for _, retained in published(mqtt_mock, "dn/lumilang/doc")] == [
        True
    ]  # the first has its own screen


async def _one_key_patch(hass, mqtt_mock, panel, value: str) -> tuple[str, str]:
    """One key set on the glass: the patch HA sends, and the state it retains after it, as their text."""
    patches, states = len(published(mqtt_mock, "dn/lumilang/patch")), len(published(mqtt_mock, "dn/lumilang/state"))
    await panel.async_patch({"humid": value})
    await hass.async_block_till_done()
    assert len(published(mqtt_mock, "dn/lumilang/patch")) == patches + 1
    assert len(published(mqtt_mock, "dn/lumilang/state")) == states + 1
    return published(mqtt_mock, "dn/lumilang/patch")[-1][0], published(mqtt_mock, "dn/lumilang/state")[-1][0]


def _head(text: str) -> int:
    """The `~r` a payload opens with: a panel reads it from the first bytes, before it parses anything."""
    head = '{"~r": '
    assert text.startswith(head), text[:40]
    return int(text[len(head) :].split(",", 1)[0])


async def test_the_state_after_a_one_key_patch_opens_with_the_patch_s_revision(hass, mqtt_mock, shown):
    """HA-95: the whole state is still retained after each patch, for a panel that reconnects; a live panel that took
    the patch reads its `~r` and skips the rest."""
    patch, state = await _one_key_patch(hass, mqtt_mock, shown, "49 %")
    first = _head(patch)
    assert first > 0 and _head(state) == first
    assert read_dn(json.loads(patch))[0] == {"humid": "49 %"}  # the one key, nothing else of the state
    assert json.loads(state)["humid"] == "49 %" and "page" in json.loads(state)  # the whole state, as before
    assert published(mqtt_mock, "dn/lumilang/state")[-1][1] is True  # retained, as a reconnect needs it
    patch, state = await _one_key_patch(hass, mqtt_mock, shown, "50 %")
    assert _head(patch) == _head(state) == first + 1  # one past the last: the panel can tell none went missing


async def test_a_change_not_sent_as_a_patch_skips_a_revision_and_a_whole_state_has_none(hass, mqtt_mock, shown):
    patch, _ = await _one_key_patch(hass, mqtt_mock, shown, "49 %")
    before = _head(patch)
    await _deliver(hass, _fake(mqtt_mock).tap_next())  # the panel turned the page: HA keeps it and sends nothing
    patch, state = await _one_key_patch(hass, mqtt_mock, shown, "50 %")
    assert _head(patch) == _head(state) == before + 2  # a gap, so the panel reads this state whole
    await shown.async_resend()
    await hass.async_block_till_done()
    assert "~r" not in json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])


@pytest.mark.parametrize("announce", [ANNOUNCE])
async def test_a_panel_without_the_stamp_rule_gets_no_revision(hass, mqtt_mock, shown):
    patch, state = await _one_key_patch(hass, mqtt_mock, shown, "49 %")
    assert json.loads(patch) == {"humid": "49 %"} and "~r" not in json.loads(state)
