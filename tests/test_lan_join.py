"""A panel with no server finds Home Assistant on the LAN and joins with the code on its glass (PROV-2, SEC-36).

The guest login is held to its join: it publishes only its live announce and its answer, reads only its dn/adopt,
under an id nobody holds, for a bounded time; anything else ends it and counts against its address."""

from __future__ import annotations

import asyncio
import contextlib
import json
from pathlib import Path
import re
import secrets
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import TCPConnector
from homeassistant.data_entry_flow import FlowResultType, UnknownFlow
import orjson
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import discovery_lan, endpoints, mqtt_codec as codec, pairing, wslink, wslink_broker
from custom_components.lumilang.const import (
    CONF_ANNOUNCE,
    CONF_LOGIN,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    INSTALLS_KEY,
    TRANSPORT_FLEET,
    TRANSPORT_VIRTUAL,
    TRANSPORT_WS,
)
from custom_components.lumilang.lumilang import MOST_ENDS
from custom_components.lumilang.transport import read_message

from .conftest import ANNOUNCE, added
from .cpace_panel import PanelExchange, mac
from .local_broker_fixtures import ACCOUNT
from .wslink_wire import WireStream, connect, dial, publish, subscribe, until

NEW = "fedcba9876543210fedcba9876543210"  # the joining panel's own id
HELD = "0123456789abcdef0123456789abcdef"  # an id a login already holds
FIXTURES = Path(__file__).parent / "fixtures"  # lan-join-cpace.json and lan-join-hmac.json are lumilang-interfaces'
REFUSED, NO_ROOM = b"\x20\x02\x00\x05", b"\x20\x02\x00\x03"


class Guest:
    """A panel with no server, by hand: it signs in as `guest` and speaks MQTT packet by packet."""

    def __init__(self, broker: Any, panel_id: str = NEW) -> None:
        self.broker, self.id, self.buffer = broker, panel_id, bytearray()
        self.code, self.nonce = f"{secrets.randbelow(10**6):06d}", secrets.token_hex(16)
        self.exchange: PanelExchange | None = None
        self.wrong = 0
        self.stream: WireStream | None = None

    async def open(
        self, password: str | None = None, will: tuple[str, bytes, int] | None = None, source: str = "127.0.0.1"
    ) -> bytes:
        self.stream = await dial(self.broker, connector=TCPConnector(local_addr=(source, 0)))
        self.stream.write(connect(self.id, "guest", password, will=will))
        try:
            async with asyncio.timeout(3):
                return await self.stream.readexactly(4)
        except (asyncio.IncompleteReadError, ConnectionError):
            return b""

    async def send(self, data: bytes) -> None:
        self.stream.write(data)
        await self.stream.drain()

    async def join(self) -> None:
        """Subscribe to its reply and announce itself with a fresh nonce, as the glass shows a fresh code."""
        await self.send(subscribe(f"disp/{self.id}/dn/adopt", 1))
        announce = {**ANNOUNCE, "id": self.id, "name": "Hall panel", "pair": 2, "nonce": self.nonce}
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
                    chunk = await self.stream.read(4096)
                except ConnectionError:
                    chunk = b""
                if not chunk:
                    return None
                self.buffer += chunk

    async def adopt_message(self) -> str:
        topic, payload = await self.message()
        assert topic == f"disp/{self.id}/dn/adopt"
        return payload.decode()

    async def begun(self, code: str | None = None) -> str:
        """Answer a begin with the share made from the code on the glass (a forger brings another code): the login."""
        self.exchange = PanelExchange(code or self.code, self.id, self.nonce, await self.adopt_message())
        await self.say({"y": self.exchange.share.hex()})
        return await self.adopt_message()

    async def say(self, message: Any) -> None:
        await self.send(publish(f"disp/{self.id}/up/adopt", json.dumps(message).encode()))

    async def answer(self, guess: str | None = None) -> dict[str, Any] | None:
        """As the firmware does: the login it was sent, or None when the code typed is not the one it shows; after the
        third of those it shows a new one."""
        sent = await self.begun(guess)
        body = self.exchange.open(sent)
        await self.say({"ok": self.exchange.confirm() if body else False})
        self.wrong += body is None
        if body is None and self.wrong % 3 == 0:
            self.code, self.nonce = f"{secrets.randbelow(10**6):06d}", secrets.token_hex(16)
            await self.join()
        return body and body | {"key": self.exchange.pairing_key()}

    async def closed(self, within: float = 3.0) -> bool:
        with contextlib.suppress(TimeoutError):
            return await self.message(within) is None
        return False

    async def close(self) -> None:
        if self.stream:
            await self.stream.close()


@pytest.fixture
async def guest(hass, broker):
    made: list[Guest] = []

    async def make(panel_id: str = NEW) -> Guest:
        made.append(Guest(broker, panel_id))
        return made[-1]

    yield make
    for one in made:
        await one.close()


def strikes(broker) -> int:
    return len(broker.link.bad.get("127.0.0.1", [])) + (5 if "127.0.0.1" in broker.link.shut else 0)


def cards(hass) -> list[dict[str, Any]]:
    return hass.config_entries.flow.async_progress_by_handler(DOMAIN, match_context={"unique_id": NEW})


# --- the guest's limits ----------------------------------------------------------------------------------------------


async def test_a_guest_announces_itself_and_reads_its_reply(hass, broker, guest):
    panel = await guest()
    assert await panel.open() == b"\x20\x02\x00\x00"
    await panel.join()
    await until(lambda: any(topic.endswith("/up/announce") for topic, _p in broker.guests))
    assert not broker.heard  # nobody but the join hears a guest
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
        subscribe(f"disp/{NEW}/dn/verify"),
        subscribe(f"disp/{HELD}/dn/adopt"),
        publish(f"disp/{NEW}/up/status", b"online"),
        publish(f"disp/{NEW}/up/announce", b"{}", retain=True),
        publish(f"disp/{HELD}/up/adopt", b'{"ok":true}'),
        publish(f"disp/{NEW}/dn/adopt", b"x"),
    ],
    ids=["all", "root", "own-dn", "own-doc", "verify", "other-adopt", "status", "retained", "other-up", "own-dn-write"],
)
async def test_a_guest_that_reaches_past_its_join_is_dropped_and_counted(hass, broker, guest, packet):
    await broker.link.async_publish(f"disp/{HELD}/dn/lumilang/doc", b"secret", True, 1)
    panel = await guest()
    assert await panel.open() == b"\x20\x02\x00\x00"
    broker.heard.clear()
    await panel.send(packet)
    assert await panel.closed()  # nothing delivered first: not the retained document, not a SUBACK's messages
    assert broker.heard == [] and broker.guests == [] and NEW not in broker.link.live
    assert strikes(broker) == 1


async def test_a_guest_never_takes_an_id_a_login_or_a_browsers_panel_holds(hass, broker, guest):
    broker.secrets.bind(ACCOUNT, HELD)
    for panel_id, transport in (("v12345678", TRANSPORT_VIRTUAL), ("disp-fleet", TRANSPORT_FLEET)):
        data = {CONF_PANEL_ID: panel_id, CONF_TRANSPORT: transport}
        MockConfigEntry(domain=DOMAIN, unique_id=panel_id, data=data).add_to_hass(hass)
    for taken in (HELD, ACCOUNT, "v12345678", "disp-fleet"):
        assert await (await guest(taken)).open() == REFUSED
        broker.link.bad.clear()
    assert await (await guest("bad/id")).open() in (REFUSED, b"")
    assert strikes(broker)


async def test_a_guest_with_a_password_is_an_ordinary_login(hass, broker, guest):
    assert await (await guest()).open(password="anything") == REFUSED


async def test_guests_are_few_and_few_per_address(hass, broker, guest):
    ids = [f"{n:032x}" for n in range(1, 12)]
    assert [await (await guest(i)).open() for i in ids[:3]][2] == NO_ROOM  # two per address
    with patch.object(wslink_broker, "MAX_GUESTS_PER_ADDRESS", 20):
        assert [await (await guest(i)).open() for i in ids[2:]][-1] == NO_ROOM  # eight in all
    assert sum(bool(panel.guest) for panel in broker.link.live.values()) == wslink_broker.MAX_GUESTS
    assert strikes(broker) == 0


async def test_strangers_leave_the_seats_of_added_panels_free(hass, broker, guest):
    """Every seat for guests taken: a panel that is added still gets in to find its server or to pair again."""
    data = {CONF_PANEL_ID: NEW, CONF_TRANSPORT: TRANSPORT_WS}
    MockConfigEntry(domain=DOMAIN, unique_id=NEW, data=data).add_to_hass(hass)
    with patch.object(wslink_broker, "MAX_GUESTS_PER_ADDRESS", 20):
        for number in range(1, 10):
            last = await (await guest(f"{number:032x}")).open()
        assert last == NO_ROOM
        assert await (await guest(NEW)).open() == b"\x20\x02\x00\x00"


async def test_a_guest_that_says_nothing_leaves_its_seat(hass, broker, guest):
    with patch.object(wslink_broker, "GUEST_SPEAKS", 0.2):
        silent, speaking = await guest(), await guest(HELD)
        await silent.open()
        await speaking.open()
        await speaking.join()
        await until(lambda: NEW not in broker.link.live, 3)
        assert HELD in broker.link.live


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
    real = Guest(broker, HELD)
    real.stream = await dial(broker)
    await real.send(connect(HELD, ACCOUNT, broker.secret))
    await until(lambda: HELD in broker.link.live)
    assert await (await guest(HELD)).open() == REFUSED  # an install link's login: its code is not the way back in
    assert not broker.link.live[HELD].guest
    await real.close()


async def test_only_the_same_address_takes_over_a_waiting_guest(hass, broker, guest):
    """A panel that restarts comes back from its own address; another machine cannot take its reply. The second one
    may be the real panel, whose id a stranger took, so it is told to wait and is not shut out."""
    first = await guest()
    assert await first.open() == b"\x20\x02\x00\x00"
    for _ in range(wslink_broker.BAD_LOGINS + 1):
        assert await (await guest()).open(source="127.0.0.2") == NO_ROOM
    assert not broker.link.bad and not broker.link.shut
    assert await (await guest()).open() == b"\x20\x02\x00\x00"
    assert await first.closed()


# --- the announcement --------------------------------------------------------------------------------------------


def test_the_exchange_matches_the_shared_vectors():
    vectors = json.loads((FIXTURES / "lan-join-cpace.json").read_text())
    draft = {key: bytes.fromhex(value) for key, value in vectors["draft"].items()}
    point = pairing.generator(draft["password"], draft["context"], draft["session"])
    assert point == draft["generator"] and pairing.multiply(draft["scalar_a"], point) == draft["share_a"]
    shared = pairing.multiply(draft["scalar_a"], draft["share_b"])
    sides = (draft["share_a"], draft["associated_a"]), (draft["share_b"], draft["associated_b"])
    assert pairing.shared_secret(draft["session"], shared, *sides) == draft["secret"]
    assert len(vectors["joins"]) >= 3
    for join in vectors["joins"]:
        exchange = pairing.Exchange(
            join["code"],
            join["panel"],
            join["server"],
            join["panel_nonce"],
            bytes.fromhex(join["server_nonce"]),
            bytes.fromhex(join["server_scalar"]),
        )
        assert exchange.begin() == join["begin"]
        assert exchange.take(join["panel_share"]) and exchange.secret.hex() == join["secret"]
        assert exchange.seal(json.loads(join["body"])) == join["login"]
        assert exchange.confirmed(join["confirm"]) and exchange.pairing_key() == join["pairing_key"]
        assert not exchange.confirmed(join["confirm"][:-1] + ("0" if join["confirm"][-1] != "0" else "1"))
        assert not exchange.confirmed(True) and not exchange.confirmed(None)


def test_a_share_that_gives_the_secret_away_ends_the_exchange():
    refused = json.loads((FIXTURES / "lan-join-cpace.json").read_text())["refused_shares"]
    assert len(refused) >= 7
    for share in [*refused, "00", "zz" * 32, None, 7]:
        exchange = pairing.Exchange("123456", NEW, "a1b2", "00" * 16)
        exchange.begin()
        assert not exchange.take(share) and exchange.secret == b""


def test_the_proof_of_an_address_matches_the_shared_vectors():
    for vector in json.loads((FIXTURES / "lan-join-hmac.json").read_text())["verify"]:
        made = discovery_lan.verify_answer(
            vector["key"], vector["nonce"], vector["server"], vector["endpoint"], vector.get("tls", "")
        )
        assert made == vector["answer"]


def test_the_record_carries_only_public_keys():
    plain = {"v": "1", "id": "a1b2c3d4e5f60718", "name": "Home", "tr": "ws", "path": wslink.PATH, "pair": "2"}
    assert discovery_lan.record("a1b2c3d4e5f60718", "Home") == plain
    assert discovery_lan.record("a1b2c3d4e5f60718", "Home", tls=True) == plain | {"tr": "wss"}
    beside = endpoints.Endpoint("ha.example.org", 443, "name:ha.example.org")
    assert discovery_lan.record("a1b2c3d4e5f60718", "Home", beside=beside) == plain | {"tls": "ha.example.org:443"}


async def test_the_record_names_the_endpoint_on_home_assistants_own_server(hass, broker, zeroconf_records):
    join = hass.data[discovery_lan.LAN]
    await until(lambda: zeroconf_records and zeroconf_records[-1][1].properties.get(b"tr") == b"ws")
    info = zeroconf_records[-1][1]
    assert info.port == hass.config.api.port and info.properties[b"id"] == join.server_id.encode()
    assert info.properties[b"path"] == wslink.PATH.encode()
    assert not any(b"pass" in key or b"login" in key for key in info.properties)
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
    assert result["errors"] == {"code": "code_wrong"} and body is None
    assert not added(hass)
    assert len(broker.secrets._hashes) == 1  # a wrong code mints nothing

    result, body = await _try(hass, flow_id, f"{panel.code[:3]} {panel.code[3:]}", panel)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_TRANSPORT] == TRANSPORT_WS and result["data"][CONF_LOGIN] == body["login"]
    assert body["server"] == hass.data[discovery_lan.LAN].server_id
    endpoint = f"ws://127.0.0.1:{hass.config.api.port}{wslink.PATH}"
    assert body["uri"] == endpoint and re.fullmatch(r"[0-9a-f]{64}", body["key"])

    own = Guest(broker, NEW)
    own.stream = await dial(broker)
    await own.send(connect(NEW, body["login"], body["password"]))
    assert await own.stream.readexactly(4) == b"\x20\x02\x00\x00"
    await until(lambda: not broker.link.live[NEW].guest)
    await own.close()


async def test_a_stranger_under_a_waiting_panels_id_does_not_end_its_card(hass, broker, guest):
    """The id is no secret on a home network: whoever signs in under it is refused, also while Add is at work."""
    panel, flow_id = await _card(hass, broker, guest)
    assert await (await guest()).open(source="127.0.0.2") == NO_ROOM
    task = hass.async_create_task(hass.config_entries.flow.async_configure(flow_id, {"code": panel.code}))
    await asyncio.sleep(0)
    assert await (await guest()).open(source="127.0.0.2") == NO_ROOM
    body = await panel.answer()
    assert (await task)["type"] is FlowResultType.CREATE_ENTRY
    assert added(hass)[0].data[CONF_LOGIN] == body["login"]


async def test_a_guest_without_the_code_is_never_added_nor_told_a_login(hass, broker, guest):
    """A forged panel whose card a person confirms with the real one's code: it cannot open the login it is sent, its
    answer proves nothing, and the login is gone again."""
    panel, flow_id = await _card(hass, broker, guest)
    result, body = await _try(hass, flow_id, panel.code, panel, f"{(int(panel.code) + 1) % 10**6:06d}")
    assert result["errors"] == {"code": "code_wrong"} and body is None
    for claim in (True, "0" * 64, None):  # and claiming to have opened it is not enough
        task = hass.async_create_task(hass.config_entries.flow.async_configure(flow_id, {"code": panel.code}))
        sent = await panel.begun("999999" if panel.code != "999999" else "000000")
        assert "password" not in sent and panel.exchange.open(sent) is None
        await panel.say({"ok": claim})
        assert (await task)["errors"] == {"code": "code_wrong"}
    assert len(broker.secrets._hashes) == 1 and not added(hass)


async def test_a_code_crosses_the_wire_in_no_form(hass, broker, guest):
    """Nothing a listener records lets it test codes: every try has shares of its own, for the same code too."""
    panel, flow_id = await _card(hass, broker, guest)
    seen = []
    for _ in range(2):
        task = hass.async_create_task(hass.config_entries.flow.async_configure(flow_id, {"code": panel.code}))
        begin = await panel.adopt_message()
        seen.append(begin)
        await panel.say({"y": None})
        assert (await task)["errors"] == {"code": "code_wrong"}
    assert seen[0].split(".")[1:3] != seen[1].split(".")[1:3]
    assert panel.code not in "".join(seen) + "".join(data.decode() for _t, data in broker.guests)


@pytest.mark.parametrize("disk", [0, 0.1])
async def test_a_panel_that_says_goodbye_at_once_is_added_all_the_same(hass, broker, guest, disk):
    """The firmware ends its guest session with its last word on the way, while Home Assistant still saves."""
    panel, flow_id = await _card(hass, broker, guest)
    saved = wslink.Secrets.async_only

    async def slow(self, *args):
        await asyncio.sleep(disk)
        await saved(self, *args)

    with patch.object(wslink.Secrets, "async_only", slow):
        task = hass.async_create_task(hass.config_entries.flow.async_configure(flow_id, {"code": panel.code}))
        body = await panel.answer()
        await panel.send(b"\xe0\x00")
        assert (await task)["type"] is FlowResultType.CREATE_ENTRY
    assert broker.secrets.verify(body["login"], body["password"]) and len(added(hass)) == 1


async def test_a_dialog_closed_during_the_check_leaves_no_login(hass, broker, guest):
    panel, flow_id = await _card(hass, broker, guest)
    with patch.object(discovery_lan, "ENTRY_WITHIN", 0.05):
        task = hass.async_create_task(hass.config_entries.flow.async_configure(flow_id, {"code": panel.code}))
        sent = await panel.begun()
        hass.config_entries.flow.async_abort(flow_id)
        await panel.say({"ok": panel.exchange.open(sent) and panel.exchange.confirm()})
        with pytest.raises(UnknownFlow):
            await task
        await until(lambda: len(broker.secrets._hashes) == 1)
    assert not added(hass)
    await panel.close()
    await until(lambda: NEW not in broker.link.live)
    assert await (await guest()).open() == b"\x20\x02\x00\x00"


async def test_a_check_cut_off_after_an_added_panel_took_its_login(hass, broker, guest):
    """Its older login has ended by then, so the new one goes into the entry even with no dialog left; what an install
    link gave it on the person's own server ends as well."""
    first = await _joined(hass, broker, guest)
    installs = hass.data[INSTALLS_KEY]
    hass.config_entries.async_update_entry(added(hass)[0], data=added(hass)[0].data | {CONF_ANNOUNCE: {"id": NEW}})
    panel = await guest()
    await panel.open()
    await panel.join()
    await until(lambda: cards(hass))
    saved = wslink.Secrets.async_only

    async def slow(self, *args):
        await saved(self, *args)
        await asyncio.sleep(5)

    with (
        patch.object(discovery_lan, "ENTRY_WITHIN", 0.05),
        patch.object(wslink.Secrets, "async_only", slow),
        patch.object(installs, "async_revoke", AsyncMock()) as revoked,
    ):
        task = hass.async_create_task(hass.data[discovery_lan.LAN].async_join(NEW, panel.code))
        body = await panel.answer()
        await until(lambda: NEW not in hass.data[discovery_lan.LAN].waiting)
        task.cancel()
        await until(lambda: added(hass)[0].data[CONF_LOGIN] == body["login"])
        await until(lambda: revoked.await_count)
    revoked.assert_awaited_once_with(NEW, first["login"])
    assert added(hass)[0].data[CONF_ANNOUNCE]["name"]  # what it says of itself now, not what the link knew
    assert broker.secrets.verify(body["login"], body["password"])


async def test_a_check_cancelled_while_its_login_is_saved_leaves_none(hass, broker, guest):
    panel, _flow = await _card(hass, broker, guest)
    saved = wslink.Secrets.async_mint_paired

    async def slow(self, *args):
        await saved(self, *args)
        await asyncio.sleep(5)

    with patch.object(wslink.Secrets, "async_mint_paired", slow):
        task = hass.async_create_task(hass.data[discovery_lan.LAN].async_join(NEW, panel.code))
        panel.exchange = PanelExchange(panel.code, NEW, panel.nonce, await panel.adopt_message())
        await panel.say({"y": panel.exchange.share.hex()})
        await until(lambda: broker.secrets.held(NEW))
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert not broker.secrets.held(NEW)


async def test_a_login_whose_entry_was_never_made_ends_at_the_next_start(hass, broker):
    """Home Assistant stopped between the panel's last word and the entry."""
    await broker.secrets.async_mint_paired("dfp_ffffffffffffffff", NEW, "00" * 32)
    await broker.secrets.async_prune()
    assert not broker.secrets.held(NEW) and len(broker.secrets._hashes) == 1


async def test_an_older_login_does_not_end_a_check_at_work(hass, broker, guest):
    """Over plain HTTP a stranger may have read it; the code gives the panel a new one and ends it."""
    first = await _joined(hass, broker, guest)
    panel = await guest()
    assert await panel.open() == b"\x20\x02\x00\x00"
    await panel.join()
    await until(lambda: cards(hass))
    task = hass.async_create_task(
        hass.config_entries.flow.async_configure(cards(hass)[0]["flow_id"], {"code": panel.code})
    )
    await until(lambda: NEW in broker.link.pairing)
    thief = Guest(broker, NEW)
    thief.stream = await dial(broker)
    await thief.send(connect(NEW, first["login"], first["password"]))
    assert await thief.stream.readexactly(4) == NO_ROOM
    await panel.answer()
    assert (await task)["reason"] == "join_renewed"
    assert not broker.secrets.verify(first["login"], first["password"])


async def test_an_ignored_panel_may_show_its_code_again(hass, broker, guest):
    panel, _flow = await _card(hass, broker, guest)
    await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "ignore"}, data={"unique_id": NEW, "title": "x"}
    )
    await panel.close()
    await until(lambda: NEW not in broker.link.live)
    assert await (await guest()).open() == b"\x20\x02\x00\x00"


@pytest.mark.parametrize("value", ["\ud800", 2**70, ["x"], "x" * 101], ids=["half a character", "huge", "list", "long"])
@pytest.mark.parametrize("key", ["name", "fw"])
async def test_an_announce_never_breaks_what_lists_or_stores_it(hass, broker, guest, key, value):
    panel = await guest()
    await panel.open()
    said = {**ANNOUNCE, "id": NEW, "pair": 2, "nonce": panel.nonce, key: value}
    await panel.send(subscribe(f"disp/{NEW}/dn/adopt", 1))
    await panel.send(publish(f"disp/{NEW}/up/announce", json.dumps(said).encode()))
    await asyncio.sleep(0.2)
    for waiting in hass.data[discovery_lan.LAN].waiting.values():
        assert key not in waiting.announce
    orjson.dumps([flow["context"] for flow in cards(hass)])


def test_a_message_in_which_too_many_lists_end_together_is_ignored():
    def nested(levels: int, last: bytes = b"") -> bytes:
        return b'{"a":' + b"[" * (levels - 1) + last + b"]" * (levels - 1) + b"}"

    assert read_message(nested(MOST_ENDS, b'""')) is not None
    assert read_message(nested(MOST_ENDS + 1, b'""')) is None
    assert read_message(nested(MOST_ENDS + 1)) is None
    assert read_message(b'{"a":[' + b",".join([b"[0]"] * 500) + b"]}") is not None  # long is not deep


async def test_a_confirmation_that_is_no_tag_is_a_wrong_code(hass, broker, guest):
    panel, flow_id = await _card(hass, broker, guest)
    task = hass.async_create_task(hass.config_entries.flow.async_configure(flow_id, {"code": panel.code}))
    await panel.begun()
    await panel.say({"ok": "\ud800"})
    assert (await task)["errors"] == {"code": "code_wrong"} and len(broker.secrets._hashes) == 1


async def test_a_guest_costs_the_loop_little(hass, broker, guest):
    """A packet longer than any announce ends it, as does a stream of small ones."""
    for flood in ([b"\xa2" + b"\xff\x7f" + b"\0\1" + b"\0\1x" * 5461], [b"\xc0\x00"] * 60):
        panel = await guest()
        assert await panel.open() == b"\x20\x02\x00\x00"
        for packet in flood:
            with contextlib.suppress(ConnectionError):
                await panel.send(packet)
        assert await panel.closed()
    with pytest.raises(ValueError, match="too many filters"):
        codec.read(b"\xa2" + bytes([2 + 17 * 3]) + b"\0\1" + b"\0\1x" * 17)


def test_one_host_with_many_addresses_leaves_seats_for_the_home(broker):
    """An IPv6 host picks any address of its network, which it shares with the whole home."""
    link = broker.link

    def seat(address: str) -> bool:
        if room := link._guest_room(address, wslink_broker.JOIN):
            link.live[address] = Mock(guest=wslink_broker.JOIN, connection=Mock(address=address))
        return room

    try:
        assert [seat(f"fd00:1:2:3::{host:x}") for host in range(1, 9)] == [True] * 6 + [False] * 2
        assert seat("192.0.2.7") and seat("::ffff:192.0.2.8") and not seat("192.0.2.9")
    finally:
        link.live.clear()
    assert wslink_broker.network_of("fd00:1:2:3:aaaa::1") == wslink_broker.network_of("fd00:1:2:3::2%eth0")
    assert wslink_broker.network_of("?") is None


async def test_a_login_the_panel_does_not_confirm_is_revoked(hass, broker, guest):
    panel, flow_id = await _card(hass, broker, guest)
    task = hass.async_create_task(hass.config_entries.flow.async_configure(flow_id, {"code": panel.code}))
    assert panel.exchange is None and panel.code
    sent = await panel.begun()
    assert panel.exchange.open(sent) and len(broker.secrets._hashes) == 2  # the login went out
    await panel.say({"ok": False})  # and the panel did not take it
    assert (await task)["errors"] == {"code": "code_wrong"}
    assert len(broker.secrets._hashes) == 1 and not added(hass)


async def test_a_stranger_gets_nine_tries_and_no_more(hass, broker, guest):
    """Whatever codes are typed: the third wrong one brings a new code, the tenth try ends the card."""
    panel, flow_id = await _card(hass, broker, guest)
    codes = {panel.code}
    for number in range(discovery_lan.MAX_TRIES):
        nonce = panel.nonce
        wrong = f"{(int(panel.code) + 1) % 10**6:06d}"
        assert (await _try(hass, flow_id, wrong, panel))[0]["errors"] == {"code": "code_wrong"}, number
        if panel.nonce != nonce:
            codes.add(panel.code)
            await until(lambda: hass.data[discovery_lan.LAN].waiting[NEW].nonce == panel.nonce)
    assert len(codes) == 4
    result, _body = await _try(hass, flow_id, panel.code, None)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "join_tries"
    assert len(broker.secrets._hashes) == 1 and not added(hass)


async def test_what_is_no_code_is_never_tried(hass, broker, guest):
    _panel, flow_id = await _card(hass, broker, guest)
    result, _body = await _try(hass, flow_id, "12345", None)
    assert result["errors"] == {"code": "code_wrong"} and hass.data[discovery_lan.LAN].waiting[NEW].tries == 0


@pytest.mark.parametrize(
    "said",
    [
        {"adopt": "0011223344556677"},
        {"nonce": "00" * 16},
        {"pair": 1, "nonce": "00" * 16},
        {"pair": 2, "nonce": "zz"},
        {},
    ],
    ids=["old-exchange", "no-version", "another-version", "bad-nonce", "nothing"],
)
async def test_a_guest_that_shows_no_code_adds_nothing(hass, mqtt_mock, broker, guest, said):
    """The audit's critical finding: an announce that asks for nothing, `remote` or not, opens no card and no entry, and
    reaches neither Home Assistant's own MQTT nor any listener but the join."""
    panel = await guest()
    await panel.open()
    announce = {**ANNOUNCE, "id": NEW, "remote": True, **said}
    await panel.send(publish(f"disp/{NEW}/up/announce", json.dumps(announce).encode()))
    await until(lambda: broker.guests)
    await hass.async_block_till_done()
    assert not added(hass) and not cards(hass) and not broker.heard
    assert hass.data[discovery_lan.LAN].waiting == {}
    assert not mqtt_mock.async_publish.called


async def test_strangers_never_push_out_the_card_of_a_panel_that_is_here(hass, broker, guest):
    """The audit's finding: one address with new ids kept pushing the real panel's card out."""
    _panel, _flow = await _card(hass, broker, guest)
    for number in range(1, 30):
        other = await guest(f"{number:032x}")
        assert await other.open(source=f"127.0.1.{number % 12 + 1}") == b"\x20\x02\x00\x00"
        await other.join()
        await until(lambda at=number: len({t for t, _d in broker.guests}) > at)
        await other.close()
        await until(lambda one=other: one.id not in broker.link.live)
    assert cards(hass) and NEW in hass.data[discovery_lan.LAN].showing()
    assert len(hass.data[discovery_lan.LAN].waiting) <= discovery_lan.MAX_PENDING


async def test_a_panel_that_joined_elsewhere_leaves_this_home_assistant(hass, broker, guest):
    """PROV-4 step 6: it says goodbye here, and its card goes at once with nobody acting."""
    panel, _flow = await _card(hass, broker, guest)
    await panel.send(b"\xe0\x00")
    await until(lambda: not cards(hass))


async def test_a_panel_that_dropped_off_keeps_its_card_for_a_moment(hass, broker, guest):
    with patch.object(discovery_lan, "GONE_FOR", 0.5):
        panel, _flow = await _card(hass, broker, guest)
        await panel.close()
        await until(lambda: NEW not in broker.link.live)
        assert cards(hass)  # its Wi-Fi may come back
        await until(lambda: not cards(hass))
    assert discovery_lan.GONE_FOR <= 60


async def test_an_added_panel_that_lost_its_login_pairs_again(hass, broker, guest):
    """A reset, or a certificate that changed: the code gives the same entry a new login, and the old one ends."""
    body = await _joined(hass, broker, guest)
    entry = added(hass)[0]
    hass.config_entries.async_update_entry(entry, title="Hall")
    await hass.async_block_till_done()
    panel = await guest()
    assert await panel.open() == b"\x20\x02\x00\x00"
    await panel.join()
    await until(lambda: cards(hass))
    flow = cards(hass)[0]
    assert flow["step_id"] == "join_again" and flow["context"]["title_placeholders"] == {"name": "Hall"}
    result, again = await _try(hass, flow["flow_id"], panel.code, panel)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "join_renewed"
    assert [one.entry_id for one in added(hass)] == [entry.entry_id]
    assert entry.data[CONF_LOGIN] == again["login"] != body["login"]
    assert not broker.secrets.verify(body["login"], body["password"])
    assert broker.secrets.verify(again["login"], again["password"]) and broker.secrets.pairing_key(NEW) == again["key"]


async def test_a_strangers_announce_never_reaches_the_panel_it_names(hass, broker, guest):
    """A guest under an added panel's id is heard by the join alone: the driven panel keeps what it knew."""
    await _joined(hass, broker, guest)
    await hass.async_block_till_done()
    before = dict(added(hass)[0].runtime_data.data.announce)
    panel = await guest()
    await panel.open()
    announce = {**ANNOUNCE, "id": NEW, "name": "Not me", "display": {"w": 1, "h": 1}}
    broker.heard.clear()
    await panel.send(publish(f"disp/{NEW}/up/announce", json.dumps(announce).encode()))
    await until(lambda: any(b"Not me" in data for _t, data in broker.guests))
    assert not broker.heard and added(hass)[0].runtime_data.data.announce == before


async def test_a_panel_that_stopped_waiting_ends_its_card(hass, broker, guest):
    panel, flow_id = await _card(hass, broker, guest)
    await panel.close()
    await until(lambda: NEW not in broker.link.live)
    result, _body = await _try(hass, flow_id, panel.code, None)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "join_gone"
    assert len(broker.secrets._hashes) == 1  # nothing was minted for a panel that is gone


async def test_a_code_that_ran_out_is_said_and_the_next_one_fills_the_same_dialog(hass, broker, guest):
    with patch.object(discovery_lan, "WINDOW", 2.0):
        panel, flow_id = await _card(hass, broker, guest)
        await until(lambda: NEW not in hass.data[discovery_lan.LAN].waiting)
        result, _body = await _try(hass, flow_id, panel.code, None)
        assert result["errors"] == {"base": "join_expired"}
        assert len(broker.secrets._hashes) == 1
        await panel.close()
        again = await guest()
        await again.open()
        await again.join()
        await until(lambda: NEW in hass.data[discovery_lan.LAN].waiting)
        assert [flow["flow_id"] for flow in cards(hass)] == [flow_id]
        result, _body = await _try(hass, flow_id, again.code, again)
        assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_a_run_out_card_still_ends_when_its_panels_next_code_finds_no_seat(hass, broker, guest):
    with patch.object(discovery_lan, "WINDOW", 2.0):
        panel, _flow = await _card(hass, broker, guest)
        await until(lambda: NEW not in hass.data[discovery_lan.LAN].waiting)
        await panel.close()
        with patch.object(discovery_lan.LanJoin, "_seat", return_value=False):
            again = await guest()
            await again.open()
            await again.join()
            await until(lambda: not cards(hass))


async def test_the_card_goes_a_window_after_its_code_ran_out(hass, broker, guest):
    with patch.object(discovery_lan, "WINDOW", 0.2):
        await _card(hass, broker, guest)
        await until(lambda: not cards(hass))


async def test_only_a_guest_opens_a_card(hass, broker):
    """A signed-in panel's announce with a nonce is an ordinary announce: no card, no login."""
    stream = await dial(broker)
    stream.write(connect(HELD, ACCOUNT, broker.secret))
    assert await stream.readexactly(4) == b"\x20\x02\x00\x00"
    announce = {**ANNOUNCE, "id": HELD, "pair": 2, "nonce": "00" * 16}
    stream.write(publish(f"disp/{HELD}/up/announce", json.dumps(announce).encode()))
    await stream.drain()
    await until(lambda: any(topic.endswith("/up/announce") for topic, _p, _r in broker.heard))
    await hass.async_block_till_done()
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert hass.data[discovery_lan.LAN].waiting == {}
    await stream.close()


# --- finding the server again -----------------------------------------------------------------------------------


async def _joined(hass, broker, guest) -> dict[str, Any]:
    """A panel that joined with its code, then went offline: the login it keeps."""
    panel, flow_id = await _card(hass, broker, guest)
    _result, body = await _try(hass, flow_id, panel.code, panel)
    await panel.close()
    await until(lambda: NEW not in broker.link.live)
    return body


async def _verify(broker, nonce: str) -> tuple[Guest, bytes]:
    panel = Guest(broker)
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
    await panel.close()


async def test_a_panel_finding_its_server_never_pushes_out_its_own_session(hass, broker, guest):
    body = await _joined(hass, broker, guest)
    stream = await dial(broker)
    stream.write(connect(NEW, body["login"], body["password"]))
    assert await stream.readexactly(4) == b"\x20\x02\x00\x00"
    for _ in range(wslink_broker.BAD_LOGINS + 1):  # a lingering session: refused, and never shuts the address
        assert await (await guest()).open() == NO_ROOM
    assert not broker.link.live[NEW].guest and strikes(broker) == 0
    await stream.close()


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
