"""The conversation a person had with their own AI about a design or a drawn card (HA-321), kept beside it.

Each turn is the person's words, small pictures of their photos, the AI's short answer or why it brought nothing, and
the version of the screen it made. Every conversation is a file of its own, which only an administrator reads; nothing
else holds a word of it, so it is never part of a design that is shared, exported or published, and a release that knows
nothing of it reads every design as before. `of`: the designs and drafts it is about; a drawn card has a new draft id
after every change (draft.py), and the newest leads to the same conversation.
"""  # @req HA-321

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
import json
import logging
from pathlib import Path
import re
import secrets
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.json import json_bytes
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import photos
from .const import DOMAIN
from .designs import DESIGNS, MAX_PAGES
from .spec import HEADERS

_LOGGER = logging.getLogger(__name__)

TALKS: HassKey[Talks] = HassKey(f"{DOMAIN}_talks")
# One conversation at most. Over it the oldest versions go first, then the oldest turns: the words stay longest.
BYTES, TURNS = 4 * 1024 * 1024, 300
VERSION_BYTES = 500_000  # one version's pages
WISH_MOST, SAID_MOST = 4000, 600
ID = vol.Match(r"^[0-9a-f]{16}$")
DRAFT = vol.Match(r"^d[0-9a-f]{16}$")  # as Drafts._new makes
OF = vol.All(str, vol.Length(min=1, max=64))
DRAWN_FROM = re.compile(r'"made": ?\{[^{}]*?"draft": ?"(d[0-9a-f]{16})"')
type Turn = dict[str, Any]


def _size(value: Any) -> int:
    return len(json_bytes(value))


def told(turn: Turn) -> Turn:
    """A turn as the page lists it: of its version only its kind, a design's pages ("page") or a drawing ("drawn")."""
    version = turn.get("version")
    kind = None if version is None else "page" if "pages" in version else "drawn"
    return {k: v for k, v in turn.items() if k != "version"} | ({"kind": kind} if kind else {})


def trimmed(talk: dict[str, Any]) -> None:
    """Keep to TURNS and BYTES, in place; `dropped` counts the turns that went, `lost` marks one without its version."""
    turns: list[Turn] = talk["turns"]
    if (over := len(turns) - TURNS) > 0:
        del turns[:over]
        talk["dropped"] += over
    room = BYTES - sum(map(_size, turns))
    for turn in turns[:-1]:
        if room >= 0:
            return
        if (version := turn.pop("version", None)) is not None:
            turn["lost"] = True
            room += _size(version)
    while room < 0 and len(turns) > 1:
        room += _size(turns.pop(0))
        talk["dropped"] += 1


class Talks:
    """Every conversation's index in memory, each conversation itself in `.storage/lumilang.ai_talk.<id>`."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.ai_talks", private=True)
        self._index: dict[str, dict[str, Any]] = {}  # id: {of, at, drawn}
        self._lock = asyncio.Lock()

    async def async_load(self) -> None:
        self._index = (await self._store.async_load() or {}).get("talks", {})

    def _file(self, talk_id: str) -> Store[dict[str, Any]]:
        return Store(self.hass, 1, f"{DOMAIN}.ai_talk.{talk_id}", private=True)

    def _keep(self) -> None:
        self._store.async_delay_save(lambda: {"talks": self._index}, 1)

    def find(self, of: str) -> str | None:
        return next((k for k, v in self._index.items() if of in v["of"]), None)

    def drawn(self) -> set[str]:
        """The drawn screens a kept version has a page of: "Change with AI" goes on from their history."""
        return {d for v in self._index.values() for d in v["drawn"]}

    @callback
    def follow(self, before: str, after: str) -> None:
        """The draft `before` is `after` now: what was said about it is about that one."""
        if (talk_id := self.find(before)) is not None:
            self._index[talk_id]["of"].append(after)
            self._keep()

    async def _read(self, talk_id: str) -> dict[str, Any]:
        return await self._file(talk_id).async_load() or {"turns": [], "dropped": 0, "next": 1}

    async def _write(self, talk_id: str, talk: dict[str, Any]) -> None:
        trimmed(talk)
        await self._file(talk_id).async_save(talk)
        self._index[talk_id]["at"] = dt_util.utcnow().isoformat()
        self._keep()

    def _new(self, of: str | None) -> str:
        talk_id = secrets.token_hex(8)
        self._index[talk_id] = {"of": [of] if of else [], "at": dt_util.utcnow().isoformat(), "drawn": []}
        return talk_id

    async def _for(self, of: str) -> str | None:
        """The conversation about this. A drawing made before there were conversations has its requests in its own steps
        (draft.py): they begin one."""
        from .draft import DRAFTS

        if (talk_id := self.find(of)) is not None:
            return talk_id
        draft = await self.hass.data[DRAFTS].async_get(of)
        turns: list[Turn] = []
        for step in (draft or {}).get("steps", []):
            if "answer" not in step or not step["wish"]:  # the ready card it started from; words that were deleted
                continue
            if turns and turns[-1]["wish"] == step["wish"]:  # a device put in another's place by hand is no request
                turns.pop()
            turns.append({
                "id": secrets.token_hex(8), "state": "made", "wish": step["wish"], "version": {"step": step},
                "said": str(step["answer"].get("note") or "")[:SAID_MOST],
            })  # fmt: skip
        if not turns:
            return None
        for n, turn in enumerate(turns):
            turn["n"] = n + 1
        talk_id = self._new(of)
        await self._write(talk_id, {"turns": turns, "dropped": 0, "next": len(turns) + 1})
        return talk_id

    async def async_get(self, of: str | None = None, talk_id: str | None = None) -> dict[str, Any]:
        async with self._lock:
            talk_id = (await self._for(of) if of else None) or (talk_id if talk_id in self._index else None)
            if talk_id is None:
                return {"talk": None, "turns": [], "dropped": 0}
            talk = await self._read(talk_id)
            return {"talk": talk_id, "turns": [told(t) for t in talk["turns"]], "dropped": talk["dropped"]}

    async def async_ask(self, of: str | None, talk_id: str | None, turn: Turn) -> dict[str, str]:
        """A turn begins; what became of it follows with `async_change`. One that never hears back stays `asked`."""
        async with self._lock:
            found = (await self._for(of) if of else None) or (talk_id if talk_id in self._index else None)
            talk_id = found or self._new(of)
            talk = await self._read(talk_id)
            turn = {"id": secrets.token_hex(8), "at": dt_util.utcnow().isoformat(), "state": "asked", **turn}
            talk["turns"].append(turn)
            await self._write(talk_id, talk)
            return {"talk": talk_id, "turn": turn["id"]}

    async def async_change(self, talk_id: str, turn_id: str, change: Callable[[Turn, dict[str, Any]], None]) -> bool:
        """`change(turn, talk)` on a kept turn; False where the conversation was cleared meanwhile."""
        async with self._lock:
            if talk_id not in self._index:
                return False
            talk = await self._read(talk_id)
            if (turn := next((t for t in talk["turns"] if t["id"] == turn_id), None)) is None:
                return False
            change(turn, talk)
            await self._write(talk_id, talk)
            return True

    async def async_turn(self, talk_id: str, turn_id: str) -> Turn | None:
        async with self._lock:
            talk = await self._read(talk_id) if talk_id in self._index else {"turns": []}
            return next((t for t in talk["turns"] if t["id"] == turn_id), None)

    @callback
    def about(self, talk_id: str, draft_id: str | None, drawn: set[str]) -> None:
        """The conversation is about this draft too, and a version of it has pages these drawings made."""
        entry = self._index[talk_id]
        if draft_id and draft_id not in entry["of"]:
            entry["of"].append(draft_id)
        entry["drawn"] = sorted({*entry["drawn"], *drawn})
        self._keep()

    async def async_clear(self, talk_id: str) -> None:
        """The person deletes what was said. The empty conversation stays known, so that a drawn card's own steps do not
        begin it anew; they lose the words of the requests too (the drawings stay, for one step back)."""
        from .draft import DRAFTS

        async with self._lock:
            if (entry := self._index.get(talk_id)) is None:
                return
            await self.hass.data[DRAFTS].async_forget({*entry["of"], *entry["drawn"]})
            entry["drawn"] = []
            await self._file(talk_id).async_remove()
            self._keep()

    async def async_remove(self, talk_id: str) -> None:
        async with self._lock:
            if self._index.pop(talk_id, None) is not None:
                await self._file(talk_id).async_remove()
                await self._store.async_save({"talks": self._index})

    async def async_wipe(self) -> None:
        """LumiLang leaves Home Assistant: every conversation goes, also one the index does not name."""
        begin = f"{DOMAIN}.ai_talk."

        def kept() -> set[str]:
            folder = Path(self.hass.config.path(".storage"))
            return {f.name.removeprefix(begin) for f in folder.glob(f"{begin}*")}

        async with self._lock:
            talks = self._index.keys() | await self.hass.async_add_executor_job(kept)
            self._index = {}
            for store in (*map(self._file, talks), self._store):
                try:
                    await store.async_remove()
                except OSError as err:  # the others still go
                    _LOGGER.error("%s could not be deleted, please delete it yourself: %s", store.path, err)

    async def async_gone(self, design_id: str) -> None:
        """The person deleted a design: what was said about it goes with it, unless another kept one came from it."""
        if (talk_id := self.find(design_id)) is None:
            return
        self._index[talk_id]["of"].remove(design_id)
        if any(other in self.hass.data[DESIGNS] for other in self._index[talk_id]["of"]):
            self._keep()
        else:
            await self.async_remove(talk_id)

    async def async_tidy(self, drafts: set[str], old: str) -> None:
        """Once a day: a conversation about nothing that is left goes a week (`old`) after its last turn."""
        designs = self.hass.data[DESIGNS]
        for talk_id, entry in list(self._index.items()):
            if left := [of for of in entry["of"] if of in designs or of in drafts]:
                entry["of"] = left
            elif entry["at"] < old:
                await self.async_remove(talk_id)
        if self._index:
            self._keep()


async def async_wipe(hass: HomeAssistant) -> None:
    """LumiLang's last entry was removed: the conversations go, and the requests the drawings remember. An entry can be
    removed while LumiLang is not running (disabled, or its setup failed). An error is logged and stops nothing else."""
    from .draft import DRAFTS, Drafts

    for delete in (
        (hass.data.get(TALKS) or Talks(hass)).async_wipe,
        (hass.data.get(DRAFTS) or Drafts(hass)).async_forget,
    ):
        try:
            await delete()
        except Exception:
            _LOGGER.exception("The conversations with the AI were not all deleted")


# --- the commands -------------------------------------------------------------------------


async def async_setup(hass: HomeAssistant) -> None:
    hass.data[TALKS] = Talks(hass)
    await hass.data[TALKS].async_load()
    for command in (ws_get, ws_ask, ws_done, ws_open, ws_clear):
        websocket_api.async_register_command(hass, command)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/talk/get", vol.Optional("of"): OF, vol.Optional("talk"): ID}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_get(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The whole conversation about a design or a drawn screen, oldest turn first."""
    connection.send_result(msg["id"], await hass.data[TALKS].async_get(msg.get("of"), msg.get("talk")))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/talk/ask",
        vol.Optional("of"): OF,
        vol.Optional("talk"): ID,
        vol.Optional("wish", default=""): vol.All(str, lambda v: v[:WISH_MOST]),
        vol.Optional("ai"): vol.All(str, lambda v: v[:100]),
        vol.Optional("photos", default=list): photos.SMALL,
        vol.Optional("back"): vol.All(int, vol.Range(min=1)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_ask(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Keep that the person asked something, before it is sent; or that they went `back` to version n."""
    turn: Turn = {"wish": msg["wish"]} | {k: msg[k] for k in ("ai", "back") if msg.get(k)}
    if msg["photos"]:
        turn["photos"] = [base64.b64encode(p).decode() for p in msg["photos"]]
    if "back" in turn:
        turn["state"] = "back"
    connection.send_result(msg["id"], await hass.data[TALKS].async_ask(msg.get("of"), msg.get("talk"), turn))


def _pages(value: Any) -> list[dict[str, Any]]:
    pages = vol.All([dict], vol.Length(min=1, max=MAX_PAGES))(value)
    if _size(pages) > VERSION_BYTES:
        raise vol.Invalid("the version is too large to keep")
    return pages


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/talk/done",
        vol.Required("talk"): ID,
        vol.Required("turn"): ID,
        vol.Required("state"): vol.In(("made", "failed", "stopped")),
        vol.Optional("said"): vol.All(str, lambda v: v[:SAID_MOST]),
        vol.Optional("seen"): vol.Any(None, vol.All(str, lambda v: v[:SAID_MOST])),
        vol.Exclusive("pages", "version"): _pages,
        vol.Exclusive("draft", "version"): DRAFT,
        vol.Optional("header"): vol.Any(None, vol.In(HEADERS)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_done(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What became of a turn: what the AI said, or why there is nothing, and the version of the screen it made. `kept`
    is false where the conversation was cleared meanwhile."""
    from .draft import DRAFTS

    talks, version, drawn = hass.data[TALKS], None, set()
    if "pages" in msg:
        version = {"pages": msg["pages"]} | ({"header": msg["header"]} if msg.get("header") else {})
        drawn = set(DRAWN_FROM.findall(json.dumps(msg["pages"])))
    elif "draft" in msg and (draft := await hass.data[DRAFTS].async_get(msg["draft"])) is not None:
        version = {"step": draft["steps"][-1]}

    def change(turn: Turn, talk: dict[str, Any]) -> None:
        turn["state"] = msg["state"]
        turn.update({k: msg[k] for k in ("said", "seen", "draft") if msg.get(k)})
        if version:
            if "n" not in turn:
                turn["n"], talk["next"] = talk["next"], talk["next"] + 1
            turn["version"] = version

    if kept := await talks.async_change(msg["talk"], msg["turn"], change):
        talks.about(msg["talk"], msg.get("draft"), drawn)
    connection.send_result(msg["id"], {"kept": kept})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/talk/open",
        vol.Required("talk"): ID,
        vol.Required("turn"): ID,
        vol.Optional("draft"): DRAFT,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_open(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A version again: `pages` for the editor, with its `header`; a drawing also as the `draft` a card shows, which
    follows the one the card has now (`draft`), so no later version is lost. Null where it is no longer kept."""
    from .draft import DRAFTS, async_page

    talks, drafts = hass.data[TALKS], hass.data[DRAFTS]
    version = ((await talks.async_turn(msg["talk"], msg["turn"])) or {}).get("version")
    if version is None:
        connection.send_result(msg["id"], None)
        return
    if "pages" in version:
        connection.send_result(msg["id"], version)
        return
    step = version["step"]
    now = msg.get("draft") if await drafts.async_get(msg.get("draft", "")) else None
    draft_id = await drafts.async_put(now, step["wish"], step["answer"], spec=step.get("spec"), glass=step.get("glass"))
    talks.about(msg["talk"], draft_id, set())
    page = await async_page(hass, draft_id) or {}
    connection.send_result(msg["id"], {"draft": draft_id, "pages": [page["page"]] if "page" in page else None})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/talk/clear", vol.Required("talk"): ID})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_clear(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Delete the conversation; the design stays as it is."""
    await hass.data[TALKS].async_clear(msg["talk"])
    connection.send_result(msg["id"])
