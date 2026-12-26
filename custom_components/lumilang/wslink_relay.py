"""Panel traffic on the broker Home Assistant already has (HA-105): what sits behind the WebSocket when there is one.

Nobody is asked which broker a panel uses. With Home Assistant's MQTT integration set up, every message a panel or
Home Assistant publishes goes out to that broker and comes back on one subscription, so that broker holds the
retained state and everything else on it sees the panels; with no MQTT integration, the broker inside Home Assistant
serves the panels itself. The route follows the MQTT integration, at start and whenever one is added or removed, and
nothing about it is stored.

Exactly once: while relaying, nothing is handed to Home Assistant's listeners where it is published - only what the
broker sends back reaches `Link.inbound`. A relayed message is therefore never distinguished from a new one, because
there is only one of it. A message the broker never takes, and one it takes without ever sending back before the
route changes, is handed on here instead, so a panel's event is not lost with the broker that was carrying it.
"""  # @req HA-105

from __future__ import annotations

import asyncio
from collections import deque
import contextlib
from functools import partial
import logging
from typing import Any

from homeassistant.components import mqtt
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later

from . import messages
from .const import DOMAIN, TOPIC_ROOT

_LOGGER = logging.getLogger(__name__)
FILTER = f"{TOPIC_ROOT}/#"
WAITING = 512  # messages waiting for the broker; a further one opens the repair rather than growing Home Assistant
SETTLE = 1.0  # s the subscription stays after the last message went out, so its answer still arrives
SEND_WAIT = 2.0  # s a message may take to reach the configured broker; one going away never takes it at all
REPLAY_WAIT = 10.0  # s a replay filter stays: a broker sends what it kept once the subscription is through
REASON_MAX = 300
UNREACHABLE = "relay_unreachable"  # the configured broker cannot be reached or refused the login
REFUSED = "relay_refused"  # it took the connection but not a message


class Relay:
    """The configured broker, when there is one: messages out through Home Assistant's MQTT, and back on one filter."""

    def __init__(self, hass: HomeAssistant, link: Any) -> None:
        self.hass, self.link = hass, link
        self.reason = ""
        self._unsubscribe: Any = None
        self._watch: Any = None
        self._queue: asyncio.Queue[tuple[str, bytes, bool, int]] | None = None
        self._worker: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._route: asyncio.Task[None] | None = None
        self._settle: Any = None  # the filter of a route just left, until its last answers are in
        self._pending: deque[tuple[str, bytes, bool, int]] = deque()  # out, not answered by the broker yet
        self._replays: list[Any] = []  # the replay subscriptions open now, until each one's own time is up
        self._following = False

    @property
    def on(self) -> bool:
        return self._unsubscribe is not None

    @callback
    def async_follow_mqtt(self, _event: Any = None) -> None:
        """At start, and after every config entry change: the route the MQTT integration decides."""
        if not self._following:
            self._following = True
            async_dispatcher_connect(self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._changed)
        self._changed()

    @callback
    def _changed(self, *_args: Any) -> None:
        if self.hass.is_stopping:
            return  # Home Assistant unloading its MQTT entry is not a route change; the panels go down with it
        wanted = bool(self.hass.config_entries.async_entries("mqtt"))
        if wanted is not self.on:
            # In the background: waiting for a broker that may never answer must not hold up a shutdown.
            self._route = self.hass.async_create_background_task(
                self.async_set(wanted), f"{DOMAIN} relay route", eager_start=False
            )

    async def async_set(self, on: bool) -> None:
        """Relay to the configured broker, or serve the panels here; panels stay connected either way."""
        async with self._lock:
            if on is self.on:
                return
            await (self._async_start() if on else self._async_stop())

    async def async_stop(self) -> None:
        """Home Assistant going down: an arming still waiting for a broker is given up, not waited for."""
        if (route := self._route) is not None:
            route.cancel()
        async with self._lock:
            if self.on:
                await self._async_stop()

    async def _async_start(self) -> None:
        if (stale := self._settle) is not None:  # the same broker is back before its filter went: the old filter
            self._settle = None  # goes, and what it still owes is answered on the new one or handed on at SETTLE
            stale()
            async_call_later(self.hass, SETTLE, self._settled_pending)
        try:
            if not await mqtt.async_wait_for_mqtt_client(self.hass):
                raise messages.error("mqtt_not_connected")
            unsubscribe = await mqtt.async_subscribe(self.hass, FILTER, self._heard, qos=1, encoding=None)
        except HomeAssistantError as err:
            self._trouble(UNREACHABLE, err)
            return
        watch = mqtt.async_subscribe_connection_status(self.hass, self._reconnected)  # after it: nothing to undo
        self._queue = asyncio.Queue(WAITING)
        self._unsubscribe, self._watch = unsubscribe, watch  # the link now publishes outward and hands on nothing
        self._cleared()
        _LOGGER.debug("panels relayed to Home Assistant's MQTT broker")
        for topic, (payload, qos) in list(self.link.retained.items()):
            self.publish(topic, payload, True, qos)  # what Home Assistant knew goes to the broker that now holds it

    @callback
    def replay(self, topic_filter: str) -> None:
        """Ask the configured broker for what it kept under `topic_filter`, for a listener that is new here.

        A message published retained while nothing in Home Assistant was subscribed arrives live, with its retain
        flag cleared (MQTT-3.3.1-9), so the broker is the only place it still is: subscribing again is what replays
        it. The replay comes in on the one filter this relay reads, so nothing is handed on twice.
        """
        if not self.on:
            return
        self.hass.async_create_background_task(
            self._async_replay(topic_filter), f"{DOMAIN} relay replay", eager_start=False
        )

    async def _async_replay(self, topic_filter: str) -> None:
        """Every listener asks for itself, even where one is already asking: what it waits for may have been
        published since, and Home Assistant subscribes again for each one, which is what makes the broker send."""
        if not self.on:
            return
        try:
            unsubscribe = await mqtt.async_subscribe(self.hass, topic_filter, _hears_nothing, qos=1, encoding=None)
        except HomeAssistantError as err:
            self._trouble(UNREACHABLE, err)
            return
        if not self.on:  # the route changed while this was subscribing
            unsubscribe()
            return
        self._replays.append(unsubscribe)
        async_call_later(self.hass, REPLAY_WAIT, partial(self._replayed, unsubscribe))

    @callback
    def _replayed(self, unsubscribe: Any, _now: Any = None) -> None:
        if unsubscribe in self._replays:
            self._replays.remove(unsubscribe)
            unsubscribe()

    @callback
    def _drop_replays(self) -> None:
        """Every replay subscription goes with the route; what the broker kept is in the link by now."""
        for unsubscribe in list(self._replays):
            self._replayed(unsubscribe)

    async def _async_stop(self) -> None:
        """Back to serving the panels here, losing nothing: what went out is answered before the filter goes."""
        unsubscribe, self._unsubscribe = self._unsubscribe, None  # from here the link hands messages on itself
        self._drop_replays()
        if (watch := self._watch) is not None:
            self._watch = None
            watch()
        queue, self._queue = self._queue, None
        await self._drained()  # what the worker is sending still goes out, and its answer comes back below
        self._worker = None
        while queue is not None and not queue.empty():
            self.link.inbound(*queue.get_nowait())  # the rest never left: Home Assistant hands it on itself
        self._settle = unsubscribe  # the filter stays SETTLE on, so the answers to what left last still come in
        async_call_later(self.hass, SETTLE, self._settled)
        _LOGGER.debug("panels served by the broker inside Home Assistant")

    @callback
    def _settled(self, _now: Any = None) -> None:
        """The filter of the route just left goes, and what that broker never answered is handed on here: with it
        gone, nothing else would ever deliver those messages."""
        if (unsubscribe := self._settle) is None:
            return
        self._settle = None
        unsubscribe()
        while self._pending:
            self.link.inbound(*self._pending.popleft())

    @callback
    def _settled_pending(self, _now: Any = None) -> None:
        """What the broker never answered after a route that came back: nothing else would ever deliver it."""
        while self._pending:
            self.link.inbound(*self._pending.popleft())

    @callback
    def _reconnected(self, connected: bool) -> None:
        """Home Assistant's client dialled the broker again: what it held may be gone, so the panels are told."""
        if connected:
            self.link.came_back()

    async def async_publish(self, topic: str, payload: bytes, retain: bool, qos: int) -> None:
        """Out from a caller that can wait: through the one queue, so two callers keep the order they asked in."""
        self.publish(topic, payload, retain, qos)
        await self._drained()

    async def _drained(self) -> None:
        """Wait for the message the worker has in hand, which it gives up after SEND_WAIT of its own, so what it
        sends and what a route change hands on stay in the order the panel sent them."""
        if (worker := self._worker) is not None and not worker.done():
            with contextlib.suppress(TimeoutError, asyncio.CancelledError):
                async with asyncio.timeout(SEND_WAIT + SETTLE):
                    await worker

    def publish(self, topic: str, payload: bytes, retain: bool, qos: int) -> None:
        """Out to the configured broker from a callback that cannot wait; it comes back on the filter."""
        if (queue := self._queue) is None:
            return
        try:
            queue.put_nowait((topic, payload, retain, qos))
        except asyncio.QueueFull:
            self._trouble(REFUSED, messages.error("relay_waiting_full", count=WAITING))
            return
        if self._worker is None or self._worker.done():
            self._worker = self.hass.async_create_background_task(
                self._send(queue), f"{DOMAIN} relay out", eager_start=False
            )

    async def _send(self, queue: asyncio.Queue[tuple[str, bytes, bool, int]]) -> None:
        """Everything waiting, in order; it ends when the queue is empty, so a caller can wait for what it sent.

        It stops at once when the route changes: what is left over then is handed on here (`_async_stop`), because a
        broker that is going away answers nothing and the panel's message would be lost."""
        while self._queue is queue and not queue.empty():
            topic, payload, retain, qos = queue.get_nowait()
            try:
                await self._send_one(topic, payload, retain, qos)
            finally:
                queue.task_done()

    async def _send_one(self, topic: str, payload: bytes, retain: bool, qos: int) -> None:
        sent = (topic, payload, retain, qos)
        if len(self._pending) == WAITING:  # a broker that takes messages and sends none back (an ACL that forbids
            self.link.inbound(*self._pending.popleft())  # reading them): the oldest is handed on, never dropped
        self._pending.append(sent)  # from here until the filter brings it back, or the route change hands it on
        try:
            async with asyncio.timeout(SEND_WAIT):
                await mqtt.async_publish(self.hass, topic, payload, qos=qos, retain=retain)
        except (HomeAssistantError, TimeoutError) as err:
            if sent in self._pending:  # it never reached the broker: Home Assistant hands it on itself
                self._pending.remove(sent)
                self.link.inbound(*sent)
            self._trouble(REFUSED, err)
            return
        if self.reason:
            self._cleared()

    @callback
    def _heard(self, message: mqtt.ReceiveMessage) -> None:
        payload = message.payload if isinstance(message.payload, bytes) else str(message.payload).encode()
        for index, (topic, sent, _retain, _qos) in enumerate(self._pending):
            if topic == message.topic and sent == payload:  # answered: it needs no hand-on of its own any more
                del self._pending[index]
                break
        self.link.inbound(message.topic, payload, bool(message.retain), message.qos)

    def _trouble(self, key: str, err: Exception) -> None:
        said = str(err) if isinstance(err, messages.TranslatedError) else f"{type(err).__name__}: {err}"
        self.reason = said[:REASON_MAX]
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            key,
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key=key,
            translation_placeholders={"reason": self.reason},
        )

    def _cleared(self) -> None:
        self.reason = ""
        for key in (UNREACHABLE, REFUSED):
            ir.async_delete_issue(self.hass, DOMAIN, key)


@callback
def _hears_nothing(_message: mqtt.ReceiveMessage) -> None:
    """A replay subscription asks the broker; the one filter above is what hands a message on."""
