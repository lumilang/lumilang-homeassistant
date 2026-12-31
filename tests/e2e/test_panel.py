"""A panel against a real HA: discovered with its glass, shown every tile domain, and its taps change HA."""

from __future__ import annotations

import time

import pytest

from .fixtures import PANEL, wait_for

ALL_TILES = (
    "light.kitchen",
    "switch.coffee",
    "input_boolean.hall",
    "fan.ceiling",
    "cover.blind",
    "lock.door",
    "scene.evening",
    "script.count_run",
    "input_button.doorbell",
    "sensor.porch_temperature",
    "binary_sensor.window",
    "person.anna",
    "camera.demo_camera",
    "climate.living",
    "media_player.speaker",
    "weather.home",
)

# tile shown, what the panel sends, the entity that must change, and the state or attribute it must reach
TAPS = [
    ("light.kitchen", "tap t0", "light.kitchen", "on"),
    ("switch.coffee", "tap t0", "switch.coffee", "on"),
    ("input_boolean.hall", "tap t0", "input_boolean.hall", "on"),
    ("fan.ceiling", "tap t0", "fan.ceiling", "on"),
    ("cover.blind", "tap t0", "cover.blind", "open"),  # open and close only: no bar, the whole tile toggles
    ("scene.evening", "tap t0", "input_boolean.evening", "on"),
    ("script.count_run", "tap t0", "input_number.script_runs", "1.0"),
    ("media_player.speaker", "tap t0.pp", "media_player.speaker", "playing"),
    ("climate.living", "emit t0.sp 21.5", "climate.living", ("temperature", 21.5)),
]


def test_discovery_keeps_the_announced_display(ha, panel):
    diag = ha.rest("GET", f"/api/diagnostics/config_entry/{panel.entry_id}")["data"]
    assert diag["entry"]["announce"]["id"] == PANEL
    assert diag["entry"]["announce"]["display"] == {
        "w": 800,
        "h": 480,
        "dpi": 133,
        "shape": "rect",
        "touch": True,
        "color": "rgb565",
    }


def test_every_tile_domain_builds_on_the_panel(ha, panel):
    for entity in ALL_TILES:
        ha.state(entity)
    built: list[str] = []
    for page in range(len(ALL_TILES)):
        report = panel.show("all", *ALL_TILES, page=page)
        assert report["t"] == "built", report
        if report["id"] in built:
            break  # past the last page, HA shows the last one again
        built.append(report["id"])


@pytest.mark.parametrize(("tile", "command", "entity", "want"), TAPS, ids=[t[0] for t in TAPS])
def test_a_tap_changes_ha(ha, panel, tile, command, entity, want):
    before = ha.state(entity)
    assert panel.show(tile, tile)["t"] == "built"
    panel.command(command)
    if isinstance(want, tuple):
        key, value = want
        assert before["attributes"][key] != value
        wait_for(lambda: ha.state(entity)["attributes"][key] == value, f"{entity}.{key} = {value}")
    else:
        assert before["state"] != want
        wait_for(lambda: ha.state(entity)["state"] == want, f"{entity} = {want}")


def test_a_lock_opens_only_after_home_assistants_own_question(ha, panel):  # @req HA-103
    """The tile's sheet asks for the tap; Home Assistant then asks on the panel, and its key alone unlocks."""
    assert ha.state("lock.door")["state"] == "locked"
    assert panel.show("lock", "lock.door")["t"] == "built"
    shown = panel.doc["id"]
    panel.command("tap t0s_y")
    wait_for(lambda: panel.doc.get("id") == "ha.ask", "the question on the panel")
    assert ha.state("lock.door")["state"] == "locked"
    time.sleep(1)  # a new question takes no yes for 0.8 s: the second tap of a double tap
    panel.command("tap yes")
    wait_for(lambda: ha.state("lock.door")["state"] == "unlocked", "lock.door = unlocked")
    wait_for(lambda: panel.doc.get("id") == shown, "the panel's own screen back")


def test_a_button_tap_presses_it(ha, panel):
    before = ha.state("input_button.doorbell")["state"]
    panel.show("doorbell", "input_button.doorbell")
    panel.command("tap t0")
    wait_for(lambda: ha.state("input_button.doorbell")["state"] != before, "input_button.doorbell pressed")


def test_the_panel_follows_ha(ha, panel):
    panel.show("follow", "input_boolean.hall")
    for service, lit in (("turn_off", 0), ("turn_on", 1), ("turn_off", 0)):
        ha.call(f"input_boolean.{service}", entity_id="input_boolean.hall")
        wait_for(lambda lit=lit: panel.state.get("t0.on") == lit, f"the panel's t0.on = {lit}")
