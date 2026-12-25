"""Install links (docs/api.md §2): broker logins on the add-on, a claim the panel proves, adoption without a card."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.components import persistent_notification
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.service_info.mqtt import MqttServiceInfo
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.lumilang.const import CONF_LOGIN, DOMAIN, INSTALL_PAGE
from custom_components.lumilang.designs import DESIGNS
from custom_components.lumilang.install import (
    ADOPT_S,
    INSTALLS,
    MQTT_CONNECTION_STATE,
    AddonLogins,
    Installs,
    claim_hash,
)

from .conftest import ANNOUNCE, published

LAN = "192.168.1.10"


class FakeAddon:
    """The Mosquitto add-on's logins, as AddonLogins changes them."""

    def __init__(self) -> None:
        self.logins: dict[str, str] = {"homeassistant": "x"}
        self.available = True
        self.fail = False  # the add-on doesn't take a login
        self.fail_remove = 0  # removals that fail before one works
        self.restarts = 0  # restarts for removals

    async def async_add(self, username: str, password: str) -> str:
        if not self.available:
            return "unavailable"
        if self.fail:
            raise HomeAssistantError("the add-on did not restart")
        if username in self.logins:
            return "taken"
        self.logins[username] = password
        return "added"

    async def async_names(self) -> set[str] | None:
        return set(self.logins) if self.available else None

    async def async_remove(self, usernames: set[str], restart: bool) -> None:
        if self.fail_remove:
            self.fail_remove -= 1
            raise HomeAssistantError("Supervisor unavailable")
        for name in usernames:
            self.logins.pop(name, None)
        self.restarts += restart


@pytest.fixture
def addon():
    fake = FakeAddon()
    # The test broker's host stands for the add-on's: changing HA's MQTT entry would reload its mocked client.
    with (
        patch("custom_components.lumilang.install.AddonLogins", return_value=fake),
        patch("custom_components.lumilang.install.async_get_source_ip", return_value=LAN),
        patch("custom_components.lumilang.install.ADDON_HOSTS", ("mock-broker",)),
        patch("custom_components.lumilang.install.LOCAL_HOSTS", ("mock-broker",)),
    ):
        yield fake


def other_broker():
    """A broker that is not the add-on: HA can't add a login on it."""
    return patch("custom_components.lumilang.install.ADDON_HOSTS", ())


@pytest.fixture
async def ws(hass, mqtt_mock, hass_ws_client, addon):
    assert await async_setup_component(hass, DOMAIN, {})
    return await hass_ws_client(hass)


async def link(client, **fields) -> dict:
    await client.send_json_auto_id({"type": f"{DOMAIN}/install/link", **fields})
    reply = await client.receive_json()
    assert reply["success"], reply
    return reply["result"]


def token(url: str) -> dict:
    assert url.startswith(f"{INSTALL_PAGE}#t=")
    raw = url.split("#t=", 1)[1]
    return json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))


def announce(hass, panel_id: str, claim: str | None, retain: bool = False) -> None:
    payload = {**ANNOUNCE, "id": panel_id} | ({"claim": claim} if claim is not None else {})
    async_fire_mqtt_message(hass, f"disp/{panel_id}/up/announce", json.dumps(payload), retain=retain)


def acks(mqtt_mock, panel_id: str) -> list:
    return [json.loads(p) for p, retain in published(mqtt_mock, "dn/claim", panel_id) if not retain]


# --- links ----------------------------------------------------------------------------------


async def test_a_link_on_the_addon_adds_a_broker_login(hass, ws, addon):
    users = len(await hass.auth.async_get_users())
    made = await link(ws, name="Kitchen panel")
    t = token(made["url"])
    assert made["broker"] == "minted" and made["broker_restart"] and t["id"] == made["panel_id"]
    assert t["id"].startswith("dfp_") and len(t["id"]) == 20
    assert (t["v"], t["name"], t["exp"]) == (1, "Kitchen panel", made["expires"])
    assert t["mqtt"] == {"uri": f"mqtt://{LAN}:1883", "id": t["id"], "pass": addon.logins[t["id"]], "cn": None}
    assert len(t["claim"]) == 22 and t["claim"] != t["mqtt"]["pass"]
    assert len(await hass.auth.async_get_users()) == users  # a broker login, not a Home Assistant user


async def test_a_link_on_another_broker_asks_for_the_password(hass, ws, addon):
    with other_broker():
        made = await link(ws)
    t = token(made["url"])
    assert made["broker"] == "typed" and t["mqtt"]["pass"] is None and t["mqtt"]["uri"] == f"mqtt://{LAN}:1883"
    assert made["panel_id"] not in addon.logins


async def test_no_link_without_mqtt(hass, hass_ws_client, addon):
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/install/link"})
    reply = await client.receive_json()
    assert "MQTT" in reply["error"]["message"]  # the claim could never be heard


async def test_a_link_without_the_addon_running(hass, ws, addon):
    addon.available = False
    made = await link(ws)
    assert made["broker"] == "typed" and made["panel_id"] not in addon.logins


async def test_a_link_opens_lumilang_ai_unless_the_yaml_names_another_page(hass, mqtt_mock, hass_ws_client, addon):
    assert INSTALL_PAGE == "https://lumilang.ai/install/"
    assert await async_setup_component(hass, DOMAIN, {DOMAIN: {"install_page": "http://localhost:4321/install/"}})
    made = await link(await hass_ws_client(hass))
    assert made["url"].startswith("http://localhost:4321/install/#t=")


async def test_a_link_carries_its_design(hass, ws):
    design = await hass.data[DESIGNS].async_create({"name": "Kitchen", "board": "dlc35010r"})
    t = token((await link(ws, design_id=design["id"]))["url"])
    assert (t["design"], t["board"]) == ("Kitchen", "dlc35010r")
    await ws.send_json_auto_id({"type": f"{DOMAIN}/install/link", "design_id": "nope"})
    assert not (await ws.receive_json())["success"]


@pytest.mark.parametrize(
    "msg",
    [
        {"type": f"{DOMAIN}/install/link"},
        {"type": f"{DOMAIN}/install/cancel", "panel_id": "dfp_1"},
        {"type": f"{DOMAIN}/install/pending"},
        {"type": f"{DOMAIN}/install/boards"},
    ],
)
async def test_links_are_for_admins(hass, mqtt_mock, hass_ws_client, hass_read_only_access_token, addon, msg):
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id(msg)
    assert (await client.receive_json())["error"]["code"] == "unauthorized"


async def test_cancel_removes_the_login(hass, ws, addon):
    made = await link(ws)
    await ws.send_json_auto_id({"type": f"{DOMAIN}/install/pending"})
    assert [p["panel_id"] for p in (await ws.receive_json())["result"]["pending"]] == [made["panel_id"]]
    await ws.send_json_auto_id({"type": f"{DOMAIN}/install/cancel", "panel_id": made["panel_id"]})
    assert (await ws.receive_json())["success"]
    assert made["panel_id"] not in addon.logins and made["panel_id"] not in hass.data[INSTALLS].reserved


async def test_a_failed_login_leaves_nothing(hass, ws, addon):
    addon.fail = True
    await ws.send_json_auto_id({"type": f"{DOMAIN}/install/link"})
    assert not (await ws.receive_json())["success"]
    installs = hass.data[INSTALLS]
    assert installs.reserved == {} and installs.data.logins == []


async def test_an_id_never_takes_an_existing_name(hass, ws, addon):
    addon.logins["dfp_0000000000000000"] = "someone's"
    ids = iter(["0000000000000000", "1111111111111111"])
    with patch("custom_components.lumilang.install.secrets.token_hex", side_effect=lambda _n: next(ids)):
        made = await link(ws)
    assert made["panel_id"] == "dfp_1111111111111111"
    assert addon.logins["dfp_0000000000000000"] == "someone's"  # never re-passworded


class Manager:
    """The Supervisor's view of the add-on: options it holds, restarts it does (or fails)."""

    def __init__(self) -> None:
        self.options = {"logins": [{"username": "someone", "password": "theirs"}], "anonymous": False}
        self.fail_restart = False

    async def async_get_addon_info(self):
        await asyncio.sleep(0)  # a Supervisor call yields, as two links racing would
        state = type("State", (), {"value": "running"})()
        return type("Info", (), {"options": json.loads(json.dumps(self.options)), "state": state})()

    async def async_set_addon_options(self, options):
        await asyncio.sleep(0)
        self.options = options

    async def async_restart_addon(self):
        if self.fail_restart:
            raise HomeAssistantError("no restart")


@pytest.fixture
def supervisor():
    manager = Manager()
    with (
        patch.object(AddonLogins, "_manager", return_value=manager),
        patch("custom_components.lumilang.install.is_hassio", return_value=True),
    ):
        yield manager


async def test_the_addon_rolls_back_a_login_it_could_not_start(hass, supervisor):
    supervisor.fail_restart = True
    with pytest.raises(HomeAssistantError):
        await AddonLogins(hass).async_add("dfp_x", "pw")
    assert [login["username"] for login in supervisor.options["logins"]] == ["someone"]


async def test_two_links_at_once_keep_every_login_and_option(hass, supervisor):
    logins = AddonLogins(hass)
    results = await asyncio.gather(logins.async_add("dfp_a", "1"), logins.async_add("dfp_b", "2"))
    assert results == ["added", "added"]
    assert [login["username"] for login in supervisor.options["logins"]] == ["someone", "dfp_a", "dfp_b"]
    assert supervisor.options["anonymous"] is False
    await logins.async_remove({"dfp_a"}, restart=False)
    assert [login["username"] for login in supervisor.options["logins"]] == ["someone", "dfp_b"]


# --- adoption -------------------------------------------------------------------------------


async def test_a_live_claim_adopts_and_is_acknowledged(hass, ws, mqtt_mock):
    hass.states.async_set("switch.fan", "off", {"friendly_name": "Fan"})
    area = ar.async_get(hass).async_create("Kitchen")
    design = await hass.data[DESIGNS].async_create({"name": "Kitchen", "spec": {"tiles": ["switch.fan"]}})
    made = await link(ws, name="Kitchen panel", area_id=area.id, design_id=design["id"])
    t = token(made["url"])
    announce(hass, t["id"], t["claim"])
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, t["id"])
    assert entry is not None and entry.title == "Kitchen panel" and entry.data[CONF_LOGIN] == t["id"]
    assert "claim" not in json.dumps(dict(entry.data))  # never kept, never logged
    device = dr.async_get(hass).async_get(entry.runtime_data.device_id)
    assert device.area_id == area.id and entry.runtime_data.design == design["id"]
    assert acks(mqtt_mock, t["id"]) == [{"adopted": True}]
    notes = persistent_notification._async_get_or_create_notifications(hass)
    assert any("It's showing “Kitchen”" in n["message"] for n in notes.values())


async def test_a_panel_named_by_its_own_key_claims_by_its_account(hass, ws, mqtt_mock):
    """Firmware names its topics by its key's id and signs in with the link's id: the claim goes by the latter."""
    t = token((await link(ws, name="Hall panel"))["url"])
    ident = "0123456789abcdef0123456789abcdef"
    payload = {**ANNOUNCE, "id": ident, "ident": ident, "account": t["id"], "claim": t["claim"]}
    async_fire_mqtt_message(hass, f"disp/{ident}/up/announce", json.dumps(payload), retain=False)
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, ident)
    assert entry is not None and entry.title == "Hall panel" and entry.data[CONF_LOGIN] == t["id"]
    assert acks(mqtt_mock, ident) == [{"adopted": True}] and t["id"] not in hass.data[INSTALLS].reserved


async def test_a_repeated_claim_is_acknowledged_again_not_adopted_again(hass, ws, mqtt_mock):
    t = token((await link(ws))["url"])
    announce(hass, t["id"], t["claim"])
    await hass.async_block_till_done()
    announce(hass, t["id"], t["claim"])  # the ack was lost: the panel says it again on reconnect
    await hass.async_block_till_done()
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    assert acks(mqtt_mock, t["id"]) == [{"adopted": True}] * 2


async def test_a_retained_claim_adopts_nothing(hass, ws, mqtt_mock):
    t = token((await link(ws))["url"])
    announce(hass, t["id"], t["claim"], retain=True)
    await hass.async_block_till_done()
    assert hass.config_entries.async_entries(DOMAIN) == [] and acks(mqtt_mock, t["id"]) == []


@pytest.mark.parametrize("claim", ["wrong-claim-value-0000", None, "", "bad claim!"])
async def test_a_wrong_or_missing_claim_adopts_nothing(hass, ws, mqtt_mock, claim):
    t = token((await link(ws))["url"])
    announce(hass, t["id"], claim)
    await hass.async_block_till_done()
    assert hass.config_entries.async_entries(DOMAIN) == [] and t["id"] in hass.data[INSTALLS].reserved


async def test_a_claim_is_used_once(hass, ws, mqtt_mock):
    first, second = token((await link(ws))["url"]), token((await link(ws))["url"])
    announce(hass, first["id"], first["claim"])
    await hass.async_block_till_done()
    announce(hass, first["id"], first["claim"])  # the same claim again: acknowledged, not adopted again
    announce(hass, second["id"], first["claim"])  # and it opens no other id
    await hass.async_block_till_done()
    assert [e.unique_id for e in hass.config_entries.async_entries(DOMAIN)] == [first["id"]]
    assert second["id"] in hass.data[INSTALLS].reserved


async def test_a_failed_adoption_keeps_the_link_and_sends_no_ack(hass, ws, mqtt_mock, addon):
    t = token((await link(ws))["url"])
    installs = hass.data[INSTALLS]
    with patch.object(installs, "_async_adopt", side_effect=HomeAssistantError("flow aborted")):
        assert not await installs.async_claim(t["id"], json.dumps({"id": t["id"], "claim": t["claim"]}))
    assert acks(mqtt_mock, t["id"]) == [] and t["id"] in installs.reserved and t["id"] in addon.logins
    announce(hass, t["id"], t["claim"])  # the panel tries again on its next connect
    await hass.async_block_till_done()
    assert hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, t["id"]) is not None


async def test_a_late_claim_adopts_nothing(hass, ws, mqtt_mock):
    t = token((await link(ws))["url"])
    later = time.time() + ADOPT_S + 60
    with patch("custom_components.lumilang.install.time.time", return_value=later):
        assert not await hass.data[INSTALLS].async_claim(t["id"], json.dumps({"id": t["id"], "claim": t["claim"]}))


async def test_two_claims_at_once_adopt_once_and_ack_after(hass, ws, mqtt_mock):
    t = token((await link(ws))["url"])
    installs = hass.data[INSTALLS]
    payload = json.dumps({**ANNOUNCE, "id": t["id"], "claim": t["claim"]})
    assert await asyncio.gather(installs.async_claim(t["id"], payload), installs.async_claim(t["id"], payload)) == [
        True,
        True,
    ]
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    assert acks(mqtt_mock, t["id"]) == [{"adopted": True}] * 2


async def test_a_failed_removal_is_retried(hass, ws, mqtt_mock, addon):
    t = token((await link(ws))["url"])
    announce(hass, t["id"], t["claim"])
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, t["id"])
    addon.fail_remove = 1
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    installs = hass.data[INSTALLS]
    assert t["id"] in addon.logins and t["id"] in installs.data.logins  # still tracked
    assert t["id"] not in installs.data.adopted
    await installs.async_reconcile()
    assert t["id"] not in addon.logins and installs.data.logins == [] and addon.restarts == 1


async def test_an_untracked_leftover_is_reconciled(hass, ws, addon):
    installs = hass.data[INSTALLS]
    installs.data.logins.append("dfp_interrupted")  # an add interrupted after tracking (a closed websocket)
    addon.logins["dfp_interrupted"] = "pw"
    await installs.async_reconcile()
    assert "dfp_interrupted" not in addon.logins and addon.restarts == 0  # batched: no restart for it
    assert "homeassistant" in addon.logins  # never touches a login HA didn't make


async def test_claims_are_heard_once_mqtt_connects(hass, ws, mqtt_mock):
    t = token((await link(ws))["url"])
    installs = hass.data[INSTALLS]
    installs._unsub_claims()
    installs._unsub_claims = None
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, True)
    await hass.async_block_till_done()
    announce(hass, t["id"], t["claim"])
    await hass.async_block_till_done()
    assert hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, t["id"]) is not None


async def test_the_claim_is_stored_only_as_a_hash(hass, ws, hass_storage):
    t = token((await link(ws))["url"])
    await hass.async_block_till_done()
    assert t["claim"] not in json.dumps(hass_storage[f"{DOMAIN}.installs"])


async def test_a_reserved_id_gets_no_discovery_card(hass, ws):
    t = token((await link(ws))["url"])
    info = MqttServiceInfo(
        topic=f"disp/{t['id']}/up/announce",
        payload=json.dumps({**ANNOUNCE, "id": t["id"]}),
        qos=0,
        retain=True,
        subscribed_topic="disp/+/up/announce",
        timestamp=0,
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_MQTT}, data=info
    )
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "awaiting_claim")


async def test_a_typed_broker_adoption_notifies_too(hass, ws, mqtt_mock, addon):
    with other_broker():
        t = token((await link(ws, name="Hall panel"))["url"])
    announce(hass, t["id"], t["claim"])
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, t["id"])
    assert CONF_LOGIN not in entry.data
    notes = persistent_notification._async_get_or_create_notifications(hass)
    assert any(n["message"] == "Hall panel is on your wall." for n in notes.values())


async def test_pending_links_survive_a_restart(hass, ws, mqtt_mock, addon):
    t = token((await link(ws))["url"])
    await hass.data[INSTALLS].async_unload()
    again = Installs(hass, addon)
    await again.async_load()
    await hass.async_block_till_done(wait_background_tasks=True)
    hass.data[INSTALLS] = again
    assert again.reserved[t["id"]].claim_hash == claim_hash(t["claim"])
    announce(hass, t["id"], t["claim"])
    await hass.async_block_till_done()
    assert hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, t["id"]) is not None


async def test_unused_links_expire_with_their_login(hass, ws, addon):
    made = await link(ws)
    installs = hass.data[INSTALLS]
    assert made["panel_id"] in installs._timers
    with patch("custom_components.lumilang.install.time.time", return_value=time.time() + ADOPT_S + 60):
        await installs.async_prune()
    assert made["panel_id"] not in installs.reserved and made["panel_id"] not in addon.logins
    assert addon.restarts == 0  # an expiry waits for the broker's next restart


async def test_removing_the_panel_removes_its_login(hass, ws, mqtt_mock, addon):
    t = token((await link(ws))["url"])
    announce(hass, t["id"], t["claim"])
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, t["id"])
    await ws.send_json_auto_id({"type": f"{DOMAIN}/panels/list"})
    listed = (await ws.receive_json())["result"]["panels"]
    assert listed[0]["broker_restart_on_delete"] is True
    assert listed[0]["login_revoked_on_delete"] is True
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert t["id"] not in addon.logins and hass.data[INSTALLS].data.logins == []
    assert addon.restarts == 1  # a revocation takes effect at once


# --- replacing a panel ----------------------------------------------------------------------


async def _adopted(hass, client) -> tuple[MockConfigEntry, dict]:
    t = token((await link(client, name="Kitchen panel"))["url"])
    announce(hass, t["id"], t["claim"])
    await hass.async_block_till_done()
    return hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, t["id"]), t


async def test_a_replacement_takes_over_the_old_panel(hass, ws, mqtt_mock, addon):
    old, first = await _adopted(hass, ws)
    entity_ids = {e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), old.entry_id)}
    made = await link(ws, replace_panel_id=first["id"])
    t = token(made["url"])
    assert t["id"] != first["id"] and t["name"] == "Kitchen panel"
    assert first["id"] in addon.logins and t["id"] in addon.logins  # the old login stays until the new board is in
    announce(hass, t["id"], t["claim"])
    await hass.async_block_till_done()
    assert (old.unique_id, len(hass.config_entries.async_entries(DOMAIN))) == (t["id"], 1)
    after = {e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), old.entry_id)}
    assert after == entity_ids  # automations keep their entities
    assert first["id"] not in addon.logins and t["id"] in addon.logins
    assert acks(mqtt_mock, t["id"]) == [{"adopted": True}]


async def test_a_cancelled_or_expired_replacement_changes_nothing(hass, ws, addon):
    old, first = await _adopted(hass, ws)
    made = await link(ws, replace_panel_id=first["id"])
    await ws.send_json_auto_id({"type": f"{DOMAIN}/install/cancel", "panel_id": made["panel_id"]})
    assert (await ws.receive_json())["success"]
    expiring = await link(ws, replace_panel_id=first["id"])
    with patch("custom_components.lumilang.install.time.time", return_value=time.time() + ADOPT_S + 60):
        await hass.data[INSTALLS].async_prune()
    assert old.unique_id == first["id"] and first["id"] in addon.logins
    assert made["panel_id"] not in addon.logins and expiring["panel_id"] not in addon.logins
