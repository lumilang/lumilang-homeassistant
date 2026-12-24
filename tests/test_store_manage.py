"""An installed store design after the install (HA-76, HA-30): an update carries the earlier mapping and asks only
new or changed ports, a re-map rewrites only the bindings, a removal deletes both files and puts the panels back on
their room, My shares lists what the account shared and makes one private again, and a share link opens an
unlisted design that installs through the link alone (store E2E 2026-10-13, B5 and the flows planned but missing)."""

from __future__ import annotations

import copy
from pathlib import Path

from homeassistant.util.yaml import parse_yaml

from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.files import FILES, SCREENS_DIR

from .fake_store import DOCUMENT, ITEM, OLD_VERSION, SHARE_TOKEN, SHARED_ITEM, SHARED_VERSION, VERSION

TEMP = {"device_class": "temperature", "unit_of_measurement": "°C"}
NEWER = "6f2a3b4c-5d6e-4f70-8a91-a2b3c4d5e6f7"
MAPPING = {"outdoor_temp": "sensor.garden", "weather": "weather.home"}


def _folder(hass) -> Path:
    return Path(hass.config.path(*SCREENS_DIR))


def _side(hass, stem="weather") -> dict:
    return parse_yaml((_folder(hass) / f"{stem}.lumi.yaml").read_text())


def _entities(hass) -> None:
    hass.states.async_set("sensor.garden", "13", TEMP)
    hass.states.async_set("sensor.balcony", "11", TEMP)
    hass.states.async_set("weather.home", "sunny", {})


async def _install(env, version=VERSION, item=ITEM, **kw):
    return await env.ws("designs/store_install", item=item, version=version, panel_id="disp-b2", name="Weather", **kw)


def _newer(env, bindings=None) -> None:
    """The store releases seq 4 of the item; `bindings` (default: the same ports) is its bindings.json."""
    fake = env.fake
    fake.add_version(NEWER, ITEM, DOCUMENT, {"outdoor_temp": 12.5}, bindings or fake.bindings, seq=4)
    fake.item["latest"] = {**fake.item["latest"], "id": NEWER, "seq": 4, "label": "1.3.0"}
    fake.item["versions"] = [
        {**fake.item["versions"][0], "id": NEWER, "seq": 4, "label": "1.3.0", "changelog": "Calmer."},
        *fake.item["versions"],
    ]


async def test_an_update_carries_the_mapping_and_asks_only_new_or_changed_ports(hass, store_env):
    _entities(hass)
    await _install(store_env, mapping=MAPPING)
    _newer(store_env)
    (one,) = (await store_env.ws("store/updates"))["result"]["updates"]
    assert one["mapping"] == MAPPING, "the earlier choices travel with the update"
    assert one["new_ports"] == [], "the same ports: nothing to ask"
    assert one["panel_ids"] == ["disp-b2"] and one["title"] == "Weather (e-paper)"
    listed = (await store_env.ws("store/list"))["result"]["items"][0]
    assert listed["installed"]["mapping"] == MAPPING and listed["installed"]["panel_ids"] == ["disp-b2"]


async def test_a_changed_unit_or_a_new_port_is_asked_again(hass, store_env):
    _entities(hass)
    await _install(store_env, mapping=MAPPING)
    ports = copy.deepcopy(store_env.fake.bindings["ports"])
    ports[0]["unit"] = "°F"
    _newer(store_env, {"format": 1, "ports": ports})
    (one,) = (await store_env.ws("store/updates"))["result"]["updates"]
    assert one["new_ports"] == ["outdoor_temp"] and one["mapping"] == MAPPING


async def test_the_updates_are_asked_again_after_an_install(hass, store_env):
    _entities(hass)
    await _install(store_env, version=OLD_VERSION)
    assert len((await store_env.ws("store/updates"))["result"]["updates"]) == 1
    await _install(store_env, mapping=MAPPING)
    assert (await store_env.ws("store/updates"))["result"]["updates"] == [], "not the list from before the update"


async def test_a_remap_rewrites_only_the_bindings(hass, store_env):
    _entities(hass)
    await _install(store_env, mapping=MAPPING)
    doc_before = (_folder(hass) / "weather.lumi.json").read_bytes()
    pin = _side(hass)["store"]
    got = await store_env.ws(
        "store/remap", file="weather.lumi.json", mapping={**MAPPING, "outdoor_temp": "sensor.balcony"}
    )
    assert got["result"]["unmapped"] == []
    side = _side(hass)
    assert side["bindings"]["outdoor_temp"]["entity_id"] == "sensor.balcony" and side["store"] == pin
    assert (_folder(hass) / "weather.lumi.json").read_bytes() == doc_before
    bad = await store_env.ws("store/remap", file="weather.lumi.json", mapping={"outdoor_temp": "sensor.garden"})
    assert bad["error"]["code"] == "mapping_invalid" and "weather: missing_required" in bad["error"]["message"]
    assert _side(hass)["bindings"]["outdoor_temp"]["entity_id"] == "sensor.balcony", "an error writes nothing"


async def test_only_a_store_install_can_be_remapped_or_removed(hass, store_env):
    _folder(hass).mkdir(parents=True, exist_ok=True)
    (_folder(hass) / "mine.lumi.json").write_text('{"lumilang": 1, "root": {"type": "label", "text": "hi"}}')
    await hass.data[FILES].async_poll()
    for cmd, kw in (("store/remap", {"mapping": {}}), ("store/remove", {})):
        got = await store_env.ws(cmd, file="mine.lumi.json", **kw)
        assert got["error"]["code"] == "not_store", cmd
    assert (_folder(hass) / "mine.lumi.json").exists()


async def test_remove_deletes_both_files_and_the_panel_goes_back_to_its_room(hass, store_env, panel_entry):
    _entities(hass)
    await _install(store_env, mapping=MAPPING)
    panel = panel_entry.runtime_data
    assert panel.file == "weather.lumi.json"
    got = (await store_env.ws("store/remove", file="weather.lumi.json"))["result"]
    assert got == {"removed": ["weather.lumi.json", "weather.lumi.yaml"], "panels": ["disp-b2"], "kept": []}
    assert not any(_folder(hass).iterdir())
    assert panel.file is None and panel.current_screen == "room"
    assert (await store_env.ws("store/list"))["result"]["items"][0]["installed"] is None


async def test_my_shares_list_each_item_with_its_link_and_unlist_makes_it_private(hass, store_env):
    assert (await store_env.ws("store/shares"))["error"]["code"] == "no_account"
    store_env.link()
    (one,) = (await store_env.ws("store/shares"))["result"]["items"]
    assert one["visibility"] == "unlisted" and one["share_url"].endswith("/v1/s/Q2xhdWRlU2hhcmVUb2tlbjAx")
    assert one["submission"]["target"] == "public" and one["submission"]["approve_url"].startswith("https://")
    assert (await store_env.ws("store/unlist", item_id=one["id"]))["result"] == {"visibility": "private"}
    (patch,) = [r for r in store_env.fake.requests if r["method"] == "PATCH"]
    assert patch["body"] == {"visibility": "private"} and patch["auth"]
    (again,) = (await store_env.ws("store/shares"))["result"]["items"]
    assert again["visibility"] == "private" and again["share_url"] is None


async def test_a_share_link_opens_an_unlisted_design_that_installs_through_the_link(hass, store_env):
    _entities(hass)
    link = f"{store_env.base}/v1/s/{SHARE_TOKEN}"
    item = (await store_env.ws("store/open_share", url=link))["result"]["item"]
    assert item["id"] == SHARED_ITEM and item["version"] == SHARED_VERSION and item["share"] == SHARE_TOKEN
    assert [p["name"] for p in item["ports"]] == ["outdoor_temp", "weather", "lamp"]
    ports = (await store_env.ws("store/ports", version=SHARED_VERSION))["result"]
    assert ports["source"] == "bindings"
    got = (await _install(store_env, version=SHARED_VERSION, item=SHARED_ITEM, mapping=MAPPING))["result"]
    assert got["shown"] is True and _side(hass)["store"]["share"] == SHARE_TOKEN
    (mine,) = (await store_env.ws("store/installed"))["result"]["installed"]
    assert mine["file"] == "weather.lumi.json" and mine["share"] == SHARE_TOKEN, "listed although it has no card"
    assert mine["mapping"] == MAPPING and mine["panel_ids"] == ["disp-b2"]
    paths = [r["path"] for r in store_env.fake.requests]
    assert f"/v1/versions/{SHARED_VERSION}" not in paths and all(
        p.startswith(f"/v1/s/{SHARE_TOKEN}") for p in paths if "/blobs/" in p
    ), "an unlisted design is read only under its link"
    # Re-map reads it under the link again, from the token in its pin.
    hass.data[DOMAIN]["store"]._shared.clear()
    remap = await store_env.ws(
        "store/remap", file="weather.lumi.json", mapping={**MAPPING, "outdoor_temp": "sensor.balcony"}
    )
    assert remap["success"], remap


async def test_the_item_sheet_of_a_shared_design_comes_from_its_link(hass, store_env):
    await store_env.ws("store/open_share", url=f"{store_env.base}/v1/s/{SHARE_TOKEN}")
    got = (await store_env.ws("store/item", item=SHARED_ITEM, share=SHARE_TOKEN))["result"]
    assert got["item"]["id"] == SHARED_ITEM and [p["name"] for p in got["item"]["ports"]] == [
        "outdoor_temp",
        "weather",
        "lamp",
    ]
    assert [v["id"] for v in got["item"]["versions"]] == [SHARED_VERSION] and got["item"]["description"] is not None
    assert got["mine"] is None and got["account"] in (True, False)
    # The link must belong to that item, and an item with no link is not served by the public route.
    wrong = await store_env.ws("store/item", item=ITEM, share=SHARE_TOKEN)
    assert wrong["error"]["code"] == "not_found"
    paths = [r["path"] for r in store_env.fake.requests]
    assert f"/v1/items/{SHARED_ITEM}" not in paths, "an unlisted item is read under its link only"


async def test_a_share_install_keeps_its_mapping_and_can_be_remapped_after_the_link_moved_on(hass, store_env):
    _entities(hass)
    await store_env.ws("store/open_share", url=SHARE_TOKEN)
    await _install(store_env, version=SHARED_VERSION, item=SHARED_ITEM, mapping=MAPPING)
    newer = "9f3a4b5c-6d7e-4f80-8a92-a3b4c5d6e7f8"
    ports = copy.deepcopy(store_env.fake.bindings["ports"])
    ports.append({"key": "wind", "direction": "in", "domain": "sensor", "required": False})
    store_env.fake.add_version(newer, SHARED_ITEM, DOCUMENT, {"outdoor_temp": 1}, {"format": 1, "ports": ports}, seq=2)
    store_env.fake.shared[SHARE_TOKEN] = newer  # the link serves only its newest version
    hass.data[DOMAIN]["store"]._shared.clear()
    (one,) = (await store_env.ws("store/updates"))["result"]["updates"]
    assert one["mapping"] == MAPPING and one["new_ports"] == ["wind"], "only the new port is asked, not every port"
    assert "ports" not in one["pin"]
    # Re-map works on the installed version although the link no longer serves it.
    remap = await store_env.ws(
        "store/remap", file="weather.lumi.json", mapping={**MAPPING, "outdoor_temp": "sensor.balcony"}
    )
    assert remap["success"], remap
    (mine,) = (await store_env.ws("store/installed"))["result"]["installed"]
    assert mine["mapping"]["outdoor_temp"] == "sensor.balcony" and "ports" not in mine


async def test_a_share_link_must_be_to_this_store_and_be_a_link(hass, store_env):
    other = await store_env.ws("store/open_share", url=f"https://elsewhere.example/v1/s/{SHARE_TOKEN}")
    assert other["error"]["code"] == "other_store"
    assert (await store_env.ws("store/open_share", url="hello"))["error"]["code"] == "bad_link"
    gone = await store_env.ws("store/open_share", url="ZZZZZZZZZZZZZZZZZZZZZZZZ")
    assert gone["error"]["code"] == "not_found"
    assert not any(r["path"].startswith("/v1/s/") and "elsewhere" in r["path"] for r in store_env.fake.requests)


async def test_an_install_says_whether_the_panel_is_online(hass, store_env, panel_entry):
    _entities(hass)
    got = (await _install(store_env, mapping=MAPPING))["result"]
    assert got["online"] is (panel_entry.runtime_data.data.online is True)
