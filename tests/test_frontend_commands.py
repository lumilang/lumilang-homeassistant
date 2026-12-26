"""The page's websocket client against the integration: the page's own tests run on a mock, which answers anything."""

from pathlib import Path
import re

from homeassistant.setup import async_setup_component

from custom_components.lumilang.const import DOMAIN

CLIENT = Path(__file__).resolve().parent.parent / "frontend/src/api/ws.ts"
SENT = re.compile(r"\b(?:call|subscribe)(?:<[^(]*>)?\(\s*\"([a-z_]+/[a-z_/]+)\"")


async def test_every_command_the_page_sends_is_registered(hass):
    sent = {f"{DOMAIN}/{command}" for command in SENT.findall(CLIENT.read_text("utf-8"))}
    assert len(sent) > 40, "the client is written in another way: this finds its commands no more"
    assert await async_setup_component(hass, DOMAIN, {})
    assert not sent - set(hass.data["websocket_api"]), "the page sends commands the integration does not know"
