"""Origin and stamp: one rule for every key more than one party writes (display-fleet PRO-7, research/state-sync.md).

A change of a shared key carries who made it (`o`) and a Lamport counter (`n`, uint16, compared modulo 2^16). A receiver
keeps the newest stamp per key and drops a message that is not newer; applying a remote change sends nothing; a party
ignores its own stamp coming back. @req PRO-7
"""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any, Final

STATE_STAMP_CAP: Final = "state_stamp"  # up/announce caps: the panel keeps the stamp rule
MOD: Final = 1 << 16
HALF: Final = MOD // 2
PANEL, HA, EDITOR, MCP = "p", "h", "e", "m"
RANK: Final = {EDITOR: 3, PANEL: 2, MCP: 1, HA: 0}  # a gesture beats an automation; the last tie-break
WIRE_O, WIRE_N, WIRE_T, WIRE_S = "~o", "~n", "~t", "~s"  # reserved keys of a dn/ payload; `~` is no state key
WIRE_R: Final = "~r"  # a patch's revision, opening it and the state after it: a panel that took it skips that state
CLOCK_HEADROOM: Final = 64  # a restart resumes this far past the clock it last stored
NEW_DOCUMENT: Final = 255  # a document shown jumps the clock this far: its first stamp beats a gesture still in flight


def after(a: int, b: int) -> bool:
    """`a` is later than `b` on the wrapping counter."""
    return 0 < (a - b) % MOD < HALF


@dataclass(frozen=True)
class Stamp:
    o: str
    n: int
    t: int | None = None  # ms of the gesture, for a party that has a clock

    def beats(self, old: Stamp | None) -> bool:
        """Newer than `old`; a true tie (same counter, other origin) goes to the later gesture, then the fixed order."""
        if old is None:
            return True
        if self.n != old.n:
            return after(self.n, old.n)
        if self.o == old.o:
            return False
        if (self.t is None) != (old.t is None):
            return self.t is not None
        if self.t is not None and old.t is not None and self.t != old.t:
            return self.t > old.t
        return RANK.get(self.o, -1) > RANK.get(old.o, -1)

    def compact(self) -> str:
        """The stamp as a retained state names it per key: origin and counter, `h41`."""
        return f"{self.o}{self.n}"

    def wire(self) -> dict[str, Any]:
        out: dict[str, Any] = {WIRE_O: self.o, WIRE_N: self.n}
        if self.t is not None:
            out[WIRE_T] = self.t
        return out


def read(msg: Any, o: str = "o", n: str = "n", t: str = "t") -> Stamp | None:
    """The stamp of an emit (`o`, `n`, `t`) or, with the `~` names, of a dn/ payload; None when it has none."""
    if not isinstance(msg, dict):
        return None
    origin, count = msg.get(o), msg.get(n)
    if not (isinstance(origin, str) and len(origin) == 1) or isinstance(count, bool) or not isinstance(count, int):
        return None
    when = msg.get(t)
    return Stamp(origin, count % MOD, when if isinstance(when, int) and not isinstance(when, bool) else None)


def parse_compact(text: Any) -> Stamp | None:
    if not isinstance(text, str) or len(text) < 2 or not text[1:].isdigit():
        return None
    return Stamp(text[0], int(text[1:]) % MOD)


def read_dn(payload: dict[str, Any]) -> tuple[dict[str, Any], Stamp | None]:
    """A dn/ payload without its reserved keys, and its stamp."""
    data = {k: v for k, v in payload.items() if k not in (WIRE_O, WIRE_N, WIRE_T, WIRE_S, WIRE_R)}
    return data, read(payload, WIRE_O, WIRE_N, WIRE_T)


class Clock:
    """A party's Lamport clock: `tick` when it sends, `see` when it applies."""

    def __init__(self, origin: str, n: int = 0, wall: bool = True) -> None:
        self.origin, self.n, self._wall = origin, n % MOD, wall

    def tick(self) -> Stamp:
        self.n = (self.n + 1) % MOD
        return Stamp(self.origin, self.n, int(time.time() * 1000) if self._wall else None)

    def see(self, stamp: Stamp | None) -> None:
        """Applying a stamped message: the clock passes it."""
        if stamp is not None:
            self.n = ((stamp.n if after(stamp.n, self.n) else self.n) + 1) % MOD

    def jump(self, by: int) -> None:
        """A new epoch: past anything a gesture still in flight can have counted."""
        self.n = (self.n + by) % MOD

    def resume(self, stored: int) -> None:
        """After a restart: past the clock last stored, with headroom for the sends that never got stored."""
        self.n = (stored + CLOCK_HEADROOM) % MOD


class Table:
    """The newest stamp applied per shared key. `me` is the origin whose own stamps coming back are ignored."""

    def __init__(self, me: str) -> None:
        self.me = me
        self.seen: dict[str, Stamp] = {}

    def admit(self, key: str, stamp: Stamp | None) -> bool:
        """Apply a remote change of `key`? An unstamped one is the unstamped world's, and is applied."""
        if stamp is None:
            return True
        if stamp.o == self.me:
            return False
        if not stamp.beats(self.seen.get(key)):
            return False
        self.seen[key] = stamp
        return True

    def note(self, key: str, stamp: Stamp) -> None:
        """This party's own change of `key`."""
        self.seen[key] = stamp

    def clear(self) -> None:
        self.seen.clear()
