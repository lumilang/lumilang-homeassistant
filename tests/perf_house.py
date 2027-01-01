"""The integration behind the editor's browser checks (frontend/perf), which draw what `designs/compile` answers.

    python -m pytest -q -p no:cacheprovider tests/perf_house.py        # serves until stopped; perf/part.mjs starts it

One Home Assistant as the tests have it, on 127.0.0.1:8765: each POST is a `designs/compile` message, with the states
and the custom themes of the page that asks."""

from __future__ import annotations

import asyncio

from aiohttp import web
from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.themes import THEMES

PORT = 8765
ANY = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*"}


@pytest.mark.timeout(0)
async def test_serve(hass, hass_ws_client, socket_enabled) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    client, one = await hass_ws_client(hass), asyncio.Lock()

    async def answer(request: web.Request) -> web.Response:
        if request.method == "OPTIONS":
            return web.Response(headers=ANY)
        asked = await request.json()
        async with one:
            for s in asked["states"]:
                hass.states.async_set(s["entity_id"], s["state"], s["attributes"])
            hass.data[THEMES]._themes = {t["id"]: t for t in asked["themes"]}
            await client.send_json_auto_id({"type": f"{DOMAIN}/designs/compile", "preview": True, **asked["message"]})
            return web.json_response((await client.receive_json())["result"], headers=ANY)

    app = web.Application(client_max_size=8 * 2**20)
    app.router.add_route("*", "/", answer)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", PORT).start()
    await asyncio.Event().wait()
