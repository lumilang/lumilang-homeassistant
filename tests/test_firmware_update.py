"""A panel's firmware update entity against a fake panel: an install it takes, one it rolls back, one it refuses, the
links that serve the bundle, and the retained word that HA manages the panel's firmware (OTA-24).
@req HA-104 @req OTA-24
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import AsyncMock

from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang import firmware

from .conftest import fire, published

OLD, NEW = "0.1.2+aaaaaaaa.1111111", "0.1.3+bbbbbbbb.2222222"
ENTITY = "update.kitchen_panel_firmware_update"
IMAGE = b"\xe9" + bytes(4095)
RELEASE_KEY, DEV_KEY = "8ce574537448fb85", "c257ee966f7ddaef"  # health `ota_key`, as a manifest's rows name them


@pytest.fixture
def announce(announce) -> dict:
    return {**announce, "model": "esp32s3", "fw": OLD}


@pytest.fixture
def bundle_folder(tmp_path, monkeypatch):
    """A bundle as firmware_pin.py fetches one: the signed manifest, its image, and their pins."""
    manifest = (
        json.dumps(
            {
                "version": NEW,
                "url": "panel-ota-esp32s3.bin",
                "target": "esp32s3",
                "images": [
                    {"key": "release", "digest": RELEASE_KEY, "url": "panel-ota-esp32s3.bin"},
                    {"key": "dev", "digest": DEV_KEY, "url": "panel-ota-esp32s3-dev.bin"},
                ],
                "chips": {"esp32p4": {"version": "9.9.9", "url": "panel-ota-esp32p4.bin"}},
            },
            separators=(",", ":"),
        )
        + "\nsig 00ff\n"
    )
    files = {"firmware.json": manifest.encode(), "panel-ota-esp32s3.bin": IMAGE}
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    pins = {name: {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)} for name, data in files.items()}
    (tmp_path / "bundle.json").write_text(json.dumps({"origin": "https://example.invalid/", "files": pins}))
    monkeypatch.setattr(firmware, "FOLDER", tmp_path)
    return tmp_path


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
    assert hass.states.get(ENTITY) is None


async def test_a_copy_without_firmware_has_no_update_entity_and_leaves_the_panel_its_store(
    hass, mqtt_mock, entry, tmp_path, monkeypatch, caplog
):
    monkeypatch.setattr(firmware, "FOLDER", tmp_path)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    fire(hass, "up/health", health(OLD))
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY) is None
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
def pin_script(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "scripts"))
    sys.modules.pop("firmware_pin", None)
    import firmware_pin

    monkeypatch.setattr(firmware_pin, "PIN", tmp_path / "pin.json")
    return firmware_pin


def test_a_pin_outlives_the_sites_next_publish(pin_script, monkeypatch, tmp_path, bundle_folder):
    """The site keeps only its newest files: the pin names a release of this repository, never the site."""
    site = {f"https://site.invalid/{p.name}": p.read_bytes() for p in bundle_folder.iterdir()}
    site["https://site.invalid/panel-ota-esp32p4.bin"] = IMAGE
    monkeypatch.setattr(pin_script, "download", site.__getitem__)
    pin_script.update(tmp_path / "files", "https://site.invalid")
    pin = json.loads(pin_script.PIN.read_text())
    assert pin["origin"].startswith(pin_script.RELEASES) and pin["version"] == NEW

    release = {pin["origin"] + p.name: p.read_bytes() for p in (tmp_path / "files").iterdir()}
    monkeypatch.setattr(pin_script, "download", release.__getitem__)
    pin_script.fetch(tmp_path / "shipped")
    assert firmware.read_bundle(tmp_path / "shipped").versions == {"esp32s3": NEW, "esp32p4": "9.9.9"}

    pin_script.PIN.write_text(json.dumps({**pin, "origin": "https://site.invalid/"}))
    with pytest.raises(SystemExit, match="may drop these files"):
        pin_script.fetch(tmp_path / "refused")


def test_a_release_without_a_pin_ships_no_firmware(pin_script, tmp_path):
    assert pin_script.fetch(tmp_path / "shipped") == 0
    assert not (tmp_path / "shipped").exists()
