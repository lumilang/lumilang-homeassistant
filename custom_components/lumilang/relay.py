"""The outbound socket to the cloud that carries an assistant's calls (HA-80).

HA dials out, signed in with the account link's token; there is no inbound port. INTERIM (replaced by the account
sign-in, SRV-24): with no account linked, HA signs in as this installation instead, with a
random id and secret made once and kept in HA's storage (never the MAC, never HA's own instance id, never logged;
Installation). The socket is open while a link is live or being made, and is redialled with backoff. Plain http (ws)
goes only to this machine or the home network (address_problem). Frames are relay_protocol's; a bad frame closes the
socket.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import hashlib
import ipaddress
import itertools
import logging
import os
import random
import secrets
import time
import traceback
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers import instance_id
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.util.hass_dict import HassKey

from . import relay_protocol as proto
from .account import ACCOUNT, SIGNED_OUT, AccountError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

BACKOFF = (1.0, 60.0)  # s: first retry, ceiling
CONNECT_WAIT = 10.0  # s a request waits for the socket
CALL_TIMEOUT = 20.0  # s the cloud takes to answer
READY_WAIT = 5.0  # s the hub takes to answer hello
IN_FLIGHT = 4  # cloud requests answered at once
Handler = Callable[[str, dict[str, Any]], Awaitable[Any]]
AS_INSTALLATION = "installation"
INSTALLATION_STORE = f"{DOMAIN}.relay_installation"


SEAT = (".cache", DOMAIN, "seat")  # this machine's random seat; Home Assistant's backups leave `.cache/` out


def _seat(path: str) -> str:
    """The seat kept at `path`, made on first use; "" when it can be neither read nor written."""
    try:
        with open(path, encoding="ascii") as file:
            if len(seat := file.read().strip()) == 32:
                return seat
    except (OSError, UnicodeDecodeError):
        pass
    seat = secrets.token_hex(16)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="ascii") as file:
            file.write(seat)
    except OSError:
        _LOGGER.warning(
            "relay: the installation's seat cannot be kept under .cache; a restore is told by the instance id only"
        )
        return ""
    return seat


class Installation:
    """INTERIM (SRV-24): this installation's identity at the cloud when no account is linked: an id and a secret (16
    and 32 random bytes, base64url) made once and kept in `.storage`; the hub registers the id at the first socket and
    from then on refuses any other secret for it. Never logged, never the MAC, never Home Assistant's own id.

    A backup carries `.storage`, so a restore onto another machine would make two homes one installation. The identity
    is therefore bound to Home Assistant's instance id and to a random seat in `.cache/` (which no backup holds): when
    that binding no longer matches, this copy makes itself a new identity (`renewed.why` "restored") and the links of
    the old one are not its own. A person can also renew it (`renew("reset")`)."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, INSTALLATION_STORE, private=True)
        self.data: dict[str, Any] = {}

    async def _binding(self) -> str:
        uuid = await instance_id.async_get(self.hass)
        seat = await self.hass.async_add_executor_job(_seat, self.hass.config.path(*SEAT))
        return hashlib.sha256(f"display-fleet-installation:{uuid}:{seat}".encode()).hexdigest()

    async def async_load(self, make: bool = True) -> str | None:
        """Load and check the identity, making one if `make` (else a home that never linked keeps none): "restored"
        when this is a copy of another installation's (it was renewed here), else None. One made before the binding
        existed is bound now, unchanged."""
        if self.data:
            return None
        kept = await self._store.async_load() or {}
        if not (isinstance(kept.get("id"), str) and isinstance(kept.get("secret"), str)):
            if make:
                await self._make(await self._binding(), None)
            return None
        bound = await self._binding()
        self.data = kept
        if kept.get("bound") is None:
            self.data = {**kept, "bound": bound}
            await self._store.async_save(self.data)
            return None
        if kept["bound"] != bound:
            await self._make(bound, "restored")
            _LOGGER.warning(
                "relay: this Home Assistant was restored or copied; it made itself a new assistant identity"
            )
            return "restored"
        return None

    async def _make(self, bound: str, why: str | None) -> None:
        self.data = {
            "id": secrets.token_urlsafe(16),
            "secret": secrets.token_urlsafe(32),
            "bound": bound,
            "made_at": time.time(),
            "renewed": {"at": time.time(), "why": why} if why else None,
        }
        await self._store.async_save(self.data)

    async def renew(self, why: str) -> None:
        """A new id and secret; the old ones are never used again."""
        await self.async_load()
        await self._make(self.data["bound"], why)

    async def credential(self) -> str:
        """The `Authorization` value of this installation."""
        await self.async_load()
        return f"Installation {self.data['id']}.{self.data['secret']}"

    async def mark_used(self) -> None:
        """The hub has seen this identity (it registered it): renewing it then also asks the hub to retire it."""
        if not self.data.get("used"):
            self.data["used"] = True
            await self._store.async_save(self.data)

    def view(self) -> dict[str, Any]:
        """What the Connection panel says about it: never the id or the secret."""
        return {
            "made_at": self.data.get("made_at"),
            "used": bool(self.data.get("used")),
            "renewed": self.data.get("renewed"),
        }


INSTALLATION: HassKey[Installation] = HassKey(f"{DOMAIN}_installation")


def installation(hass: HomeAssistant) -> Installation:
    if (found := hass.data.get(INSTALLATION)) is None:
        found = hass.data[INSTALLATION] = Installation(hass)
    return found


async def installation_credential(hass: HomeAssistant) -> str:
    """INTERIM (SRV-24): the `Authorization` value of this installation when no account is linked (Installation)."""
    return await installation(hass).credential()


class RelayError(Exception):
    """Why nothing went through: off (no address), offline, timeout, or the cloud's own code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# Names that never leave the home network: plain http (ws) goes to these only, or to a loopback or private address.
# (`.test`, RFC 6761, resolves nowhere on the internet either: only a local resolver can answer for it.)
LOCAL_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal", ".localhost", ".test")
# The dev cloud's tailnet, until the production host is chosen (#247): Tailscale carries it inside WireGuard, so a
# plain http address there is encrypted on the wire all the same (`*.ts.net`, 100.64.0.0/10, fd7a:115c:a1e0::/48).
TAILNET_SUFFIXES = (".ts.net",)
TAILNET_NETS = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))


def is_local_host(host: str | None) -> bool:
    """Whether `host` is this machine or the home network: a loopback, private or link-local address, `localhost`,
    a name without a dot, or one under LOCAL_SUFFIXES (a cluster's `*.svc.cluster.local`); or the tailnet (dev)."""
    name = (host or "").strip("[]").lower().rstrip(".")
    if not name:
        return False
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return name == "localhost" or "." not in name or name.endswith(LOCAL_SUFFIXES + TAILNET_SUFFIXES)
    return ip.is_loopback or ip.is_private or ip.is_link_local or any(ip in net for net in TAILNET_NETS)


def address_problem(address: str | None) -> str | None:
    """Why the cloud address can't be dialled: "off" (none, or not http/https) or "insecure" (plain http to a host
    outside the home network: the socket would carry the sign-in and every link's traffic in cleartext). None: fine."""
    parts = urlsplit((address or "").strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return "off"
    if parts.scheme == "http" and not is_local_host(parts.hostname):
        return "insecure"
    return None


def socket_url(address: str | None) -> str | None:
    """The socket's address from the cloud address, or None when address_problem has one."""
    if address_problem(address):
        return None
    parts = urlsplit((address or "").strip())
    return f"{'wss' if parts.scheme == 'https' else 'ws'}://{parts.netloc}{parts.path.rstrip('/')}{proto.PATH}"


class Relay:
    """One socket; `handle(op, args)` answers what the cloud asks, `live()` says whether it is still needed."""

    def __init__(
        self,
        hass: HomeAssistant,
        address: Callable[[], str | None],
        handle: Handler,
        live: Callable[[], bool],
        event: Callable[[str, dict[str, Any]], None] = lambda _name, _args: None,
    ) -> None:
        self.hass, self._address, self._handle, self._live, self._event = hass, address, handle, live, event
        self.state = "closed"  # closed, connecting, online, backoff
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._task: asyncio.Task[None] | None = None
        self._online = asyncio.Event()
        self._waiting: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._ids = itertools.count(1)
        self._grace = 0.0
        self._stopped = False
        self._slots = asyncio.Semaphore(IN_FLIGHT)
        self._jobs: set[asyncio.Task[None]] = set()
        self.on_change: Callable[[], None] = lambda: None
        self.signed_as: str | None = None  # who the last socket signed in as: an account's id, or AS_INSTALLATION

    def _wanted(self) -> bool:
        return self._live() or time.monotonic() < self._grace

    async def request(self, op: str, args: dict[str, Any]) -> Any:
        """Ask the cloud one thing: its result, or RelayError."""
        await self._open()
        frame_id = f"h{next(self._ids)}"
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._waiting[frame_id] = future
        try:
            if self._ws is None or self._ws.closed:
                raise RelayError("offline")
            await self._ws.send_str(proto.request(frame_id, op, args))
            async with asyncio.timeout(CALL_TIMEOUT):
                frame = await future
        except (TimeoutError, ConnectionError, aiohttp.ClientError) as err:
            raise RelayError("timeout" if isinstance(err, TimeoutError) else "offline") from err
        finally:
            self._waiting.pop(frame_id, None)
        if not frame["ok"]:
            raise RelayError(proto.error_of(frame))
        return frame.get("result")

    def _problem(self) -> str | None:
        """Why the socket can't be dialled now: address_problem's, or "account_elsewhere" when an account is linked to
        another service than the cloud address names (its bearer is never sent to a host it was not issued by), or
        "signed_out" when its sign-in has ended."""
        if self._stopped:
            return "offline"
        address = self._address()
        if problem := address_problem(address):
            return problem
        account = self.hass.data.get(ACCOUNT)
        if account is None:
            return None
        if account.state == SIGNED_OUT:  # never as the installation instead: its links would be another identity's
            return "signed_out"
        return None if account.serves(address) else "account_elsewhere"

    async def _open(self) -> None:
        if problem := self._problem():
            raise RelayError(problem)
        self._grace = time.monotonic() + CONNECT_WAIT
        if self._task is None or self._task.done():
            self._task = self.hass.async_create_background_task(self._run(), "lumilang relay")
        try:
            async with asyncio.timeout(CONNECT_WAIT):
                await self._online.wait()
        except TimeoutError as err:
            raise RelayError("offline") from err

    def keep(self) -> None:
        """Dial now and keep the socket while it is wanted, without asking anything (the studio's open socket)."""
        if self._problem() is None and self._wanted() and (self._task is None or self._task.done()):
            self._task = self.hass.async_create_background_task(self._run(), "lumilang relay")

    async def async_stop(self) -> None:
        """Close it for good: Home Assistant is stopping, and whatever still asks must not dial again."""
        self._stopped = True
        await self.async_close()

    async def async_close(self) -> None:
        task, self._task, self._grace = self._task, None, 0.0
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await self._drop()

    async def _drop(self) -> None:
        ws, self._ws = self._ws, None
        self._online.clear()
        for job in list(self._jobs):
            job.cancel()
        for future in self._waiting.values():
            if not future.done():
                future.set_exception(RelayError("offline"))
        if ws is not None and not ws.closed:
            await ws.close()
        self._set("closed" if not self._wanted() else "backoff")

    def _set(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self.on_change()

    async def _run(self) -> None:
        delay = BACKOFF[0]
        while self._wanted():
            self._set("connecting")
            try:
                await self._session()
                delay = BACKOFF[0]
            except (aiohttp.ClientError, TimeoutError, proto.ProtocolError, AccountError, RelayError) as err:
                _LOGGER.info("relay: %s", type(err).__name__)  # never the text: it may hold an address
            await self._drop()
            if not self._wanted():
                break
            self._set("backoff")
            await asyncio.sleep(delay * random.uniform(0.8, 1.2))
            delay = min(delay * 2, BACKOFF[1])
        self._set("closed")

    async def _session(self) -> None:
        if problem := self._problem():
            raise RelayError(problem)
        url, account = socket_url(self._address()), self.hass.data.get(ACCOUNT)
        if account is not None:
            authorization = f"Bearer {await account.async_token()}"
        else:  # INTERIM (SRV-24): no account linked, sign in as this installation
            authorization = await installation_credential(self.hass)
        as_installation = account is None
        session = async_get_clientsession(self.hass)
        async with session.ws_connect(
            url,
            headers={"Authorization": authorization},
            heartbeat=25,
            max_msg_size=proto.MAX_FRAME,
            autoclose=True,
        ) as ws:
            self._ws = ws
            await ws.send_str(proto.hello(await self._instance()))
            async with asyncio.timeout(READY_WAIT):
                first = await ws.receive()
            if first.type != aiohttp.WSMsgType.TEXT or proto.parse(first.data)["t"] != "ready":
                raise proto.ProtocolError("no_ready")
            self.signed_as = AS_INSTALLATION if account is None else account.id
            if as_installation:
                await installation(self.hass).mark_used()
            self._online.set()
            self._set("online")
            async for msg in ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    raise proto.ProtocolError("not_text")
                frame = proto.parse(msg.data)
                if frame["t"] == "evt":
                    self._event(frame["name"], frame["args"])
                elif frame["t"] == "req":
                    job = self.hass.async_create_background_task(self._serve(ws, frame), "lumilang relay call")
                    self._jobs.add(job)
                    job.add_done_callback(self._jobs.discard)
                elif (
                    frame["t"] == "res" and (future := self._waiting.get(frame["id"])) is not None and not future.done()
                ):
                    future.set_result(frame)
                if not self._wanted():
                    return

    async def _instance(self) -> str:
        """This installation's name at the cloud: stable, and not Home Assistant's own id."""
        uuid = await instance_id.async_get(self.hass)
        return hashlib.sha256(f"display-fleet-relay:{uuid}".encode()).hexdigest()[:32]

    async def _serve(self, ws: aiohttp.ClientWebSocketResponse, frame: dict[str, Any]) -> None:
        async with self._slots:
            try:
                out = proto.answer(frame["id"], await self._handle(frame["op"], frame["args"]))
            except RelayError as err:
                out = proto.answer(frame["id"], error=(err.code, err.code))
            except Exception as err:  # an answerer's bug is an error frame, not a dead socket
                where = "".join(traceback.format_tb(err.__traceback__))  # never the text: it may quote a value
                _LOGGER.error("relay: %s failed: %s\n%s", frame["op"], type(err).__name__, where)
                out = proto.answer(frame["id"], error=("internal", "internal"))
            if not ws.closed:
                await ws.send_str(out)
