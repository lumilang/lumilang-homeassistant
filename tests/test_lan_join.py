"""A panel with no server finds Home Assistant on the LAN and joins with the code on its glass (PROV-2, SEC-36).

The guest login is held to its join: it publishes only its live announce and its answer, reads only its dn/adopt,
under an id nobody holds, for a bounded time; anything else ends it and counts against its address."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
from pathlib import Path
import re
import secrets
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import discovery_lan, mqtt_codec as codec, wslink, wslink_broker
from custom_components.lumilang.const import CONF_LOGIN, CONF_TRANSPORT, DOMAIN, TRANSPORT_WS

from .conftest import ANNOUNCE
from .local_broker_fixtures import ACCOUNT
from .wslink_wire import connect, publish, subscribe, until

NEW = "fedcba9876543210fedcba9876543210"  # the joining panel's own id
HELD = "0123456789abcdef0123456789abcdef"  # an id a login already holds
VECTORS = Path(__file__).parent / "fixtures" / "lan-join-hmac.json"  # lumilang-interfaces vectors/lan-join-hmac.json
REFUSED, NO_ROOM = b"\x20\x02\x00\x05", b"\x20\x02\x00\x03"


def mac(key: str, message: str) -> str:
    """Written out here, not taken from discovery_lan: the test holds the wire format, not the code."""
    return hmac.new(key.encode(), message.encode(), "sha256").hexdigest()


class Guest:
    """A panel with no server, by hand: it signs in as `guest` and speaks MQTT packet by packet."""

    def __init__(self, port: int, panel_id: str = NEW) -> None:
        self.port, self.id, self.buffer = port, panel_id, bytearray()
        self.code, self.nonce = f"{secrets.randbelow(10**6):06d}", secrets.token_hex(8)
        self.proofs: list[str] = []
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None

    async def open(
        self, password: str | None = None, will: tuple[str, bytes, int] | None = None, source: str = "127.0.0.1"
    ) -> bytes:
        self.reader, self.writer = await asyncio.open_connection("127.0.0.1", self.port, local_addr=(source, 0))
        self.writer.write(connect(self.id, "guest", password, will=will))
        try:
            async with asyncio.timeout(3):
                return await self.reader.readexactly(4)
        except (asyncio.IncompleteReadError, ConnectionError):
            return b""

    async def send(self, data: bytes) -> None:
        self.writer.write(data)
        await self.writer.drain()

    async def join(self) -> None:
        """Subscribe to its reply and announce itself with a fresh nonce, as the glass shows a fresh code."""
        await self.send(subscribe(f"disp/{self.id}/dn/adopt", 1))
        announce = {**ANNOUNCE, "id": self.id, "name": "Hall panel", "adopt": self.nonce}
        await self.send(publish(f"disp/{self.id}/up/announce", json.dumps(announce).encode()))

    async def message(self, within: float = 5.0) -> tuple[str, bytes] | None:
        """The next PUBLISH from the broker; None once the broker closed the connection."""
        async with asyncio.timeout(within):
            while True:
                if (sizes := codec.frame(self.buffer, 1 << 20)) and len(self.buffer) >= sizes[1]:
                    data = bytes(self.buffer[: sizes[1]])
                    del self.buffer[: sizes[1]]
                    if data[0] >> 4 == codec.PUBLISH:
                        packet = codec.read(data)
                        return packet.topic, packet.payload
                    continue
                try:
                    chunk = await self.reader.read(4096)
                except ConnectionError:
                    chunk = b""
                if not chunk:
                    return None
                self.buffer += chunk

    async def adopt_message(self) -> str:
        topic, payload = await self.message()
        assert topic == f"disp/{self.id}/dn/adopt"
        return payload.decode()

    async def answer(self, guess: str | None = None) -> dict[str, Any] | None:
        """As the firmware does: prove the code on the glass (a forger sends `guess`), then check the MAC on what HA
        sends and say so; the login it was sent, or None for `wrong`."""
        challenge = await self.adopt_message()
        assert challenge.startswith("c.") and len(challenge) == 34
        made = guess or mac(self.code, f"proof.{self.nonce}.{challenge[2:]}")
        self.proofs.append(made)
        await self.send(publish(f"disp/{self.id}/up/adopt", json.dumps({"proof": made}).encode()))
        sent = await self.adopt_message()
        if sent == "wrong":
            return None
        signature, body = sent.split(".", 1)
        ok = hmac.compare_digest(signature, mac(self.code, f"{self.nonce}.{body}"))
        await self.send(publish(f"disp/{self.id}/up/adopt", json.dumps({"ok": ok}).encode()))
        return json.loads(body) if ok else None

    async def closed(self, within: float = 3.0) -> bool:
        with contextlib.suppress(TimeoutError):
            return await self.message(within) is None
        return False

    def close(self) -> None:
        if self.writer:
            self.writer.close()


@pytest.fixture
async def guest(hass, broker):
    made: list[Guest] = []

    async def make(panel_id: str = NEW) -> Guest:
        made.append(Guest(broker.port, panel_id))
        return made[-1]

    yield make
    for one in made:
        one.close()


def strikes(broker) -> int:
    return len(broker.link.bad.get("127.0.0.1", [])) + (5 if "127.0.0.1" in broker.link.shut else 0)


def cards(hass) -> list[dict[str, Any]]:
    return hass.config_entries.flow.async_progress_by_handler(DOMAIN, match_context={"unique_id": NEW})


# --- the guest's limits ----------------------------------------------------------------------------------------------


async def test_a_guest_announces_itself_and_reads_its_reply(hass, broker, guest):
    panel = await guest()
    assert await panel.open() == b"\x20\x02\x00\x00"
    await panel.join()
    await until(lambda: any(topic.endswith("/up/announce") for topic, _p, _r in broker.heard))
    await broker.link.async_publish(f"disp/{NEW}/dn/adopt", b"x", False, 1)
    assert await panel.message() == (f"disp/{NEW}/dn/adopt", b"x")
    assert broker.link.live[NEW].guest and strikes(broker) == 0


@pytest.mark.parametrize(
    "packet",
    [
        subscribe("disp/#"),
        subscribe("#"),
        subscribe(f"disp/{NEW}/dn/#"),
        subscribe(f"disp/{NEW}/dn/lumilang/doc"),
        subscribe(f"disp/{HELD}/dn/adopt"),
        publish(f"disp/{NEW}/up/status", b"online"),
        publish(f"disp/{NEW}/up/announce", b"{}", retain=True),
        publish(f"disp/{HELD}/up/adopt", b'{"ok":true}'),
        publish(f"disp/{NEW}/dn/adopt", b"x"),
    ],
    ids=["all", "root", "own-dn", "own-doc", "other-adopt", "status", "retained", "other-up", "own-dn-write"],
)
async def test_a_guest_that_reaches_past_its_join_is_dropped_and_counted(hass, broker, guest, packet):
    await broker.link.async_publish(f"disp/{HELD}/dn/lumilang/doc", b"secret", True, 1)
    panel = await guest()
    assert await panel.open() == b"\x20\x02\x00\x00"
    broker.heard.clear()
    await panel.send(packet)
    assert await panel.closed()  # nothing delivered first: not the retained document, not a SUBACK's messages
    assert broker.heard == [] and NEW not in broker.link.live
    assert strikes(broker) == 1


async def test_a_guest_never_takes_an_id_a_login_or_a_panel_holds(hass, broker, guest):
    broker.secrets.bind(ACCOUNT, HELD)
    MockConfigEntry(domain=DOMAIN, unique_id="disp-b2", data={}).add_to_hass(hass)
    for taken in (HELD, ACCOUNT, "disp-b2"):
        assert await (await guest(taken)).open() == REFUSED
    assert await (await guest("bad/id")).open() in (REFUSED, b"")
    assert strikes(broker) >= 3


async def test_a_guest_with_a_password_is_an_ordinary_login(hass, broker, guest):
    assert await (await guest()).open(password="anything") == REFUSED


async def test_guests_are_few_and_few_per_address(hass, broker, guest):
    ids = [f"{n:032x}" for n in range(1, 7)]
    assert [await (await guest(i)).open() for i in ids[:3]][2] == NO_ROOM  # two per address
    with patch.object(wslink_broker, "MAX_GUESTS_PER_ADDRESS", 10):
        assert [await (await guest(i)).open() for i in ids[2:]][-1] == NO_ROOM  # four in all
    assert sum(bool(panel.guest) for panel in broker.link.live.values()) == wslink_broker.MAX_GUESTS


async def test_a_guest_leaves_after_its_window_however_busy(hass, broker, guest):
    with patch.object(wslink_broker, "GUEST_FOR", 0.5):
        panel = await guest()
        assert await panel.open(will=(f"disp/{NEW}/up/status", b"offline", 1)) == b"\x20\x02\x00\x00"
    broker.heard.clear()
    with contextlib.suppress(ConnectionError):
        for _ in range(20):
            await panel.send(b"\xc0\x00")  # PINGREQ: busy, so only the window can end it
            await asyncio.sleep(0.1)
    await until(lambda: NEW not in broker.link.live, 3)
    assert broker.heard == []  # a guest's will is dropped: it leaves nothing behind
    assert strikes(broker) == 0


async def test_a_guest_cannot_push_out_a_signed_in_panel(hass, broker, guest):
    real = Guest(broker.port, HELD)
    real.reader, real.writer = await asyncio.open_connection("127.0.0.1", broker.port)
    await real.send(connect(HELD, ACCOUNT, broker.secret))
    await until(lambda: HELD in broker.link.live)
    assert await (await guest(HELD)).open() == REFUSED
    assert not broker.link.live[HELD].guest
    real.close()


async def test_only_the_same_address_takes_over_a_waiting_guest(hass, broker, guest):
    """A panel that restarts comes back from its own address; another machine cannot steal its reply."""
    first = await guest()
    assert await first.open() == b"\x20\x02\x00\x00"
    assert await (await guest()).open(source="127.0.0.2") == REFUSED
    assert len(broker.link.bad.get("127.0.0.2", [])) == 1  # a try at another's reply counts as a bad login
    assert await (await guest()).open() == b"\x20\x02\x00\x00"
    assert await first.closed()


# --- the announcement --------------------------------------------------------------------------------------------


def test_the_mac_matches_the_shared_vectors():
    vectors = json.loads(VECTORS.read_text())["vectors"]
    assert len(vectors) >= 3
    for vector in vectors:
        assert discovery_lan.sign(vector["code"], vector["nonce"], vector["message"]) == vector["mac"]
        other = f"{(int(vector['code']) + 1) % 10**6:06d}"
        assert discovery_lan.sign(other, vector["nonce"], vector["message"]) != vector["mac"]
    for vector in json.loads(VECTORS.read_text())["proofs"]:
        assert discovery_lan.proof(vector["code"], vector["nonce"], vector["challenge"]) == vector["proof"]
    for vector in json.loads(VECTORS.read_text())["verify"]:
        made = discovery_lan.verify_answer(vector["key"], vector["nonce"], vector["server"], vector["endpoint"])
        assert made == vector["answer"]


def test_the_record_carries_only_public_keys():
    assert discovery_lan.record("a1b2c3d4e5f60718", "Home", "mqtt") == {
        "v": "1",
        "id": "a1b2c3d4e5f60718",
        "name": "Home",
        "tr": "mqtt",
    }
    assert discovery_lan.record("a1b2c3d4e5f60718", "Home", "ws")["path"] == wslink.PATH


async def test_the_record_follows_what_the_broker_serves(hass, broker, zeroconf_records):
    join = hass.data[discovery_lan.LAN]
    await until(lambda: zeroconf_records and zeroconf_records[-1][1].properties.get(b"tr") == b"mqtt")
    info = zeroconf_records[-1][1]
    assert info.port == broker.port and info.properties[b"id"] == join.server_id.encode()
    assert not any(b"pass" in key or b"login" in key for key in info.properties)
    await wslink.async_disable_tcp(hass)
    await until(lambda: zeroconf_records[-1][1].properties.get(b"tr") == b"ws")
    assert zeroconf_records[-1][0] == "update"  # the same instance, its TXT changed: no gap while it changes
    await join.async_withdraw()
    assert zeroconf_records[-1][0] == "unregister" and join._info is None


# --- the card ------------------------------------------------------------------------------------------------------


async def _card(hass, broker, guest) -> tuple[Guest, str]:
    panel = await guest()
    assert await panel.open() == b"\x20\x02\x00\x00"
    await panel.join()
    await until(lambda: cards(hass))
    flow = cards(hass)[0]
    assert flow["step_id"] == "join"
    return panel, flow["flow_id"]


async def _try(
    hass, flow_id: str, code: str, panel: Guest | None, guess: str | None = None
) -> tuple[dict[str, Any], dict | None]:
    task = hass.async_create_task(hass.config_entries.flow.async_configure(flow_id, {"code": code}))
    body = await panel.answer(guess) if panel else None
    return await task, body


async def test_a_new_panel_joins_with_the_code_on_its_glass(hass, broker, guest):
    panel, flow_id = await _card(hass, broker, guest)
    wrong = f"{(int(panel.code) + 1) % 10**6:06d}"
    result, body = await _try(hass, flow_id, wrong, panel)
    assert result["errors"] == {"code": "code_replaced"} and body is None
    assert not [entry for entry in hass.config_entries.async_entries(DOMAIN)]
    assert len(broker.secrets._hashes) == 1  # a wrong code mints nothing

    result, body = await _try(hass, flow_id, f"{panel.code[:3]} {panel.code[3:]}", panel)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_TRANSPORT] == TRANSPORT_WS and result["data"][CONF_LOGIN] == body["login"]
    assert body["server"] == hass.data[discovery_lan.LAN].server_id
    assert body["uri"] == f"mqtt://127.0.0.1:{broker.port}" and re.fullmatch(r"[0-9a-f]{64}", body["key"])

    own = Guest(broker.port, NEW)
    own.reader, own.writer = await asyncio.open_connection("127.0.0.1", broker.port)
    await own.send(connect(NEW, body["login"], body["password"]))
    assert await own.reader.readexactly(4) == b"\x20\x02\x00\x00"
    await until(lambda: not broker.link.live[NEW].guest)
    own.close()


async def test_a_guest_without_the_code_is_never_added_nor_sent_a_login(hass, broker, guest):
    """A forged panel whose card a person confirms with some code: its proof fails, so no login, no entry."""
    panel, flow_id = await _card(hass, broker, guest)
    errors = []
    for guess in ("0" * 64, mac("000000", f"proof.{panel.nonce}.x"), "not hex"):
        result, body = await _try(hass, flow_id, panel.code, panel, guess)
        errors.append(result["errors"]["code"])
        assert body is None
    assert errors == ["code_replaced"] * 3  # the person is told to read the glass again
    assert len(broker.secrets._hashes) == 1 and not hass.config_entries.async_entries(DOMAIN)


async def test_a_proof_seen_once_does_not_pass_again(hass, broker, guest):
    """Each try has a fresh challenge: the panel's own proof, replayed by a listener, opens nothing."""
    panel, flow_id = await _card(hass, broker, guest)
    wrong = f"{(int(panel.code) + 1) % 10**6:06d}"
    assert (await _try(hass, flow_id, wrong, panel))[0]["errors"] == {"code": "code_replaced"}
    result, body = await _try(hass, flow_id, panel.code, panel, panel.proofs[-1])
    assert result["errors"] == {"code": "code_replaced"} and body is None
    assert len(broker.secrets._hashes) == 1 and not hass.config_entries.async_entries(DOMAIN)


async def test_a_login_the_panel_does_not_confirm_is_revoked(hass, broker, guest):
    panel, flow_id = await _card(hass, broker, guest)
    task = hass.async_create_task(hass.config_entries.flow.async_configure(flow_id, {"code": panel.code}))
    challenge = (await panel.adopt_message())[2:]
    made = mac(panel.code, f"proof.{panel.nonce}.{challenge}")
    await panel.send(publish(f"disp/{NEW}/up/adopt", json.dumps({"proof": made}).encode()))
    assert "." in await panel.adopt_message() and len(broker.secrets._hashes) == 2  # the login went out
    await panel.send(publish(f"disp/{NEW}/up/adopt", b'{"ok":false}'))  # and the panel did not take it
    result = await task
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "join_declined"  # the panel shows no new code
    assert len(broker.secrets._hashes) == 1 and not hass.config_entries.async_entries(DOMAIN)


async def test_each_wrong_code_says_the_panel_shows_a_new_one(hass, broker, guest):
    panel, flow_id = await _card(hass, broker, guest)
    wrong = f"{(int(panel.code) + 1) % 10**6:06d}"
    errors = [(await _try(hass, flow_id, wrong, panel))[0]["errors"]["code"] for _ in range(3)]
    assert errors == ["code_replaced"] * 3  # as the firmware: mqtt_link_join.c renews its window on each `wrong`
    result, _body = await _try(hass, flow_id, "12345", None)  # not six digits: never sent, never counted
    assert result["errors"] == {"code": "code_wrong"}


async def test_a_panel_that_stopped_waiting_ends_its_card(hass, broker, guest):
    panel, flow_id = await _card(hass, broker, guest)
    panel.close()
    await until(lambda: NEW not in broker.link.live)
    result, _body = await _try(hass, flow_id, panel.code, None)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "join_gone"
    assert len(broker.secrets._hashes) == 1  # nothing was minted for a panel that is gone


async def test_the_card_goes_when_the_window_ends(hass, broker, guest):
    with patch.object(discovery_lan, "WINDOW", 0.2):
        await _card(hass, broker, guest)
        await until(lambda: not cards(hass))


async def test_only_a_guest_opens_a_card(hass, broker):
    """A signed-in panel's announce with a nonce is an ordinary announce: no card, no login."""
    reader, writer = await asyncio.open_connection("127.0.0.1", broker.port)
    writer.write(connect(HELD, ACCOUNT, broker.secret))
    assert await reader.readexactly(4) == b"\x20\x02\x00\x00"
    announce = {**ANNOUNCE, "id": HELD, "adopt": "0011223344556677"}
    writer.write(publish(f"disp/{HELD}/up/announce", json.dumps(announce).encode()))
    await until(lambda: any(topic.endswith("/up/announce") for topic, _p, _r in broker.heard))
    await hass.async_block_till_done()
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert hass.data[discovery_lan.LAN].waiting == {}
    writer.close()


# --- finding the server again -----------------------------------------------------------------------------------


async def _joined(hass, broker, guest) -> dict[str, Any]:
    """A panel that joined with its code, then went offline: the login it keeps."""
    panel, flow_id = await _card(hass, broker, guest)
    _result, body = await _try(hass, flow_id, panel.code, panel)
    panel.close()
    await until(lambda: NEW not in broker.link.live)
    return body


async def _verify(broker, nonce: str) -> tuple[Guest, bytes]:
    panel = Guest(broker.port)
    assert await panel.open() == b"\x20\x02\x00\x00"
    await panel.send(subscribe(f"disp/{NEW}/dn/verify", 1))
    await panel.send(publish(f"disp/{NEW}/up/verify", json.dumps({"nonce": nonce}).encode()))
    topic, answer = await panel.message()
    assert topic == f"disp/{NEW}/dn/verify"
    return panel, answer


async def test_a_joined_panel_finds_its_server_again_only_where_it_dialed(hass, broker, guest):
    body = await _joined(hass, broker, guest)
    nonce = secrets.token_hex(16)
    panel, answer = await _verify(broker, nonce)
    server = hass.data[discovery_lan.LAN].server_id
    assert answer.decode() == mac(body["key"], f"verify.{nonce}.{server}.127.0.0.1:{broker.port}")
    # a fake server at another address relaying the panel's nonce here gets an answer the panel refuses
    assert answer.decode() != mac(body["key"], f"verify.{nonce}.{server}.127.0.0.2:{broker.port}")
    # a fake server that does not hold the key cannot make it
    assert answer.decode() != mac(secrets.token_hex(32), f"verify.{nonce}.{server}.127.0.0.1:{broker.port}")
    await panel.send(publish(f"disp/{NEW}/up/announce", b'{"v":1,"adopt":"0011223344556677"}'))
    assert await panel.closed()  # a panel finding its server again cannot open a card under its own id


async def test_a_panel_finding_its_server_never_pushes_out_its_own_session(hass, broker, guest):
    body = await _joined(hass, broker, guest)
    reader, writer = await asyncio.open_connection("127.0.0.1", broker.port)
    writer.write(connect(NEW, body["login"], body["password"]))
    assert await reader.readexactly(4) == b"\x20\x02\x00\x00"
    for _ in range(wslink_broker.BAD_LOGINS + 1):  # a lingering session: refused, and never shuts the address
        assert await (await guest()).open() == REFUSED
    assert not broker.link.live[NEW].guest and strikes(broker) == 0
    writer.close()


async def test_only_a_lan_joined_panel_may_ask_for_the_proof(hass, broker, guest):
    broker.secrets.bind(ACCOUNT, HELD)  # an install link's login: no pairing key
    assert await (await guest(HELD)).open() == REFUSED
    joiner = await guest()
    assert await joiner.open() == b"\x20\x02\x00\x00"
    await joiner.send(subscribe(f"disp/{NEW}/dn/verify", 1))
    assert await joiner.closed()  # a joining guest has no proof to ask for


async def test_zeroconf_failing_leaves_the_rest_working(hass, socket_enabled, lan):
    from homeassistant.setup import async_setup_component

    with patch("homeassistant.components.zeroconf.async_get_async_instance", AsyncMock(side_effect=OSError("off"))):
        assert await async_setup_component(hass, DOMAIN, {})
    assert hass.data[wslink.WSLINK].on
    await hass.data[wslink.WSLINK].link.async_stop()
