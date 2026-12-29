"""A setpoint's taps (+ and -) become few calls to the device, the last with the last value (R-ha-defects).

A thermostat key sends the whole value it now shows (`t0.sp` 21.5), so the taps between carry nothing the last does
not. The first tap of a run goes at once, as a single tap always did. The taps that follow are held; when they stop
for SETPOINT_QUIET (1 s: the debounce of Home Assistant's own thermostat card, src/state-control/climate/
ha-state-control-climate-temperature.ts, `debounce(..., 1000)`) one call goes with the newest. A call still running
for the tile is waited for, so the device never has two in flight and the last tap is never the one dropped."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later

from .const import SETPOINT_MAX, SETPOINT_QUIET

LEAVES = frozenset({"sp", "low", "high"})  # a thermostat's target, or the two ends of the range it keeps


def is_setpoint(verb: str, value: Any) -> bool:
    """A tap on a setpoint's key: its leaf, and a number (a tap with none sends what the entity has)."""
    return verb.rpartition(".")[2] in LEAVES and isinstance(value, int | float) and not isinstance(value, bool)


@dataclass
class _Held:
    start: Callable[[], asyncio.Task[Any] | None]
    since: float
    stop: Callable[[], None]


class Setpoints:  # @req HA-201
    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._held: dict[str, _Held] = {}  # by verb: the newest tap's call, waiting for the taps to stop
        self._running: dict[str, asyncio.Task[Any]] = {}  # by tile: the call on its way to the device
        self._tapped: dict[str, float] = {}  # by verb: loop time of its last tap

    @callback
    def hold(self, verb: str, start: Callable[[], asyncio.Task[Any] | None]) -> None:
        """`start` makes the call for the newest tap of `verb` and returns its task; an older held one is dropped."""
        now = self._hass.loop.time()
        last, self._tapped[verb] = self._tapped.get(verb), now
        tile = verb.partition(".")[0]
        running = self._running.get(tile)
        if (
            verb not in self._held
            and (last is None or now - last >= SETPOINT_QUIET)
            and (running is None or running.done())
        ):
            if (task := start()) is not None and not task.done():  # the first tap of a run: now
                self._running[tile] = task
            return
        old = self._held.pop(verb, None)
        if old:
            old.stop()
        since = old.since if old else now
        delay = max(0.0, min(SETPOINT_QUIET, since + SETPOINT_MAX - now))  # a hand that never stops is let through
        stop = async_call_later(self._hass, delay, partial(self._release, verb)) if delay else (lambda: None)
        self._held[verb] = _Held(start, since, stop)
        if not delay:
            self._release(verb)

    @callback
    def _release(self, verb: str, _now: Any = None) -> None:
        held = self._held.get(verb)
        if held is None:
            return
        tile = verb.partition(".")[0]
        if (running := self._running.get(tile)) is not None and not running.done():
            running.add_done_callback(lambda _t: self._release(verb))  # after it: the device takes one at a time
            return
        del self._held[verb]
        if (task := held.start()) is not None and not task.done():
            self._running[tile] = task

    @callback
    def flush(self) -> None:
        """The held calls go now (the panel is unloaded: a tap of the last second is not lost)."""
        held, self._held = self._held, {}
        for item in held.values():
            item.stop()
            item.start()

    @callback
    def stop(self) -> None:
        for held in self._held.values():
            held.stop()
        self._held.clear()
