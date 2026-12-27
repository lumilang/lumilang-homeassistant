"""A tap's wait for its entity: `<tile>.busy` is 1 while it waits, 2 when nothing answered, else 0.

A value a slider's release or a setpoint key sends waits too when it differs from the entity's (#126): a script error
or no answer shows failed, and the entity's real value is sent again, which the panel shows once its own settle time
has passed (display-fleet #1468)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
import logging
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Context, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

from .const import ANSWER_TIMEOUT, ANSWER_TIMEOUTS, BUSY_AFTER, FAILED_FOR

_LOGGER = logging.getLogger(__name__)

BUSY, FAILED = 1, 2
# The verbs that ask the entity to change whatever its state; a value (a release, a setpoint) waits only when it
# differs from the entity's (`asks_change`), since one that sets what the entity already is gets no answer.
WAITED = frozenset({"tap", "toggle", "unlock"})


def asks_change(value: Any, real: Any) -> bool:
    """A value emit asks for a change: a number other than the entity's (None: the entity has none to compare)."""
    if not isinstance(value, int | float) or isinstance(value, bool):
        return False
    if not isinstance(real, int | float) or isinstance(real, bool):
        return True
    return abs(float(value) - float(real)) > 1e-6


def key(tid: str) -> str:
    return f"{tid}.busy"


@dataclass
class _Wait:
    entity_id: str
    context_id: str
    shown: bool = False
    value: bool = False  # a value's wait: an attribute's change answers it (a brightness, a setpoint)
    stops: list[Callable[[], None]] = field(default_factory=list)


class Waits:
    """One wait per tile: from its tap's emit until the entity answers, the script errs, or the time runs out.

    `apply` takes a state patch; `real` the tile's keys as the entity has them, to put back what a tap
    flipped ahead of the answer."""

    def __init__(
        self,
        hass: HomeAssistant,
        apply: Callable[[dict[str, Any]], None],
        real: Callable[[str], dict[str, Any]],
    ) -> None:
        self._hass = hass
        self._apply = apply
        self._real = real
        self._waits: dict[str, _Wait] = {}
        self._failed: dict[str, Callable[[], None]] = {}

    def start(self, tid: str, entity_id: str, context: Context, value: bool = False) -> None:
        """`tid` asked `entity_id` for something under `context`; `value`: a value, answered by an attribute too."""
        shown = self._drop(tid)
        if reset := self._failed.pop(tid, None):
            reset()
            shown = True
            self._apply({key(tid): BUSY})
        wait = self._waits[tid] = _Wait(entity_id, context.id, shown, value)
        wait.stops.append(async_track_state_change_event(self._hass, [entity_id], partial(self._on_state, tid)))
        wait.stops.append(async_call_later(self._hass, BUSY_AFTER, partial(self._show, tid)))
        limit = ANSWER_TIMEOUTS.get(entity_id.split(".", 1)[0], ANSWER_TIMEOUT)
        wait.stops.append(async_call_later(self._hass, limit, partial(self._timeout, tid)))

    def pending(self, tid: str) -> bool:
        return tid in self._waits

    def settled(self, tid: str) -> None:
        """The tap's script ran to its end. HA skips an unavailable entity without a word, so nothing will answer."""
        if wait := self._waits.get(tid):
            state = self._hass.states.get(wait.entity_id)
            if state is None or state.state == STATE_UNAVAILABLE:
                self.fail(tid)
            # Else a device may still be on its way: its state, or the timeout, ends the wait.

    def fail(self, tid: str) -> None:
        """No answer, or the tap's script erred (after its entity answered: a script it ran was on): `tid` shows
        it failed for a moment, then what the entity really is."""
        if wait := self._waits.get(tid):
            _LOGGER.debug("%s: %s did not answer", tid, wait.entity_id)
        self._drop(tid)
        if reset := self._failed.pop(tid, None):
            reset()
        self._apply({**self._real(tid), key(tid): FAILED})
        self._failed[tid] = async_call_later(self._hass, FAILED_FOR, partial(self._reset, tid))

    def pause(self, context_id: str) -> Callable[[], None]:
        """The tap under this context waits for a person first (asking.py): its look goes, and calling the result starts
        its wait again."""
        for tid, wait in self._waits.items():
            if wait.context_id == context_id:
                if self._drop(tid):
                    self._apply({key(tid): 0})
                return partial(self.start, tid, wait.entity_id, Context(id=context_id), wait.value)
        return lambda: None

    def stop(self) -> None:
        for tid in list(self._waits):
            self._drop(tid)
        for stop in self._failed.values():
            stop()
        self._failed.clear()

    def _drop(self, tid: str) -> bool:
        """End `tid`'s wait without a word; whether its busy look was on."""
        if (wait := self._waits.pop(tid, None)) is None:
            return False
        for stop in wait.stops:
            stop()
        return wait.shown

    @callback
    def _show(self, tid: str, _now: Any = None) -> None:
        if (wait := self._waits.get(tid)) and not wait.shown:
            wait.shown = True
            self._apply({key(tid): BUSY})

    @callback
    def _timeout(self, tid: str, _now: Any) -> None:
        self.fail(tid)

    @callback
    def _reset(self, tid: str, _now: Any = None) -> None:
        self._failed.pop(tid, None)
        # The real value again: the one fail() sent may have reached a slider still settling after its release.
        self._apply({**self._real(tid), key(tid): 0})

    @callback
    def _on_state(self, tid: str, event: Event[EventStateChangedData]) -> None:
        """An answer is a change under the tap's context (or one it caused), or the state itself changing:
        an integration that reports from its device answers under a context of its own."""
        wait, new, old = self._waits.get(tid), event.data["new_state"], event.data["old_state"]
        if wait is None or new is None:
            return
        own = wait.context_id in (new.context.id, new.context.parent_id)
        changed = old is not None and (old.state != new.state or (wait.value and old.attributes != new.attributes))
        if (own or changed) and self._drop(tid):
            self._apply({key(tid): 0})
