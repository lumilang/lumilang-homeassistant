"""Who may call the page's commands: an administrator, but for those a browser panel or a card calls itself."""

from __future__ import annotations

from unittest.mock import Mock

from homeassistant.exceptions import Unauthorized
from homeassistant.setup import async_setup_component

from custom_components.lumilang.const import DOMAIN

ANYONE = {
    "about",
    "card/open",
    "card/press",
    "card/renderer",
    "virtual/bundle",
    "virtual/connect",
    "virtual/mirror",
    "virtual/publish",
    "virtual/size",
}


async def test_every_other_command_refuses_who_is_no_administrator(hass):
    assert await async_setup_component(hass, DOMAIN, {})
    ours = {k: v for k, v in hass.data["websocket_api"].items() if k.startswith(f"{DOMAIN}/")}
    open_to_anyone = set()
    for name, (handler, _schema) in ours.items():
        try:
            handler(hass, Mock(user=Mock(is_admin=False)), {"id": 1, "type": name})
        except Unauthorized:
            continue
        except Exception:
            pass
        open_to_anyone.add(name.removeprefix(f"{DOMAIN}/"))
    await hass.async_block_till_done()
    assert len(ours) > 100 and open_to_anyone == ANYONE
