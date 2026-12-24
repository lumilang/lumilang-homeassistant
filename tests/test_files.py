"""Screens as files: a save reaches the panel, a broken save raises a repair and keeps the old screen."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

from homeassistant.helpers import issue_registry as ir

from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.files import FILES, SCREENS_DIR

from .conftest import published

ROOT = Path(__file__).parent.parent
XML = '<lumilang lumilang="1" id="hall"><label text="{$msg}"/></lumilang>'


def _dir(hass) -> Path:
    folder = Path(hass.config.path(*SCREENS_DIR))
    folder.mkdir(parents=True, exist_ok=True)
    return folder


async def _saved(hass, name: str, text: str) -> None:
    """Write a file and let one poll pass, as a save in an editor would be seen."""
    path = _dir(hass) / name
    await hass.async_add_executor_job(path.write_text, text)
    await _tick(hass)


async def _tick(hass) -> None:
    await hass.data[FILES].async_poll()
    await hass.async_block_till_done()


def _issues(hass) -> dict:
    return {i: v for (d, i), v in ir.async_get(hass).issues.items() if d == DOMAIN}


def _select(hass) -> dict:
    st = hass.states.get("select.kitchen_panel_active_screen")
    return {"state": st.state, "options": st.attributes["options"]}


async def test_a_spec_file_is_offered_shown_and_follows_saves(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.a", "on", {"friendly_name": "Lamp A"})
    hass.states.async_set("light.b", "on", {"friendly_name": "Lamp B"})
    await _saved(hass, "kitchen.yaml", "title: Kitchen\ntiles: [light.a]\n")
    assert _select(hass)["options"] == ["room", "kitchen.yaml"]

    await hass.services.async_call(
        "select", "select_option", {"entity_id": "select.kitchen_panel_active_screen", "option": "kitchen.yaml"}
    )
    await hass.async_block_till_done()
    panel = panel_entry.runtime_data
    assert panel.file == "kitchen.yaml" and _select(hass)["state"] == "kitchen.yaml"

    await _saved(hass, "kitchen.yaml", "title: Kitchen\ntiles: [light.a, light.b]\n")
    assert panel.screen["spec"]["tiles"] == ["light.a", "light.b"]
    assert "Lamp B" in published(mqtt_mock, "dn/lumilang/doc")[-1][0]

    # A broken save: a repair that says why, and the panel keeps the last good screen.
    await _saved(hass, "kitchen.yaml", "tiles: [not an entity]\n")
    (issue,) = _issues(hass).values()
    assert "kitchen.yaml" in issue.translation_placeholders["file"]
    assert panel.screen["spec"]["tiles"] == ["light.a", "light.b"]

    await _saved(hass, "kitchen.yaml", "title: Kitchen\ntiles: [light.b]\n")
    assert _issues(hass) == {} and panel.screen["spec"]["tiles"] == ["light.b"]

    # Deleted: no longer offered; the panel keeps what it shows.
    await hass.async_add_executor_job((_dir(hass) / "kitchen.yaml").unlink)
    await _tick(hass)
    assert _select(hass) == {"state": "unknown", "options": ["room"]}
    assert panel.screen["spec"]["tiles"] == ["light.b"]


async def test_a_lumilang_file_with_its_sidecar(hass, mqtt_mock, panel_entry):
    hass.states.async_set("sensor.msg", "hello")
    await _saved(hass, "hall.lumi.yaml", "bindings: {msg: sensor.msg}\n")
    await _saved(hass, "hall.lumi.xml", XML)
    panel = panel_entry.runtime_data
    await panel.async_show_screen("hall.lumi.xml")
    assert panel.screen["document"]["id"] == "hall"
    assert json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0]) == {"msg": "hello"}


async def test_a_file_screen_comes_back_after_a_restart_as_the_file_is_now(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.a", "on")
    await _saved(hass, "kitchen.yaml", "tiles: [light.a]\n")
    await panel_entry.runtime_data.async_show_screen("kitchen.yaml")
    await hass.config_entries.async_unload(panel_entry.entry_id)
    await hass.async_add_executor_job((_dir(hass) / "kitchen.yaml").write_text, "title: New\ntiles: [light.a]\n")
    await hass.data[FILES].async_poll()
    assert await hass.config_entries.async_setup(panel_entry.entry_id)
    await hass.async_block_till_done()
    assert panel_entry.runtime_data.screen["spec"]["title"] == "New"


def test_the_json_schema_is_current():
    """schema/screen.schema.json is generated; a tile kind added without regenerating it fails here."""
    check = subprocess.run([sys.executable, "scripts/screen_schema.py", "--check"], cwd=ROOT, check=False)
    assert check.returncode == 0, "run: python scripts/screen_schema.py"
