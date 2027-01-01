"""Designs bind tiles by the entity registry's unique id, and migrate forward from older formats."""  # @req HA-5

from __future__ import annotations

import copy
import json
from pathlib import Path

from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import FORMAT, DesignStore, bind, migrate, pages_of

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


def test_migrate_binds_a_design_and_refuses_a_newer_format():
    design = {"name": "K", "format": FORMAT, "spec": {"tiles": ["light.a"]}}
    migrate(design, {"light.a": "p:1"}.get, lambda _d, _u: None)
    assert design == {"name": "K", "format": FORMAT, "spec": {"tiles": [{"entity": "light.a", "uid": "p:1"}]}}
    with pytest.raises(ValueError, match="newer release"):
        migrate({"name": "K", "format": FORMAT + 1, "spec": {}}, {}.get, lambda _d, _u: None)


def test_bind_leaves_what_it_cannot_resolve():
    spec = {"pages": [{"tiles": [{"tile": "clock"}, "light.a", {"entity": "light.b", "uid": "p:2"}]}]}
    bind(spec, {}.get, lambda _d, _u: None)
    assert spec["pages"][0]["tiles"] == [{"tile": "clock"}, "light.a", {"entity": "light.b", "uid": "p:2"}]
