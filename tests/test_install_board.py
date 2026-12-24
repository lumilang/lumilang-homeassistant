"""The install dialog starts with the board (display-fleet HA-84): one list, supported and experimental boards, and an
install link from the board alone. Home Assistant identifies no board itself (HA-85)."""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

import aiohttp

from custom_components.lumilang import fingerprint
from custom_components.lumilang.const import DOMAIN

from .test_board_setup import BASE
from .test_install import addon, link, token, ws  # noqa: F401


def test_a_board_is_known_by_either_spelling_and_the_built_in_ones_have_a_size():
    assert fingerprint.install_board("ESP32-8048S070C") == "esp32_8048s070c"
    assert fingerprint.install_board("waveshare_p4_7b") == "waveshare-p4-7b"
    assert fingerprint.install_board("no-such-board") is None
    (row,) = fingerprint.builtin_boards()
    assert row["builtin"] and row["px"] == [1024, 600] and row["mm"][0] > row["mm"][1] and row["shape"] == "rect"


async def test_a_link_needs_only_the_board(hass, ws, addon, aioclient_mock):
    made = await link(ws, board="esp32-4848s040c")
    t = token(made["url"])
    assert (t["board"], t["design"], t["name"]) == ("esp32-4848s040c", None, "Display")
    assert (await link(ws, board="esp32_8048s070c"))["panel_id"] != made["panel_id"]
    assert token((await link(ws, board="ESP32-8048S070C"))["url"])["board"] == "esp32_8048s070c"
    assert aioclient_mock.mock_calls == []  # choosing a board from the list sends nothing
    await ws.send_json_auto_id({"type": f"{DOMAIN}/install/link", "board": "No such board!"})
    assert not (await ws.receive_json())["success"]


async def test_with_no_board_service_the_built_in_boards_come_with_no_warning_and_nothing_is_dialled(
    hass, ws, aioclient_mock
):
    await ws.send_json_auto_id({"type": f"{DOMAIN}/install/boards"})
    got = (await ws.receive_json())["result"]
    assert got["source"] == "builtin" and [b["id"] for b in got["boards"]] == ["waveshare-p4-7b"]
    assert not any(b.get("builtin") for b in got["boards"]) and got["failures"] == 0  # no "cannot be reached" note
    assert aioclient_mock.mock_calls == []


async def test_the_list_is_the_fleet_apis_boards_and_only_the_built_in_ones_when_it_is_away(hass, ws, aioclient_mock):
    hass.data[fingerprint.IDENTIFY_URL] = BASE  # a service set in YAML
    aioclient_mock.get(f"{BASE}/v1/health", json={"ok": True})
    card = {
        "id": "acme-9",
        "name": "Acme 9",
        "maker": "Acme",
        "chip": "ESP32-S3",
        "px": [320, 480],
        "inch": 3.5,
        "tier": "experimental",
    }
    aioclient_mock.get(f"{BASE}/v1/boards?q=acme", json={"boards": [card, {"junk": 1}]})
    await ws.send_json_auto_id({"type": f"{DOMAIN}/install/boards", "q": "acme"})
    got = (await ws.receive_json())["result"]
    assert got["source"] == "api" and [b["id"] for b in got["boards"]] == ["acme-9"]
    assert got["boards"][0]["experimental"] and got["boards"][0]["mm"][0] < got["boards"][0]["mm"][1]
    assert token((await link(ws, board="acme-9"))["url"])["board"] == "acme-9"
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/v1/health", exc=aiohttp.ClientConnectionError())
    fingerprint_probe = hass.data[fingerprint.SETUP_DATA].relay
    fingerprint_probe._reachable = None
    await ws.send_json_auto_id({"type": f"{DOMAIN}/install/boards"})
    away = (await ws.receive_json())["result"]
    assert away["source"] == "builtin" and [b["id"] for b in away["boards"]] == ["waveshare-p4-7b"]
    assert all(b["builtin"] for b in away["boards"]) and away["failures"] >= 1


async def test_a_detect_link_names_no_board_and_asks_the_page_for_the_probe(hass, ws, addon):
    t = token((await link(ws, detect=True))["url"])
    assert t["detect"] is True and t["board"] is None
    assert "detect" not in token((await link(ws, board="dlc35010r"))["url"])
