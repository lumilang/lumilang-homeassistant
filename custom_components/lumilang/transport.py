"""How the integration reaches a panel: the broker inside Home Assistant, HA's own MQTT, or a fleet broker."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
import json
import logging
import re
import ssl
from typing import Any, Protocol

from homeassistant.components import mqtt
from homeassistant.core import HomeAssistant, callback
import orjson

from . import messages
from .at_home import address_in_home, async_host_in_home
from .const import DOMAIN, MAX_MESSAGE, TOPIC_ROOT
from .lumilang import MOST_ENDS, ends_together

_LOGGER = logging.getLogger(__name__)

PANEL_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")  # one topic level: Home Assistant subscribes and publishes under it
LEVEL = re.compile(r"[A-Za-z0-9_.:-]{1,64}")  # one level of a topic Home Assistant publishes to a panel's server
SHOWN, SHOWN_MAX = ("name", "board", "model", "fw"), 100  # what lists and cards show of an announce, and how long
TOPIC = re.compile(rf"{TOPIC_ROOT}(?:/{LEVEL.pattern}){{1,8}}")

type MessageCallback = Callable[[str, str, bool], None]
"""topic, payload (text), retained."""


class Transport(Protocol):
    """What a panel needs from a broker."""

    async def async_subscribe(self, topic: str, cb: MessageCallback) -> Callable[[], None]:
        """Subscribe; call the result to unsubscribe."""

    async def async_publish(self, topic: str, payload: str, retain: bool = False, qos: int = 1) -> None:
        """Publish text."""

    def async_listen_connected(self, cb: Callable[[], None]) -> Callable[[], None]:
        """Call `cb` each time the client is connected to the broker again; the result stops it."""

    async def async_in_home(self, panel_id: str) -> bool:
        """Whether what this panel says now comes from inside the home (HA-103); what cannot be told is outside."""


def _check(topic: str) -> None:
    """Refuse a topic a server could end the connection over (a control character, a wildcard, too many levels). A
    panel names some of them itself (an output), and the connection is every MQTT device's, not only its own."""
    if TOPIC.fullmatch(topic) is None:
        raise messages.error("topic_refused", topic=topic.encode("unicode_escape").decode()[:120])


def read_message(payload: str | bytes) -> dict[str, Any] | None:
    """The JSON object a panel sent, or None where Home Assistant could not write it down again (half a character, a
    number past 64 bits, too many lists ending together): one such value in an entry or a card would fail whatever is
    saved or listed with it."""
    try:
        message = json.loads(payload)
        if ends_together(message) > MOST_ENDS:
            return None
        orjson.dumps(message)
    except (ValueError, TypeError, RecursionError):  # orjson's own error is a TypeError
        return None
    return message if isinstance(message, dict) else None


def read_announce(payload: str | bytes) -> dict[str, Any] | None:
    """An announce, less what it calls itself where that is no text to show."""
    if (announce := read_message(payload)) is not None:
        for key in SHOWN:
            if key in announce and not (isinstance(announce[key], str) and len(announce[key]) <= SHOWN_MAX):
                del announce[key]
    return announce


class HaMqttTransport:
    """Home Assistant's own MQTT client, for a panel a person pointed at that broker by hand. Nothing a panel on the
    WebSocket sends or reads passes here (HA-109)."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def async_subscribe(self, topic: str, cb: MessageCallback) -> Callable[[], None]:
        if not await mqtt.async_wait_for_mqtt_client(self.hass):
            raise messages.error("mqtt_not_set_up")

        @callback
        def on_message(msg: mqtt.ReceiveMessage) -> None:
            payload = msg.payload if isinstance(msg.payload, str) else msg.payload.decode("utf8", "replace")
            cb(msg.topic, payload, msg.retain)

        # As bytes: Home Assistant drops a message that is no UTF-8, and the panel still obeys such a line (HA-103).
        return await mqtt.async_subscribe(self.hass, topic, on_message, qos=1, encoding=None)

    async def async_publish(self, topic: str, payload: str, retain: bool = False, qos: int = 1) -> None:
        _check(topic)
        await mqtt.async_publish(self.hass, topic, payload, qos=qos, retain=retain)

    def async_listen_connected(self, cb: Callable[[], None]) -> Callable[[], None]:
        @callback
        def changed(connected: bool) -> None:
            if connected:
                cb()

        return mqtt.async_subscribe_connection_status(self.hass, changed)

    async def async_in_home(self, panel_id: str) -> bool:
        entries = self.hass.config_entries.async_entries("mqtt")
        return bool(entries) and await async_host_in_home(self.hass, entries[0].data.get(mqtt.CONF_BROKER))


class WsTransport:
    """The WebSocket link's broker, in this process: HA's side of the panels that dial in (HA-62)."""

    max_message = (
        MAX_MESSAGE  # bytes of one message its connections can queue (HA-190); other brokers carry what is sent
    )

    def __init__(self, link: Any) -> None:
        self.link = link  # wslink_broker.Link: this module never imports the vendored broker

    async def async_subscribe(self, topic: str, cb: MessageCallback) -> Callable[[], None]:
        from paho.mqtt.client import topic_matches_sub

        def deliver(msg_topic: str, payload: bytes, _retain: bool) -> None:
            if topic_matches_sub(topic, msg_topic):
                cb(msg_topic, payload.decode("utf8", "replace"), False)  # live, as a broker forwards it

        for msg_topic, (kept, _qos) in list(self.link.retained.items()):  # retained first, no gap before live
            if topic_matches_sub(topic, msg_topic):
                cb(msg_topic, kept.decode("utf8", "replace"), True)
        self.link.listeners.append(deliver)

        @callback
        def unsubscribe() -> None:
            if deliver in self.link.listeners:
                self.link.listeners.remove(deliver)

        return unsubscribe

    async def async_publish(self, topic: str, payload: str, retain: bool = False, qos: int = 1) -> None:
        await self.link.async_publish(topic, payload.encode(), retain, qos)

    def async_listen_connected(self, cb: Callable[[], None]) -> Callable[[], None]:
        return lambda: None  # the broker is in this process: it never drops HA

    async def async_in_home(self, panel_id: str) -> bool:
        connection = panel.connection if (panel := self.link.live.get(panel_id)) else None
        return connection is not None and not connection.cloud and address_in_home(connection.address)


@dataclass(frozen=True)
class BrokerConfig:
    """A fleet broker's address and credential."""

    host: str
    port: int = 1883
    username: str | None = None
    password: str | None = None
    tls: bool = False

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> BrokerConfig:
        return cls(
            d["host"],
            int(d.get("port", 1883)),
            d.get("username") or None,
            d.get("password") or None,
            bool(d.get("tls", False)),
        )

    @property
    def key(self) -> str:
        return f"{self.username or ''}@{self.host}:{self.port}"


class FleetTransport:
    """An own paho client on the fleet broker, shared by every panel on it."""

    def __init__(self, hass: HomeAssistant, config: BrokerConfig) -> None:
        self.hass = hass
        self.config = config
        self._client: Any = None
        self._subs: dict[str, list[MessageCallback]] = {}
        self._connected = asyncio.Event()
        self._reconnected: list[Callable[[], None]] = []
        self.users = 0
        self.watch_unsub: Callable[[], None] | None = None

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    async def async_connect(self, wait: float = 10.0) -> None:
        """Connect, or raise ConnectionError."""
        import paho.mqtt.client as paho

        client = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=f"ha-{DOMAIN}-{id(self):x}")
        if self.config.username:
            client.username_pw_set(self.config.username, self.config.password)
        if self.config.tls:
            ctx = await self.hass.async_add_executor_job(ssl.create_default_context)
            client.tls_set_context(ctx)
        loop = self.hass.loop

        def on_connect(_c: Any, _u: Any, _f: Any, reason: Any, _p: Any = None) -> None:
            if not reason.is_failure:
                loop.call_soon_threadsafe(self._on_connected)
            else:
                _LOGGER.warning("fleet broker %s refused: %s", self.config.key, reason)

        def on_disconnect(*_a: Any) -> None:
            loop.call_soon_threadsafe(self._connected.clear)

        def on_message(_c: Any, _u: Any, msg: Any) -> None:
            loop.call_soon_threadsafe(self._dispatch, msg.topic, msg.payload, bool(msg.retain))

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        self._client = client
        try:
            await self.hass.async_add_executor_job(client.connect, self.config.host, self.config.port, 30)
        except OSError as err:
            raise ConnectionError(str(err)) from err
        client.loop_start()
        try:
            async with asyncio.timeout(wait):
                await self._connected.wait()
        except TimeoutError as err:
            await self.async_close()
            raise ConnectionError("the broker did not accept the connection") from err

    @callback
    def _on_connected(self) -> None:
        self._connected.set()
        for topic in self._subs:
            self._client.subscribe(topic, 1)
        for cb in list(self._reconnected):
            cb()

    def async_listen_connected(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._reconnected.append(cb)
        return lambda: cb in self._reconnected and self._reconnected.remove(cb)

    async def async_in_home(self, panel_id: str) -> bool:
        return await async_host_in_home(self.hass, self.config.host)

    @callback
    def _dispatch(self, topic: str, payload: bytes, retain: bool) -> None:
        from paho.mqtt.client import topic_matches_sub

        text = payload.decode("utf8", "replace")
        for sub, cbs in list(self._subs.items()):
            if topic_matches_sub(sub, topic):
                for cb in list(cbs):
                    cb(topic, text, retain)

    async def async_subscribe(self, topic: str, cb: MessageCallback) -> Callable[[], None]:
        first = topic not in self._subs
        self._subs.setdefault(topic, []).append(cb)
        if first and self._connected.is_set():
            self._client.subscribe(topic, 1)

        @callback
        def unsubscribe() -> None:
            cbs = self._subs.get(topic, [])
            if cb in cbs:
                cbs.remove(cb)
            if not cbs and topic in self._subs:
                del self._subs[topic]
                if self._client is not None:
                    self._client.unsubscribe(topic)

        return unsubscribe

    async def async_publish(self, topic: str, payload: str, retain: bool = False, qos: int = 1) -> None:
        if not self._connected.is_set():
            raise messages.error("fleet_not_connected", broker=self.config.key)
        _check(topic)
        self._client.publish(topic, payload, qos=qos, retain=retain)

    async def async_close(self) -> None:
        if self._client is not None:
            client, self._client = self._client, None
            client.disconnect()
            await self.hass.async_add_executor_job(client.loop_stop)


async def async_fleet_transport(hass: HomeAssistant, config: BrokerConfig) -> FleetTransport:
    """The shared client for this broker, connected; release with async_release_fleet."""
    pool: dict[str, FleetTransport] = hass.data.setdefault(DOMAIN, {}).setdefault("fleet", {})
    transport = pool.get(config.key)
    if transport is None:
        transport = FleetTransport(hass, config)
        await transport.async_connect()
        pool[config.key] = transport
    transport.users += 1
    return transport


async def async_release_fleet(hass: HomeAssistant, transport: FleetTransport) -> None:
    transport.users -= 1
    if transport.users <= 0:
        hass.data[DOMAIN]["fleet"].pop(transport.config.key, None)
        await transport.async_close()
