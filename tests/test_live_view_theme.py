"""The live view draws the theme the panel wears, whatever look sends it (HA-230).

The view's renderer is the panel's own software: it starts dark and takes a `dn/lumilang/theme` as the glass does. A
panel in its own look is sent no theme, a person can pick Light or Dark on the glass (UI-194), and a pair follows the
sun, so what the view must draw is what the panel says it wears (`up/lumilang/theme`), not only what HA sent.
"""

from __future__ import annotations

from datetime import timedelta
import json

from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_mqtt_message, async_fire_time_changed

from custom_components.lumilang import theme as looks
from custom_components.lumilang.const import CONF_THEME, DOMAIN, WS_MIRROR
from custom_components.lumilang.virtual import THEME_ASK

from .conftest import fire, published
from .test_custom_themes import DARK, LIGHT, _theme, _wear

OWN = "hearth"  # the direction a panel names in its answer, `hearth-light`


@pytest.fixture
async def ws(hass, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})
    return hass_ws_client


def glass(sent: dict | None, pick: str, own: str) -> str:
    """The mode the panel's glass wears (UI-194): a pick holds whatever the server says; Server takes the server's
    `mode`, else the panel's own."""
    if pick != "server":
        return pick
    return (sent or {}).get("mode") or own


def answer(sent: dict | None, mode: str) -> dict:
    """plug_view.c's report: the theme as `<direction>-<mode>`, and `ignored` when the server named another mode."""
    named = (sent or {}).get("mode")
    out = {"theme": f"{OWN}-{mode}", "walked": {}, "refused": {}, "rebuilt": False}
    if named and named != mode and (sent or {}).get("colors"):
        out["ignored"] = named
    return out


async def sent_theme(hass, mqtt_mock, panel) -> dict | None:
    await panel._async_send_theme()
    await hass.async_block_till_done()
    text = published(mqtt_mock, "dn/lumilang/theme")[-1][0] if published(mqtt_mock, "dn/lumilang/theme") else ""
    return json.loads(text) if text else None


async def seen(client) -> list[dict]:
    """Every event the view was given before Home Assistant answers a ping: it answers in order, so none is missed."""
    await client.send_json_auto_id({"type": "ping"})
    got = []
    while (msg := await client.receive_json())["type"] != "pong":
        if "event" in msg:  # the subscription's own result is none
            got.append(msg["event"])
    return got


def drawn(events: list[dict]) -> str:
    """The mode the renderer ends up in: the last theme it was given, dark when given none (a cleared one too)."""
    mode = "dark"
    for e in events:
        if e.get("leaf") == "dn/lumilang/theme":
            mode = (json.loads(e["payload"]) if e["payload"] else {}).get("mode", "dark")
    return mode


LOOKS = ["panel", "ha", "ha_dark", "ha_light", "seed", "custom_dark", "custom_light", "custom_pair"]


async def wear_look(hass, panel_entry, look: str) -> None:
    if look.startswith("custom"):
        theme = {
            "custom_dark": _theme(DARK[0]),
            "custom_light": _theme(LIGHT[0]),
            "custom_pair": _theme(pair=(DARK[0], LIGHT[0])),
        }[look]
        await _wear(hass, panel_entry, theme)
    else:
        hass.config_entries.async_update_entry(panel_entry, options={**panel_entry.options, CONF_THEME: look})
        await hass.async_block_till_done()


@pytest.mark.parametrize("pick", ["server", "light", "dark"])
@pytest.mark.parametrize("own", ["light", "dark"])
@pytest.mark.parametrize("look", LOOKS)
async def test_the_live_view_draws_the_mode_the_panel_wears(hass, mqtt_mock, panel_entry, ws, look, own, pick):
    hass.states.async_set("sun.sun", "above_horizon")
    panel = panel_entry.runtime_data
    await wear_look(hass, panel_entry, look)
    sent = await sent_theme(hass, mqtt_mock, panel)
    worn = glass(sent, pick, own)
    fire(hass, "up/lumilang/theme", answer(sent, worn), retain=True)
    await hass.async_block_till_done()

    client = await ws()
    await client.send_json_auto_id({"type": WS_MIRROR, "panel_id": "disp-b2"})
    if sent:  # the broker replays the retained theme on subscribing; a cleared one is no message
        async_fire_mqtt_message(hass, "disp/disp-b2/dn/lumilang/theme", json.dumps(sent), retain=True)
    first = await seen(client)
    assert drawn(first) == worn, (look, own, pick, first)
    status = next(e["status"] for e in first if "status" in e)
    assert status["theme"] == f"{OWN}-{worn}"

    # The glass changes (a pick, the sun): the view follows without being opened again.
    other = "dark" if worn == "light" else "light"
    fire(hass, "up/lumilang/theme", answer(sent, other))  # a live message: a broker forwards it without the retain flag
    await hass.async_block_till_done()
    assert drawn(first + await seen(client)) == other, (look, own, pick)


async def test_the_live_view_follows_a_theme_ha_sends_the_panel(hass, mqtt_mock, panel_entry, ws):
    """A pair follows Home Assistant's mode: HA sends the new theme, the panel answers it, the view follows both."""
    hass.states.async_set("sun.sun", "below_horizon")
    panel = panel_entry.runtime_data
    await wear_look(hass, panel_entry, "custom_pair")
    sent = await sent_theme(hass, mqtt_mock, panel)
    fire(hass, "up/lumilang/theme", answer(sent, glass(sent, "server", "dark")), retain=True)
    await hass.async_block_till_done()
    client = await ws()
    await client.send_json_auto_id({"type": WS_MIRROR, "panel_id": "disp-b2"})
    first = await seen(client)
    assert drawn(first) == "dark"
    hass.states.async_set("sun.sun", "above_horizon")
    await hass.async_block_till_done()
    sent = json.loads(published(mqtt_mock, "dn/lumilang/theme")[-1][0])
    async_fire_mqtt_message(hass, "disp/disp-b2/dn/lumilang/theme", json.dumps(sent))  # live: no retain flag
    fire(hass, "up/lumilang/theme", answer(sent, glass(sent, "server", "dark")))
    await hass.async_block_till_done()
    got = first + await seen(client)
    assert drawn(got) == "light" == sent["mode"]
    last = [e for e in got if e.get("leaf") == "dn/lumilang/theme"][-1]
    assert json.loads(last["payload"])["colors"] == sent["colors"]  # the pair's own colours, not a mode alone


async def test_a_pick_on_the_glass_beats_the_servers_mode_and_drops_its_colours(hass, mqtt_mock, panel_entry, ws):
    """The panel wears Dark though the server named light: its `colors` are for light, so the view takes the seed."""
    panel = panel_entry.runtime_data
    await wear_look(hass, panel_entry, "ha_light")
    sent = await sent_theme(hass, mqtt_mock, panel)
    assert sent["mode"] == "light" and sent["colors"]
    fire(hass, "up/lumilang/theme", answer(sent, "dark"), retain=True)
    await hass.async_block_till_done()
    client = await ws()
    await client.send_json_auto_id({"type": WS_MIRROR, "panel_id": "disp-b2"})
    async_fire_mqtt_message(hass, "disp/disp-b2/dn/lumilang/theme", json.dumps(sent), retain=True)
    got = await seen(client)
    msg = json.loads(next(e["payload"] for e in reversed(got) if e.get("leaf") == "dn/lumilang/theme"))
    assert msg["mode"] == "dark" and "colors" not in msg and msg["seed"] == sent["seed"]


async def test_a_panel_that_has_not_said_what_it_wears_is_said_to_be_unknown(hass, mqtt_mock, panel_entry, ws):
    """Old software answers no theme: the view is given what HA sent, as before, and its status says it is a guess."""
    client = await ws()
    await client.send_json_auto_id({"type": WS_MIRROR, "panel_id": "disp-b2"})
    sent = panel_entry.runtime_data.theme_sent  # what the broker holds for the panel
    got = await seen(client)
    assert next(e["status"] for e in got if "status" in e)["theme"] is None
    assert [e["payload"] for e in got if e.get("leaf") == "dn/lumilang/theme"] == [sent]


def test_the_mode_a_panel_names():
    assert looks.worn_mode({"theme": "hearth-light"}) == "light"
    assert looks.worn_mode({"theme": "lantern-night"}) == "night"
    assert looks.worn_mode({"theme": "hearth-light", "error": "no theme here"}) is None
    assert looks.worn_mode({"theme": "t"}) is None and looks.worn_mode(None) is None


@pytest.mark.parametrize("look", ["panel", "ha"])
async def test_light_picked_on_the_panel_itself_is_drawn_when_the_view_opens_and_while_it_is_open(
    hass, mqtt_mock, panel_entry, ws, look
):
    """The owner's case: the panel in its own look (or HA's default one, which names dark), switched to Light in its
    settings. The glass reports nothing for a pick, so the view asks: the theme HA last sent goes again, and the panel
    answers it with what it wears."""
    panel = panel_entry.runtime_data
    await wear_look(hass, panel_entry, look)
    sent = await sent_theme(hass, mqtt_mock, panel)
    assert (sent is None) == (look == "panel")  # its own look: HA sends the panel no theme
    fire(
        hass, "up/lumilang/theme", answer(sent, "dark"), retain=True
    )  # the answer from before the pick, kept by the broker
    await hass.async_block_till_done()
    asked = lambda: len(published(mqtt_mock, "dn/lumilang/theme"))  # noqa: E731
    before = asked()

    client = await ws()
    await client.send_json_auto_id({"type": WS_MIRROR, "panel_id": "disp-b2"})
    first = await seen(client)
    assert asked() == before + 1 and drawn(first) == "dark"  # asked at once; the panel has not answered yet
    fire(hass, "up/lumilang/theme", answer(sent, "light"))  # the panel's answer: it wears light
    await hass.async_block_till_done()
    first += await seen(client)
    assert drawn(first) == "light", first

    # Switched back on the panel while the view is open: nothing is reported until HA asks again.
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=THEME_ASK + 1))
    await hass.async_block_till_done()
    assert asked() == before + 2
    fire(hass, "up/lumilang/theme", answer(sent, "dark"))
    await hass.async_block_till_done()
    assert drawn(first + await seen(client)) == "dark"
