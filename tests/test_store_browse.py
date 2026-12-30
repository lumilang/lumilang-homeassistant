"""The Store page's commands against a fake store answering with lumilang-fleet-api's own example bodies: browse, one
item and its ratings, rating, ports with candidates, the mapping check, and updates (HA-30, HA-76)."""

from __future__ import annotations

import json

import pytest

from custom_components.lumilang import store, store_ports
from custom_components.lumilang.lumilang import MOST_ENDS
from custom_components.lumilang.store_publish import bindings_file

from .fake_store import DOCUMENT, EXAMPLES, ITEM, OLD_VERSION, SAMPLE, TOKEN, VERSION, example

TEMP = {"device_class": "temperature", "unit_of_measurement": "°C", "friendly_name": "Garden thermometer"}


# --- the contract: the store's example bodies read as HA reads them -----------------------------------------------


def test_every_list_row_of_the_example_is_read_with_its_rating_ports_and_fork():
    rows = [store.row(r) for r in example("R1-items-list")["response"]["items"]]
    assert all(rows)
    first, fork = rows[0], rows[1]
    assert first["rating"] == {"avg": 4.4, "count": 17, "score": 4.25}
    assert first["installs"] == 41 and first["author"] == "ola" and first["version"] == VERSION
    assert {p["name"] for p in first["ports"]} == {"outdoor_temp", "weather", "lamp"}
    assert [p["direction"] for p in first["ports"]] == ["in", "in", "out"]
    assert first["ports"][1]["device_class"] is None
    assert fork["forked_from"]["item_id"] == ITEM and fork["forked_from"]["title"]


def test_a_row_keeps_only_the_kind_of_value_it_names():
    raw = example("R1-items-list")["response"]["items"][1]
    odd = {"item_id": [[]], "version_id": {}, "seq": [[]], "title": "t"}
    got = store.row({**raw, "forked_from": odd, "rating": {"count": [[]]}})
    assert got["forked_from"] == {"item_id": None, "version_id": None, "seq": None, "title": "t"}
    assert got["rating"] == {"avg": None, "count": 0, "score": None}


def test_the_example_bindings_file_parses_and_ours_validates_against_the_store_schema():
    ports = store_ports.parse_bindings_file(example("bindings"))
    assert [p["key"] for p in ports] == ["outdoor_temp", "weather", "lamp"]
    assert ports[0]["unit"] == "°C" and "attribute" not in ports[0] and ports[2]["required"] is False
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((EXAMPLES / "bindings.schema.json").read_text())
    ours = [{k: v for k, v in p.items() if k != "service"} for p in ports if p["direction"] == "in"]
    jsonschema.validate(bindings_file(ours), schema)
    jsonschema.validate(example("bindings"), schema)


def test_a_newer_bindings_format_is_refused_with_its_own_code():
    with pytest.raises(store_ports.PortsError) as err:
        store_ports.parse_bindings_file({"format": 2, "ports": []})
    assert err.value.code == "needs_newer"
    with pytest.raises(store_ports.PortsError) as err:
        store_ports.parse_bindings_file({"format": 1, "ports": [{"key": "Bad", "domain": "sensor"}]})
    assert err.value.path == "/ports/0/key"


async def test_a_design_in_which_too_many_lists_end_together_reaches_no_command(hass, store_env):
    """The document goes to the preview and a sample value to the mapping step: both are held to one limit."""
    new = "5c1e8b9d-2f4a-4e6b-8a7c-3d9e0f1a2b99"

    def nested(levels: int) -> list:
        value: list = [""]
        for _ in range(levels - 1):
            value = [value]
        return value

    for levels, refused in ((MOST_ENDS - 1, False), (MOST_ENDS, True)):  # and the object they lie in
        held = new[:-1] + str(int(refused))
        store_env.fake.add_version(held, ITEM, {**DOCUMENT, "x": nested(levels)}, SAMPLE, example("bindings"), seq=9)
        got = await store_env.ws("designs/store_document", version=held)
        assert (got.get("error") or {}).get("code") == ("bad_document" if refused else None)
        if not refused:
            assert got["result"]["state"] == SAMPLE  # a card draws the version's own sample values
        held = new[:-1] + str(2 + int(refused))
        sample = {**SAMPLE, "weather": nested(levels)}
        store_env.fake.add_version(held, ITEM, DOCUMENT, sample, example("bindings"), seq=9)
        got = await store_env.ws("store/ports", version=held)
        assert (got.get("error") or {}).get("code") == ("bad_document" if refused else None)


# --- browse --------------------------------------------------------------------------------------------------------


async def test_a_search_forwards_its_query_and_marks_what_this_home_can_bind(hass, store_env):
    hass.states.async_set("sensor.garden", "13", TEMP)
    got = (await store_env.ws("store/list", q="weather", sort="rating", board="epd-4.2"))["result"]
    assert got["state"] == "ok" and got["next"] == example("R1-items-list")["response"]["next"]
    asked = next(r for r in store_env.fake.requests if r["path"] == "/v1/items")
    assert asked["query"] == {"kind": "scene", "limit": "50", "q": "weather", "sort": "rating", "board": "epd-4.2"}
    assert asked["auth"] is None
    first = got["items"][0]
    assert first["missing_domains"] == ["weather"] and first["bindable"] is False  # no weather entity here
    assert got["items"][1]["bindable"] is True
    only = (await store_env.ws("store/list", q="weather", sort="rating", board="epd-4.2", bindable_only=True))["result"]
    assert [i["id"] for i in only["items"]] == [got["items"][1]["id"]]
    assert sum(r["path"] == "/v1/items" for r in store_env.fake.requests) == 1, "the same search is kept a minute"


async def test_an_unreachable_store_is_offline_not_an_error(hass, store_env):
    from custom_components.lumilang.ai import SETTINGS
    from custom_components.lumilang.const import CONF_STORE

    await hass.data[SETTINGS].async_set(**{CONF_STORE: "http://127.0.0.1:9"})
    got = (await store_env.ws("store/list"))["result"]
    assert got["state"] == "offline" and got["items"] == []


async def test_the_page_chooses_a_store_itself_lumilangs_or_a_typed_one(
    hass, store_env, hass_ws_client, hass_read_only_access_token
):
    """The store page's own button and address field; the store is asked nothing until listed."""  # @req HA-30
    from custom_components.lumilang.ai import SETTINGS
    from custom_components.lumilang.const import CONF_STORE

    await hass.data[SETTINGS].async_set(**{CONF_STORE: None})
    assert (await store_env.ws("store/list"))["result"]["state"] == "off"
    asked = len(store_env.fake.requests)
    assert (await store_env.ws("store/use"))["success"]
    assert hass.data[SETTINGS].data[CONF_STORE] == "https://lumilang.ai"
    assert len(store_env.fake.requests) == asked  # choosing asks the store nothing
    assert (await store_env.ws("store/use", url="lumilang.ai"))["error"]["code"] == "store_address_invalid"
    assert hass.data[SETTINGS].data[CONF_STORE] == "https://lumilang.ai"  # a refused address changes nothing
    assert (await store_env.ws("store/use", url=f" {store_env.base} "))["success"]
    assert (await store_env.ws("store/list"))["result"]["state"] == "ok"
    guest = await hass_ws_client(hass, hass_read_only_access_token)
    await guest.send_json_auto_id({"type": "lumilang/store/use", "url": "https://elsewhere.test"})
    assert (await guest.receive_json())["error"]["code"] == "unauthorized"
    assert hass.data[SETTINGS].data[CONF_STORE] == store_env.base


async def test_an_item_comes_with_versions_ratings_and_my_rating_when_linked(hass, store_env):
    got = (await store_env.ws("store/item", item=ITEM))["result"]
    assert got["account"] is False and got["mine"] is None
    assert [v["seq"] for v in got["item"]["versions"]][:2] == [3, 2]
    assert got["item"]["versions"][0]["changelog"] == "Bigger digits."
    assert got["ratings"]["summary"]["hist"] == [0, 1, 1, 5, 10]
    assert got["ratings"]["ratings"][0]["id"] and got["ratings"]["ratings"][1]["author"] is None
    store_env.fake.has_ratings = False
    store_env.link()
    store_env.fake.used.add((ITEM, "install"))
    assert (await store_env.ws("store/rate", item=ITEM, stars=4))["success"]
    got = (await store_env.ws("store/item", item=ITEM))["result"]
    assert got["ratings"] is None and got["account"] is True and got["mine"]["stars"] == 4


# --- rating --------------------------------------------------------------------------------------------------------


async def test_rating_needs_an_account_then_a_use_and_never_ones_own(hass, store_env):
    assert (await store_env.ws("store/rate", item=ITEM, stars=5))["error"]["code"] == "no_account"
    store_env.link()
    assert (await store_env.ws("store/rate", item=ITEM, stars=5))["error"]["code"] == "store-rating-needs-use"
    store_env.fake.used.add((ITEM, "install"))
    got = await store_env.ws("store/rate", item=ITEM, stars=5, comment="  Clear.  ")
    assert got["result"]["stars"] == 5
    put = [r for r in store_env.fake.requests if r["method"] == "PUT"][-1]
    assert put["body"] == {"stars": 5, "comment": "Clear."} and put["auth"] == f"Bearer {TOKEN}"
    assert (await store_env.ws("store/unrate", item=ITEM))["result"] == {}
    store_env.fake.own.add(ITEM)
    assert (await store_env.ws("store/rate", item=ITEM, stars=1))["error"]["code"] == "store-rating-own-item"
    assert (await store_env.ws("store/rate", item=ITEM, stars=6))["error"]["code"] == "invalid_format"


# --- ports and the check -------------------------------------------------------------------------------------------


async def test_ports_rank_this_homes_entities_and_pick_one_only_when_it_stands_out(hass, store_env):
    hass.states.async_set("sensor.garden", "13", TEMP)
    hass.states.async_set("sensor.cellar_humidity", "60", {"device_class": "humidity", "unit_of_measurement": "%"})
    hass.states.async_set("weather.home", "sunny", {})
    hass.states.async_set("weather.other", "rainy", {})
    got = (await store_env.ws("store/ports", version=VERSION, panel_id="disp-b2"))["result"]
    assert got["source"] == "bindings"
    ports = {p["key"]: p for p in got["ports"]}
    temp = ports["outdoor_temp"]
    assert [c["entity_id"] for c in temp["candidates"]] == ["sensor.garden"]
    assert temp["candidates"][0]["why"] == ["domain", "device_class", "unit"]
    assert temp["auto"] == "sensor.garden" and temp["sample"] == 12.5
    assert "auto" not in ports["weather"], "two weather entities: the person picks"
    assert ports["lamp"]["candidates"] == [] and ports["lamp"]["direction"] == "out"


async def test_a_safety_entity_is_offered_only_to_a_port_naming_it_and_never_picked(hass):
    hass.states.async_set("cover.garage", "closed", {"device_class": "garage"})
    hass.states.async_set("cover.blind", "open", {"device_class": "blind"})
    plain = {"key": "cover", "direction": "in", "domain": "cover", "required": True}
    found, auto = store_ports.candidates(hass, plain)
    assert [c["entity_id"] for c in found] == ["cover.blind"] and auto is None, "cover is a safety domain"
    garage = {**plain, "device_class": "garage"}
    found, auto = store_ports.candidates(hass, garage)
    assert [c["entity_id"] for c in found] == ["cover.garage"] and auto is None
    assert store_ports.check(hass, [plain], {"cover": "cover.garage"})[0]["code"] == "safety_class"


async def test_the_check_blocks_a_missing_required_port_and_warns_about_units(hass, store_env):
    hass.states.async_set("sensor.f", "55", {**TEMP, "unit_of_measurement": "°F"})
    hass.states.async_set("light.desk", "on", {})
    got = (await store_env.ws("store/check", version=VERSION, mapping={"outdoor_temp": "sensor.f"}))["result"]
    codes = {(f["port"], f["code"], f["level"]) for f in got["findings"]}
    assert ("weather", "missing_required", "error") in codes and got["ok"] is False
    unit = next(f for f in got["findings"] if f["code"] == "unit_mismatch")
    assert unit["detail"] == {"have": "°F", "want": "°C"} and unit["level"] == "warning"
    got = (await store_env.ws("store/check", version=VERSION, mapping={"weather": "light.desk"}))["result"]
    assert any(f["code"] == "wrong_domain" for f in got["findings"])


async def test_a_version_without_bindings_falls_back_to_its_state_keys_all_optional(hass, store_env):
    got = (await store_env.ws("store/ports", version=OLD_VERSION))["result"]
    assert got["source"] == "state_keys"
    assert {p["key"]: (p["required"], p.get("sample")) for p in got["ports"]} == {
        "outdoor_temp": (False, 12.5),
        "weather": (False, "sunny"),
    }
    assert (await store_env.ws("store/check", version=OLD_VERSION, mapping={}))["result"]["ok"] is True
