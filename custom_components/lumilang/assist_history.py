"""What an assistant drew (HA-81): each render the cloud sent, kept in Home Assistant's own storage.

An entry is the document, its renderings, the board, the findings and their error and warning counts. At most
MAX_ENTRIES and MAX_BYTES; the oldest go first, counted in `dropped` (the page says so) and remembered by hash, so a
catch-up does not pull a dropped or deleted version back. Nothing leaves Home Assistant from here.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
import hashlib
import json
from typing import Any
import uuid

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN
from .display import drawn_name

HISTORY: HassKey[AssistHistory] = HassKey(f"{DOMAIN}_assist_history")
MAX_ENTRIES = 200  # a version without a picture is a few KB; the pictures are what MAX_BYTES bounds
MAX_BYTES = 8 * 1024 * 1024
MAX_GONE = 2000  # hashes of dropped and deleted versions remembered, so a catch-up skips them


def listed(entry: dict[str, Any]) -> dict[str, Any]:
    """An entry without its bulk (document, state, pictures): what the sidebar lists."""
    bulk = ("document", "state", "renderings")
    # The glass it was drawn on, density included, so the page draws it the same (an older render named the size alone).
    board = {"board": drawn_name(entry["board"])} if "board" in entry else {}
    return {k: v for k, v in entry.items() if k not in bulk} | {"pictures": len(entry["renderings"])} | board


def digest(document: Any) -> str:
    return hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()


def counts(findings: list[dict[str, Any]]) -> tuple[int, int]:
    """(errors, warnings) of a findings list."""
    return (
        sum(f.get("severity") == "error" for f in findings),
        sum(f.get("severity") == "warning" for f in findings),
    )


class AssistHistory:
    """The entries, newest last, in `.storage`."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.assist_history")
        self.entries: list[dict[str, Any]] = []
        self.dropped = 0  # entries the caps pushed out, since the history began
        self._gone: list[str] = []  # their hashes and those of deleted entries, newest last
        # [entry id, link, pad version, board, time] in the entries' order; those of dropped and deleted entries stay
        self._trail: list[list[Any]] = []
        self._listeners: list[Callable[[], None]] = []

    @callback
    def async_listen(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call `listener` after each change of the entries (an add, a delete); the remover."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def _changed(self) -> None:
        for listener in list(self._listeners):
            listener()

    def announce(self) -> None:
        """Tell the open pages again: what waits from the studio stands in the same list (studio.py, HA-100)."""
        self._changed()

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.entries, self.dropped, self._gone = data.get("entries", []), data.get("dropped", 0), data.get("gone", [])
        self._trail = data.get("trail") or [self._mark(e) for e in self.entries]

    async def _save(self) -> None:
        await self._store.async_save(
            {"entries": self.entries, "dropped": self.dropped, "gone": self._gone, "trail": self._trail}
        )

    @staticmethod
    def _mark(entry: dict[str, Any]) -> list[Any]:
        board = entry.get("board")
        return [entry["id"], entry["link"], entry.get("pad_version"), board and drawn_name(board), entry["time"]]

    def _forget(self, entry: dict[str, Any]) -> None:
        self._gone += [h for h in (entry["version"], entry.get("pad_version")) if h]
        del self._gone[:-MAX_GONE]

    async def async_add(
        self,
        link: str,
        document: Any,
        renderings: list[dict[str, str]],
        findings: list[dict[str, str]],
        base_version: str | None,
        board: str | None = None,
        state: dict[str, Any] | None = None,
        touch_errors: int | None = None,
        pad_version: str | None = None,
        caught_up: bool = False,
        again: bool = False,
        theme: dict[str, Any] | None = None,
        when: str | None = None,
        edited: bool = False,
        source: dict[str, Any] | None = None,
        screen: dict[str, Any] | None = None,
        read: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Keep one version; the entry, dropping the oldest while over the caps (counted). The same document sent again
        for the link's newest entry, or a pad version the link has already, is no new version: its pictures fill that
        entry if it had none, else it stands (a picture for another board is an entry of its own). A pad version drawn
        already that comes back after another one is a return to that state, an entry of its own (`again`: known to be).
        `when`: the time the version was made (a caught-up one is placed among the others by it); default now."""
        same = self._newest(link, digest(document)) or (None if again else self._pad(link, pad_version, when))
        ref = lambda s: s and (s["kind"], s["id"])  # noqa: E731
        if same is not None and screen and same.get("screen") and ref(same["screen"]) != ref(screen):
            same = None  # the same drawing, made for another screen of the home
        if same is not None and (
            not renderings or not same["renderings"] or drawn_name(same["board"]) == drawn_name(board)
        ):
            if screen and not same.get("screen"):
                same["screen"] = screen
                same.pop("read", None)
            if renderings and not same["renderings"]:
                same.update(renderings=renderings, board=board, state=state, touch_errors=touch_errors, theme=theme)
                same["pad_version"] = same.get("pad_version") or pad_version
                self._trail = [self._mark(same) if mark[0] == same["id"] else mark for mark in self._trail]
                await self._save()
                self._changed()
            return same
        if source is None and screen:  # an assistant's edit of a copy stays that copy: the credit goes with the screen
            ref = (screen["kind"], screen["id"])
            source = next(
                (
                    e["source"]
                    for e in reversed(self.entries)
                    if e.get("source") and (s := e.get("screen")) and (s["kind"], s["id"]) == ref
                ),
                None,
            )
        errors, warnings = counts(findings)
        made = dt_util.parse_datetime(when) if when else None
        entry = {
            "id": uuid.uuid4().hex,
            "time": (made or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds"),
            "link": link[:8],
            "version": digest(document),
            "base_version": base_version,
            "board": board,
            "state": state,
            "touch_errors": touch_errors,
            "pad_version": pad_version,  # the cloud's name for the pad version this came from
            "caught_up": caught_up,  # pulled after a missed push, not pushed: no picture yet, Try it draws it here
            "theme": theme,  # the theme message the cloud drew in (the home's look): Try it and Preview wear it
            "edited": edited,  # saved from the editor here (base_version: the version it was edited from)
            "source": source,  # {item, version} of a store version this came from (reuse), else None
            **({"screen": screen} if screen else {}),  # the screen of this home this is an edit of (screen_read)
            # of no known screen: those its connection had read by then, which the person is offered first (`assign`)
            **({"read": [dict(r) for r in read]} if read else {}),
            "document": document,
            "renderings": renderings,
            "findings": findings,
            "errors": errors,
            "warnings": warnings,
        }
        at = len(self.entries)
        while made and at and self.entries[at - 1]["time"] > entry["time"]:
            at -= 1  # a caught-up version goes where it was made, not after what came later
        self.entries.insert(at, entry)
        at = len(self._trail)
        while made and at and self._trail[at - 1][4] > entry["time"]:
            at -= 1
        self._trail.insert(at, self._mark(entry))
        del self._trail[:-MAX_GONE]
        while len(self.entries) > MAX_ENTRIES or (len(self.entries) > 1 and self._bytes() > MAX_BYTES):
            self._forget(self.entries.pop(0))
            self.dropped += 1
        await self._save()
        self._changed()
        return entry

    def _newest(self, link: str, version: str) -> dict[str, Any] | None:
        """The link's newest entry when it holds this document and no other version came after it (a deleted one did
        come), else None."""
        mine = next((e for e in reversed(self.entries) if e["link"] == link[:8]), None)
        last = next((sha for _, of, sha, *_ in reversed(self._trail) if of == link[:8]), None)
        return mine if mine and mine["version"] == version and mine.get("pad_version") == last else None

    def _pad(self, link: str, pad_version: str | None, when: str | None) -> dict[str, Any] | None:
        """The link's entry from this pad version when that is the pad's newest here (a catch-up pulled it before its
        push came), or whenever the push says it was made earlier (`when`), else None: a return to that state."""
        if not pad_version:
            return None
        found: list[str] = []
        for entry_id, of, sha, *_ in self._trail:  # deleted ones count: what comes after one is no longer the newest
            if of == link[:8] and sha == pad_version:
                found.append(entry_id)
            elif of == link[:8] and sha and not when:
                found = []
        return next((e for e in self.entries if e["id"] in found), None)

    def lacks(self, link: str, versions: list[tuple[int, str]], seen: int, owed: list[int]) -> dict[int, bool]:
        """Which of a pad's versions (number, hash; oldest first) the history lacks: {number: whether an earlier
        version held the same files}. Such a return is matched by its place among the entries the link had, dropped and
        deleted ones too, and only when its number is above `seen`; one in `owed` could not be pulled before."""
        mine = [(sha, board) for _, of, sha, board, _ in self._trail if of == link[:8]]
        out: dict[int, bool] = {}
        before: set[str] = set()
        at = 0  # the entries before this one are matched
        for seq, sha in versions:
            again = sha in before
            before.add(sha)
            if again and seq in owed:
                out[seq] = True
            elif (found := next((i for i in range(at, len(mine)) if mine[i][0] == sha), None)) is not None:
                at, boards = found, set()
                # one version drawn on several boards; on the same board again it is a later version
                while at < len(mine) and mine[at][0] == sha and mine[at][1] not in boards:
                    boards.add(mine[at][1])
                    at += 1
            elif (again and seq > seen) or not self.has(sha):
                out[seq] = again
        return out

    def has(self, version: str) -> bool:
        """Whether an entry holds this document (HA's hash) or came from this pad version, or one did that was
        dropped or deleted."""
        return version in self._gone or any(version in (e["version"], e.get("pad_version")) for e in self.entries)

    async def async_known(self, version: str) -> None:
        """Remember a pad version whose document an entry already holds, so a catch-up does not pull it again."""
        if not self.has(version):
            self._gone = [*self._gone, version][-MAX_GONE:]
            await self._save()

    def get(self, entry_id: str) -> dict[str, Any] | None:
        return next((e for e in self.entries if e["id"] == entry_id), None)

    async def async_save_request(self, entry: dict[str, Any], name: str | None) -> None:
        """`entry` waits for a person to save it (HA-149): the newest request of its connection is the only one. Nothing
        is written here; only `claim/apply`, an administrator's own call, writes a screen."""
        for other in self.entries:
            if other["link"] == entry["link"]:
                other.pop("save_request", None)
        entry["save_request"] = {"name": name, "at": datetime.now(UTC).isoformat(timespec="seconds")}
        await self._save()
        self._changed()

    async def async_assign(self, entry: dict[str, Any], screen: dict[str, Any], found: list[dict[str, Any]]) -> None:
        """The person said which screen this version is of."""
        errors, warnings = counts(found)
        entry.update(screen=screen, findings=found, errors=errors, warnings=warnings)
        entry.pop("read", None)
        await self._save()
        self._changed()

    async def async_save_answered(self, entry_id: str) -> None:
        """The person saved the version, or said no."""
        if (entry := self.get(entry_id)) is not None and entry.pop("save_request", None) is not None:
            await self._save()
            self._changed()

    async def async_delete(self, entry_id: str) -> bool:
        found = self.get(entry_id)
        if found is None:
            return False
        self.entries = [e for e in self.entries if e["id"] != entry_id]
        self._forget(found)
        await self._save()
        self._changed()
        return True

    def _bytes(self) -> int:
        return len(json.dumps(self.entries))
