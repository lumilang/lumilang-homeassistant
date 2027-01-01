"""Install links (docs/api.md §2): a login of the broker inside Home Assistant, a claim the panel proves, adoption
without a card."""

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
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.service_info.mqtt import MqttServiceInfo
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import wslink
from custom_components.lumilang.const import (
    CONF_LOGIN,
    DOMAIN,
    INSTALL_PAGE,
)
from custom_components.lumilang.designs import DESIGNS
from custom_components.lumilang.install import ADOPT_S, INSTALLS, Installs, claim_hash

from .conftest import ANNOUNCE, added

LAN = "192.168.1.10"


@pytest.fixture
def addon():
    """A Home Assistant on the home network."""
    with patch.object(wslink, "async_lan_addresses", return_value=[LAN]):
        yield


@pytest.fixture
async def ws(hass, hass_ws_client, addon):
    assert await async_setup_component(hass, DOMAIN, {})
    return await hass_ws_client(hass)


@pytest.fixture
def sent(hass, ws) -> list:
    """Every message the broker sent a panel but a password: (topic, payload)."""
    out: list = []
    hass.data[wslink.WSLINK].link.listeners.append(lambda topic, payload, _retain: out.append((topic, payload)))
    return out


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
    """What the panel publishes once it signed in with the link's login, which that binds to its id."""
    state = hass.data[wslink.WSLINK]
    state.secrets.bind(panel_id, panel_id)
    payload = {**ANNOUNCE, "id": panel_id} | ({"claim": claim} if claim is not None else {})
    state.link.hear(f"disp/{panel_id}/up/announce", json.dumps(payload).encode(), retain)


def acks(sent: list, panel_id: str) -> list:
    return [json.loads(payload) for topic, payload in sent if topic == f"disp/{panel_id}/dn/claim"]


def signs_in(hass, account: str, secret: str) -> bool:
    return hass.data[wslink.WSLINK].secrets.verify(account, secret)


# --- links ----------------------------------------------------------------------------------


async def test_a_link_carries_a_login_of_the_broker_inside_home_assistant(hass, ws, addon):
    """The audit's finding: a login on the add-on reaches that whole server, so a link never makes one."""
    users = len(await hass.auth.async_get_users())
    made = await link(ws, name="Kitchen panel")
    t = token(made["url"])
    assert made["broker"] == "builtin" and t["id"] == made["panel_id"]
    assert t["id"].startswith("dfp_") and len(t["id"]) == 20
    assert (t["v"], t["name"], t["exp"]) == (1, "Kitchen panel", made["expires"])
    assert t["mqtt"]["uri"] == f"ws://{LAN}:{hass.config.api.port}{wslink.PATH}" and t["mqtt"]["cn"] is None
    assert t["mqtt"]["id"] == t["id"] and signs_in(hass, t["id"], t["mqtt"]["pass"])
    assert len(t["claim"]) == 22 and t["claim"] != t["mqtt"]["pass"]
    assert len(await hass.auth.async_get_users()) == users


async def test_no_link_without_an_address(hass, ws):
    with patch.object(wslink, "async_lan_addresses", return_value=[]):
        await ws.send_json_auto_id({"type": f"{DOMAIN}/install/link"})
        reply = await ws.receive_json()
    assert reply["error"]["translation_key"] == "install_needs_address"  # the panel would have nowhere to dial
    assert hass.data[INSTALLS].reserved == {}


async def test_a_link_opens_lumilang_ai_unless_the_yaml_names_another_page(hass, hass_ws_client, addon):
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
    ],
)
async def test_links_are_for_admins(hass, hass_ws_client, hass_read_only_access_token, addon, msg):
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
    assert not signs_in(hass, made["panel_id"], token(made["url"])["mqtt"]["pass"])
    assert made["panel_id"] not in hass.data[INSTALLS].reserved


async def test_an_id_never_takes_an_existing_name(hass, ws, addon):
    ids = iter(["0000000000000000", "0000000000000000", "1111111111111111"])
    with patch("custom_components.lumilang.install.secrets.token_hex", side_effect=lambda _n: next(ids)):
        assert [(await link(ws))["panel_id"] for _ in range(2)] == ["dfp_" + "0" * 16, "dfp_" + "1" * 16]


async def test_links_an_older_version_stored_are_read(hass, hass_storage):
    """0.4.9 to 0.4.11 kept what became of the logins of an add-on beside the links."""
    row = {"panel_id": "dfp_a", "name": "Hall", "area_id": None, "design_id": None, "board": None, "made": time.time()}
    row |= {"claim_hash": "x", "login": False, "replaces": None, "builtin": True}
    kept = {"reserved": [row], "logins": [], "adopted": {"p": "y"}, "restart_pending": False, "revoke_pending": []}
    hass_storage[f"{DOMAIN}.installs"] = {"version": 1, "data": kept}
    await (installs := Installs(hass)).async_load()
    assert installs.reserved["dfp_a"].name == "Hall" and installs.data.adopted == {"p": "y"}
    await installs.async_unload()


# --- adoption -------------------------------------------------------------------------------


async def test_a_live_claim_adopts_and_is_acknowledged(hass, ws, sent):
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
    assert acks(sent, t["id"]) == [{"adopted": True}]
    notes = persistent_notification._async_get_or_create_notifications(hass)
    assert any("It's showing “Kitchen”" in n["message"] for n in notes.values())


async def test_a_panel_named_by_its_own_key_claims_by_its_account(hass, ws, sent):
    """Firmware names its topics by its key's id and signs in with the link's id: the claim goes by the latter."""
    t = token((await link(ws, name="Hall panel"))["url"])
    ident = "0123456789abcdef0123456789abcdef"
    payload = {**ANNOUNCE, "id": ident, "ident": ident, "account": t["id"], "claim": t["claim"]}
    state = hass.data[wslink.WSLINK]
    state.link.hear(f"disp/{ident}/up/announce", json.dumps(payload).encode(), False)
    await hass.async_block_till_done()
    assert not added(hass)  # the account it names is not the login that signed in under this id
    state.secrets.bind(t["id"], ident)
    state.link.hear(f"disp/{ident}/up/announce", json.dumps(payload).encode(), False)
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, ident)
    assert entry is not None and entry.title == "Hall panel" and entry.data[CONF_LOGIN] == t["id"]
    assert acks(sent, ident) == [{"adopted": True}] and t["id"] not in hass.data[INSTALLS].reserved


async def test_a_repeated_claim_is_acknowledged_again_not_adopted_again(hass, ws, sent):
    t = token((await link(ws))["url"])
    announce(hass, t["id"], t["claim"])
    await hass.async_block_till_done()
    announce(hass, t["id"], t["claim"])  # the ack was lost: the panel says it again on reconnect
    await hass.async_block_till_done()
    assert len(added(hass)) == 1
    assert acks(sent, t["id"]) == [{"adopted": True}] * 2


async def test_a_retained_claim_adopts_nothing(hass, ws, sent):
    t = token((await link(ws))["url"])
    announce(hass, t["id"], t["claim"], retain=True)
    await hass.async_block_till_done()
    assert added(hass) == [] and acks(sent, t["id"]) == []


@pytest.mark.parametrize("claim", ["wrong-claim-value-0000", None, "", "bad claim!"])
async def test_a_wrong_or_missing_claim_adopts_nothing(hass, ws, sent, claim):
    t = token((await link(ws))["url"])
    announce(hass, t["id"], claim)
    await hass.async_block_till_done()
    assert added(hass) == [] and t["id"] in hass.data[INSTALLS].reserved


async def test_a_claim_is_used_once(hass, ws, sent):
    first, second = token((await link(ws))["url"]), token((await link(ws))["url"])
    announce(hass, first["id"], first["claim"])
    await hass.async_block_till_done()
    announce(hass, first["id"], first["claim"])  # the same claim again: acknowledged, not adopted again
    announce(hass, second["id"], first["claim"])  # and it opens no other id
    await hass.async_block_till_done()
    assert [e.unique_id for e in added(hass)] == [first["id"]]
    assert second["id"] in hass.data[INSTALLS].reserved


async def test_a_failed_adoption_keeps_the_link_and_sends_no_ack(hass, ws, sent, addon):
    t = token((await link(ws))["url"])
    hass.data[wslink.WSLINK].secrets.bind(t["id"], t["id"])
    installs = hass.data[INSTALLS]
    with patch.object(installs, "_async_adopt", side_effect=HomeAssistantError("flow aborted")):
        assert not await installs.async_claim(t["id"], json.dumps({"id": t["id"], "claim": t["claim"]}))
    assert acks(sent, t["id"]) == [] and t["id"] in installs.reserved
    assert signs_in(hass, t["id"], t["mqtt"]["pass"])
    announce(hass, t["id"], t["claim"])  # the panel tries again on its next connect
    await hass.async_block_till_done()
    assert hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, t["id"]) is not None


async def test_a_late_claim_adopts_nothing(hass, ws, sent):
    t = token((await link(ws))["url"])
    later = time.time() + ADOPT_S + 60
    with patch("custom_components.lumilang.install.time.time", return_value=later):
        assert not await hass.data[INSTALLS].async_claim(t["id"], json.dumps({"id": t["id"], "claim": t["claim"]}))


async def test_two_claims_at_once_adopt_once_and_ack_after(hass, ws, sent):
    t = token((await link(ws))["url"])
    hass.data[wslink.WSLINK].secrets.bind(t["id"], t["id"])
    installs = hass.data[INSTALLS]
    payload = json.dumps({**ANNOUNCE, "id": t["id"], "claim": t["claim"]})
    assert await asyncio.gather(installs.async_claim(t["id"], payload), installs.async_claim(t["id"], payload)) == [
        True,
        True,
    ]
    assert len(added(hass)) == 1
    assert acks(sent, t["id"]) == [{"adopted": True}] * 2


async def test_the_password_in_the_link_ends_once_the_panel_has_its_own(hass, ws):
    """The audit's finding: whoever read the link kept the panel's password for ever."""
    t = token((await link(ws))["url"])
    state, told = hass.data[wslink.WSLINK], []
    publish = state.link.async_publish

    async def seen(topic, payload, retain=False, qos=1):
        told.append((topic, payload, retain))
        await publish(topic, payload, retain, qos)

    heard: list = []
    state.link.listeners.append(lambda topic, _payload, _retain: heard.append(topic))
    with patch.object(state.link, "async_publish", seen):
        announce(hass, t["id"], t["claim"])
        await hass.async_block_till_done()
        announce(hass, t["id"], t["claim"])  # neither the ack nor what followed it reached the panel
        await hass.async_block_till_done()
    logins = [json.loads(payload)["password"] for topic, payload, _r in told if topic == f"disp/{t['id']}/dn/login"]
    assert len(logins) == 2 and not any(retain for topic, _p, retain in told if topic.endswith("dn/login"))
    answers = [topic.rsplit("/", 1)[1] for topic, _p, _r in told if topic.endswith(("dn/login", "dn/claim"))]
    assert answers == ["login", "claim"] * 2  # the ack ends the claim, so it comes last
    assert f"disp/{t['id']}/dn/login" not in heard  # no listener learns a password
    assert signs_in(hass, t["id"], t["mqtt"]["pass"])  # firmware that does not know the message keeps working
    assert not signs_in(hass, t["id"], logins[0]) and signs_in(hass, t["id"], logins[1])
    assert not signs_in(hass, t["id"], t["mqtt"]["pass"]) and signs_in(hass, t["id"], logins[1])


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


async def test_pending_links_survive_a_restart(hass, ws, sent, addon):
    t = token((await link(ws))["url"])
    await hass.data[INSTALLS].async_unload()
    again = Installs(hass)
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
    assert made["panel_id"] not in installs.reserved
    assert not signs_in(hass, made["panel_id"], token(made["url"])["mqtt"]["pass"])


async def test_removing_the_panel_removes_its_login(hass, ws, sent, addon):
    t = token((await link(ws))["url"])
    announce(hass, t["id"], t["claim"])
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, t["id"])
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not hass.data[wslink.WSLINK].secrets.held(t["id"])


# --- replacing a panel ----------------------------------------------------------------------


async def _adopted(hass, client) -> tuple[MockConfigEntry, dict]:
    t = token((await link(client, name="Kitchen panel"))["url"])
    announce(hass, t["id"], t["claim"])
    await hass.async_block_till_done()
    return hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, t["id"]), t


async def test_a_replacement_takes_over_the_old_panel(hass, ws, sent):
    old, first = await _adopted(hass, ws)
    entity_ids = {e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), old.entry_id)}
    made = await link(ws, replace_panel_id=first["id"])
    t = token(made["url"])
    assert t["id"] != first["id"] and t["name"] == "Kitchen panel"
    held = hass.data[wslink.WSLINK].secrets.held
    assert held(first["id"]) and held(t["id"])  # the old login stays until the new board is in
    announce(hass, t["id"], t["claim"])
    await hass.async_block_till_done()
    assert (old.unique_id, len(added(hass))) == (t["id"], 1)
    after = {e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), old.entry_id)}
    assert after == entity_ids  # automations keep their entities
    assert not held(first["id"]) and held(t["id"])
    assert acks(sent, t["id"]) == [{"adopted": True}]


async def test_a_cancelled_or_expired_replacement_changes_nothing(hass, ws, addon):
    old, first = await _adopted(hass, ws)
    made = await link(ws, replace_panel_id=first["id"])
    await ws.send_json_auto_id({"type": f"{DOMAIN}/install/cancel", "panel_id": made["panel_id"]})
    assert (await ws.receive_json())["success"]
    expiring = await link(ws, replace_panel_id=first["id"])
    with patch("custom_components.lumilang.install.time.time", return_value=time.time() + ADOPT_S + 60):
        await hass.data[INSTALLS].async_prune()
    held = hass.data[wslink.WSLINK].secrets.held
    assert old.unique_id == first["id"] and held(first["id"])
    assert not held(made["panel_id"]) and not held(expiring["panel_id"])
