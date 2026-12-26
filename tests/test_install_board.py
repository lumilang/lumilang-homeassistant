"""The install link and the board (display-fleet HA-84): Home Assistant asks for no board and lists none, the link
asks the install page to detect it, and a caller that names one is still taken."""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

from custom_components.lumilang import fingerprint
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS

from .test_install import addon, link, token, ws  # noqa: F401


def test_a_board_is_known_by_either_spelling_the_built_in_ones_included():
    assert fingerprint.install_board("ESP32-8048S070C") == "esp32_8048s070c"
    assert fingerprint.install_board("waveshare_p4_7b") == "waveshare-p4-7b"
    assert fingerprint.install_board("no-such-board") is None


async def test_a_detect_link_names_no_board_even_for_a_design_that_has_one(hass, ws, addon):
    design = await hass.data[DESIGNS].async_create({"name": "Kitchen", "board": "dlc35010r"})
    t = token((await link(ws, detect=True, design_id=design["id"]))["url"])
    assert t["detect"] is True and t["board"] is None and t["design"] == "Kitchen"


async def test_a_link_still_takes_a_board_a_caller_names(hass, ws, addon, aioclient_mock):
    assert token((await link(ws, board="ESP32-8048S070C"))["url"])["board"] == "esp32_8048s070c"
    assert "detect" not in token((await link(ws, board="dlc35010r"))["url"])
    assert aioclient_mock.mock_calls == []  # no board service is asked: Home Assistant lists no board
    await ws.send_json_auto_id({"type": f"{DOMAIN}/install/link", "board": "No such board!"})
    assert not (await ws.receive_json())["success"]


async def test_home_assistant_serves_no_board_list(hass, ws, aioclient_mock):
    await ws.send_json_auto_id({"type": f"{DOMAIN}/install/boards"})
    reply = await ws.receive_json()
    assert not reply["success"] and reply["error"]["code"] == "unknown_command"
    assert aioclient_mock.mock_calls == []
