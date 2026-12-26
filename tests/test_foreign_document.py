"""A panel shows what the broker retains: HA's own recompile or restart never sends its screen over another writer's."""

from __future__ import annotations

import asyncio
import json

from homeassistant.helpers import area_registry as ar, device_registry as dr
import pytest

from custom_components.lumilang import panel as panel_module
from custom_components.lumilang.const import CONF_OPTIMISE, DN_DOC, DOMAIN
from custom_components.lumilang.transport import HaMqttTransport

from .conftest import ANNOUNCE, fire, published

BOAT = json.dumps({"id": "sailboat_wireframe_final", "root": {"type": "box"}}, separators=(",", ":"))
OWN_OLD = json.dumps({"id": "ha_screen", "root": {"type": "box"}}, separators=(",", ":"))  # from before a restart
BIG = {
    "lumilang": 1,
    "id": "d",
    "classes": {"used": {"color": "fg"}, "unused": {"color": "muted"}},
    "root": {"type": "col"},
}


def _sent(mqtt_mock) -> int:
    return len(published(mqtt_mock, DN_DOC))


async def _wider(hass, _panel_entry) -> None:  # the phone's reconnect announces another glass
    fire(hass, "up/announce", {**ANNOUNCE, "display": {**ANNOUNCE["display"], "w": 400}})


async def _theme(hass, _panel_entry) -> None:  # the panel's theme answer: tokens instead of hex
    fire(hass, "up/lumilang/theme", {"theme": "hearth-dark", "walked": {}, "refused": {}})


async def _glass_option(hass, panel_entry) -> None:
    hass.config_entries.async_update_entry(
        panel_entry, options={**panel_entry.options, "display": {"w": 800, "h": 480, "dpi": 133}}
    )


async def _room_moved(hass, panel_entry) -> None:
    kitchen = ar.async_get(hass).async_create("Kitchen").id
    dr.async_get(hass).async_update_device(panel_entry.runtime_data.device_id, area_id=kitchen)


async def _optimiser_switch(hass, panel_entry) -> None:
    hass.config_entries.async_update_entry(panel_entry, options={**panel_entry.options, CONF_OPTIMISE: False})


async def _firmware_gains_while(hass, _panel_entry) -> None:  # a document is sent again, looks rewritten
    fire(hass, "up/announce", {**ANNOUNCE, "caps": ["while"]})


# (what runs, the screen it runs over, what HA's own recompile does there)
RECOMPILES = {
    "announce": (_wider, {"area": "this"}),
    "theme": (_theme, {"area": "this"}),
    "glass option": (_glass_option, {"area": "this"}),
    "room moved": (_room_moved, {"area": "this"}),
    "optimiser switch": (_optimiser_switch, BIG),
    "firmware gains while": (_firmware_gains_while, BIG),
}


async def _show(panel, screen: dict) -> None:
    await (panel.async_show(screen) if "root" in screen else panel.async_show_spec(screen))


@pytest.mark.parametrize("retained", [BOAT, ""], ids=["a foreign document", "no document"])
@pytest.mark.parametrize("name", RECOMPILES)
async def test_a_recompile_leaves_a_foreign_document(hass, mqtt_mock, panel_entry, name, retained):
    run, screen = RECOMPILES[name]
    panel = panel_entry.runtime_data
    await _show(panel, screen)
    fire(hass, DN_DOC, retained)  # the broker's echo of what it holds
    await hass.async_block_till_done()
    before = _sent(mqtt_mock)
    await run(hass, panel_entry)
    await hass.async_block_till_done()
    assert (_sent(mqtt_mock) == before) is (retained == BOAT)  # an empty topic gets the screen as before


async def test_a_reconnect_with_the_same_glass_sends_nothing_over_a_foreign_document(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    await panel.async_show_spec({"area": "this"})
    fire(hass, DN_DOC, BOAT)
    await hass.async_block_till_done()
    before = _sent(mqtt_mock)
    for status in ("offline", "online"):
        fire(hass, "up/status", status)
        fire(hass, "up/announce", ANNOUNCE)
        await hass.async_block_till_done()
    assert _sent(mqtt_mock) == before


async def test_its_own_document_is_refreshed_and_a_foreign_one_that_replaced_it_is_left(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    await panel.async_show_spec({"area": "this"})
    own = published(mqtt_mock, DN_DOC)[-1][0]
    fire(hass, DN_DOC, own)  # its own echo
    await hass.async_block_till_done()
    before = _sent(mqtt_mock)
    await _wider(hass, panel_entry)
    await hass.async_block_till_done()
    assert _sent(mqtt_mock) == before + 1
    fire(hass, DN_DOC, BOAT)
    await hass.async_block_till_done()
    await _wider(hass, panel_entry)
    await _theme(hass, panel_entry)
    await hass.async_block_till_done()
    assert _sent(mqtt_mock) == before + 1


async def test_a_deliberate_show_or_resend_replaces_a_foreign_document(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    area_this = {"area": "this"}
    await panel.async_show_spec(area_this)
    fire(hass, DN_DOC, BOAT)
    await hass.async_block_till_done()
    before = _sent(mqtt_mock)
    await panel.async_show_spec(area_this)  # the owner's "Show room screen"
    assert _sent(mqtt_mock) == before + 1
    fire(hass, DN_DOC, BOAT)
    await hass.async_block_till_done()
    await panel.async_resend()  # Displays' "Send its screen now"
    assert _sent(mqtt_mock) == before + 2


def _replay_on_subscribe(monkeypatch, payload: str | None) -> None:
    """A broker's retained copy arrives after the subscription is answered, as a broker delivers it."""
    real = HaMqttTransport.async_subscribe

    async def subscribe(self, topic, cb):
        undo = await real(self, topic, cb)
        if payload is not None and topic.endswith(DN_DOC):
            asyncio.get_running_loop().call_later(0.05, cb, topic, payload, True)
        return undo

    monkeypatch.setattr(HaMqttTransport, "async_subscribe", subscribe)
    monkeypatch.setattr(panel_module, "DOC_SETTLE_S", 2.0)


async def _restart(hass, hass_storage, entry) -> None:
    entry.add_to_hass(hass)
    hass_storage[f"{DOMAIN}.{entry.entry_id}"] = {
        "version": 1,
        "key": f"{DOMAIN}.{entry.entry_id}",
        "data": {"spec": {"area": "this"}, "page": 0, "document": None, "state": {}},
    }
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("retained", "sends"),
    [(BOAT, 0), (OWN_OLD, 1), (None, 1)],
    ids=["a foreign document", "its own from before", "an empty topic: a first connect"],
)
async def test_a_restart_leaves_a_foreign_document(hass, hass_storage, mqtt_mock, entry, monkeypatch, retained, sends):
    _replay_on_subscribe(monkeypatch, retained)
    await _restart(hass, hass_storage, entry)
    assert _sent(mqtt_mock) == sends


async def test_the_placeholder_wraps_on_every_glass(hass):
    from custom_components.lumilang import display as displays
    from custom_components.lumilang.spec import async_context, compile_spec, expand

    def labels(node):
        yield node
        for child in node.get("children") or []:
            yield from labels(child)

    for glass in (displays.Display(820, 1708, 150), displays.Display(410, 854, 160), displays.DEFAULT):
        full = expand(hass, {"area": "this"}, None)
        screen = compile_spec(full, glass, await async_context(hass, full))
        (note,) = [n for n in labels(screen["document"]["root"]) if "Pick a room" in str(n.get("text"))]
        assert note["width"] == "fill" and note["max-lines"] > 1  # the surface's width, not the compiled glass's


async def test_after_a_restart_a_swipe_turns_a_page_sent_one_at_a_time(hass, mqtt_mock, entry, monkeypatch):
    """C1: the document HA stored before a restart is its own, so the first swipe after it sends the next page."""
    from custom_components.lumilang import spec as spec_module

    monkeypatch.setattr(spec_module, "_all_pages", lambda *_a, **_k: (None, "every page together is too many widgets"))
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    paged = {"pages": [{"title": t, "tiles": [f"light.{t}"]} for t in ("a", "b", "c")]}
    await entry.runtime_data.async_show_spec(paged)
    first = published(mqtt_mock, DN_DOC)[-1][0]
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    _replay_on_subscribe(monkeypatch, first)  # the broker still holds page 1 as HA sent it
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    panel = entry.runtime_data
    before = _sent(mqtt_mock)
    fire(hass, "up/lumilang/emit", {"doc": json.loads(first)["id"], "v": "page.next", "from": "swipe.left"})
    await hass.async_block_till_done()
    assert _sent(mqtt_mock) == before + 1 and panel.screen["page"] == 1
    turned = json.loads(published(mqtt_mock, DN_DOC)[-1][0])["id"]
    assert turned == panel.screen["document"]["id"] != json.loads(first)["id"]
