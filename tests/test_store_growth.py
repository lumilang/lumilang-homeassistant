"""Make it yours with credit (HA-284), what panels show (HA-285), our pick, the starters and photos (HA-286)."""

from __future__ import annotations

from datetime import timedelta
import hashlib
import json
from pathlib import Path

from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import parse_yaml
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang.assist_history import HISTORY
from custom_components.lumilang.designs import DESIGNS
from custom_components.lumilang.files import FILES, SCREENS_DIR
from custom_components.lumilang.share_source import DESIGN_FILE
from custom_components.lumilang.showings import SETTLE, SHOWINGS

from .conftest import fire
from .fake_store import ITEM, SHARE_TOKEN, SHARED_ITEM, SHARED_VERSION, VERSION

TEMP = {"device_class": "temperature", "unit_of_measurement": "°C"}
MAPPING = {"outdoor_temp": "sensor.garden", "weather": "weather.home"}
BASED = {"title": "Sky", "author": "ada", "url": "/d/abc-sky", "gone": False}


def _entities(hass) -> None:
    hass.states.async_set("sensor.garden", "13", TEMP)
    hass.states.async_set("weather.home", "sunny", {})


def _side(hass, stem: str) -> dict:
    return parse_yaml(Path(hass.config.path(*SCREENS_DIR), f"{stem}.lumi.yaml").read_text())


def _uses(env) -> list[str]:
    return [r["body"]["kind"] for r in env.fake.requests if r["path"].endswith("/uses")]


async def _make(env, **kw):
    return await env.ws("store/make", item=ITEM, version=VERSION, name="My weather", mapping=MAPPING, **kw)


async def test_rows_carry_the_credit_the_count_and_the_photo_page(hass, store_env):
    """@req HA-284 @req HA-285 @req HA-286"""
    fake = store_env.fake
    fake.list["items"][0].update(based_on=BASED, on_panels=3)
    fake.item.update(based_on={"gone": True}, on_panels=1, made_url="/d/1-x/made", made_count=2)
    (first, *_) = (await store_env.ws("store/list"))["result"]["items"]
    assert first["on_panels"] == 3 and first["used_here"] is False
    assert first["based_on"] == {**BASED, "url": f"{store_env.base}/d/abc-sky"}
    item = (await store_env.ws("store/item", item=ITEM))["result"]["item"]
    assert item["based_on"] == {"title": None, "author": None, "url": None, "gone": True}
    assert item["made_url"] == f"{store_env.base}/d/1-x/made" and item["made_count"] == 2
    fake.item.update(made_url="javascript:alert(1)")
    assert (await store_env.ws("store/item", item=ITEM))["result"]["item"]["made_url"] is None


async def test_a_copy_goes_to_the_panel_and_opens_under_design_with_ai(hass, store_env, panel_entry):
    """@req HA-284"""
    _entities(hass)
    store_env.link()
    got = (await _make(store_env, panel_id="disp-b2"))["result"]
    await hass.async_block_till_done(wait_background_tasks=True)
    assert got["file"] == "my-weather.lumi.json" and got["shown"] is True
    assert "_copy" not in got
    entry = hass.data[HISTORY].get(got["entry_id"])
    link = entry["source"]["copy"]
    assert entry["source"] == {"item": ITEM, "version": VERSION, "copy": link}
    assert entry["screen"] == {"kind": "file", "id": "my-weather.lumi.json", "name": "my-weather"}
    assert sorted(_uses(store_env)) == ["install", "remix"]
    said = (await store_env.ws("assist/ports", entry_id=entry["id"]))["result"]
    assert said["based_on"]["title"] == "Weather (e-paper)"
    assert said["based_on"]["license"] == "CC-BY-4.0"  # so the sheet does not offer CC0 for a copy
    shared = await store_env.ws("store/publish", entry_id=entry["id"], title="Mine")
    assert shared["success"], shared
    (create,) = (r["body"] for r in store_env.fake.requests if r["path"] == "/v1/items" and r["method"] == "POST")
    assert create["forked_from_version_id"] == VERSION


async def test_a_copy_is_made_with_no_panel(hass, store_env):
    """@req HA-284"""
    _entities(hass)
    store_env.link()
    got = (await _make(store_env))["result"]
    await hass.async_block_till_done(wait_background_tasks=True)
    assert got["shown"] is False and got["online"] is False and got["panel_id"] is None and got["entry_id"]
    side = _side(hass, "my-weather")
    assert side["bindings"]["outdoor_temp"]["entity_id"] == "sensor.garden"
    assert _uses(store_env) == ["remix"], "nothing shows it: no install"


async def test_an_install_still_needs_its_panel(hass, store_env):
    got = await store_env.ws("designs/store_install", item=ITEM, version=VERSION, panel_id="nope", name="x")
    assert got["error"]["code"] == "no_panel"


async def _share_tile_design(hass, env) -> None:
    """A tile design as the fake store holds it for whoever has the link."""
    hass.states.async_set("light.hall_ceiling", "on")
    made = await hass.data[DESIGNS].async_create(
        {"name": "Hall", "spec": {"tiles": [{"entity": "light.hall_ceiling"}]}}
    )
    got = (await env.ws("assist/ports", source={"kind": "design", "id": made["id"]}))["result"]
    env.fake.add_version(SHARED_VERSION, SHARED_ITEM, got["document"], got["state"], None, seq=1)
    raw = json.dumps(got["design"]).encode()
    sha = hashlib.sha256(raw).hexdigest()
    env.fake.blobs[sha] = raw
    env.fake.versions[SHARED_VERSION]["files"].append(
        {"path": DESIGN_FILE, "role": "generator", "sha256": sha, "size": len(raw)}
    )


async def _adopt_tile_design(hass, env, command: str = "store/make", **kw):
    await _share_tile_design(hass, env)
    item = (await env.ws("store/open_share", url=f"{env.base}/d/k/{SHARE_TOKEN}"))["result"]["item"]
    return (
        await env.ws(
            command,
            item=item["id"],
            version=item["version"],
            name="My hall",
            mapping={"light_1": "light.hall_ceiling"},
            **kw,
        )
    )["result"]


@pytest.mark.parametrize("command", ["store/make", "designs/store_install"])
async def test_a_tile_design_remembers_what_it_came_from(hass, store_env, panel_entry, command):
    """@req HA-284"""
    store_env.link()
    got = await _adopt_tile_design(hass, store_env, command, panel_id="disp-b2")
    source = {"kind": "design", "id": got["design_id"]}
    said = (await store_env.ws("assist/ports", source=source))["result"]
    assert said["based_on"]["title"] == "Shared weather"
    assert said["based_on"]["license"] == "CC-BY-4.0"  # read from the link's version list
    assert (await store_env.ws("store/publish", source=source, title="Mine"))["success"]
    create = [r["body"] for r in store_env.fake.requests if r["path"] == "/v1/items" and r["method"] == "POST"][-1]
    assert create["forked_from_version_id"] == SHARED_VERSION


async def test_a_tile_copy_is_made_with_no_panel(hass, store_env):
    """@req HA-284"""
    got = await _adopt_tile_design(hass, store_env)
    assert got["design_id"] in hass.data[DESIGNS] and got["panel_id"] is None and got["shown"] is False


def _online(hass, panel_entry):
    """The panel is there and says it built what it was sent."""
    panel = panel_entry.runtime_data
    fire(hass, "up/status", "online")
    panel._update(online=True)
    fire(hass, "up/lumilang/report", {"t": "built", "id": panel.screen["document"]["id"]})


async def test_a_panel_is_told_only_while_it_shows_the_version_unchanged(hass, store_env, panel_entry):
    """@req HA-285"""
    _entities(hass)
    store_env.link()
    await store_env.ws(
        "designs/store_install", item=ITEM, version=VERSION, panel_id="disp-b2", name="w", mapping=MAPPING
    )
    panel, showings = panel_entry.runtime_data, hass.data[SHOWINGS]
    assert await showings.async_listed() == [], "nothing built yet"
    _online(hass, panel_entry)
    await hass.async_block_till_done()
    (one,) = await showings.async_listed()
    assert one["version_id"] == VERSION and len(one["panel"]) == 32
    assert panel.panel_id not in json.dumps(one)
    panel.preview = object()
    assert await showings.async_listed() == [], "a preview is on it"
    panel.preview = None
    panel._update(online=False)
    assert await showings.async_listed() == []
    panel._update(online=True)
    file = hass.data[FILES].folder / "w.lumi.json"
    file.write_bytes(file.read_bytes() + b"\n")
    assert await showings.async_listed() == [], "a changed copy does not count for the original"


async def test_a_tile_design_counts_until_it_is_changed(hass, store_env, panel_entry):
    """@req HA-285"""
    store_env.link()
    got = await _adopt_tile_design(hass, store_env, panel_id="disp-b2")
    _online(hass, panel_entry)
    await hass.async_block_till_done()
    showings = hass.data[SHOWINGS]
    (one,) = await showings.async_listed()
    assert one["version_id"] == SHARED_VERSION
    await hass.data[DESIGNS].async_update(got["design_id"], {"spec": {"tiles": [{"tile": "clock"}]}})
    await hass.async_block_till_done()
    _online(hass, panel_entry)
    assert await showings.async_listed() == []


async def _later(hass, seconds: float) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done(wait_background_tasks=True)


async def _installed_and_built(hass, env, panel_entry) -> None:
    _entities(hass)
    env.link()
    await env.ws("designs/store_install", item=ITEM, version=VERSION, panel_id="disp-b2", name="w", mapping=MAPPING)
    _online(hass, panel_entry)
    await hass.async_block_till_done()


async def test_the_report_goes_ten_minutes_after_a_change_and_once_a_day(hass, store_env, panel_entry):
    """@req HA-285"""
    await _installed_and_built(hass, store_env, panel_entry)
    hass.data[SHOWINGS].changed()
    await _later(hass, SETTLE + 1)
    assert len(store_env.fake.showings) == 1
    hass.data[SHOWINGS].changed()
    await _later(hass, 2 * SETTLE + 2)
    assert len(store_env.fake.showings) == 1, "nothing new to say"
    await _later(hass, 86400 + 1)
    assert len(store_env.fake.showings) == 2, "the daily one says it again"


async def test_switched_off_nothing_is_sent(hass, store_env, panel_entry):
    """@req HA-285"""
    await _installed_and_built(hass, store_env, panel_entry)
    got = (await store_env.ws("store/counting"))["result"]
    assert got == {"on": True, "said": False, "available": True}
    got = (await store_env.ws("store/counting", on=False, said=True))["result"]
    assert got == {"on": False, "said": True, "available": True}
    await hass.data[SHOWINGS].async_report(daily=True)
    assert store_env.fake.showings == []


async def test_without_an_account_or_with_an_older_store_nothing_is_counted(hass, store_env, panel_entry):
    """@req HA-285"""
    assert (await store_env.ws("store/counting"))["result"]["available"] is False
    await _installed_and_built(hass, store_env, panel_entry)
    store_env.fake.counts = False
    await hass.data[SHOWINGS].async_report(daily=True)
    assert (await store_env.ws("store/counting"))["result"]["available"] is False


async def test_the_pick_and_the_starters_come_in_the_persons_language(hass, store_env):
    """@req HA-286"""
    fake = store_env.fake
    got = (await store_env.ws("store/picks", lang="de"))["result"]
    assert got == {"pick": None, "current": False, "starters": [], "absent": True}, "a store from before picks"
    row = {**fake.list["items"][0], "title": "Uhr", "pick": "starter"}
    fake.picks = {"pick": row, "current": False, "starters": [row, {"id": "nonsense"}]}
    got = (await store_env.ws("store/picks", lang="de"))["result"]
    assert got["absent"] is False and got["current"] is False and got["pick"]["title"] == "Uhr"
    assert [r["title"] for r in got["starters"]] == ["Uhr"] and got["starters"][0]["used_here"] is False
    assert fake.requests[-1]["query"] == {"lang": "de"}


async def test_my_shares_say_where_the_photos_are(hass, store_env):
    """@req HA-286"""
    store_env.link()
    store_env.fake.me_items["items"][0].update(
        on_panels=4, made_count=2, made_url="https://store.example/d/1-x/made", based_on=BASED
    )
    (one, *_) = (await store_env.ws("store/shares"))["result"]["items"]
    assert one["made_count"] == 2 and one["made_url"] == "https://store.example/d/1-x/made"
    assert one["on_panels"] == 4 and one["based_on"]["author"] == "ada"


async def test_a_duplicate_of_a_copy_keeps_its_credit(hass, store_env):
    """@req HA-284"""
    store_env.link()
    got = await _adopt_tile_design(hass, store_env)
    twin = (await store_env.ws("designs/duplicate", design_id=got["design_id"]))["result"]
    source = {"kind": "design", "id": twin["id"]}
    said = (await store_env.ws("assist/ports", source=source))["result"]
    assert said["based_on"]["title"] == "Shared weather"


async def test_an_assistants_edit_of_a_copy_keeps_its_credit(hass, store_env):
    """@req HA-284"""
    _entities(hass)
    store_env.link()
    got = (await _make(store_env))["result"]
    history = hass.data[HISTORY]
    first = history.get(got["entry_id"])
    edited = {**first["document"], "title": "Changed by an assistant"}
    later = await history.async_add("otherlnk", edited, [], [], None, screen=first["screen"])
    assert later["source"] == first["source"]
    other = await history.async_add("otherlnk", {**edited, "title": "Another"}, [], [], None)
    assert other["source"] is None, "a screen of its own names nobody"
    await history.async_delete(first["id"])
    await history.async_delete(later["id"])
    again = await history.async_add("otherlnk", {**edited, "title": "Later"}, [], [], None, screen=first["screen"])
    assert again["source"] is None
    said = (await store_env.ws("assist/ports", entry_id=again["id"]))["result"]
    assert said["based_on"]["title"] == "Weather (e-paper)", "the screen file still says whose it is"


async def test_a_kept_edit_of_a_copy_still_credits_its_author(hass, store_env):
    """@req HA-284"""
    _entities(hass)
    store_env.link()
    got = (await _make(store_env))["result"]
    history = hass.data[HISTORY]
    first = history.get(got["entry_id"])
    edited = {**first["document"], "title": "Changed by an assistant"}
    later = await history.async_add("otherlnk", edited, [], [], None, screen=first["screen"])
    review = (await store_env.ws("claim/review", entry_id=later["id"]))["result"]
    made = (await store_env.ws("claim/apply", claim_id=review["claim_id"], mode="new", name="Kept copy"))["result"]
    await hass.async_block_till_done()
    said = (await store_env.ws("assist/ports", source={"kind": "file", "id": made["files"][0]["file"]}))["result"]
    assert said["based_on"]["title"] == "Weather (e-paper)"
