"""A panel's firmware update entity against a fake panel: an install it takes, one it rolls back, one it refuses, the
links that serve the bundle, the retained word that HA manages the panel's firmware (OTA-24), and the feed at
lumilang.ai/install/firmware/ the bundle comes from (HA-104).
@req HA-104 @req OTA-24
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from unittest.mock import AsyncMock

from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang import firmware, firmware_feed
from custom_components.lumilang.const import CONF_FIRMWARE_FEED_OFF

from .conftest import fire, published

OLD, NEW = "0.1.2+aaaaaaaa.1111111", "0.1.3+bbbbbbbb.2222222"
ENTITY = "update.kitchen_panel_firmware_update"
IMAGE = b"\xe9" + bytes(4095)
RELEASE_KEY, DEV_KEY = "8ce574537448fb85", "c257ee966f7ddaef"  # health `ota_key`, as a manifest's rows name them


@pytest.fixture
def announce(announce) -> dict:
    return {**announce, "model": "esp32s3", "fw": OLD}


def signed(version: str = NEW, **more) -> bytes:
    """A feed manifest as the install page publishes it: the JSON, then its signature line."""
    return (
        json.dumps(
            {
                "version": version,
                "url": "panel-ota-esp32s3.bin",
                "target": "esp32s3",
                "notes": "built from 2222222",
                "images": [
                    {"key": "release", "digest": RELEASE_KEY, "url": "panel-ota-esp32s3.bin"},
                    {"key": "dev", "digest": DEV_KEY, "url": "panel-ota-esp32s3-dev.bin"},
                ],
                "chips": {"esp32p4": {"version": "9.9.9", "url": "panel-ota-esp32p4.bin"}},
                **more,
            },
            separators=(",", ":"),
        )
        + "\nsig 00ff\n"
    ).encode()


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def fill(folder: Path, files: dict[str, bytes], origin: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    pins = {name: {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)} for name, data in files.items()}
    (folder / "bundle.json").write_text(json.dumps({"origin": origin, "files": pins}))


@pytest.fixture
def bundle_folder(hass):
    """A bundle a person filled by hand: the signed manifest, its image, and their pins. The feed never replaces it."""
    folder = Path(hass.config.path(firmware.FOLDER_NAME))
    fill(folder, {"firmware.json": signed(), "panel-ota-esp32s3.bin": IMAGE}, "https://example.invalid/")
    return folder


@pytest.fixture
def feed(hass, monkeypatch):
    """The feed's files by name; a name not in it answers 404. `calls` lists what was asked."""
    site: dict[str, bytes] = {"firmware.json": signed(), "panel-ota-esp32s3.bin": IMAGE}
    calls: list[str] = []

    async def get(_hass, name, limit):
        calls.append(name)
        if name not in site:
            raise firmware_feed.FeedError(f"{firmware_feed.FEED}{name} answered 404")
        if len(site[name]) > limit:
            raise firmware_feed.FeedError(f"{name} is larger than any real one")
        return site[name]

    monkeypatch.setattr(firmware, "_get", get)
    site["calls"] = calls  # type: ignore[assignment]
    return site


@pytest.fixture
async def panel(hass, mqtt_mock, bundle_folder, entry):
    await hass.config.async_update(internal_url="http://192.0.2.10:8123")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fire(hass, "up/status", "online")
    fire(hass, "up/health", {"version": OLD, "ota_key": RELEASE_KEY})
    await hass.async_block_till_done()
    return entry


def health(version: str, key: str | None = RELEASE_KEY) -> dict:
    return {"version": version, **({"ota_key": key} if key else {})}


async def settle() -> None:
    """Let the loop run without waiting for the install, which `async_block_till_done` would wait out."""
    for _ in range(20):
        await asyncio.sleep(0)


async def start_install(hass, mqtt_mock):
    task = asyncio.create_task(hass.services.async_call("update", "install", {"entity_id": ENTITY}, blocking=True))
    for _ in range(50):
        offers = [p for p, retain in published(mqtt_mock, "dn/update") if not retain]
        if offers:
            return task, offers[-1]
        await asyncio.sleep(0.02)  # the install reads the bundle's stamp in the executor first
    raise AssertionError("no offer was published")


async def test_a_panel_is_offered_its_chips_image_and_runs_it(hass, mqtt_mock, panel, hass_client_no_auth):
    state = hass.states.get(ENTITY)
    assert state.state == "on" and state.attributes["installed_version"] == OLD
    assert state.attributes["latest_version"] == NEW
    assert ("managed", True) in published(mqtt_mock, "dn/update"), "adoption says HA manages its firmware, retained"

    task, offer = await start_install(hass, mqtt_mock)
    assert offer.startswith("http://192.0.2.10:8123/api/lumilang/firmware/") and offer.endswith("/firmware.json")
    path = offer.removeprefix("http://192.0.2.10:8123")
    client = await hass_client_no_auth()
    response = await client.get(path)
    assert response.status == 200 and (await response.read()).startswith(b'{"version":"0.1.3')
    image = await client.get(path.replace("firmware.json", "panel-ota-esp32s3.bin"))
    assert image.status == 200 and await image.read() == IMAGE
    assert (await client.get(path.replace("firmware.json", "panel-ota-esp32s3-dev.bin"))).status == 404
    assert (await client.get(path.replace("firmware.json", "bundle.json"))).status == 404

    fire(hass, "up/update", "40 downloading")
    await settle()
    state = hass.states.get(ENTITY)
    assert state.attributes["in_progress"] is True and state.attributes["update_percentage"] == 40

    fire(hass, "up/health", {"version": NEW, "probation": True})
    await settle()
    assert not task.done(), "an image on probation may still be rolled back"
    fire(hass, "up/health", health(NEW))
    await asyncio.wait_for(task, 5)
    state = hass.states.get(ENTITY)
    assert state.state == "off" and state.attributes["installed_version"] == NEW
    assert (await client.get(path)).status == 404, "the link ends with the install"


async def test_a_rollback_is_an_error_naming_the_reason(hass, mqtt_mock, panel):
    task, _offer = await start_install(hass, mqtt_mock)
    fire(hass, "up/update", "100 installed - restarting")
    fire(hass, "up/health", {"version": NEW, "probation": True})
    await settle()
    fire(hass, "up/health", {**health(OLD), "rolled_back": NEW, "rolled_back_why": "crash loop"})
    with pytest.raises(HomeAssistantError, match="crash loop"):
        await asyncio.wait_for(task, 5)
    await settle()
    state = hass.states.get(ENTITY)
    assert state.state == "on" and state.attributes["in_progress"] is False


async def test_a_rollback_from_before_the_press_does_not_end_the_next_try(hass, mqtt_mock, panel):
    before = {**health(OLD), "rolled_back": NEW, "rolled_back_why": "crash loop"}
    fire(hass, "up/health", before)
    task, _offer = await start_install(hass, mqtt_mock)
    fire(hass, "up/update", "40 downloading")
    fire(hass, "up/health", before)
    await settle()
    assert not task.done()
    fire(hass, "up/update", "100 installed - restarting")
    fire(hass, "up/health", before)
    with pytest.raises(HomeAssistantError, match="crash loop"):
        await asyncio.wait_for(task, 5)


async def test_a_panel_that_sleeps_is_offered_nothing_and_keeps_its_store(hass, mqtt_mock, panel):
    fire(hass, "up/power", {"interval_s": 900})
    fire(hass, "up/health", health(OLD))
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).attributes["latest_version"] is None
    assert published(mqtt_mock, "dn/update")[-1] == ("", True)


async def test_panels_that_start_together_share_one_bundle(hass, mqtt_mock, bundle_folder):
    assert await async_setup_component(hass, "http", {})
    first, second = await asyncio.gather(firmware.async_bundle(hass), firmware.async_bundle(hass))
    assert first is second


async def test_the_managed_word_a_dead_broker_missed_is_sent_again(hass, mqtt_mock, panel, monkeypatch):
    runtime = panel.runtime_data
    with monkeypatch.context() as dead:
        dead.setattr(runtime.transport, "async_publish", AsyncMock(side_effect=HomeAssistantError("gone")))
        fire(hass, "up/health", health(OLD, DEV_KEY))
        await hass.async_block_till_done()
        fire(hass, "up/health", health(OLD))
        await hass.async_block_till_done()
    before = len(published(mqtt_mock, "dn/update"))
    fire(hass, "up/status", "online")
    await hass.async_block_till_done()
    assert published(mqtt_mock, "dn/update")[before:] == [("managed", True)]


async def test_a_refusal_is_an_error_naming_the_panels_reason(hass, mqtt_mock, panel):
    task, _offer = await start_install(hass, mqtt_mock)
    fire(hass, "up/update", "0 this image checks no signature")
    with pytest.raises(HomeAssistantError, match="checks no signature"):
        await asyncio.wait_for(task, 5)


async def test_a_bundle_that_differs_from_its_pin_offers_nothing(hass, mqtt_mock, bundle_folder, entry):
    (bundle_folder / "panel-ota-esp32s3.bin").write_bytes(IMAGE + b"x")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).attributes["latest_version"] is None
    assert "does not match its pin" in hass.states.get(ENTITY).attributes["note"]


async def test_before_the_feed_was_read_a_panel_has_no_offer_and_keeps_its_store(hass, mqtt_mock, entry, caplog):
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    fire(hass, "up/health", health(OLD))
    await hass.async_block_till_done()
    state = hass.states.get(ENTITY)
    assert state.attributes["latest_version"] is None
    assert "has not fetched the panel firmware yet" in state.attributes["note"]
    assert published(mqtt_mock, "dn/update") == [("", True)]
    assert "firmware updates are off" not in caplog.text


@pytest.mark.parametrize("key", [DEV_KEY, None], ids=["another key", "no key"])
async def test_a_panel_whose_key_the_bundle_lacks_is_offered_nothing_and_keeps_its_store(hass, mqtt_mock, panel, key):
    assert hass.states.get(ENTITY).state == "on" and published(mqtt_mock, "dn/update")[-1] == ("managed", True)
    fire(hass, "up/health", health(OLD, key))
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).attributes["latest_version"] is None
    assert published(mqtt_mock, "dn/update")[-1] == ("", True)


async def test_a_build_the_panel_calls_older_is_not_offered_again(hass, mqtt_mock, panel):
    newer_build = "0.1.3+cccccccc.3333333"  # of the bundle's own base version: the versions alone do not tell
    fire(hass, "up/health", health(newer_build))
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == "on"
    task, _offer = await start_install(hass, mqtt_mock)
    fire(hass, "up/update", "0 built before the newest image this panel ran")
    with pytest.raises(HomeAssistantError, match="built before"):
        await asyncio.wait_for(task, 5)
    await settle()
    assert hass.states.get(ENTITY).state == "off"
    await hass.config_entries.async_reload(panel.entry_id)
    fire(hass, "up/status", "online")
    fire(hass, "up/health", health(newer_build))
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == "off", "a restart of Home Assistant keeps it"


async def test_a_chip_the_bundle_has_no_image_for_is_offered_nothing(hass, mqtt_mock, bundle_folder, entry):
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fire(hass, "up/announce", {**entry.data["announce"], "model": "esp32c3"})
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).attributes["latest_version"] is None


async def test_removing_the_panel_hands_its_firmware_back_to_the_store(hass, mqtt_mock, panel):
    await hass.config_entries.async_remove(panel.entry_id)
    await hass.async_block_till_done()
    assert published(mqtt_mock, "dn/update")[-1] == ("", True)


def test_a_newer_build_of_one_base_and_a_newer_base_are_offered():
    assert firmware.newer(NEW, OLD)
    assert firmware.newer("0.1.2+aaaaaaaa.3333333", OLD)
    assert not firmware.newer(OLD, NEW)
    assert not firmware.newer(OLD, OLD)


async def test_the_server_says_it_manages_only_a_panel_whose_chip_it_carries(hass, mqtt_mock, panel):
    assert ("managed", True) in published(mqtt_mock, "dn/update")
    entry = hass.config_entries.async_get_entry(panel.entry_id)
    other_chip = {**entry.data["announce"], "model": "esp32c3"}
    hass.config_entries.async_update_entry(entry, data={**entry.data, "announce": other_chip})
    await hass.config_entries.async_reload(entry.entry_id)
    fire(hass, "up/health", health(OLD))
    await hass.async_block_till_done()
    assert published(mqtt_mock, "dn/update")[-1] == ("", True), "a chip the bundle lacks keeps the store"


@pytest.fixture
async def bare_panel(hass, mqtt_mock, entry):
    """A panel with older firmware and no firmware folder at all: the state of a new installation."""
    await hass.config.async_update(internal_url="http://192.0.2.10:8123")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fire(hass, "up/status", "online")
    fire(hass, "up/health", {"version": OLD, "ota_key": RELEASE_KEY})
    await hass.async_block_till_done()
    return entry


async def test_a_new_installation_reads_the_feed_and_offers_the_panel_an_update(hass, mqtt_mock, bare_panel, feed):
    assert hass.states.get(ENTITY).attributes["latest_version"] is None
    assert await firmware.async_refresh(hass) is True
    await hass.async_block_till_done()
    state = hass.states.get(ENTITY)
    assert state.state == "on" and state.attributes["latest_version"] == NEW
    assert state.attributes["release_summary"] == "built from 2222222"
    assert ("managed", True) in published(mqtt_mock, "dn/update"), "it now manages the panel's firmware"
    assert feed["calls"] == ["firmware.json"], "only the manifest came: no image until a person presses install"
    assert await firmware.async_refresh(hass) is False, "the same manifest changes nothing"


async def test_pressing_install_fetches_the_image_of_the_panels_chip_and_serves_it(
    hass, mqtt_mock, bare_panel, feed, hass_client_no_auth
):
    await firmware.async_refresh(hass)
    await hass.async_block_till_done()
    task, offer = await start_install(hass, mqtt_mock)
    assert feed["calls"] == ["firmware.json", "firmware.json", "panel-ota-esp32s3.bin", "firmware.json"], (
        "the manifest is read again before and after the image, and the esp32p4 image is not fetched"
    )
    client = await hass_client_no_auth()
    path = offer.removeprefix("http://192.0.2.10:8123")
    image = await client.get(path.replace("firmware.json", "panel-ota-esp32s3.bin"))
    assert image.status == 200 and await image.read() == IMAGE
    fire(hass, "up/health", health(NEW))
    await asyncio.wait_for(task, 5)
    folder = Path(hass.config.path(firmware.FOLDER_NAME))
    assert names(folder) == ["bundle.json", "firmware.json", "panel-ota-esp32s3.bin"]
    assert json.loads((folder / "bundle.json").read_text())["origin"] == firmware_feed.FEED
    assert firmware.read_bundle(folder).versions == {"esp32s3": NEW, "esp32p4": "9.9.9"}


async def test_an_image_the_feed_does_not_have_is_an_error_in_words_and_offers_nothing(
    hass, mqtt_mock, bare_panel, feed
):
    await firmware.async_refresh(hass)
    del feed["panel-ota-esp32s3.bin"]
    with pytest.raises(
        HomeAssistantError, match=r"could not get the firmware: .*answered 404.*keeps the firmware it runs"
    ):
        await hass.services.async_call("update", "install", {"entity_id": ENTITY}, blocking=True)
    assert not [1 for _p, retain in published(mqtt_mock, "dn/update") if not retain], "no offer was made"


@pytest.mark.parametrize(
    ("image", "why"),
    [(b"MZ" + bytes(100), "is not a panel image"), (bytes(9 * 1024 * 1024), "larger than any real one")],
    ids=["not an image", "too large"],
)
async def test_a_file_that_is_no_panel_image_is_never_stored(hass, mqtt_mock, bare_panel, feed, image, why):
    await firmware.async_refresh(hass)
    feed["panel-ota-esp32s3.bin"] = image
    with pytest.raises(HomeAssistantError, match=why):
        await hass.services.async_call("update", "install", {"entity_id": ENTITY}, blocking=True)
    assert "panel-ota-esp32s3.bin" not in names(Path(hass.config.path(firmware.FOLDER_NAME)))


async def test_an_unsigned_manifest_is_not_kept(hass, mqtt_mock, bare_panel, feed):
    feed["firmware.json"] = signed().partition(b"\nsig ")[0]
    with pytest.raises(firmware_feed.FeedError, match="no signature"):
        await firmware.async_refresh(hass)
    assert names(Path(hass.config.path(firmware.FOLDER_NAME))) == []


async def test_a_new_manifest_drops_the_old_images_so_none_is_served_under_the_wrong_version(
    hass, mqtt_mock, bare_panel, feed
):
    await firmware.async_refresh(hass)
    await firmware.async_fetch_images(hass, "esp32s3")
    feed["firmware.json"] = signed("0.1.4+dddddddd.4444444")
    assert await firmware.async_refresh(hass) is True
    folder = Path(hass.config.path(firmware.FOLDER_NAME))
    assert names(folder) == ["bundle.json", "firmware.json"]
    assert (await firmware.async_bundle(hass)).versions["esp32s3"] == "0.1.4+dddddddd.4444444"


async def test_a_folder_a_person_filled_is_never_replaced_by_the_feed(hass, mqtt_mock, bundle_folder, feed):
    assert await firmware.async_refresh(hass) is False
    assert feed["calls"] == []
    assert (bundle_folder / "firmware.json").read_bytes() == signed()


async def test_a_folder_without_the_image_names_what_is_missing_and_fetches_nothing(
    hass, mqtt_mock, bundle_folder, feed, bare_panel
):
    (bundle_folder / "panel-ota-esp32s3.bin").unlink()
    fill(bundle_folder, {"firmware.json": signed()}, "https://example.invalid/")
    await firmware.async_bundle(hass)
    with pytest.raises(HomeAssistantError, match=r"panel-ota-esp32s3\.bin is missing from the folder"):
        await hass.services.async_call("update", "install", {"entity_id": ENTITY}, blocking=True)
    assert feed["calls"] == []


async def test_the_daily_look_runs_at_start_unless_a_person_switched_it_off(hass, mqtt_mock, entry, feed, monkeypatch):
    monkeypatch.setattr(firmware, "CHECK_FEED", True)
    from custom_components.lumilang.ai import SETTINGS

    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    for _ in range(100):  # a background task: block_till_done does not wait for it
        if feed["calls"]:
            break
        await asyncio.sleep(0.02)
    assert feed["calls"] == ["firmware.json"], "a new installation looks once at start"

    await hass.data[SETTINGS].async_set(**{CONF_FIRMWARE_FEED_OFF: True})
    feed["calls"].clear()
    from datetime import timedelta

    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    async_fire_time_changed(hass, dt_util.utcnow() + firmware.CHECK_EVERY + timedelta(minutes=1))
    await hass.async_block_till_done()
    assert feed["calls"] == [], "switched off: no call"


async def test_check_for_updates_looks_at_the_feed_even_when_the_daily_look_is_off(hass, mqtt_mock, bare_panel, feed):
    from custom_components.lumilang.ai import SETTINGS

    assert await async_setup_component(hass, "homeassistant", {})
    await hass.data[SETTINGS].async_set(**{CONF_FIRMWARE_FEED_OFF: True})
    await hass.services.async_call("homeassistant", "update_entity", {"entity_id": ENTITY}, blocking=True)
    assert hass.states.get(ENTITY).attributes["latest_version"] == NEW


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"model": "esp32c3"}, "no firmware for its chip (esp32c3)"),
        ({"power": {"interval_s": 600}}, "sleeps between wakes"),
    ],
    ids=["a chip with no image", "a panel on battery"],
)
async def test_a_panel_without_an_offer_is_told_why_in_plain_words(
    hass, mqtt_mock, bundle_folder, entry, change, words
):
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    if "model" in change:
        fire(hass, "up/announce", {**entry.data["announce"], **change})
    else:
        fire(hass, "up/power", change["power"])
    fire(hass, "up/health", health(OLD))
    await hass.async_block_till_done()
    state = hass.states.get(ENTITY)
    assert state.attributes["latest_version"] is None and words in state.attributes["note"]
    with pytest.raises(HomeAssistantError, match="No update available"):  # Home Assistant itself refuses the press
        await hass.services.async_call("update", "install", {"entity_id": ENTITY}, blocking=True)


async def test_a_panel_that_runs_a_newer_build_than_the_feed_is_not_offered_the_older(hass, mqtt_mock, panel):
    fire(hass, "up/health", health("0.2.0+eeeeeeee.5555555"))
    await hass.async_block_till_done()
    state = hass.states.get(ENTITY)
    assert state.state == "off" and "newer build" in state.attributes["note"]


async def test_the_feed_is_read_over_https_with_a_cap_and_its_failures_are_words(hass, aioclient_mock):
    url = firmware_feed.FEED + "firmware.json"
    aioclient_mock.get(url, content=signed())
    assert await firmware._get(hass, "firmware.json", firmware_feed.MAX_MANIFEST) == signed()
    aioclient_mock.get(firmware_feed.FEED + "gone.bin", status=404)
    with pytest.raises(firmware_feed.FeedError, match="answered 404"):
        await firmware._get(hass, "gone.bin", 10)
    aioclient_mock.get(firmware_feed.FEED + "big.bin", content=bytes(100_000))
    with pytest.raises(firmware_feed.FeedError, match="larger than any real one"):
        await firmware._get(hass, "big.bin", 1000)
    aioclient_mock.get(firmware_feed.FEED + "down.bin", exc=TimeoutError())
    with pytest.raises(firmware_feed.FeedError, match="could not reach"):
        await firmware._get(hass, "down.bin", 1000)


def test_the_feed_module_reads_a_manifest_without_home_assistant():
    manifest = firmware_feed.manifest_json(signed())
    found = firmware_feed.offers(manifest)
    assert found["esp32s3"].files == ("panel-ota-esp32s3.bin",)
    assert found["esp32s3"].digests == {RELEASE_KEY}, "a development image is not offered"
    assert found["esp32p4"].digests is None and found["esp32p4"].version == "9.9.9"
    bad = {"target": "esp32s3", "version": "1", "url": "../etc/passwd"}
    assert firmware_feed.offers(bad) == {}, "only a plain file beside the manifest"


async def test_the_daily_look_is_a_setting_that_is_on_until_a_person_switches_it_off(hass, mqtt_mock, panel_ws):
    from custom_components.lumilang.ai import SETTINGS

    assert (await panel_ws("settings/get"))["result"]["firmware_feed"] is True
    assert (await panel_ws("settings/set", firmware_feed=False))["result"]["firmware_feed"] is False
    assert hass.data[SETTINGS].data[CONF_FIRMWARE_FEED_OFF] is True
    assert (await panel_ws("settings/set", firmware_feed=True))["result"]["firmware_feed"] is True
    assert CONF_FIRMWARE_FEED_OFF not in hass.data[SETTINGS].data


@pytest.mark.parametrize(
    "name", ["../x.bin", "bundle.json", "x.bin.part", "a?b.bin", "a#b.bin", ".hidden.bin", "firmware.json", "a b.bin"]
)
def test_only_a_plain_bin_name_is_ever_fetched_or_served(name):
    manifest = {"target": "esp32s3", "version": "1", "url": name}
    assert firmware_feed.offers(manifest) == {}


def test_a_manifest_naming_many_files_for_one_chip_is_not_a_real_one():
    rows = [{"key": "release", "digest": f"{i:016x}", "url": f"panel-{i}.bin"} for i in range(firmware_feed.MAX_FILES)]
    manifest = {"target": "esp32s3", "version": "1", "url": "first.bin", "images": rows}
    assert firmware_feed.offers(manifest) == {}, "five files are too many"
    assert "esp32s3" in firmware_feed.offers({**manifest, "images": rows[:2]})


async def test_a_release_published_since_the_daily_look_is_fetched_whole_at_the_press(
    hass, mqtt_mock, bare_panel, feed, hass_client_no_auth
):
    await firmware.async_refresh(hass)
    newest = "0.1.4+dddddddd.4444444"
    feed["firmware.json"] = signed(newest)
    feed["panel-ota-esp32s3.bin"] = b"\xe9" + bytes(8191)
    task, offer = await start_install(hass, mqtt_mock)
    path = offer.removeprefix("http://192.0.2.10:8123")
    client = await hass_client_no_auth()
    assert (await (await client.get(path)).read()).startswith(b'{"version":"0.1.4')
    assert len(await (await client.get(path.replace("firmware.json", "panel-ota-esp32s3.bin"))).read()) == 8192
    fire(hass, "up/health", health(newest))
    await asyncio.wait_for(task, 5)


async def test_a_release_published_while_the_image_comes_stores_nothing_under_the_old_manifest(
    hass, mqtt_mock, bare_panel, feed, monkeypatch
):
    await firmware.async_refresh(hass)
    real = firmware._get

    async def get(hass_, name, limit):
        data = await real(hass_, name, limit)
        if name == "panel-ota-esp32s3.bin":
            feed["firmware.json"] = signed("0.1.4+dddddddd.4444444")  # published as the image arrives
        return data

    monkeypatch.setattr(firmware, "_get", get)
    with pytest.raises(HomeAssistantError, match="new release was published while the image came"):
        await hass.services.async_call("update", "install", {"entity_id": ENTITY}, blocking=True)
    assert not [1 for _p, retain in published(mqtt_mock, "dn/update") if not retain]
    assert (await firmware.async_bundle(hass)).versions["esp32s3"] == "0.1.4+dddddddd.4444444"
    assert "panel-ota-esp32s3.bin" not in names(Path(hass.config.path(firmware.FOLDER_NAME)))


async def test_a_look_never_takes_an_image_from_under_a_panel_that_is_downloading_it(hass, mqtt_mock, bare_panel, feed):
    await firmware.async_refresh(hass)
    bundle = await firmware.async_fetch_images(hass, "esp32s3")
    token = bundle.mint()
    feed["firmware.json"] = signed("0.1.4+dddddddd.4444444")
    assert await firmware.async_refresh(hass) is False, "kept as it is while a link is live"
    assert bundle.serves(token, "panel-ota-esp32s3.bin") is not None
    bundle.revoke(token)
    assert await firmware.async_refresh(hass) is True
    assert "panel-ota-esp32s3.bin" not in names(Path(hass.config.path(firmware.FOLDER_NAME)))


async def test_an_image_that_differs_from_its_pin_is_fetched_again_not_offered_for_ever(
    hass, mqtt_mock, bare_panel, feed
):
    await firmware.async_refresh(hass)
    await firmware.async_fetch_images(hass, "esp32s3")
    folder = Path(hass.config.path(firmware.FOLDER_NAME))
    (folder / "panel-ota-esp32s3.bin").write_bytes(b"\xe9" + b"\x01" * 4095)  # flipped while Home Assistant runs
    bundle = await firmware.async_fetch_images(hass, "esp32s3")
    assert (folder / "panel-ota-esp32s3.bin").read_bytes() == IMAGE and bundle.problem is None


async def test_after_a_restart_an_image_that_differs_from_its_pin_is_dropped_and_fetched_at_the_next_press(
    hass, mqtt_mock, bare_panel, feed
):
    await firmware.async_refresh(hass)
    await firmware.async_fetch_images(hass, "esp32s3")
    folder = Path(hass.config.path(firmware.FOLDER_NAME))
    (folder / "panel-ota-esp32s3.bin").write_bytes(b"\xe9" + b"\x01" * 4095)
    hass.data["lumilang"].pop("firmware")  # a new start reads the folder afresh
    bundle = await firmware.async_bundle(hass)
    assert bundle.problem is None and "panel-ota-esp32s3.bin" not in names(folder)
    assert (await firmware.async_fetch_images(hass, "esp32s3")).problem is None
    assert (folder / "panel-ota-esp32s3.bin").read_bytes() == IMAGE


async def test_a_panel_that_calls_the_image_damaged_makes_home_assistant_fetch_it_again(
    hass, mqtt_mock, bare_panel, feed
):
    await firmware.async_refresh(hass)
    task, _offer = await start_install(hass, mqtt_mock)
    folder = Path(hass.config.path(firmware.FOLDER_NAME))
    assert "panel-ota-esp32s3.bin" in names(folder)
    fire(hass, "up/update", "0 not signed by this panel's key, or damaged")
    with pytest.raises(HomeAssistantError, match="fetches the image again"):
        await asyncio.wait_for(task, 5)
    assert "panel-ota-esp32s3.bin" not in names(folder)


async def test_without_internet_the_note_says_why_nothing_was_fetched(hass, mqtt_mock, bare_panel, monkeypatch):
    async def down(_hass, _name, _limit):
        raise firmware_feed.FeedError("Home Assistant could not reach the feed: Network is unreachable")

    monkeypatch.setattr(firmware, "_get", down)
    with pytest.raises(firmware_feed.FeedError):
        await firmware.async_refresh(hass)
    await hass.async_block_till_done()
    bundle = await firmware.async_bundle(hass)
    assert "Network is unreachable" in (bundle.why_none(hass_panel_data(hass)) or "")


def hass_panel_data(hass):
    entry = hass.config_entries.async_entries("lumilang")[0]
    return entry.runtime_data.data


async def test_a_redirect_from_the_feed_is_not_followed(hass, aioclient_mock):
    aioclient_mock.get(firmware_feed.FEED + "firmware.json", status=302, headers={"Location": "http://192.168.1.5/x"})
    with pytest.raises(firmware_feed.FeedError, match="answered 302"):
        await firmware._get(hass, "firmware.json", 1000)


async def test_a_disk_that_refuses_is_said_in_words_and_leaves_no_part_file(
    hass, mqtt_mock, bare_panel, feed, monkeypatch
):
    def refuse(*_a, **_k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_bytes", refuse)
    with pytest.raises(firmware_feed.FeedError, match=r"could not write .*No space left"):
        await firmware.async_refresh(hass)
    assert not [n for n in names(Path(hass.config.path(firmware.FOLDER_NAME))) if n.endswith(".part")]
