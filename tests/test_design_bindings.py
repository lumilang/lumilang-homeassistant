"""Designs bind tiles by the entity registry's unique id, and migrate forward from older formats."""  # @req HA-5

from __future__ import annotations

import copy
import json
from pathlib import Path

from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import BASE_FORMAT, DESIGNS, FORMAT, DesignStore, bind, migrate, pages_of

KEY = f"{DOMAIN}.designs"
# A designs store as the release before HA-5 wrote it: no `format`, tiles by entity id alone.
V1 = json.loads((Path(__file__).parent / "fixtures" / "designs_v1.json").read_text("utf-8"))
ENTITIES = (
    ("light", "hue", "k1", "kitchen"),
    ("switch", "tplink", "c1", "coffee"),
    ("light", "hue", "p1", "pantry"),
    ("sensor", "met", "o1", "outside"),
)


def _registry(hass) -> er.EntityRegistry:
    reg = er.async_get(hass)
    for domain, platform, unique_id, object_id in ENTITIES:
        e = reg.async_get_or_create(domain, platform, unique_id, suggested_object_id=object_id)
        hass.states.async_set(e.entity_id, "on", {"friendly_name": object_id.capitalize()})
    hass.states.async_set("sensor.yaml_only", "3", {"friendly_name": "YAML"})  # no unique id: not in the registry
    return reg


async def _store(hass) -> DesignStore:
    store = DesignStore(hass)
    await store.async_load()
    return store


async def test_a_saved_design_from_the_last_release_migrates_forward(hass, hass_storage, hass_ws_client):
    """Today's stored designs load as the current format, bound by unique id, and each opens, takes an edit, saves and
    compiles (display-fleet HA-10)."""
    hass_storage[KEY] = copy.deepcopy(V1)
    _registry(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    kitchen = hass.data[DESIGNS].get("d0a1b2c3d")
    assert (kitchen["format"], kitchen["rev"], kitchen["name"]) == (BASE_FORMAT, 7, "Kitchen")
    lights, more = kitchen["spec"]["pages"]
    assert lights["tiles"] == [
        {"entity": "light.kitchen", "uid": "hue:k1"},
        {"entity": "switch.coffee", "size": "2x1", "name": "Coffee", "uid": "tplink:c1"},
        {
            "entity": "light.pantry",
            "tap": [{"action": "light.toggle", "target": {"entity_id": "light.pantry"}}],
            "uid": "hue:p1",
        },
        {"entity": "sensor.yaml_only"},  # not in the registry: by its entity id, as before
    ]
    page = copy.deepcopy(V1["data"]["designs"]["d0a1b2c3d"]["spec"]["pages"][1])
    page["tiles"][2]["node"] = {"type": "label", "text": "{k}"}  # the raw tile's node: value strings, as on load
    assert more == page  # clock, page: unchanged
    assert hass.data[DESIGNS].get("d8c9d0e1f")["spec"]["tiles"][1] == {"entity": "sensor.outside", "uid": "met:o1"}
    assert hass.data[DESIGNS].get("d4e5f6a7b")["spec"] == {"area": "this"}
    stored = hass_storage[KEY]
    assert stored["minor_version"] == 3
    assert {d["format"] for d in stored["data"]["designs"].values()} == {BASE_FORMAT}

    client = await hass_ws_client(hass)
    for n, design_id in enumerate(V1["data"]["designs"], 1):
        await client.send_json_auto_id({"type": f"{DOMAIN}/designs/get", "design_id": design_id})
        got = (await client.receive_json())["result"]
        assert got["format"] == BASE_FORMAT
        edited = {**got, "name": f"{got['name']} {n}"}
        msg = {"type": f"{DOMAIN}/designs/update", "design_id": design_id, "design": edited, "base_rev": got["rev"]}
        await client.send_json_auto_id(msg)
        saved = await client.receive_json()
        assert saved["success"], saved
        await client.send_json_auto_id({"type": f"{DOMAIN}/designs/compile", "design_id": design_id})
        compiled = (await client.receive_json())["result"]
        assert compiled["screen"]["document"], compiled["findings"]


async def test_a_renamed_entity_keeps_its_binding(hass):
    """Renamed in HA, every design naming it follows: its tile by the uid, its actions by name."""
    reg = _registry(hass)
    store = await _store(hass)
    tap = [{"action": "light.toggle", "target": {"entity_id": "light.kitchen"}}]
    made = await store.async_create(
        {"name": "K", "spec": {"pages": [{"tiles": ["light.kitchen", {"entity": "switch.coffee", "tap": tap}]}]}}
    )
    assert pages_of(made["spec"])[0]["tiles"][0] == {"entity": "light.kitchen", "uid": "hue:k1"}
    reg.async_update_entity("light.kitchen", new_entity_id="light.island")
    await hass.async_block_till_done()
    tiles = pages_of(store.get(made["id"])["spec"])[0]["tiles"]
    assert tiles[0] == {"entity": "light.island", "uid": "hue:k1"}
    assert tiles[1]["tap"][0]["target"] == {"entity_id": "light.island"}


async def test_an_entity_back_under_a_new_id_is_followed(hass):
    """Its integration removed and added again, the light comes back as light.kitchen_2: the tile follows its
    uid, not the old id another entity now has."""
    reg = _registry(hass)
    store = await _store(hass)
    made = await store.async_create({"name": "K", "spec": {"tiles": ["light.kitchen"]}})
    reg.async_remove("light.kitchen")
    reg.async_get_or_create("light", "other", "x", suggested_object_id="kitchen")  # takes the old id
    await hass.async_block_till_done()
    back = reg.async_get_or_create("light", "hue", "k1", suggested_object_id="kitchen")
    await hass.async_block_till_done()
    assert back.entity_id != "light.kitchen"
    assert pages_of(store.get(made["id"])["spec"])[0]["tiles"] == [{"entity": back.entity_id, "uid": "hue:k1"}]


async def test_a_stale_id_on_load_is_the_uids_entity_now(hass, hass_storage):
    _registry(hass)
    design = copy.deepcopy(V1["data"]["designs"]["d8c9d0e1f"]) | {"format": FORMAT}
    design["spec"]["tiles"] = [{"entity": "light.gone_name", "uid": "hue:k1"}, {"entity": "light.x", "uid": "zz:9"}]
    hass_storage[KEY] = {"version": 1, "minor_version": 2, "key": KEY, "data": {"designs": {design["id"]: design}}}
    store = await _store(hass)
    assert store.get(design["id"])["spec"]["tiles"] == [
        {"entity": "light.kitchen", "uid": "hue:k1"},
        {"entity": "light.x", "uid": "zz:9"},  # gone from the registry: kept, for HA-11 to say so
    ]


async def test_a_save_takes_the_persons_pick(hass):
    """The editor changed the tile's entity but sent the old uid back: the pick wins, and its uid comes along."""
    _registry(hass)
    store = await _store(hass)
    made = await store.async_create({"name": "K", "spec": {"tiles": ["light.kitchen"]}})
    saved = await store.async_update(
        made["id"], {"spec": {"tiles": [{"entity": "light.pantry", "uid": "hue:k1"}]}}, made["rev"]
    )
    assert pages_of(saved["spec"])[0]["tiles"] == [{"entity": "light.pantry", "uid": "hue:p1"}]
    yaml = await store.async_update(
        made["id"], {"spec": {"tiles": [{"entity": "sensor.yaml_only", "uid": "hue:p1"}]}}, saved["rev"]
    )
    assert pages_of(yaml["spec"])[0]["tiles"] == [
        {"entity": "sensor.yaml_only"}
    ]  # no unique id: by its id, the old uid gone
    stale = await store.async_update(
        made["id"], {"spec": {"tiles": [{"entity": "light.renamed_away", "uid": "hue:k1"}]}}, yaml["rev"]
    )
    assert pages_of(stale["spec"])[0]["tiles"] == [
        {"entity": "light.kitchen", "uid": "hue:k1"}
    ]  # a stale id saved back


def test_migrate_steps_and_refuses_a_newer_format():
    design = {"name": "K", "spec": {"tiles": ["light.a"]}}
    migrate(design, {"light.a": "p:1"}.get, lambda _d, _u: None)
    assert design == {"name": "K", "format": BASE_FORMAT, "spec": {"tiles": [{"entity": "light.a", "uid": "p:1"}]}}
    with pytest.raises(ValueError, match="newer release"):
        migrate({"name": "K", "format": FORMAT + 1, "spec": {}}, {}.get, lambda _d, _u: None)


def test_bind_leaves_what_it_cannot_resolve():
    spec = {"pages": [{"tiles": [{"tile": "clock"}, "light.a", {"entity": "light.b", "uid": "p:2"}]}]}
    bind(spec, {}.get, lambda _d, _u: None)
    assert spec["pages"][0]["tiles"] == [{"tile": "clock"}, "light.a", {"entity": "light.b", "uid": "p:2"}]


async def test_a_newer_release_s_design_still_loads(hass, hass_storage):
    design = copy.deepcopy(V1["data"]["designs"]["d8c9d0e1f"]) | {"format": FORMAT + 1}
    hass_storage[KEY] = {"version": 1, "minor_version": 2, "key": KEY, "data": {"designs": {design["id"]: design}}}
    store = await _store(hass)
    assert store.get(design["id"])["format"] == FORMAT + 1
