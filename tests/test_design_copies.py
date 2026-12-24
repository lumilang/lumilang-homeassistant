"""A saved design keeps compiling with the library it was saved with, moves to a newer one only when asked, and every
release's stored designs open, take an edit, save and compile on every product board."""  # @req HA-10

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang import display as displays
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS
from custom_components.lumilang.library import LIBRARY, Library
from custom_components.lumilang.spec import SPEC_SCHEMA, async_context

FIXTURES = Path(__file__).parent / "fixtures"
OLD = (FIXTURES / "ha_lib_tile.json").read_bytes()
OLD_SHA = hashlib.sha256(OLD).hexdigest()
NEW = json.dumps({**json.loads(OLD), "version": "2.1.0"}).encode()
NEW_SHA = hashlib.sha256(NEW).hexdigest()
CORPUS = sorted(FIXTURES.glob("designs_v*.json"))  # a store as each release's format wrote it
PRODUCTS = [b["id"] for b in displays.catalogue()]
T = f"{DOMAIN}/designs"


async def _send(client, **msg) -> dict:
    await client.send_json_auto_id(msg)
    res = await client.receive_json()
    assert res["success"], res
    return res["result"]


def _keep(hass, blob: bytes, version: str) -> None:
    kept = Path(hass.config.path(".storage", "lumilang", "lib", f"ha-{version}.lib.json"))
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_bytes(blob)


async def test_a_design_keeps_its_library_until_asked(hass, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen"})
    hass.data[LIBRARY] = Library.parse(OLD, "2.0.0", OLD_SHA)
    _keep(hass, OLD, "2.0.0")
    client = await hass_ws_client(hass)
    made = await _send(client, type=f"{T}/create", name="K", pages=[{"tiles": ["light.kitchen"]}])
    assert made["library"] == {"version": "2.0.0", "sha256": OLD_SHA}  # saved with the one in use

    # A release later: another library is in use; the design still compiles with its own copy, also after an edit.
    hass.data[LIBRARY] = Library.parse(NEW, "2.1.0", NEW_SHA)
    saved = await _send(client, type=f"{T}/update", design_id=made["id"], design={**made, "name": "Kitchen"})
    assert saved["library"]["sha256"] == OLD_SHA
    spec = hass.data[DESIGNS].get(made["id"])["spec"]
    assert (await async_context(hass, SPEC_SCHEMA(spec))).library.sha256 == OLD_SHA
    assert (await async_context(hass, {"tiles": ["light.kitchen"]})).library.sha256 == NEW_SHA

    # Asked: the editor drops the pin, and the save takes the library in use.
    moved = await _send(client, type=f"{T}/update", design_id=made["id"], design={**saved, "library": None})
    assert moved["library"]["sha256"] == NEW_SHA


async def test_a_copy_that_cannot_be_had_falls_back_to_the_one_in_use(hass, aioclient_mock):
    hass.data[LIBRARY] = Library.parse(NEW, "2.1.0", NEW_SHA)
    pinned = {"tiles": ["light.kitchen"], "library": {"version": "9.9.9", "sha256": "0" * 64}}
    assert (await async_context(hass, SPEC_SCHEMA(pinned))).library.sha256 == NEW_SHA


@pytest.mark.parametrize("corpus", CORPUS, ids=[p.stem for p in CORPUS])
async def test_every_release_s_designs_open_edit_save_and_compile_on_every_board(
    hass, hass_storage, hass_ws_client, aioclient_mock, corpus
):
    # A design pinned to a library this install neither ships nor kept falls back to the one in use.
    stored = json.loads(corpus.read_text("utf-8"))
    hass_storage[stored["key"]] = copy.deepcopy(stored)
    reg = er.async_get(hass)
    for domain, platform, uid, oid in (("light", "hue", "k1", "kitchen"), ("switch", "tplink", "c1", "coffee")):
        e = reg.async_get_or_create(domain, platform, uid, suggested_object_id=oid)
        hass.states.async_set(e.entity_id, "on", {"friendly_name": oid.capitalize()})
    _keep(hass, OLD, "2.0.0")
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_ws_client(hass)
    for n, design_id in enumerate(stored["data"]["designs"], 1):
        got = await _send(client, type=f"{T}/get", design_id=design_id)
        edited = {**got, "name": f"{got['name']} {n}"}
        await _send(client, type=f"{T}/update", design_id=design_id, design=edited, base_rev=got["rev"])
        for board in PRODUCTS:
            compiled = await _send(client, type=f"{T}/compile", design_id=design_id, board=board)
            assert compiled["screen"]["document"]["lumilang"] == 1, (
                corpus.stem,
                design_id,
                board,
                compiled["findings"],
            )
