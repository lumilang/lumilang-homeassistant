"""The local broker over TCP (HA-62, HA-63): a panel on the home network signs in with its account and secret,
names its topics by its own id, and stays inside them; every bound holds and no packet takes Home Assistant down."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import random
import socket
import threading
import time
from typing import Any
from unittest.mock import patch

from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
import paho.mqtt.client as paho

from custom_components.lumilang import wslink, wslink_broker
from custom_components.lumilang.const import DOMAIN, TRANSPORT_WS
from custom_components.lumilang.install import INSTALLS, Installs, Reservation, claim_hash
from custom_components.lumilang.wslink import WSLINK

from .conftest import ANNOUNCE
from .local_broker_fixtures import ACCOUNT, _free_port
from .wslink_wire import CONNACK_OK, CONNACK_REFUSED, connect, publish, subscribe, until

IDENT = "0123456789abcdef0123456789abcdef"  # a panel's own id: what its key's hash names it


class TcpPanel:
    """A stock paho client over plain TCP, as the firmware's esp-mqtt is to the broker."""

    def __init__(self, port: int, account: str, secret: str, client_id: str = IDENT, topics: str = "") -> None:
        self.port, self.refused, self.messages = port, None, []
        self.connected, self.dropped = threading.Event(), threading.Event()
        self.client = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=client_id)
        self.client.username_pw_set(account, secret)
        self.client.will_set(f"disp/{topics or client_id}/up/status", b"offline", qos=1, retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_message = lambda _c, _u, m: self.messages.append((m.topic, bytes(m.payload), bool(m.retain)))
        self.client.on_disconnect = lambda *_a: self.dropped.set()

    def _on_connect(self, _c: Any, _u: Any, _f: Any, reason: Any, _p: Any = None) -> None:
        if reason.is_failure:
            self.refused = reason
        else:
            self.connected.set()

    async def start(self) -> TcpPanel:
        self.client.connect_async("127.0.0.1", self.port, keepalive=30)
        self.client.loop_start()
        await until(lambda: self.connected.is_set() or self.refused is not None)
        return self

    async def stop(self, hass: Any) -> None:
        self.client.disconnect()
        await hass.async_add_executor_job(self.client.loop_stop)


async def raw(port: int, data: bytes, within: float = 3.0) -> bytes:
    """Send bytes on a fresh socket; what came back before the broker closed it (or `within` passed)."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(data)
    await writer.drain()
    out = b""
    try:
        async with asyncio.timeout(within):
            while chunk := await reader.read(4096):
                out += chunk
    except TimeoutError:
        out += b"<open>"
    writer.close()
    return out


async def test_a_panel_signs_in_with_its_account_and_lives_under_its_own_id(hass, broker):
    await broker.link.async_publish(f"disp/{IDENT}/dn/lumilang/doc", b'{"doc":1}', True, 1)
    broker.heard.clear()
    panel = await TcpPanel(broker.port, ACCOUNT, broker.secret).start()
    assert panel.refused is None and list(broker.link.live) == [IDENT]
    panel.client.subscribe(f"disp/{IDENT}/dn/#", 1)
    panel.client.publish(f"disp/{IDENT}/up/status", b"online", qos=1, retain=True)
    await until(lambda: panel.messages and broker.heard)
    assert panel.messages == [(f"disp/{IDENT}/dn/lumilang/doc", b'{"doc":1}', True)]
    assert broker.heard == [(f"disp/{IDENT}/up/status", b"online", True)]
    assert broker.secrets.bound(ACCOUNT) == IDENT
    await panel.stop(hass)


async def test_the_account_keeps_the_first_id_it_signed_in_with(hass, broker):
    await (await TcpPanel(broker.port, ACCOUNT, broker.secret).start()).stop(hass)
    other = await TcpPanel(broker.port, ACCOUNT, broker.secret, client_id="ffffffffffffffffffffffffffffffff").start()
    assert other.refused is not None  # the login alone does not open another panel's topics
    await hass.async_add_executor_job(other.client.loop_stop)


async def test_a_wrong_secret_or_an_unknown_account_is_refused(hass, broker):
    for account, secret in ((ACCOUNT, "nope"), ("dfp_ffffffffffffffff", broker.secret), (ACCOUNT, None)):
        assert await raw(broker.port, connect(IDENT, account, secret)) == CONNACK_REFUSED
    assert broker.link.live == {} and broker.secrets.bound(ACCOUNT) is None


async def test_a_panel_that_writes_outside_its_up_is_disconnected(hass, broker):
    hello = connect(IDENT, ACCOUNT, broker.secret)
    out = await raw(broker.port, hello + publish(f"disp/{IDENT}/dn/lumilang/doc", b"x") + publish("disp/x/up/a", b"x"))
    assert out == CONNACK_OK and broker.heard == []
    out = await raw(broker.port, hello + subscribe("disp/#"))
    assert out.startswith(CONNACK_OK) and not out.endswith(b"<open>")


async def test_a_packet_over_the_limit_ends_the_connection(hass, broker):
    reader, writer = await asyncio.open_connection("127.0.0.1", broker.port)
    writer.write(connect(IDENT, ACCOUNT, broker.secret))
    assert await reader.readexactly(4) == CONNACK_OK
    writer.write(publish(f"disp/{IDENT}/up/health", b"x" * (wslink_broker.MAX_PACKET + 1)))
    async with asyncio.timeout(3):
        with contextlib.suppress(ConnectionResetError):  # closed with the packet unread
            assert await reader.read() == b""  # closed, unanswered
    writer.close()
    await until(lambda: not broker.link.live)
    assert broker.heard == []


async def test_a_panel_beyond_the_limit_of_connections_is_turned_away(hass, broker):
    with patch.object(wslink_broker, "MAX_LIVE", 0):
        assert await raw(broker.port, connect(IDENT, ACCOUNT, broker.secret)) == b"\x20\x02\x00\x03"


async def test_a_panel_holds_a_bounded_number_of_retained_topics(hass, broker):
    panel = await TcpPanel(broker.port, ACCOUNT, broker.secret).start()
    for n in range(wslink_broker.MAX_RETAINED + 5):
        panel.client.publish(f"disp/{IDENT}/up/t{n}", b"x", qos=1, retain=True)
    await until(lambda: len(broker.heard) == wslink_broker.MAX_RETAINED + 5)
    held = [t for t in broker.link.retained if t.startswith(f"disp/{IDENT}/up/")]
    assert len(held) == wslink_broker.MAX_RETAINED
    await panel.stop(hass)


async def test_home_assistants_retained_messages_leave_the_panel_its_own(hass, broker):
    for n in range(wslink_broker.MAX_RETAINED):
        await broker.link.async_publish(f"disp/{IDENT}/dn/d{n}", b"x", True, 1)
    panel = await TcpPanel(broker.port, ACCOUNT, broker.secret).start()
    panel.client.publish(f"disp/{IDENT}/up/status", b"online", qos=1, retain=True)
    try:
        await until(lambda: f"disp/{IDENT}/up/status" in broker.link.retained)
    finally:
        await panel.stop(hass)


async def test_a_login_cannot_take_another_panels_id(hass, broker):
    await (await TcpPanel(broker.port, ACCOUNT, broker.secret).start()).stop(hass)
    thief = "dfp_ffffffffffffffff"
    secret = await broker.secrets.async_mint(thief)
    taken = await TcpPanel(broker.port, thief, secret).start()  # an unused install link's login, the same IDENT
    assert taken.refused is not None and broker.secrets.bound(thief) is None
    await hass.async_add_executor_job(taken.client.loop_stop)


async def test_the_phone_app_signs_in_with_a_suffixed_client_id_under_its_own_topics(hass, broker):
    await broker.link.async_publish(f"disp/{IDENT}/dn/lumilang/doc", b'{"doc":1}', True, 1)
    phone = await TcpPanel(broker.port, ACCOUNT, broker.secret, client_id=f"{IDENT}-android", topics=IDENT).start()
    assert phone.refused is None and list(broker.link.live) == [IDENT]
    assert broker.secrets.bound(ACCOUNT) == IDENT
    phone.client.subscribe(f"disp/{IDENT}/dn/#", 1)
    await until(lambda: phone.messages)
    assert phone.messages == [(f"disp/{IDENT}/dn/lumilang/doc", b'{"doc":1}', True)]
    await phone.stop(hass)


async def test_a_suffixed_client_id_cannot_take_another_panels_id(hass, broker):
    await (await TcpPanel(broker.port, ACCOUNT, broker.secret).start()).stop(hass)
    thief = "dfp_ffffffffffffffff"
    secret = await broker.secrets.async_mint(thief)
    taken = await TcpPanel(broker.port, thief, secret, client_id=f"{IDENT}-android", topics=IDENT).start()
    assert taken.refused is not None and broker.secrets.bound(thief) is None
    await hass.async_add_executor_job(taken.client.loop_stop)


async def test_a_last_will_reaches_home_assistant(hass, broker):
    panel = await TcpPanel(broker.port, ACCOUNT, broker.secret).start()
    panel.client._sock.close()  # no DISCONNECT: the socket just goes
    await until(lambda: (f"disp/{IDENT}/up/status", b"offline", True) in broker.heard)
    await hass.async_add_executor_job(panel.client.loop_stop)


async def test_random_bytes_never_take_the_broker_down(hass, broker):
    """A fuzz of the parser: garbage, cut packets and mutated CONNECTs, then a real panel still signs in."""
    chance = random.Random(1883)
    hello = connect(IDENT, ACCOUNT, broker.secret)
    with patch.object(broker.link, "_strike", lambda _address: None):  # the fuzz must not shut its own address
        for _ in range(300):
            kind = chance.randrange(3)
            if kind == 0:
                data = chance.randbytes(chance.randrange(1, 64))
            elif kind == 1:
                data = hello[: chance.randrange(1, len(hello))]
            else:
                mutated = bytearray(hello + publish(f"disp/{IDENT}/up/x", b"y", qos=1))
                for _ in range(chance.randrange(1, 4)):
                    mutated[chance.randrange(len(mutated))] = chance.randrange(256)
                data = bytes(mutated)
            await raw(broker.port, data, within=0.05)
    await until(lambda: not broker.link.live)
    panel = await TcpPanel(broker.port, ACCOUNT, broker.secret).start()
    assert panel.refused is None
    await panel.stop(hass)


async def test_the_broker_listens_on_the_home_network_only(hass, socket_enabled):
    adapters = [
        {"enabled": True, "ipv4": [{"address": "192.168.1.20"}, {"address": "127.0.0.1"}]},
        {"enabled": True, "ipv4": [{"address": "5.6.7.8"}, {"address": "169.254.3.4"}, {"address": "100.101.1.2"}]},
        {"enabled": True, "ipv4": [{"address": "172.17.0.1"}]},
        {"enabled": False, "ipv4": [{"address": "10.0.0.4"}]},
    ]
    network = "homeassistant.components.network"
    with (
        patch(f"{network}.async_get_adapters", return_value=adapters),
        patch(f"{network}.async_get_source_ip", return_value="192.168.1.20"),
    ):
        assert await wslink.async_lan_addresses(hass) == ["192.168.1.20", "172.17.0.1"]  # the routed one first


async def test_a_taken_port_is_one_repair_and_one_form_error(hass, socket_enabled, lan):
    assert await async_setup_component(hass, DOMAIN, {})
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        assert await wslink.async_enable_tcp(hass, port) == "port_in_use"
        issue = ir.async_get(hass).async_get_issue(DOMAIN, wslink.TCP_UNAVAILABLE)
        assert issue is not None and issue.translation_key == "local_broker_unavailable_port_in_use"
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "esp"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "local_broker"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"enabled": True, "port": port})
        assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "port_in_use"}
    free = _free_port()
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"enabled": True, "port": free})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "local_broker_ready"
    assert result["description_placeholders"] == {"uri": f"mqtt://127.0.0.1:{free}"}
    assert ir.async_get(hass).async_get_issue(DOMAIN, wslink.TCP_UNAVAILABLE) is None
    assert wslink.status(hass)["tcp"] == "on"
    await hass.data[WSLINK].link.async_stop()


async def test_a_taken_new_port_keeps_the_old_one(hass, broker):
    panel = await TcpPanel(broker.port, ACCOUNT, broker.secret).start()
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        assert await wslink.async_enable_tcp(hass, taken.getsockname()[1]) == "port_in_use"
    assert broker.link.tcp_port == broker.port
    assert ir.async_get(hass).async_get_issue(DOMAIN, wslink.TCP_UNAVAILABLE) is None
    await panel.stop(hass)
    again = await TcpPanel(broker.port, ACCOUNT, broker.secret).start()
    assert again.refused is None
    await again.stop(hass)


async def test_the_broker_comes_back_on_after_a_restart(hass, hass_storage, socket_enabled, lan):
    port = _free_port()
    kept = {"tcp": True, "port": port}
    hass_storage[f"{DOMAIN}.local_broker"] = {"version": 1, "key": f"{DOMAIN}.local_broker", "data": kept}
    assert await async_setup_component(hass, DOMAIN, {})
    assert wslink.tcp_uri(hass) == f"mqtt://127.0.0.1:{port}"
    await hass.data[WSLINK].link.async_stop()


async def test_an_install_link_names_the_local_broker_and_its_panel_adopts_itself(hass, hass_ws_client, broker):
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/install/link", "name": "Hall panel"})
    made = (await client.receive_json())["result"]
    assert made["broker"] == "builtin" and made["broker_restart"] is False
    raw_token = made["url"].split("#t=", 1)[1]
    token = json.loads(base64.urlsafe_b64decode(raw_token + "=" * (-len(raw_token) % 4)))
    account, secret = token["mqtt"]["id"], token["mqtt"]["pass"]
    assert token["mqtt"]["uri"] == f"mqtt://127.0.0.1:{broker.port}" and account == made["panel_id"]
    await hass.data[INSTALLS]._async_listen()
    panel = await TcpPanel(broker.port, account, secret).start()
    assert panel.refused is None
    panel.client.subscribe(f"disp/{IDENT}/dn/#", 1)
    hello = {**ANNOUNCE, "id": IDENT, "ident": IDENT, "account": account, "remote": True}
    panel.client.publish(f"disp/{IDENT}/up/announce", json.dumps(hello), qos=1, retain=True)
    panel.client.publish(f"disp/{IDENT}/up/announce", json.dumps({**hello, "claim": token["claim"]}), qos=1)
    await until(lambda: hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, IDENT) is not None)
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, IDENT)
    assert (entry.title, entry.data["transport"], entry.data["broker_login"]) == ("Hall panel", TRANSPORT_WS, account)
    await until(lambda: any(t == f"disp/{IDENT}/dn/claim" for t, _p, _r in panel.messages))
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/list"})
    listed = (await client.receive_json())["result"]["panels"]
    assert listed[0]["broker_restart_on_delete"] is False  # the built-in broker restarts nothing
    assert listed[0]["login_revoked_on_delete"] is True  # so the dialog says it can't come back by itself
    await panel.stop(hass)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    again = await TcpPanel(broker.port, account, secret).start()
    assert again.refused is not None  # a removed panel's login is gone
    assert hass.data[WSLINK].secrets.removed(account) and hass.data[WSLINK].link.shut == {}  # refused without a strike
    await hass.async_add_executor_job(again.client.loop_stop)
    assert account not in hass.data[INSTALLS].data.adopted  # nor is its claim answered any more


async def test_a_link_pending_over_a_restart_is_still_heard(hass, hass_storage, socket_enabled, lan):
    port, claim = _free_port(), "a-claim"
    secrets = wslink.Secrets(hass)
    secret = await secrets.async_mint(ACCOUNT)
    hass_storage[f"{DOMAIN}.local_broker"] = {"version": 1, "data": {"tcp": True, "port": port}}
    link = Reservation(ACCOUNT, "Hall panel", None, None, None, time.time(), claim_hash(claim), builtin=True)
    before = Installs(hass)
    before.reserved[ACCOUNT] = link
    await before._async_save()
    assert await async_setup_component(hass, DOMAIN, {})  # Home Assistant starts again, with no MQTT integration
    panel = await TcpPanel(port, ACCOUNT, secret).start()
    try:
        hello = {**ANNOUNCE, "id": IDENT, "account": ACCOUNT, "remote": True, "claim": claim}
        panel.client.publish(f"disp/{IDENT}/up/announce", json.dumps(hello), qos=1)
        await until(lambda: hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, IDENT) is not None)
        await hass.async_block_till_done()
    finally:
        await panel.stop(hass)
        await hass.data[WSLINK].link.async_stop()


async def _silent(port: int, source: str) -> asyncio.StreamWriter:
    _reader, writer = await asyncio.open_connection("127.0.0.1", port, local_addr=(source, 0))
    return writer


async def test_idle_sockets_from_many_addresses_cannot_keep_a_panel_out(hass, broker):
    idle = [await _silent(broker.port, f"127.0.0.{n}") for n in range(2, 2 + 3 * wslink_broker.MAX_WAITING)]
    await until(lambda: len(broker.link.waiting) == wslink_broker.MAX_WAITING)  # each newcomer pushed out the oldest
    panel = await TcpPanel(broker.port, ACCOUNT, broker.secret).start()
    assert panel.refused is None and panel.connected.is_set()
    await panel.stop(hass)
    for writer in idle:
        writer.transport.abort()


async def test_a_socket_that_stays_silent_counts_as_a_failed_login(hass, broker):
    with patch.object(wslink_broker, "CONNECT_WITHIN", 0.05):
        for _ in range(wslink_broker.BAD_LOGINS):
            writer = await _silent(broker.port, "127.0.0.9")
            await until(lambda: not broker.link.waiting)
            writer.transport.abort()
    assert "127.0.0.9" in broker.link.shut
