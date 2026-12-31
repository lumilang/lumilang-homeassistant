"""The adoption plan's acceptance tests, steps 2-5, against a real HA and the emulated panel."""

from __future__ import annotations

from collections.abc import Iterator
import json
import time

import pytest

from .fixtures import Panel, wait_for

ROOM = ["light.kitchen", "switch.coffee", "climate.living", "sensor.porch_temperature"]  # the room's order


def _issues(ha) -> dict[str, dict]:
    return {i["issue_id"]: i for i in ha.ws(type="repairs/list_issues")["issues"] if i["domain"] == "lumilang"}


def _screen(ha, panel) -> dict:
    return ha.rest("GET", f"/api/diagnostics/config_entry/{panel.entry_id}")["data"]["panel"]["screen"]


def _select(ha, panel) -> str:
    entities = ha.ws(type="config/entity_registry/list")
    return next(
        e["entity_id"] for e in entities if e["device_id"] == panel.device_id and e["entity_id"][:7] == "select."
    )


def _tiles(screen: dict) -> list[str]:
    return [t["entity"] if isinstance(t, dict) else t for t in screen["spec"]["tiles"]]


@pytest.fixture
def kitchen(stack, ha, tmp_path) -> Iterator[Panel]:
    """A second panel, "Kitchen panel", announced after a Kitchen area with four entities exists."""
    existing = {a["name"]: a["area_id"] for a in ha.ws(type="config/area_registry/list")}
    area = existing.get("Kitchen") or ha.ws(type="config/area_registry/create", name="Kitchen")["area_id"]
    for entity in ROOM:
        ha.ws(type="config/entity_registry/update", entity_id=entity, area_id=area)
    p = Panel(stack, ha, tmp_path, "e2e-kitchen", "Kitchen panel")
    try:
        yield p
    finally:
        p.close()
        if p.entry_id:
            ha.rest("DELETE", f"/api/config/config_entries/entry/{p.entry_id}")
        for entity in ROOM:
            ha.ws(type="config/entity_registry/update", entity_id=entity, area_id=None)
        if "Kitchen" not in existing:
            ha.ws(type="config/area_registry/delete", area_id=area)


def test_step2_adding_a_panel_shows_its_room(ha, kitchen):
    """Discovery suggests the room from the panel's name; accepting it puts the room on the glass."""
    assert kitchen.accept_discovery(room=True) == "kitchen"
    device = next(d for d in ha.ws(type="config/device_registry/list") if d["id"] == kitchen.device_id)
    assert device["area_id"] == "kitchen"
    screen = wait_for(lambda: _screen(ha, kitchen), "the room screen")
    assert screen["spec"] == {"area": "this"}
    assert [screen["tiles"][f"t{i}"] for i in range(len(ROOM))] == ROOM
    wait_for(lambda: kitchen.doc.get("id") == "ha_kitchen", "the room's document on the panel")


def test_step3_a_gone_entity_raises_a_repair_that_replaces_it(ha, panel):
    assert panel.show("repair", "light.kitchen", "switch.gone")["t"] == "built"
    issue_id = wait_for(lambda: next((i for i in _issues(ha) if i.endswith("switch.gone")), None), "the repair")
    assert _issues(ha)[issue_id]["is_fixable"]
    flow = ha.rest("POST", "/api/repairs/issues/fix", {"handler": "lumilang", "issue_id": issue_id})
    done = ha.rest("POST", f"/api/repairs/issues/fix/{flow['flow_id']}", {"entity_id": "switch.coffee"})
    assert done["type"] == "create_entry"
    assert _tiles(_screen(ha, panel)) == ["light.kitchen", "switch.coffee"]
    wait_for(lambda: issue_id not in _issues(ha), "the repair closing")


def test_step3_a_refused_screen_raises_a_repair_with_the_reason(ha, panel):
    why = "e2e: 220 widgets, 100 fit"

    def refused() -> dict | None:
        # Said again until seen: a browser panel still starting reports `built` once more, which closes the repair.
        panel.publish("up/lumilang/report", json.dumps({"t": "refused", "why": why}))
        return next((v for i, v in _issues(ha).items() if "refused" in i), None)

    refused = wait_for(refused, "the repair")
    assert refused["translation_placeholders"]["why"] == why
    assert panel.show("fine", "light.kitchen")["t"] == "built"
    wait_for(lambda: not any("refused" in i for i in _issues(ha)), "the repair closing on the next built")


def test_step4_a_device_trigger_fires_on_a_tap(ha, panel):
    """One tap is one `lumilang_emit` and one run (#41). Leaves the shared entities as it found them."""
    # initial=0: a helper re-created under a deleted one's id otherwise restores its count (the Chrome run's 2).
    runs, emits = (
        "input_number." + ha.ws(type="input_number/create", name=f"e2e {n}", min=0, max=100, initial=0)["id"]
        for n in ("trigger runs", "emits")
    )
    panel.show("trigger", "input_boolean.hall")
    trigger = {"trigger": "device", "domain": "lumilang", "device_id": panel.device_id}
    heard = {"trigger": "event", "event_type": "lumilang_emit", "event_data": {"device_id": panel.device_id}}
    counters = {
        "e2e_tile_used": ({**trigger, "type": "tile_used", "subtype": "input_boolean.hall"}, runs),
        "e2e_emits": (heard, emits),
    }
    for name, (on, counter) in counters.items():
        automation = {
            "alias": name,
            "mode": "queued",  # every trigger runs, so a second one is counted
            "triggers": [on],
            "actions": [{"action": "input_number.increment", "target": {"entity_id": counter}}],
        }
        ha.rest("POST", f"/api/config/automation/config/{name}", automation)
    try:
        for name in counters:
            wait_for(lambda n=name: ha.state(f"automation.{n}")["state"] == "on", "the automations loading")
        panel.command("tap t0")
        wait_for(lambda: float(ha.state(runs)["state"]) >= 1, "the automation running")
        time.sleep(1)  # a second emit would have landed by now
        assert (float(ha.state(emits)["state"]), float(ha.state(runs)["state"])) == (1, 1)
    finally:
        for name in counters:
            ha.rest("DELETE", f"/api/config/automation/config/{name}")
        for counter in (runs, emits):
            ha.ws(type="input_number/delete", input_number_id=counter.split(".", 1)[1])
        ha.call("input_boolean.turn_off", entity_id="input_boolean.hall")


def test_step4_page_patch_and_select(ha, panel):
    toggles = [f"input_boolean.{n}" for n in ("hall", "coffee", "heater", "evening", "blind_open", "speaker_playing")]
    assert panel.show("pages", *toggles * 8)["t"] == "built"  # 48 tiles: more than one page takes, a browser panel's too
    assert _screen(ha, panel)["pages"] >= 2
    ha.call("lumilang.page", device_id=panel.device_id, page="next")
    wait_for(lambda: _screen(ha, panel)["page"] == 1, "page 2")
    ha.call("lumilang.patch", device_id=panel.device_id, state={"note": "patched"})
    wait_for(lambda: panel.state.get("note") == "patched", "the patch on the panel")
    select = _select(ha, panel)
    ha.call("select.select_option", entity_id=select, option="room")
    wait_for(lambda: ha.state(select)["state"] == "room", "the select showing the room")
    assert _screen(ha, panel)["spec"] == {"area": "this"}


def test_step5_a_saved_file_is_on_the_panel_within_2_s(ha, stack, panel):
    path = "lumilang/screens/e2e.yaml"
    stack.put(path, "title: From a file\ntiles: [light.kitchen]\n")
    select = _select(ha, panel)
    try:
        wait_for(lambda: "e2e.yaml" in ha.state(select)["attributes"]["options"], "the file offered")
        ha.call("select.select_option", entity_id=select, option="e2e.yaml")
        wait_for(lambda: panel.doc.get("id") == "ha_from_a_file", "the file's screen on the panel")

        saved = time.monotonic()
        stack.put(path, "title: Edited\ntiles: [light.kitchen, switch.coffee]\n")
        wait_for(lambda: panel.doc.get("id") == "ha_edited", "the edit on the panel", timeout=5)
        print(f"save to panel: {panel.doc_at - saved:.2f} s")
        assert panel.doc_at - saved < 2.0, f"{panel.doc_at - saved:.2f} s from save to panel"

        stack.put(path, "tiles: [not an entity]\n")
        broken = wait_for(lambda: next((v for i, v in _issues(ha).items() if "file_broken" in i), None), "a repair")
        assert "e2e.yaml" in broken["translation_placeholders"]["file"]
        assert panel.doc.get("id") == "ha_edited"  # the last good version stays up
    finally:
        stack.remove(path)
    wait_for(lambda: "e2e.yaml" not in ha.state(select)["attributes"]["options"], "the file no longer offered")
    wait_for(lambda: not any("file_broken" in i for i in _issues(ha)), "the repair closing with the file gone")
