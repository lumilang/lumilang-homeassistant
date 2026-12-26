"""A panel over HTTPS (SEC-37): Home Assistant serving it itself, a proxy beside a plain port, a certificate a public
authority vouches for and one nobody does. A real TLS end in front of Home Assistant's real http server."""

# ruff: noqa: F811  # the fixture is imported by name, then taken as an argument

from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime, timedelta
import hashlib
import json
import secrets
import socket
import ssl

from aiohttp import ClientSession, TCPConnector
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.lumilang import discovery_lan, endpoints, wslink
from custom_components.lumilang.const import CONF_LOGIN, DOMAIN
from custom_components.lumilang.discovery_lan import JoinEnd
from custom_components.lumilang.seen import SEEN

from .cpace_panel import mac
from .local_broker_fixtures import _free_port
from .test_lan_join import NEW, Guest, cards, guest  # noqa: F401  (the fixture)
from .test_panel_address import announced
from .wslink_wire import WireStream, connect, publish, subscribe, until


class Authority:
    """Signs certificates, as a public authority does; `signed` with no authority is self-signed."""

    def __init__(self, folder) -> None:
        self.folder = folder
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.certificate = self._make("Test authority", self.key, self.key, "Test authority", authority=True)
        self.file = folder / "authority.pem"
        self.file.write_bytes(self.certificate.public_bytes(serialization.Encoding.PEM))

    @staticmethod
    def _make(name, key, signer, issuer, authority=False) -> x509.Certificate:
        def named(text):
            return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])

        now = datetime.now()
        built = (
            x509.CertificateBuilder()
            .subject_name(named(name))
            .issuer_name(named(issuer))
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=9))
            .add_extension(x509.BasicConstraints(ca=authority, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name.replace(" ", "-"))]), critical=False)
        )
        if not authority:
            identifier = x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key())
            built = built.add_extension(identifier, critical=False)
        built = built.add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        usage = x509.KeyUsage(True, False, False, False, False, authority, authority, False, False)
        return built.add_extension(usage, critical=True).sign(signer, hashes.SHA256())

    def certificate_for(self, name: str, trusted: bool) -> tuple[ssl.SSLContext, str]:
        """A server's side of TLS, and the SHA-256 of its certificate."""
        key = ec.generate_private_key(ec.SECP256R1())
        made = self._make(name, key, self.key if trusted else key, "Test authority" if trusted else name)
        file = self.folder / f"{secrets.token_hex(4)}.pem"
        secret = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        file.write_bytes(made.public_bytes(serialization.Encoding.PEM) + secret)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(file)
        return context, hashlib.sha256(made.public_bytes(serialization.Encoding.DER)).hexdigest()


class Front:
    """A TLS end that passes bytes on to a plain port, as a reverse proxy in the home does."""

    def __init__(self, to: int) -> None:
        self.to, self.port, self.server, self.tasks = to, _free_port(), None, set()

    async def serve(self, context: ssl.SSLContext) -> None:
        await self.stop()

        async def client(reader, writer) -> None:
            with contextlib.suppress(OSError):  # a client that refuses the certificate breaks its handshake off
                await writer.start_tls(context)
                await self._client(reader, writer)

        self.server = await asyncio.start_server(client, "127.0.0.1", self.port)

    async def stop(self) -> None:
        if self.server is not None:
            self.server.close()
            for task in self.tasks:
                task.cancel()
            await asyncio.gather(*self.tasks, return_exceptions=True)
            self.server = None

    async def _client(self, reader, writer) -> None:
        task = asyncio.current_task()
        self.tasks.add(task)
        with contextlib.suppress(OSError, asyncio.CancelledError):
            up_reader, up_writer = await asyncio.open_connection("127.0.0.1", self.to)

            async def pipe(source, sink) -> None:
                with contextlib.suppress(OSError, asyncio.CancelledError):
                    while data := await source.read(4096):
                        sink.write(data)
                        await sink.drain()
                sink.close()

            await asyncio.gather(pipe(reader, up_writer), pipe(up_reader, writer))
        writer.close()
        self.tasks.discard(task)


@pytest.fixture
def authority(hass, tmp_path_factory):
    """Its certificates count as a public authority's here."""
    made = Authority(tmp_path_factory.mktemp("tls"))
    hass.data[endpoints.AUTHORITIES] = ssl.create_default_context(cafile=str(made.file))
    return made


@pytest.fixture
async def join(hass, broker, zeroconf_records):
    await until(lambda: zeroconf_records)
    return hass.data[discovery_lan.LAN]


@pytest.fixture
async def front(broker, join):
    made = Front(broker.port)
    yield made
    await made.stop()


class HttpsGuest(Guest):
    """A panel that came in over TLS, at the address its person typed or the announcement named."""

    host = "localhost"

    async def open(self) -> bytes:
        session = ClientSession(connector=TCPConnector(family=socket.AF_INET))
        url = f"https://{self.host}:{self.port}{wslink.PATH}"
        sock = await session.ws_connect(url, protocols=("mqtt",), ssl=False)
        self.stream = WireStream(sock, session)
        self.broker.streams.append(self.stream)
        await self.send(connect(self.id, "guest", None))
        return await self.stream.readexactly(4)

    async def join(self) -> None:
        await self.send(subscribe(f"disp/{self.id}/dn/adopt", 1))
        announce = {"v": 1, "id": self.id, "name": "Hall panel", "pair": 2, "nonce": self.nonce, "tls": True}
        announce["display"] = {"w": 480, "h": 320, "dpi": 165, "shape": "rect"}
        await self.send(publish(f"disp/{self.id}/up/announce", json.dumps(announce).encode()))


async def _card_of(hass, panel) -> dict:
    assert await panel.open() == b"\x20\x02\x00\x00"
    await panel.join()
    await until(lambda: cards(hass))
    return cards(hass)[0]


async def _asked(hass, card) -> list[str]:
    """What the card's form asks for, as the frontend reads it."""
    return [str(key) for key in (await hass.config_entries.flow.async_configure(card["flow_id"]))["data_schema"].schema]


async def _paired(hass, panel, **chosen) -> dict:
    card = await _card_of(hass, panel)
    typed = {"code": panel.code, **chosen}
    task = hass.async_create_task(hass.config_entries.flow.async_configure(card["flow_id"], typed))
    body = await panel.answer()
    assert (await task)["type"] == "create_entry"
    return body


async def _beside(hass, join, front, name="localhost") -> None:
    await hass.config.async_update(internal_url=f"https://{name}:{front.port}")
    await join.async_announce()


async def test_home_assistant_serving_https_itself_is_announced_and_pinned(
    hass, join, front, authority, zeroconf_records
):
    context, pin = authority.certificate_for("homeassistant.local", trusted=False)
    await front.serve(context)
    hass.config.api.use_ssl, hass.config.api.port = True, front.port
    await join.async_announce()
    assert announced(zeroconf_records)["tr"] == "wss" and "tls" not in announced(zeroconf_records)
    assert join.own == endpoints.Endpoint("127.0.0.1", front.port, f"pin:{pin}")
    assert ir.async_get(hass).async_get_issue(DOMAIN, discovery_lan.NO_ADDRESS) is None
    assert await wslink.async_ws_uri(hass) is None  # an install link carries no certificate: such a panel pairs


async def test_its_public_certificate_is_checked_by_name_though_the_panel_dials_the_address(
    hass, join, front, authority
):
    context, _pin = authority.certificate_for("localhost", trusted=True)
    await front.serve(context)
    hass.config.api.use_ssl, hass.config.api.port = True, front.port
    await _beside(hass, join, front)
    assert join.own == endpoints.Endpoint("127.0.0.1", front.port, "name:localhost") and join.beside is None


async def test_both_are_offered_where_both_exist_and_the_person_picks(
    hass, broker, join, front, authority, guest, zeroconf_records
):
    context, pin = authority.certificate_for("localhost", trusted=False)
    await front.serve(context)
    await _beside(hass, join, front)
    keys = announced(zeroconf_records)
    assert keys["tr"] == "ws" and keys["tls"] == f"localhost:{front.port}"
    panel = await guest()
    card = await _card_of(hass, panel)
    assert "connection" in await _asked(hass, card)
    task = hass.async_create_task(hass.config_entries.flow.async_configure(card["flow_id"], {"code": panel.code}))
    body = await panel.answer()
    assert (await task)["type"] == "create_entry"
    assert body["uri"] == f"wss://localhost:{front.port}{wslink.PATH}" and body["tls"] == f"pin:{pin}"


async def test_http_is_kept_when_the_person_picks_it(hass, broker, join, front, authority, guest):
    context, _pin = authority.certificate_for("localhost", trusted=False)
    await front.serve(context)
    await _beside(hass, join, front)
    body = await _paired(hass, await guest(), connection="http")
    assert body["uri"] == f"ws://127.0.0.1:{hass.config.api.port}{wslink.PATH}" and "tls" not in body


async def test_there_is_nothing_to_pick_where_only_http_exists(hass, broker, join, guest):
    panel = await guest()
    assert "connection" not in await _asked(hass, await _card_of(hass, panel))


async def test_a_proxy_that_leads_to_another_server_is_not_offered(hass, join, front, authority, zeroconf_records):
    context, _pin = authority.certificate_for("localhost", trusted=True)
    await front.serve(context)
    join.state.link.server_id = "another"  # what answers behind it says it is somebody else
    await _beside(hass, join, front)
    assert join.beside is None and "tls" not in announced(zeroconf_records)


@pytest.mark.parametrize("own", [False, True], ids=["behind a proxy", "its own port"])
async def test_a_relay_never_gets_its_own_address_or_certificate_kept(hass, broker, join, front, authority, own):
    """The review's finding: a stranger's HTTPS port that passes everything on answers with this server's id too."""
    good, pin = authority.certificate_for("localhost", trusted=False)
    await front.serve(good)
    if own:
        hass.config.api.use_ssl, hass.config.api.port = True, front.port
        await join.async_announce()
    else:
        await _beside(hass, join, front)
    relay = Front(broker.port)
    await relay.serve(authority.certificate_for("localhost", trusted=False)[0])
    panel = HttpsGuest(broker, NEW)
    panel.port = relay.port
    body = await _paired(hass, panel)
    await relay.stop()
    assert f":{front.port}/" in body["uri"] and body["tls"] == f"pin:{pin}"


async def test_https_once_picked_is_never_answered_with_http(hass, broker, join, front, authority, guest):
    """The proxy went away between the form and its answer."""
    await front.serve(authority.certificate_for("localhost", trusted=False)[0])
    await _beside(hass, join, front)
    panel = await guest()
    card = await _card_of(hass, panel)
    await front.stop()
    await join.async_announce()
    assert await join.async_join(NEW, panel.code, "https") is JoinEnd.ADDRESS and cards(hass) == [card]


async def test_a_panel_on_https_is_never_handed_a_plain_address(hass, broker, join, front, authority):
    """Home Assistant's settings name no HTTPS address, and what the panel came through may be a stranger's."""
    context, _pin = authority.certificate_for("localhost", trusted=True)
    await front.serve(context)
    panel = HttpsGuest(broker, NEW)
    panel.port = front.port
    await _card_of(hass, panel)
    assert await join.async_join(NEW, panel.code) is JoinEnd.ADDRESS
    assert not [
        login for login in broker.secrets._hashes if login.startswith("dfp_") and login != "dfp_00112233445566aa"
    ]


async def test_the_proof_names_the_certificate_and_follows_its_change(hass, broker, join, front, authority, guest):
    context, pin = authority.certificate_for("localhost", trusted=False)
    await front.serve(context)
    await _beside(hass, join, front)
    body = await _paired(hass, await guest())

    async def proof() -> tuple[str, str]:
        panel, nonce = HttpsGuest(broker, NEW), secrets.token_hex(16)
        panel.port = front.port
        assert await panel.open() == b"\x20\x02\x00\x00"
        await panel.send(subscribe(f"disp/{NEW}/dn/verify", 1))
        await panel.send(publish(f"disp/{NEW}/up/verify", json.dumps({"nonce": nonce}).encode()))
        _topic, answer = await panel.message()
        await panel.close()
        await until(lambda: NEW not in broker.link.live)
        return f"verify.{nonce}.{join.server_id}.localhost:{front.port}", answer.decode()

    text, answer = await proof()
    assert answer == f"{mac(body['key'], f'{text}.pin:{pin}')}.pin:{pin}"
    other, new_pin = authority.certificate_for("localhost", trusted=False)
    await front.serve(other)
    await join.async_announce()  # within REFRESH
    text, answer = await proof()
    assert new_pin != pin and answer == f"{mac(body['key'], f'{text}.pin:{new_pin}')}.pin:{new_pin}"


async def test_a_panel_whose_certificate_changed_pairs_again_under_its_entry(hass, broker, join, front, authority):
    context, _pin = authority.certificate_for("localhost", trusted=False)
    await front.serve(context)
    await _beside(hass, join, front)
    first = HttpsGuest(broker, NEW)
    first.port = front.port
    before = await _paired(hass, first)
    await first.close()
    other, new_pin = authority.certificate_for("localhost", trusted=False)
    await front.serve(other)
    await join.async_announce()
    panel = HttpsGuest(broker, NEW)
    panel.port = front.port
    card = await _card_of(hass, panel)
    assert card["step_id"] == "join_again"
    task = hass.async_create_task(hass.config_entries.flow.async_configure(card["flow_id"], {"code": panel.code}))
    body = await panel.answer()
    assert (await task)["reason"] == "join_renewed" and body["tls"] == f"pin:{new_pin}"
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, NEW)
    assert entry.data[CONF_LOGIN] == body["login"] and not broker.secrets.verify(before["login"], before["password"])


async def test_the_panels_page_offers_the_same_choice(hass, broker, join, front, authority, guest, hass_ws_client):
    context, _pin = authority.certificate_for("localhost", trusted=False)
    await front.serve(context)
    await _beside(hass, join, front)
    panel = await guest()
    await _card_of(hass, panel)
    (row,) = [one for one in hass.data[SEEN].rows() if one["panel_id"] == NEW]
    assert row["code"] and row["both"]
    client = await hass_ws_client(hass)
    asked = {"type": f"{DOMAIN}/panels/add", "panel_id": NEW, "code": panel.code, "connection": "http"}
    await client.send_json_auto_id(asked)
    body = await panel.answer()
    assert (await client.receive_json())["success"] and body["uri"].startswith("ws://")
