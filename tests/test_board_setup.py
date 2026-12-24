"""Adding a panel that sends a board fingerprint (display-fleet HA-84, HA-85): no board steps and no repair, since the
fleet API identifies boards; the relay's timeout and failures, and the withdrawal of records an earlier release sent."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from unittest.mock import patch

import aiohttp
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import async_fire_mqtt_message
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.lumilang import fingerprint
from custom_components.lumilang.const import DOMAIN

from .conftest import ANNOUNCE, fire
from .test_config_flow import info

BASE = "https://boards.example.test"  # a service set in YAML (identify_url); none is set by default
RECORD = '{"t":"fp","v":2,"src":"panel","fw":"x","chip":"ESP32-C6","rev":0,"flash":{"mb":4},"pins":"1=H11"}'


async def test_a_panel_with_a_fingerprint_is_added_at_once_with_no_board_steps_and_no_repair(hass, mqtt_mock):
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    async_fire_mqtt_message(hass, "disp/disp-b2/up/fingerprint", RECORD, retain=True)
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_MQTT}, data=info(ANNOUNCE)
    )
    assert result["step_id"] == "confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY and not result["options"]
    await hass.async_block_till_done()
    assert not [i for (d, i) in ir.async_get(hass).issues if d == DOMAIN and i.startswith("board_mismatch")]


async def test_adding_from_the_displays_page_needs_no_board_steps(hass, mqtt_mock, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    fire(hass, "up/announce", ANNOUNCE, retain=True)
    fire(hass, "up/fingerprint", RECORD, retain=True)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/add", "panel_id": "disp-b2"})
    assert (await client.receive_json())["success"]


@pytest.fixture(autouse=True)
def service_set(hass) -> None:
    hass.data[fingerprint.IDENTIFY_URL] = BASE


class FakeService:
    """The fleet API's health and delete routes, in memory."""

    def __init__(self, aioclient_mock) -> None:
        self.deleted: list[str] = []
        self.down: set[str] = set()  # session ids whose DELETE fails
        self.mock = aioclient_mock
        aioclient_mock.get(f"{BASE}/v1/health", json={"ok": True, "version": "test"})
        for sid in ("s1", "s2", "s3"):
            aioclient_mock.delete(f"{BASE}/v1/identify/{sid}", side_effect=self.delete)

    async def delete(self, method, url, data):
        sid = str(url).rsplit("/", 1)[-1]
        if sid in self.down:
            return AiohttpClientMockResponse(method, url, 503)
        self.deleted.append(sid)
        return AiohttpClientMockResponse(method, url, 204)

    def headers(self, path: str) -> list[dict]:
        return [c[3] for c in self.mock.mock_calls if str(c[1]).endswith(path)]


@pytest.fixture
def service(aioclient_mock) -> FakeService:
    return FakeService(aioclient_mock)


def _methods(aioclient_mock) -> list[str]:
    return [str(c[0]).upper() for c in aioclient_mock.mock_calls]


async def test_the_relay_uses_hass_session_with_a_10_s_timeout(hass):
    seen: dict[str, Any] = {}

    class Session:
        def request(self, method, url, **kw):
            seen.update(kw, method=method, url=url)
            raise aiohttp.ClientConnectionError

    with patch.object(fingerprint, "async_get_clientsession", return_value=Session()):
        assert await fingerprint.Relay(hass).async_delete({"id": "s9", "key": "k9"}) is False
    assert seen["timeout"].total == 10 and seen["headers"] == {"Authorization": "Bearer k9"}
    assert seen["url"] == f"{BASE}/v1/identify/s9" and seen["method"] == "DELETE"


async def test_an_unreachable_service_is_logged_once(hass, aioclient_mock, caplog):
    aioclient_mock.delete(f"{BASE}/v1/identify/s9", exc=TimeoutError())
    caplog.set_level(logging.DEBUG, logger="custom_components.lumilang.fingerprint")
    relay = fingerprint.Relay(hass)
    assert not await relay.async_delete({"id": "s9", "key": "k9"})
    assert not await relay.async_delete({"id": "s9", "key": "k9"})
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING and "did not answer" in r.message]
    assert len(warnings) == 1 and relay.failures == 2


# --- withdrawal ---------------------------------------------------------------------------------------------------


async def _sent(hass, *ids: str) -> fingerprint.SetupData:
    data = hass.data[fingerprint.SETUP_DATA]
    data.data["sent"] = [{"id": sid, "key": f"k{sid[-1]}"} for sid in ids]
    return data


async def test_delete_what_this_ha_sent_in_the_options(hass, mqtt_mock, panel_entry, service):
    data = await _sent(hass, "s1", "s2")
    result = await hass.config_entries.options.async_init(panel_entry.entry_id)
    assert "setup_data" in result["menu_options"]
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "setup_data"})
    assert result["data_schema"]({}) == {"delete": False}
    assert result["description_placeholders"] == {"sent": "2", "undeleted": "0"}
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"delete": True})
    assert result["step_id"] == "setup_data_deleted"
    assert result["description_placeholders"]["result"] == "2 setup records this Home Assistant sent were deleted."
    assert sorted(service.deleted) == ["s1", "s2"]
    assert service.headers("/v1/identify/s2") == [{"Authorization": "Bearer k2"}]
    assert data.status() == {"sent": 0, "undeleted": 0}
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_a_record_the_service_could_not_delete_is_kept_and_deleted_later(
    hass, mqtt_mock, panel_entry, service, hass_ws_client
):
    await _sent(hass, "s1", "s2")
    service.down = {"s2"}
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/setup_data/delete"})
    answer = (await client.receive_json())["result"]
    assert answer == {"sent": 0, "undeleted": 1, "deleted": 1, "failed": 1}
    service.down = set()
    await hass.data[fingerprint.SETUP_DATA].async_retry()
    assert sorted(service.deleted) == ["s1", "s2"]
    await client.send_json_auto_id({"type": f"{DOMAIN}/setup_data"})
    assert (await client.receive_json())["result"]["undeleted"] == 0


async def test_a_deletion_still_owed_at_start_is_tried_without_waiting(hass, hass_storage, service):
    hass_storage[f"{DOMAIN}.setup_data"] = {
        "version": 1,
        "minor_version": 1,
        "key": f"{DOMAIN}.setup_data",
        "data": {"undeleted": [{"id": "s3", "key": "k3"}]},
    }
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    await asyncio.sleep(0)
    await hass.async_block_till_done()
    assert service.deleted == ["s3"]


async def test_the_service_url_can_be_a_local_one(hass, mqtt_mock, aioclient_mock):
    """`lumilang: identify_url:` points the relay at a local lumilang-fleet-api (the end-to-end test's)."""
    local = "http://lumilang-fleet-api.local:8080"
    aioclient_mock.get(f"{local}/v1/health", json={"ok": True, "version": "0.0.0"})
    assert await async_setup_component(hass, DOMAIN, {DOMAIN: {"identify_url": local + "/"}})
    assert hass.data[fingerprint.SETUP_DATA].relay.base == local
    assert await hass.data[fingerprint.SETUP_DATA].relay.async_reachable()


async def test_an_older_service_without_health_is_probed_by_its_preflight(hass, aioclient_mock):
    aioclient_mock.get(f"{BASE}/v1/health", status=404)
    aioclient_mock.request("options", f"{BASE}/v1/identify", status=204)
    assert await fingerprint.Relay(hass).async_reachable()
    assert _methods(aioclient_mock) == ["GET", "OPTIONS"]


async def test_a_health_answer_that_is_not_ok_means_unreachable(hass, aioclient_mock):
    aioclient_mock.get(f"{BASE}/v1/health", status=503)
    assert not await fingerprint.Relay(hass).async_reachable()
