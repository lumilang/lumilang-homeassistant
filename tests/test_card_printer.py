"""A 3D printer as a ready card (HA-303). Every printer here is made up; its keys are its integration's own."""

from __future__ import annotations

from datetime import timedelta
import json
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.lumilang import printer
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.spec import async_texts
from tests.test_card import SESSION, Card, limit

ROOMY, LOW = {"w": 460, "h": 376}, {"w": 344, "h": 120}
TEMP = {"unit_of_measurement": "°C"}
# platform -> how a unique id is made of a key ({c}: the config entry's id, {n}: which printer), and each part's
# domain, key, state, attributes
HOMES: dict[str, tuple[str, dict[str, tuple[Any, ...]]]] = {
    "ha_creality_ws": (
        "192.0.2.{n}-{k}",
        {
            "state": ("sensor", "print_status", "printing"),
            "done": ("sensor", "print_progress", "63"),
            "left": ("sensor", "print_left_time", "8040", {"unit_of_measurement": "s"}),
            "file": ("sensor", "current_object", "Halter/vase_v2.gcode"),
            "nozzle": ("sensor", "nozzle_temperature", "219.6", TEMP),
            "nozzle_to": ("number", "nozzle_target", "220", TEMP),
            "bed": ("sensor", "bed_temperature", "60.1", TEMP),
            "bed_to": ("number", "bed_target_0", "60", TEMP),
            "chamber": ("sensor", "box_temperature", "38", TEMP),
            "layer": ("sensor", "current_layer", "142"),
            "layers": ("sensor", "total_layers", "225"),
            "pause": ("button", "pause_print", "unknown"),
            "resume": ("button", "resume_print", "unknown"),
            "stop": ("button", "stop_print", "unknown"),
            "home": ("button", "home_all", "unknown"),
            "light": ("light", "light", "on"),
            "camera": ("camera", "camera", "idle"),
        },
    ),
    "creality": (
        "{c}_{k}",
        {
            "state": ("sensor", "print_status", "printing"),
            "left": ("sensor", "print_time_left", "8040", {"unit_of_measurement": "s"}),
            "layer": ("sensor", "working_layer", "142"),
            "home": ("button", "home_xy_then_z", "unknown"),
            "camera": ("camera", "printer_camera", "idle"),
        },
    ),
    "bambu_lab": (
        "01ABC{n}_{k}",
        {
            "state": ("sensor", "print_status", "running"),
            "left": ("sensor", "remaining_time", "2.23", {"unit_of_measurement": "h"}),
            "file": ("sensor", "subtask_name", "vase_v2"),
            "nozzle": ("sensor", "nozzle_temp", "220", TEMP),
            "stop": ("button", "stop", "unknown"),
            "light": ("light", "chamber_light", "off"),
            "camera": ("camera", "camera", "idle"),
        },
    ),
    "moonraker": (
        "{c}_{k}",
        {
            "state": ("sensor", "print_state", "printing"),
            "left": ("sensor", "print_time_left", "2.23", {"unit_of_measurement": "h"}),
            "nozzle": ("sensor", "extruder_temp", "220", TEMP),
            "stop": ("button", "cancel_print", "unknown"),
            "home": ("button", "home_all_axes", "unknown"),
            "camera": ("camera", "Front_1", "idle"),
        },
    ),
    "octoprint": (
        "{k}-device-{n}",
        {
            "state": ("sensor", "Current State", "printing"),
            "ends": ("sensor", "Estimated Finish Time", "in 134 min"),
            "nozzle": ("sensor", "actual tool0 temp", "220", TEMP),
            "stop": ("button", "Stop Job", "unknown"),
        },
    ),
    "prusalink": (
        "{c}_{k}",
        {
            "state": ("sensor", "printer.state", "printing"),
            "ends": ("sensor", "job.finish", "in 134 min"),
            "nozzle": ("sensor", "printer.telemetry.temp-nozzle", "220", TEMP),
            "stop": ("button", "printer.cancel_job", "unknown"),
        },
    ),
}


async def add(hass: HomeAssistant, platform: str, *, without: tuple[str, ...] = (), n: int = 1) -> dict[str, str]:
    """A printer of this integration with names in no language; part -> its entity."""
    entry = MockConfigEntry(domain=platform)
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(platform, f"p{n}")}, name=f"Werkstattdrucker {n}"
    )
    uid, parts = HOMES[platform]
    out = {}
    for i, (part, (domain, key, state, *more)) in enumerate(parts.items()):
        if part in without:
            continue
        unique = uid.format(c=entry.entry_id, k=key, n=n)
        e = er.async_get(hass).async_get_or_create(
            domain, platform, unique, config_entry=entry, device_id=device.id, suggested_object_id=f"x{n}_{i}"
        )
        if state.startswith("in "):
            state = (dt_util.utcnow() + timedelta(minutes=134)).isoformat()
        hass.states.async_set(e.entity_id, state, more[0] if more else {})
        out[part] = e.entity_id
    await hass.async_block_till_done()
    return out


@pytest.fixture
async def home(hass: HomeAssistant) -> HomeAssistant:
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    return hass


async def shown(hass: HomeAssistant, client: Any, parts: dict[str, str], glass: dict[str, int]) -> tuple[Any, str, Any]:
    c = Card(await client(hass))
    await c.open(ready="printer", entities=[parts["state"]], glass=glass)
    return c, json.dumps(await c.leaf("dn/lumilang/doc")), await c.leaf("dn/lumilang/state")


@pytest.mark.parametrize("platform", HOMES)
async def test_a_printer_is_found_by_its_integrations_own_keys(home: HomeAssistant, platform: str) -> None:
    made = await add(home, platform)
    name, parts = printer.parts_of(home, made["nozzle"] if "nozzle" in made else made["state"])
    assert (name, parts) == ("Werkstattdrucker 1", made)


@pytest.mark.parametrize("platform", HOMES)
async def test_time_left_reads_the_same_from_every_integration(
    home: HomeAssistant, hass_ws_client: Any, platform: str
) -> None:
    _, _, state = await shown(home, hass_ws_client, await add(home, platform), LOW)
    assert state["under"].endswith("2 h 14 min left")
    assert state["phase"] == "run"


@pytest.mark.parametrize(
    ("raw", "phase", "under"),
    [("paused", "paused", "Paused · 2 h 14 min left"), ("self-testing", "busy", "Preparing · 2 h 14 min left"),
     ("idle", "idle", "Ready"), ("completed", "done", "Finished"), ("unavailable", "offline", "Offline")],
)  # fmt: skip
async def test_the_state_in_words(home: HomeAssistant, hass_ws_client: Any, raw: str, phase: str, under: str) -> None:
    made = await add(home, "ha_creality_ws")
    home.states.async_set(made["state"], raw)
    _, _, state = await shown(home, hass_ws_client, made, LOW)
    assert (state["phase"], state["under"]) == (phase, under)
    assert state["title"] == ("vase_v2" if phase in ("paused", "busy") else "Werkstattdrucker 1")


async def test_a_picture_of_the_file_is_no_camera(home: HomeAssistant) -> None:
    for platform, key in (("moonraker", "thumbnail"), ("prusalink", "job_preview")):
        made = await add(home, platform, without=("camera",))
        entry = er.async_get(home).async_get(made["state"])
        config = home.config_entries.async_get_entry(entry.config_entry_id)
        er.async_get(home).async_get_or_create(
            "camera", platform, f"{config.entry_id}_{key}", config_entry=config, device_id=entry.device_id
        )
        assert "camera" not in printer.parts_of(home, made["state"])[1]


async def test_a_part_that_is_turned_off_is_left_out(home: HomeAssistant) -> None:
    made = await add(home, "ha_creality_ws")
    home.states.async_remove(made["camera"])
    assert printer.parts_of(home, made["state"])[1] == {p: e for p, e in made.items() if p != "camera"}


async def test_a_part_the_printer_lacks_is_left_out(home: HomeAssistant) -> None:
    lacks = ("chamber", "light", "home", "layer", "layers", "camera", "resume")
    made = await add(home, "ha_creality_ws", without=lacks)
    for glass in (ROOMY, LOW, {"w": 900, "h": 376}):
        doc = json.dumps(printer.spec(home, made["state"], await async_texts(home), glass))
        assert "printer-3d-nozzle" in doc and "mdi:pause" in doc
        for gone in ("thermometer", "lightbulb", "mdi:home", "layers-triple", "cctv", "mdi:play"):
            assert gone not in doc, (gone, glass)


async def test_the_camera_is_its_own_picture_and_says_when_there_is_none(home: HomeAssistant) -> None:
    """The key goes empty, and `_since` says why, once the camera sends nothing: HA-170's own tests."""
    made = await add(home, "ha_creality_ws")
    made_for = printer.spec(home, made["state"], await async_texts(home), ROOMY)["pages"][0]["tiles"][0]
    assert made_for["bindings"]["camera"]["camera"] == made["camera"]
    picture = next(n for n in _nodes(made_for["node"]) if n.get("src") == "{camera}")
    instead = next(n for n in _nodes(made_for["node"]) if n.get("hidden") == "{camera != ''}")
    assert picture["hidden"] == "{camera == ''}" and "{camera_since}" in json.dumps(instead)


async def test_a_stop_is_asked_for_first(home: HomeAssistant) -> None:
    made = await add(home, "ha_creality_ws")
    for w, h in ((460, 376), (344, 120), (900, 376), (344, 184)):
        nodes = _nodes(printer.spec(home, made["state"], await async_texts(home), {"w": w, "h": h}))
        keys = {n["id"]: n["on"]["tap"] for n in nodes if n.get("on")}
        assert keys["ask_stop"] == {"set": {"ask": 1}}  # tells the home nothing
        assert keys["stop"] == {"set": {"ask": 0}, "emit": "stop"}
        assert [i for i, t in keys.items() if "stop" in json.dumps(t) and i not in ("ask_stop", "stop")] == []


async def test_the_axes_are_never_sent_home_during_a_print(home: HomeAssistant) -> None:
    made = await add(home, "ha_creality_ws")
    nodes = _nodes(printer.spec(home, made["state"], await async_texts(home), ROOMY))
    key = next(n for n in nodes if n.get("id") == "home")
    assert all(f"phase == '{p}'" in key["hidden"] for p in ("run", "paused", "busy"))


async def test_the_keys_press_the_printers_own_buttons(home: HomeAssistant, hass_ws_client: Any) -> None:
    made = await add(home, "ha_creality_ws")
    c, doc, _ = await shown(home, hass_ws_client, made, ROOMY)
    pressed = async_mock_service(home, "button", "press")
    for part in ("pause", "stop"):
        verb = next(v for v in (f"t0.{part}", part) if f'"{v}"' in doc)
        await c.press(verb)
        await home.async_block_till_done()
        assert pressed[-1].data["entity_id"] == [made[part]]


async def test_the_editor_is_told_the_homes_printers(
    home: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    one, two = await add(home, "ha_creality_ws"), await add(home, "octoprint", n=2)
    client = await hass_ws_client(home)
    await client.send_json_auto_id({"type": "lumilang/card/printers"})
    assert (await client.receive_json())["result"]["printers"] == [
        {"entity": one["state"], "name": "Werkstattdrucker 1", "camera": True},
        {"entity": two["state"], "name": "Werkstattdrucker 2", "camera": False},
    ]
    client = await hass_ws_client(home, hass_read_only_access_token)
    await client.send_json_auto_id({"type": "lumilang/card/printers"})
    assert (await client.receive_json())["error"]["code"] == "unauthorized"


async def test_who_may_not_read_the_printer_sees_nothing_of_it(
    home: HomeAssistant, hass_ws_client: Any, hass_admin_user: Any
) -> None:
    made = await add(home, "ha_creality_ws")
    limit(hass_admin_user, {"entities": {"entity_ids": {made["state"]: True}}})
    _, doc, state = await shown(home, hass_ws_client, made, ROOMY)
    assert state == {} or not {"title", "camera", "nozzle"} & set(state)
    assert "Werkstattdrucker" not in doc + json.dumps(state)


async def test_a_printer_that_is_gone_is_said(home: HomeAssistant, hass_ws_client: Any) -> None:
    client = await hass_ws_client(home)
    await client.send_json_auto_id(
        {"type": "lumilang/card/open", "session": SESSION, "glass": LOW, "ready": "printer", "entities": ["sensor.old"]}
    )
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"] == {"gone": ["Old"], "all": True, "shows": []}


async def test_what_hangs_on_a_printer_leads_to_it(home: HomeAssistant) -> None:
    made = await add(home, "bambu_lab")
    state = er.async_get(home).async_get(made["state"])
    devices = dr.async_get(home)
    spools = devices.async_get_or_create(config_entry_id=state.config_entry_id, identifiers={("bambu_lab", "ams")})
    devices.async_update_device(spools.id, via_device_id=state.device_id)
    tray = er.async_get(home).async_get_or_create("sensor", "bambu_lab", "ams_01_tray_1", device_id=spools.id)
    assert printer.parts_of(home, tray.entity_id)[1] == made


def _nodes(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [n for v in value for n in _nodes(v)]
    if isinstance(value, dict):
        return [value, *(n for v in value.values() for n in _nodes(v))]
    return []
