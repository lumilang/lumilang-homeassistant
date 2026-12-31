"""HA-298: a design is on the panel in the colours its preview was drawn in, never in those of the one before it."""

# ruff: noqa: F811  # the fixtures are imported by name, then taken as arguments

from __future__ import annotations

import asyncio
import json

from homeassistant.util.yaml import dump, parse_yaml
import pytest
import voluptuous as vol

from custom_components.lumilang import relay_protocol as proto, theme as looks
from custom_components.lumilang.assist_history import HISTORY
from custom_components.lumilang.const import CONF_LOOK, DN_DOC, DN_THEME, DOMAIN
from custom_components.lumilang.files import FILES, SIDECAR_SCHEMA

from .conftest import published
from .test_claim import C, doc
from .test_relay import T, call, cloud, ok, ws  # noqa: F401 - the fixtures

HOME = looks.message(None, "dark")  # what a panel with nothing chosen wears
DRAWN = {"seed": "#ff8800", "mode": "light", "colors": {"bg": "#fff4e5", "surface-1": "#ffffff", "fg": "#201000"}}
LIGHT_TILES = {"theme": "ha_light", "pages": [{"tiles": [{"entity": "light.kitchen"}]}]}


def worn(mqtt_mock) -> dict | None:
    """The colours the panel holds now."""
    payload, retained = published(mqtt_mock, DN_THEME)[-1]
    assert retained
    return json.loads(payload) if payload else None


async def drawn(ws, cloud, document: dict, theme: dict | None) -> str:
    """An AI's version, drawn in `theme`."""
    link = (await ok(ws, type=f"{T}/create", kind="trial", accepted=(await ok(ws, type=f"{T}/preview"))["sha"]))[
        "link_id"
    ]
    got = await cloud.ask(proto.HISTORY_ADD, link_id=link, document=document, renderings=[], theme=theme)
    return got["result"]["entry_id"]


async def keep(ws, entry_id: str, name: str) -> None:
    review = await ok(ws, type=f"{C}/review", entry_id=entry_id)
    await ok(ws, type=f"{C}/apply", claim_id=review["claim_id"], mode="new", name=name)


async def test_a_kept_design_wears_what_it_was_drawn_in(ws, hass, cloud, panel_entry, mqtt_mock):
    """Not the colours of the design before it, and a change of the panel's own leaves them."""  # @req HA-298
    panel = panel_entry.runtime_data
    await keep(ws, await drawn(ws, cloud, doc("Hall"), DRAWN), "hall")
    await panel.async_show_spec({**LIGHT_TILES, "theme": "ha_dark"})
    assert worn(mqtt_mock)["mode"] == "dark"
    await panel.async_show_file("hall.lumi.json")
    assert worn(mqtt_mock) == DRAWN

    hass.config_entries.async_update_entry(panel_entry, options={**panel_entry.options, "seed": "#112233"})
    await hass.async_block_till_done()
    assert worn(mqtt_mock) == DRAWN
    await panel_entry.runtime_data.async_show_spec(LIGHT_TILES)
    assert worn(mqtt_mock) == looks.message(None, "light")


async def test_it_wears_them_after_a_restart(ws, hass, cloud, panel_entry, mqtt_mock):  # @req HA-298
    await keep(ws, await drawn(ws, cloud, doc("Hall"), DRAWN), "hall")
    await panel_entry.runtime_data.async_show_file("hall.lumi.json")
    mqtt_mock.async_publish.reset_mock()
    assert await hass.config_entries.async_reload(panel_entry.entry_id)
    await hass.async_block_till_done()
    assert worn(mqtt_mock) == DRAWN


async def test_one_kept_before_wears_what_the_history_says(ws, hass, cloud, panel_entry, mqtt_mock):  # @req HA-298
    await keep(ws, await drawn(ws, cloud, doc("Hall"), DRAWN), "hall")
    side = hass.data[FILES].folder / "hall.lumi.yaml"
    kept = parse_yaml(side.read_text())
    del kept["claim"]["colours"]
    side.write_text(dump(kept))
    await hass.data[FILES].async_poll()
    panel = panel_entry.runtime_data
    await panel.async_show_file("hall.lumi.json")
    assert worn(mqtt_mock) == DRAWN
    hass.data[HISTORY].entries.clear()
    await panel.async_show_spec(LIGHT_TILES)
    await panel.async_show_file("hall.lumi.json")
    assert worn(mqtt_mock) == HOME


@pytest.mark.parametrize("way", ["file", "document"])
async def test_a_design_that_names_no_colours_wears_the_panels(hass, panel_entry, mqtt_mock, way):  # @req HA-298
    panel = panel_entry.runtime_data
    await panel.async_show_spec(LIGHT_TILES)
    assert worn(mqtt_mock)["mode"] == "light"
    if way == "file":
        hass.data[FILES].folder.mkdir(parents=True, exist_ok=True)
        (hass.data[FILES].folder / "own.lumi.json").write_text(json.dumps(doc("Own")))
        await hass.data[FILES].async_poll()
        await panel.async_show_file("own.lumi.json")
    else:
        await panel.async_show(doc("Own"))
    assert worn(mqtt_mock) == HOME


async def test_the_design_before_does_not_come_back_on_a_glass_panel(
    ws, hass, cloud, panel_entry, mqtt_mock, monkeypatch
):
    """Its cards are drawn for light or dark: a change of that draws what is up again, not what was."""  # @req HA-298
    await keep(ws, await drawn(ws, cloud, doc("Hall"), None), "hall")
    hass.config_entries.async_update_entry(panel_entry, options={**panel_entry.options, CONF_LOOK: "glass"})
    await hass.async_block_till_done()
    panel = panel_entry.runtime_data
    await panel.async_show_spec(LIGHT_TILES)
    compiled = panel.async_compile_spec

    async def slowly(*args, **kw):
        await asyncio.sleep(0.01)
        return await compiled(*args, **kw)

    monkeypatch.setattr(panel, "async_compile_spec", slowly)
    await panel.async_show_file("hall.lumi.json")
    await asyncio.sleep(0.05)
    await hass.async_block_till_done()
    assert panel.file == "hall.lumi.json"
    assert json.loads(published(mqtt_mock, DN_DOC)[-1][0])["id"] == "d"
    assert worn(mqtt_mock)["mode"] == "dark"


async def test_a_preview_on_the_panel_wears_them_and_gives_the_panel_its_own_back(
    ws, hass, cloud, panel_entry, mqtt_mock
):  # @req HA-298
    panel = panel_entry.runtime_data
    await panel.async_show_spec({**LIGHT_TILES, "theme": "ha_dark"})
    entry_id = await drawn(ws, cloud, doc("Hall"), DRAWN)
    mqtt_mock.async_publish.reset_mock()
    await ws.send_json_auto_id({"type": f"{DOMAIN}/assist/preview", "entry_id": entry_id, "panel_id": "disp-b2"})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert json.loads(published(mqtt_mock, DN_THEME)[-1][0]) == DRAWN and published(mqtt_mock, DN_DOC)
    panel.preview.async_end("closed")
    await hass.async_block_till_done()
    assert json.loads(published(mqtt_mock, DN_THEME)[-1][0]) == looks.message(None, "dark")


@pytest.mark.parametrize("bad", [{"bg": "red"}, {"b g": "#ffffff"}])
def test_a_file_takes_colours_only_as_a_panel_does(bad):  # @req HA-298
    claim = {"source": "entry", "at": "2026-12-31", "actions": "design", "colours": DRAWN}
    assert SIDECAR_SCHEMA({"claim": claim})["claim"]["colours"] == DRAWN
    with pytest.raises(vol.Invalid):
        SIDECAR_SCHEMA({"claim": {**claim, "colours": {**DRAWN, "colors": bad}}})
