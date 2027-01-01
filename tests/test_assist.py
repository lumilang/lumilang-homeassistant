"""HA-81: the history of an assistant's renders: list, open, delete, Try it and Preview from an entry."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import json
from unittest.mock import MagicMock, PropertyMock, patch

from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.lumilang import control
from custom_components.lumilang.assist import _ref_of
from custom_components.lumilang.assist_history import HISTORY, listed
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS
from custom_components.lumilang.display import CATALOGUE

from .conftest import fire, published

T = f"{DOMAIN}/assist"
DOC = {"lumilang": 1, "id": "d", "root": {"type": "label", "text": "{temp}"}}
BROKEN = {**DOC, "id": "e"}
FINDING = {"id": "unknown_entity", "path": "/root", "severity": "warning", "message": "light.ghost: no such entity"}


@pytest.fixture
async def entries(hass, mqtt_mock, panel_entry):
    mqtt_mock.async_publish.reset_mock()
    history = hass.data[HISTORY]
    clean = await history.async_add(
        "link1abc", DOC, [{"board": "480x320", "png": "AAAA"}], [], None, "480x320", {"temp": "21"}, 2
    )
    broken = await history.async_add("link1abc", BROKEN, [], [{**FINDING, "severity": "error"}, FINDING], "v", None)
    return clean, broken


async def call(client, **msg) -> dict:
    await client.send_json_auto_id(msg)
    while (reply := await client.receive_json())["type"] == "event":
        pass  # a session's events come between answers
    return reply


async def test_list_get_and_delete(hass, entries, hass_ws_client, hass_read_only_access_token):
    clean, broken = entries
    client = await hass_ws_client(hass)
    listed = (await call(client, type=f"{T}/list"))["result"]["entries"]
    assert [e["id"] for e in listed] == [broken["id"], clean["id"]]  # newest first
    assert (listed[0]["errors"], listed[0]["warnings"], listed[1]["touch_errors"], listed[1]["pictures"]) == (
        1,
        1,
        2,
        1,
    )
    assert not {"document", "state", "renderings"} & set(listed[0])
    got = (await call(client, type=f"{T}/get", entry_id=clean["id"]))["result"]
    assert got["document"] == DOC and got["state"] == {"temp": "21"} and got["renderings"][0]["png"] == "AAAA"
    assert (await call(client, type=f"{T}/delete", entry_id=clean["id"]))["success"]
    assert (await call(client, type=f"{T}/get", entry_id=clean["id"]))["error"]["code"] == "not_found"
    assert (await call(client, type=f"{T}/delete", entry_id=clean["id"]))["error"]["code"] == "not_found"
    guest = await hass_ws_client(hass, hass_read_only_access_token)
    asks = {"list": {}, "get": {"entry_id": "x"}, "delete": {"entry_id": "x"}, "try": {"entry_id": "x"}}
    asks["preview"] = {"entry_id": "x", "panel_id": "disp-b2"}
    for kind, more in asks.items():
        assert (await call(guest, type=f"{T}/{kind}", **more))["error"]["code"] == "unauthorized"


async def test_try_it_takes_a_history_document_and_writes_nothing(hass, entries, hass_ws_client):
    """TrySession alone compiles a design; DocumentTry sends the entry's document as it is, with its state."""
    clean, _ = entries
    client = await hass_ws_client(hass)
    designs_before = hass.data[DESIGNS].list()
    reply = await call(client, type=f"{T}/try", entry_id=clean["id"], session="s1")
    assert reply["success"], reply
    leaves = {}
    for _ in range(4):
        event = (await client.receive_json())["event"]
        if "leaf" in event:
            leaves[event["leaf"]] = event["payload"]
    assert json.loads(leaves["dn/lumilang/doc"]) == DOC and json.loads(leaves["dn/lumilang/state"]) == {"temp": "21"}
    emit = json.dumps({"v": "page.next"})
    assert (await call(client, type=f"{DOMAIN}/designs/try_emit", session="s1", leaf="up/lumilang/emit", payload=emit))[
        "success"
    ]
    assert hass.data[DESIGNS].list() == designs_before


async def test_preview_needs_a_confirm_for_errors_and_is_not_retained(hass, mqtt_mock, entries, hass_ws_client):
    clean, broken = entries
    client = await hass_ws_client(hass)
    ask = {"type": f"{T}/preview", "panel_id": "disp-b2"}
    refused = await call(client, entry_id=broken["id"], **ask)
    assert refused["error"]["code"] == "has_errors" and published(mqtt_mock, "dn/lumilang/doc") == []
    assert (await call(client, entry_id=broken["id"], confirm_errors=True, **ask))["success"]
    await hass.async_block_till_done()
    docs = published(mqtt_mock, "dn/lumilang/doc")
    assert len(docs) == 1 and docs[0][1] is False and json.loads(docs[0][0]) == BROKEN
    assert (await call(client, entry_id=clean["id"], **ask))["success"]  # a clean one needs none
    assert (await call(client, entry_id="nope", **ask))["error"]["code"] == "not_found"


async def test_a_preview_lights_the_panel_once_and_a_refused_one_does_not(
    hass, mqtt_mock, entries, panel_entry, hass_ws_client, monkeypatch
):  # @req HA-283
    monkeypatch.setattr(control, "ANSWER_WITHIN", 0.01)
    clean, broken = entries
    client = await hass_ws_client(hass)
    fire(hass, "up/health", {"version": "0.2.0", "present": "off", "timeouts": [60, 180, 0]}, retain=True)
    await hass.async_block_till_done()

    def lit() -> list[str]:
        return [line.split(" ", 1)[1] for line, _r in published(mqtt_mock, "dn/ctrl") if " DISPLAY" in line]

    ask = {"type": f"{T}/preview", "panel_id": "disp-b2"}
    assert (await call(client, entry_id=broken["id"], **ask))["error"]["code"] == "has_errors" and lit() == []
    assert (await call(client, entry_id=clean["id"], **ask))["success"]
    await hass.async_block_till_done()
    assert lit() == ["DISPLAY ON 0"]

    hass.states.async_set("light.a", "off")
    bound = {**DOC, "id": "f", "root": {"type": "label", "text": "{light.a}"}}
    live = await hass.data[HISTORY].async_add("link1abc", bound, [], [], None, "480x320")
    assert (await call(client, entry_id=live["id"], **ask))["success"]
    await hass.async_block_till_done()
    shown = lit()
    patches = len(published(mqtt_mock, "dn/lumilang/patch"))
    hass.states.async_set("light.a", "on")  # a value changing in it
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))  # patches are batched
    await hass.async_block_till_done()
    assert len(published(mqtt_mock, "dn/lumilang/patch")) > patches and lit() == shown


async def test_a_version_sent_again_is_one_entry_and_its_picture_fills_it(hass, panel_entry):
    """lumilang-mcp files a write without a picture and then its render: one version, now with the picture. A version
    sent again (a retry) is the same entry; a picture for another board is an entry of its own; going back to an
    older document is a new version."""
    history = hass.data[HISTORY]
    shot = [{"board": "480x320", "png": "AAAA"}]
    bare = await history.async_add("link1abc", DOC, [], [], None, pad_version="p2")
    filled = await history.async_add("link1abc", DOC, shot, [], None, "480x320", {"temp": "1"}, pad_version="p2")
    assert filled["id"] == bare["id"] and filled["renderings"] == shot and filled["board"] == "480x320"
    assert len(history.entries) == 1
    assert (await history.async_add("link1abc", DOC, shot, [], None, "480x320"))["id"] == bare["id"]
    assert (await history.async_add("link1abc", DOC, [], [], None))["id"] == bare["id"]
    other = await history.async_add("link1abc", DOC, [{"board": "dlc35010r", "png": "BBBB"}], [], None, "dlc35010r")
    assert other["id"] != bare["id"]
    await history.async_add("link1abc", BROKEN, [], [], None)
    assert len(history.entries) == 3 and (await history.async_add("link1abc", DOC, [], [], None))["id"] not in (
        bare["id"],
        other["id"],
    )
    assert (await history.async_add("link2xyz", DOC, [], [], None))["link"] == "link2xyz"[:8]  # another link
    # A push sent late (HA was offline) for a pad version a catch-up already pulled fills that entry.
    caught = await history.async_add("link1abc", {**DOC, "id": "c"}, [], [], None, pad_version="p9", caught_up=True)
    await history.async_add("link1abc", {**DOC, "id": "z"}, [], [], None)
    late = await history.async_add("link1abc", {**DOC, "id": "c"}, shot, [], None, "480x320", pad_version="p9")
    assert late["id"] == caught["id"] and late["renderings"] == shot


async def test_the_caps_drop_the_oldest_say_how_many_and_a_dropped_or_deleted_version_stays_known(
    hass, panel_entry, hass_ws_client, monkeypatch
):
    from custom_components.lumilang import assist_history

    monkeypatch.setattr(assist_history, "MAX_ENTRIES", 2)
    history = hass.data[HISTORY]
    first = await history.async_add("link1abc", {**DOC, "id": "1"}, [], [], None, pad_version="p1")
    for n in (2, 3, 4):
        await history.async_add("link1abc", {**DOC, "id": str(n)}, [], [], None, pad_version=f"p{n}")
    assert history.dropped == 2 and first not in history.entries
    assert history.has("p1") and history.has(first["version"])  # a catch-up will not pull it back
    await history.async_delete(history.entries[0]["id"])
    assert history.has("p3") and history.dropped == 2  # a delete is no drop
    client = await hass_ws_client(hass)
    assert (await call(client, type=f"{T}/list"))["result"]["dropped"] == 2
    await client.send_json_auto_id({"type": f"{T}/subscribe"})
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"]["dropped"] == 2


async def test_a_caught_up_version_is_placed_where_it_was_made(hass, panel_entry):
    history = hass.data[HISTORY]
    one = await history.async_add("link1abc", {**DOC, "id": "1"}, [], [], None)
    later = await history.async_add("link1abc", {**DOC, "id": "3"}, [], [], None, when="2999-01-01T00:00:00Z")
    old = await history.async_add(
        "link1abc", {**DOC, "id": "2"}, [], [], None, caught_up=True, when="2000-01-01T00:00:00Z"
    )
    assert [e["id"] for e in history.entries] == [old["id"], one["id"], later["id"]]
    assert old["time"] == "2000-01-01T00:00:00+00:00"


async def test_subscribe_sends_the_list_now_and_after_each_change(
    hass, entries, hass_ws_client, hass_read_only_access_token
):
    """Connect your own AI's page: the list at once, then again when a render lands or one is deleted."""
    clean, broken = entries
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{T}/subscribe"})
    assert (await client.receive_json())["success"]
    first = (await client.receive_json())["event"]["entries"]
    assert [e["id"] for e in first] == [broken["id"], clean["id"]]
    assert not {"document", "state", "renderings"} & set(first[0])
    added = await hass.data[HISTORY].async_add("link1abc", DOC, [], [], None, "480x320")
    assert (await client.receive_json())["event"]["entries"][0]["id"] == added["id"]
    await hass.data[HISTORY].async_delete(clean["id"])
    assert clean["id"] not in [e["id"] for e in (await client.receive_json())["event"]["entries"]]
    guest = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await call(guest, type=f"{T}/subscribe"))["error"]["code"] == "unauthorized"


BOUND = {
    "lumilang": 1,
    "id": "b",
    "root": {
        "type": "col",
        "children": [
            {"type": "label", "text": "{sensor.outside_temperature}"},
            {"type": "label", "text": "{light.porch == 1 ? 'ON' : 'OFF'}"},
            {"type": "label", "text": "{light.porch.brightness}"},
            {"type": "label", "text": "{lr_bri}"},
            {"type": "label", "text": "{switch.fan}"},
        ],
    },
}


async def leaves_of(client, n: int) -> dict[str, str]:
    leaves = {}
    for _ in range(n):
        event = (await client.receive_json())["event"]
        if "leaf" in event:
            leaves[event["leaf"]] = event["payload"]
    return leaves


async def leaves_and_status(client) -> tuple[dict[str, str], dict]:
    """A Try it's leaves up to its `status` event (R74), and that status."""
    leaves, seen = {}, []
    async with asyncio.timeout(10):
        while "status" not in (event := (await client.receive_json())["event"]):
            seen.append(event)
            if "leaf" in event:
                leaves[event["leaf"]] = event["payload"]
    return leaves, event["status"]


async def next_note(client, kind: str) -> dict:
    async with asyncio.timeout(10):
        while kind not in (event := (await client.receive_json())["event"]):
            pass
    return event[kind]


CONTROLS = {
    "lumilang": 1,
    "id": "c",
    "root": {
        "type": "col",
        "children": [
            {"type": "button", "id": "a", "text": "{light.porch}", "on": {"tap": "light.porch.toggle"}},
            {"type": "button", "id": "b", "text": "{lock.front}", "on": {"tap": "lock.front.unlock"}},
            {"type": "button", "id": "c", "text": "x", "on": {"tap": "light.ghost.toggle"}},
            {"type": "button", "id": "d", "text": "y", "on": {"tap": "made_up"}},
            {"type": "button", "id": "e", "text": "z", "on": {"tap": ""}},
            {"type": "label", "text": "{kitchen_state} {page}"},
        ],
    },
}


async def test_try_it_operates_the_home_as_the_person_and_says_why_a_control_does_not(
    hass, mqtt_mock, panel_entry, hass_ws_client
):
    """R73/R74: on an entry's Try it a tap on a control that names a device runs Home Assistant's own service as the
    signed-in person; a lock asks first and runs only on yes, once; a control that names nothing says why; the status
    beside the glass lists every one of them and the key linked to nothing."""
    hass.states.async_set("light.porch", "off")
    hass.states.async_set("lock.front", "locked")
    calls = []

    async def record(call):
        calls.append((call.domain, call.service, dict(call.data), call.context.user_id))

    hass.services.async_register("light", "toggle", record)
    hass.services.async_register("lock", "unlock", record)
    entry = await hass.data[HISTORY].async_add("link1abc", CONTROLS, [], [], None, "480x320")
    client = await hass_ws_client(hass)
    assert (await call(client, type=f"{T}/try", entry_id=entry["id"], session="s1", acts=True))["success"]
    _, status = await leaves_and_status(client)
    by_verb = {c["verb"]: c for c in status["controls"]}
    assert by_verb["light.porch.toggle"] == {"verb": "light.porch.toggle", "device": "porch"}
    assert by_verb["lock.front.unlock"]["asks"] is True
    assert "no such entity" in by_verb["light.ghost.toggle"]["why"] and "made_up" in by_verb["made_up"]["why"]
    assert by_verb[""]["why"].startswith("A tap here names no action")
    assert status["unbound"] == [{"key": "kitchen_state", "sample": False}]

    async def tap(verb: str) -> None:
        payload = json.dumps({"v": verb})
        reply = await call(
            client, type=f"{DOMAIN}/designs/try_emit", session="s1", leaf="up/lumilang/emit", payload=payload
        )
        assert reply["success"]

    await tap("light.porch.toggle")
    assert (await next_note(client, "ran"))["action"] == "light.toggle"
    user = await hass.auth.async_get_users()
    assert calls == [("light", "toggle", {"entity_id": "light.porch"}, calls[0][3])] and calls[0][3] is not None
    assert calls[0][3] in {u.id for u in user}
    await tap("lock.front.unlock")
    asked = await next_note(client, "ask")
    assert asked["action"] == "lock.unlock" and len(calls) == 1  # nothing runs before the yes
    # It says it is real, and that this screen has nothing that locks it again (HA-174).
    assert (asked["opens"], asked["also"]) == ("unlock", [])
    assert (await call(client, type=f"{T}/try_confirm", session="s1", token="wrong"))["error"]["code"] == "not_found"
    assert (await call(client, type=f"{T}/try_confirm", session="s1", token=asked["token"]))["success"]
    assert calls[-1][:3] == ("lock", "unlock", {"entity_id": "lock.front"})
    assert (await call(client, type=f"{T}/try_confirm", session="s1", token=asked["token"]))["error"][
        "code"
    ] == "not_found"
    await tap("light.ghost.toggle")
    assert "no such entity" in (await next_note(client, "dead"))["why"]
    await tap("made_up")
    assert "made_up" in (await next_note(client, "dead"))["why"]
    assert len(calls) == 2
    refuse = MagicMock(check_entity=lambda entity_id, policy: entity_id != "light.porch")
    with patch.object(type(user[0]), "permissions", new_callable=PropertyMock, return_value=refuse):
        await tap("light.porch.toggle")
        assert "may not control" in (await next_note(client, "dead"))["why"]
    assert len(calls) == 2  # a person without the right runs nothing


async def test_try_it_fills_the_keys_that_name_entities_and_follows_them(hass, mqtt_mock, panel_entry, hass_ws_client):
    """An assistant binds entity ids and sends no bindings: each such key reads its entity (on and off as 1 and 0
    where it is read as a number, as a tile's), the home's value wins over the cloud's sample (R73), a key that names
    nothing keeps its sample and is said to be linked to nothing, and a change is patched."""
    hass.states.async_set("sensor.outside_temperature", "12.5")
    hass.states.async_set("light.porch", "on", {"brightness": 180})
    hass.states.async_set("switch.fan", "on")
    entry = await hass.data[HISTORY].async_add(
        "link1abc", BOUND, [], [], None, "480x320", {"lr_bri": 128, "light.porch.brightness": 200}
    )
    client = await hass_ws_client(hass)
    assert (await call(client, type=f"{T}/try", entry_id=entry["id"], session="s1", acts=True))["success"]
    leaves, status = await leaves_and_status(client)
    assert leaves["dn/lumilang/theme"] == ""  # an LCD board: the renderer's own colours
    assert json.loads(leaves["dn/lumilang/state"]) == {
        "sensor.outside_temperature": 12.5,
        "light.porch": 1,
        "light.porch.brightness": 180,  # the home's, not the sample's 200
        "lr_bri": 128,
        "switch.fan": "on",  # read as text: HA's word, not a number
    }
    assert status["unbound"] == [{"key": "lr_bri", "sample": True}] and "light.porch.brightness" in status["live"]
    hass.states.async_set("light.porch", "off", {"brightness": 10})
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    event = (await client.receive_json())["event"]
    assert event["leaf"] == "dn/lumilang/patch"
    assert json.loads(event["payload"]) == {"light.porch": 0, "light.porch.brightness": 10}


LIGHT = {"seed": "#009ac7", "mode": "light", "colors": {"bg": "#fafafa", "surface-1": "#ffffff", "fg": "#212121"}}


async def test_try_it_wears_the_look_the_cloud_drew_in_on_the_size_it_drew(
    hass, mqtt_mock, panel_entry, hass_ws_client
):
    """2026-10-11: an entry drawn in the home's light look at a size no catalogue board has is tried in that look, on
    a glass of that size (the user's screen is always right)."""
    entry = await hass.data[HISTORY].async_add(
        "link1abc", DOC, [], [], None, "1024x600@170", {"temp": "21"}, theme=LIGHT
    )
    assert _ref_of(entry, None) == {"w": 1024, "h": 600, "dpi": 170, "shape": "rect", "touch": True, "color": "rgb565"}
    assert _ref_of({"board": "720x720-round"}, None)["shape"] == "round"
    assert _ref_of({"board": "720x720"}, None)["dpi"] == 160
    # R73: a size the MCP server offers, named alone by an older render, is the glass it drew it on, not 160 dpi.
    assert _ref_of({"board": "1280x720"}, None) == {
        "w": 1280,
        "h": 720,
        "dpi": 294,
        "shape": "rect",
        "touch": True,
        "color": "rgb565",
    }
    assert _ref_of({"board": "480x480"}, None)["dpi"] == 170
    assert _ref_of({"board": "1280x720@294"}, None)["dpi"] == 294
    assert _ref_of({"board": "480x320@165"}, None) == "dlc35010r"  # a catalogue board's glass keeps its id
    assert _ref_of({"board": "240x240@188-round"}, None) == "gc9a01"
    assert isinstance(_ref_of({"board": "400x300@119"}, None), dict)  # an LCD of the e-paper board's glass is not it
    assert listed({**entry, "board": "1280x720"})["board"] == "1280x720@294"
    assert listed(entry)["board"] == "1024x600@170"
    assert _ref_of({"board": "nope"}, None) == next(iter(CATALOGUE))
    client = await hass_ws_client(hass)
    assert (await call(client, type=f"{T}/try", entry_id=entry["id"]))["success"]
    assert json.loads((await leaves_of(client, 3))["dn/lumilang/theme"]) == LIGHT


async def test_try_it_on_e_paper_wears_the_light_theme(hass, mqtt_mock, panel_entry, hass_ws_client):
    """The cloud names the board by its catalogue id: drawn on it with no board asked for, in the light theme."""
    entry = await hass.data[HISTORY].async_add("link1abc", DOC, [], [], None, "nm-epd-420", {"temp": "21"})
    client = await hass_ws_client(hass)
    assert (await call(client, type=f"{T}/try", entry_id=entry["id"]))["success"]
    theme = json.loads((await leaves_of(client, 3))["dn/lumilang/theme"])
    assert theme["mode"] == "light"


async def test_try_it_does_not_call_the_edited_designs_own_actions_dead(hass, mqtt_mock, panel_entry, hass_ws_client):
    """R101: an edit of a design keeps the design's own actions (they go with it when it is kept): the status beside the
    glass does not list them as controls that do nothing, and a tap says why it does nothing in the preview."""
    document = {
        "lumilang": 1,
        "id": "own",
        "root": {
            "type": "col",
            "children": [
                {"type": "button", "id": "a", "text": "Unlock", "on": {"tap": "t1.unlock"}},
                {"type": "button", "id": "b", "text": "Made up", "on": {"tap": "made_up"}},
            ],
        },
    }
    held = {"bindings": {}, "state": {}, "actions": {"t1.unlock": {"action": "lock.unlock"}}}

    async def given(*_args, **_kwargs):
        return held

    entry = await hass.data[HISTORY].async_add("link1abc", document, [], [], None, "480x320")
    client = await hass_ws_client(hass)
    with patch("custom_components.lumilang.assist.screen_read.source", new=given):
        assert (await call(client, type=f"{T}/try", entry_id=entry["id"], session="s1", acts=True))["success"]
        _, status = await leaves_and_status(client)
        assert [c["verb"] for c in status["controls"]] == ["made_up"] and status["kept"] == ["t1.unlock"]
        payload = json.dumps({"v": "t1.unlock"})
        reply = await call(
            client, type=f"{DOMAIN}/designs/try_emit", session="s1", leaf="up/lumilang/emit", payload=payload
        )
        assert reply["success"]
        assert "kept" in (await next_note(client, "dead"))["why"]


async def test_try_it_asks_for_every_way_into_the_home_and_a_moved_door_voids_the_yes(
    hass, mqtt_mock, panel_entry, hass_ws_client
):
    """The panel's own rules, not a shorter list: a window, a cover of no known kind and a script that opens the gate
    ask too; the yes is to what was asked, not to what a toggle does by then.  @req HA-174"""
    for name, kind in (("window", "window"), ("plain", None), ("blind", "blind"), ("gate", "gate")):
        more = {"device_class": kind} if kind else {}
        hass.states.async_set(f"cover.{name}", "closed", {"supported_features": 15, "friendly_name": name, **more})
    script = {
        "in": {"alias": "Come in", "sequence": [{"action": "cover.open_cover", "target": {"entity_id": "cover.gate"}}]}
    }
    assert await async_setup_component(hass, "script", {"script": script})
    calls = [async_mock_service(hass, "cover", s) for s in ("open_cover", "toggle")]
    verbs = ["cover.window.toggle", "cover.plain.open", "cover.blind.open", "script.in.run"]
    keys = [{"type": "button", "id": f"b{n}", "text": "x", "on": {"tap": v}} for n, v in enumerate(verbs)]
    document = {"lumilang": 1, "id": "d", "root": {"type": "col", "children": keys}}
    entry = await hass.data[HISTORY].async_add("link1abc", document, [], [], None, "480x320")
    client = await hass_ws_client(hass)
    assert (await call(client, type=f"{T}/try", entry_id=entry["id"], session="s1", acts=True))["success"]
    _, status = await leaves_and_status(client)
    assert {c["verb"] for c in status["controls"] if c.get("asks")} == set(verbs) - {"cover.blind.open"}

    async def tap(verb: str) -> None:
        emit = {"session": "s1", "leaf": "up/lumilang/emit", "payload": json.dumps({"v": verb})}
        assert (await call(client, type=f"{DOMAIN}/designs/try_emit", **emit))["success"]

    await tap("cover.plain.open")
    asked = await next_note(client, "ask")
    assert (asked["device"], asked["opens"]) == ("plain", "open")
    await tap("script.in.run")
    asked = await next_note(client, "ask")
    assert asked["also"] == ["gate"] and asked["opens"] is None
    await tap("cover.window.toggle")
    asked = await next_note(client, "ask")
    assert asked["opens"] == "open"
    hass.states.async_set("cover.window", "open", hass.states.get("cover.window").attributes)
    assert (await call(client, type=f"{T}/try_confirm", session="s1", token=asked["token"]))["success"]
    assert "changed meanwhile" in (await next_note(client, "dead"))["why"]
    assert not any(calls)


async def test_a_version_acts_only_once_the_person_said_so(hass, mqtt_mock, panel_entry, hass_ws_client):
    """Before the yes, and after "look only", a tap names what it would do and runs nothing; a question that stood then
    is void; a script that restarts Home Assistant asks each time.  @req HA-34"""
    hass.states.async_set("light.porch", "off", {"friendly_name": "Porch"})
    hass.states.async_set("lock.front", "locked", {"friendly_name": "Front"})
    script = {
        "night": {"sequence": [{"action": "homeassistant.restart"}]},
        "loud": {"alias": "Loud", "sequence": [{"action": "siren.turn_on", "target": {"entity_id": "siren.roof"}}]},
    }
    assert await async_setup_component(hass, "script", {"script": script})
    lit, unlocked = async_mock_service(hass, "light", "toggle"), async_mock_service(hass, "lock", "unlock")
    ran = async_mock_service(hass, "script", "turn_on")
    verbs = ["light.porch.toggle", "lock.front.unlock", "script.night.run", "script.loud.run"]
    keys = [{"type": "button", "id": f"b{n}", "text": "x", "on": {"tap": v}} for n, v in enumerate(verbs)]
    document = {"lumilang": 1, "id": "d", "root": {"type": "col", "children": keys}}
    entry = await hass.data[HISTORY].async_add("link1abc", document, [], [], None, "480x320")
    client = await hass_ws_client(hass)
    assert (await call(client, type=f"{T}/try", entry_id=entry["id"], session="s2"))["success"]
    await leaves_and_status(client)

    async def tap(verb: str) -> None:
        emit = {"session": "s2", "leaf": "up/lumilang/emit", "payload": json.dumps({"v": verb})}
        assert (await call(client, type=f"{DOMAIN}/designs/try_emit", **emit))["success"]

    async def act(on: bool) -> None:
        assert (await call(client, type=f"{T}/try_act", session="s2", on=on))["success"]

    for verb, name in zip(verbs[:2], ("light.toggle · Porch", "lock.unlock · Front"), strict=True):
        await tap(verb)
        assert await next_note(client, "would_run") == [name]
    await act(True)
    assert not lit  # the yes itself runs nothing
    await tap(verbs[0])
    assert (await next_note(client, "ran"))["device"] == "Porch"
    assert len(lit) == 1
    await tap(verbs[2])
    assert (await next_note(client, "ask"))["wide"] == {"all": False, "where": []}
    await tap(verbs[3])
    assert (await next_note(client, "ask"))["also"] == ["siren.roof"]
    await tap(verbs[1])
    token = (await next_note(client, "ask"))["token"]
    await act(False)
    assert not (await call(client, type=f"{T}/try_confirm", session="s2", token=token))["success"]
    await tap(verbs[0])
    assert await next_note(client, "would_run")
    await hass.async_block_till_done()
    assert len(lit) == 1 and not unlocked and not ran
    assert not (await call(client, type=f"{T}/try_act", session="other", on=True))["success"]


async def test_a_press_is_tried_and_previewed_as_a_tap_and_the_entry_stays(
    hass, mqtt_mock, panel_entry, hass_ws_client
):
    key = {"type": "button", "id": "b", "text": "x", "on": {"press": "page.next"}}
    document = {"lumilang": 1, "id": "d", "root": key}
    entry = await hass.data[HISTORY].async_add("link1abc", document, [], [], None, "480x320")
    client = await hass_ws_client(hass)
    assert (await call(client, type=f"{T}/preview", panel_id="disp-b2", entry_id=entry["id"]))["success"]
    await hass.async_block_till_done()
    (sent, _), *_ = published(mqtt_mock, "dn/lumilang/doc")
    assert json.loads(sent)["root"]["on"] == {"tap": "page.next"}
    assert hass.data[HISTORY].get(entry["id"])["document"] == document
