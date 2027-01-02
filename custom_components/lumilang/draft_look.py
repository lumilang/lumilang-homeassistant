"""The AI looks at its own picture (HA-257): after a screen is drawn for a panel's glass, the editor draws it, the
person's AI is asked once or twice whether it is good or what to change, and each valid change replaces the screen.

Nothing is sent before the person asks, and a picture only on their say-so, each time. The picture is a rendering of
a screen that holds no camera (a drawing with one is never looked at) and no device the person does not share with the
AI; it is bytes in memory and a private temporary file for one call, never stored. What the AI answers is not trusted:
a patch reaches `/root`, `/title` and `/note` only, goes through the same `build` as a drawing, and a refused one is
dropped.
"""  # @req HA-257

from __future__ import annotations

import asyncio
import base64
import contextlib
import copy
from dataclasses import dataclass, field
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import tempfile
import time
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import messages
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

ROUNDS = 2
DRAW_S, PNG_S, CALL_S, TOTAL_S = 120, 8, 25, 45  # a draw longer than DRAW_S is not looked at again; waits and calls
PAGES_MOST, NAME_PX, PAGE_S = 4, 28, 2  # pages in one picture, px for the name above each, seconds more to draw each
PAGE = re.compile(r"\{\s*([A-Za-z_][\w.]*)\s*!=\s*(\d+)\s*\}")  # what hides a page: `{page != 1}`
PNG_MOST, STRIP_PX, OPS_MOST, WHY_MOST, FINDINGS_MOST = 400_000, 40, 24, 120, 12
CODE = "ABCDEFGHJKLMNPQRSTUVWXYZ"
PATHS = re.compile(r"/(root(/[^/]*)*|title|note)")
STALE_S = 600
FILE_PREFIX = "lumilang-look-"
RUN = secrets.token_hex(4)  # this run of Home Assistant, in the name of every file it writes
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
BLIND_AFTER = 2  # one misread code is a slip, two in a row say the assistant does not see the picture


def same_code(said: Any, code: str) -> bool:
    """The letters read off the strip, as the AI writes them: spaces, case and marks between them do not matter."""
    return isinstance(said, str) and re.sub(r"[^A-Z]", "", said.upper()) == code


@dataclass
class Pending:
    """A picture the server asked an editor for: whose it is, which round, and the code the picture must carry."""

    connection: int
    user: str | None
    draft: str
    round: int
    code: str
    future: asyncio.Future[tuple[bytes, list[dict[str, Any]]]]


@dataclass
class Looks:
    pending: dict[str, Pending] = field(default_factory=dict)  # by draft id: one asked at a time
    files: dict[str, Path] = field(default_factory=dict)  # a picture's media id -> its private file
    blind: set[str] = field(default_factory=set)  # agents that twice in a row did not read the code of the picture
    misses: dict[str, int] = field(default_factory=dict)  # misread codes in a row, by agent


LOOKS: HassKey[Looks] = HassKey(f"{DOMAIN}_looks")


def looks(hass: HomeAssistant) -> Looks:
    return hass.data.setdefault(LOOKS, Looks())


def _own(hass: HomeAssistant) -> str:
    """How the files of this Home Assistant begin; another one on the same computer has another configuration folder."""
    return f"{FILE_PREFIX}{hashlib.sha256(hass.config.config_dir.encode()).hexdigest()[:12]}-"


def _remove_stale(own: str) -> None:
    """A picture left by a run that was stopped: this Home Assistant's own at once, as no call of that run is left; one
    of another or of an earlier release when it is older than a call can take."""
    for old in Path(tempfile.gettempdir()).glob(f"{FILE_PREFIX}*"):
        with contextlib.suppress(OSError):
            if old.name.startswith(own):
                if not old.name.startswith(f"{own}{RUN}-"):
                    old.unlink()
            elif time.time() - old.stat().st_mtime > STALE_S:
                old.unlink()


@callback
def async_setup(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_look)
    looks(hass)
    hass.async_add_executor_job(_remove_stale, _own(hass))


def _set_by_a_key(root: Any) -> set[str]:
    """The state a press changes on the panel itself."""
    from .draft import _pressed

    does = [act for node in _pressed(root) for act in node["on"].values() if isinstance(act, dict)]
    return {key for act in does if isinstance(act.get("set"), dict) for key in act["set"]}


def pages_of(answer: dict[str, Any]) -> dict[str, Any] | None:
    """The pages of a drawing: parts beside each other that one number of its own state shows one at a time, and a press
    changes (a symbol for each state of a door is no page). The key, the numbers in the order they are drawn (the one it
    opens on first) and how many there are; None for one page."""
    state = answer.get("state") if isinstance(answer.get("state"), dict) else {}
    chosen = _set_by_a_key(answer.get("root")) & set(state) - set(answer.get("inputs") or {})
    level = [answer.get("root")]
    while level:  # the outermost first: a page may hold views of its own
        for node in level:
            of: dict[str, set[int]] = {}
            for kid in node.get("children") or [] if isinstance(node, dict) else []:
                hidden = kid.get("hidden") if isinstance(kid, dict) else None
                if (m := PAGE.fullmatch(hidden) if isinstance(hidden, str) else None) and m[1] in chosen:
                    of.setdefault(m[1], set()).add(int(m[2]))
            for key, numbers in of.items():
                if len(numbers) > 1:
                    opens = state[key]
                    order = sorted(numbers, key=lambda n: (n != opens, n))
                    return {"key": key, "values": order[:PAGES_MOST], "total": len(order)}
        level = [k for n in level if isinstance(n, dict) and isinstance(n.get("children"), list) for k in n["children"]]
    return None


def picture_size(glass: dict[str, Any], pages: int = 1) -> tuple[int, int]:
    """What the editor draws, and a strip under it with the code: the whole glass at twice its size, or every page at
    its real size, two beside each other with a name above each, which is about as large."""
    if pages == 1:
        return 2 * glass["w"], 2 * glass["h"] + STRIP_PX
    return 2 * glass["w"], (pages + 1) // 2 * (glass["h"] + NAME_PX) + STRIP_PX


def png_checked(data: bytes, glass: dict[str, Any], pages: int = 1) -> bool:
    """A PNG of the size asked for and no larger than the limit; nothing else is read from it."""
    if not (isinstance(data, bytes) and 33 <= len(data) <= PNG_MOST and data.startswith(PNG_SIGNATURE)):
        return False
    return data[12:16] == b"IHDR" and (
        int.from_bytes(data[16:20], "big"),
        int.from_bytes(data[20:24], "big"),
    ) == picture_size(glass, pages)


def can_see(hass: HomeAssistant, agent: str) -> bool:
    """Whether the AI Task entity takes attachments. It proves nothing of the model: the code does that."""
    try:
        from homeassistant.components.ai_task import DATA_COMPONENT, AITaskEntityFeature
    except ImportError:
        return False
    component = hass.data.get(DATA_COMPONENT)
    entity = next((e for e in getattr(component, "entities", ()) if e.entity_id == agent), None)
    return entity is not None and AITaskEntityFeature.SUPPORT_ATTACHMENTS in (entity.supported_features or 0)


# --- the picture from the editor ---------------------------------------------------------


async def _picture(
    hass: HomeAssistant,
    said: Any,
    who: tuple[int, str | None],
    draft: str,
    n: int,
    code: str,
    pages: dict[str, Any] | None,
) -> tuple[bytes, list[dict[str, Any]]] | None:
    """Ask the editor that asked for the drawing for its picture; None where it does not answer or answers wrong."""
    state = looks(hass)
    future: asyncio.Future[tuple[bytes, list[dict[str, Any]]]] = asyncio.get_running_loop().create_future()
    state.pending[draft] = Pending(*who, draft, n, code, future)
    look = {"draft": draft, "round": n, "code": code, "of": ROUNDS}
    said({"step": "looking", "look": look | ({"pages": pages} if pages else {})})
    try:
        async with asyncio.timeout(PNG_S + PAGE_S * (len(pages["values"]) - 1 if pages else 0)):
            return await future
    except TimeoutError:
        return None
    finally:
        state.pending.pop(draft, None)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/draft/look",
        vol.Required("draft"): vol.Match(r"^d[0-9a-f]{16}$"),
        vol.Required("round"): vol.All(int, vol.Range(min=1, max=ROUNDS)),
        vol.Required("png"): vol.All(str, vol.Length(max=PNG_MOST * 4 // 3 + 8)),
        vol.Optional("findings", default=list): vol.All(
            [
                {
                    vol.Required("say"): vol.All(str, vol.Length(max=300)),
                    vol.Optional("texts", default=list): vol.All(
                        [vol.All(str, vol.Length(max=400))], vol.Length(max=2)
                    ),
                }
            ],
            vol.Length(max=FINDINGS_MOST),
        ),
    }
)
@websocket_api.require_admin
@callback
def ws_look(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The picture of a drawing the server asked for, from the connection that asked for it, once."""
    asked = looks(hass).pending.get(msg["draft"])
    user = connection.user.id if connection.user else None
    if (
        asked is None
        or asked.future.done()
        or asked.round != msg["round"]
        or asked.user != user
        or asked.connection != id(connection)
    ):
        messages.send_error(connection, msg["id"], "not_asked", "look_not_asked")
        return
    try:
        data = base64.b64decode(msg["png"], validate=True)
    except ValueError:
        messages.send_error(connection, msg["id"], "invalid_format", "look_bad_picture")
        return
    asked.future.set_result((data, msg["findings"]))
    connection.send_result(msg["id"])


# --- what the AI is asked and what it may change ------------------------------------------


def apply_patch(answer: dict[str, Any], ops: Any) -> dict[str, Any]:
    """`answer` with RFC 6902 `replace`, `add` and `remove` applied to a copy. Only the drawing, title and note may
    change: no input, control or state, so no entity or action is added. ValueError where an operation is not that."""
    if not isinstance(ops, list) or not 1 <= len(ops) <= OPS_MOST:
        raise ValueError(f"a patch is 1 to {OPS_MOST} operations")
    out = copy.deepcopy(answer)
    for op in ops:
        if not isinstance(op, dict) or op.get("op") not in ("replace", "add", "remove"):
            raise ValueError("an operation is replace, add or remove")
        path = op.get("path")
        if not isinstance(path, str) or not PATHS.fullmatch(path):
            raise ValueError(f"{str(path)[:60]} is not under /root, /title or /note")
        parts = [p.replace("~1", "/").replace("~0", "~") for p in path.split("/")[1:]]
        if op["op"] != "remove" and "value" not in op:
            raise ValueError("replace and add need a value")
        try:
            node: Any = out
            for part in parts[:-1]:
                node = node[int(part)] if isinstance(node, list) else node[part]
            last = parts[-1]
            if isinstance(node, list):
                at = len(node) if last == "-" else int(last)
                if op["op"] == "add":
                    node.insert(at, op["value"])
                elif op["op"] == "replace":
                    node[at] = op["value"]
                else:
                    del node[at]
            elif isinstance(node, dict):
                if op["op"] == "remove":
                    del node[last]
                else:
                    node[last] = op["value"]
            else:
                raise ValueError("the path leads into a value that is not an object or a list")
        except (KeyError, IndexError, TypeError) as err:
            raise ValueError(f"{path[:60]} is not in the screen") from err
    return out


def pairs(answer: dict[str, Any]) -> set[tuple[str, str]]:
    """Each pressed node's control and its words: what the person reads before they press."""
    from .draft import _pressed, _words

    out = set()
    for node in _pressed(answer.get("root")):
        tap = (node.get("on") or {}).get("tap")
        emit = tap.get("emit") if isinstance(tap, dict) else None
        if isinstance(emit, str):
            out.add((emit, " ".join(_words(node, ("text",)))[:60]))
    return out


def press_count(answer: dict[str, Any]) -> int:
    """How many nodes press something: a look may give a key other words or another control, never add a key (a second
    key for an action already on the screen could say something else than it does).  @req HA-257"""
    from .draft import _pressed

    return len(list(_pressed(answer.get("root"))))


def changed_keys(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """The words of the pressed things a patch gave another control or other words, for the person to see."""
    return sorted({words or emit for emit, words in pairs(after) - pairs(before)})[:4]


def _guide_text() -> str:
    return Path(__file__).with_name("draft_look_guide.md").read_text("utf-8")


ONE_PAGE = "The picture is that screen as the panel shows it, at twice its size."
# The website's AI is asked the same; not whether each page has a key to the others: a look may add none.
EVERY_PAGE = (
    "The picture shows every page of the screen, each under its number, at its real size. Judge each page: can "
    "everything be read and pressed, is it empty or crowded. A fault on one page is changed on that page only."
)


def guide(text: str, glass: dict[str, Any], language: str, pages: dict[str, Any] | None = None) -> str:
    from .draft import _glass_text

    shows = EVERY_PAGE if pages else ONE_PAGE
    if pages and pages["total"] > len(pages["values"]):
        shows = shows.replace("every page", f"{len(pages['values'])} of the {pages['total']} pages", 1)
    return text.replace("PICTURE", shows).replace("GLASS", _glass_text(glass, language))


def prompt(
    text: str,
    glass: dict[str, Any],
    language: str,
    answer: dict[str, Any],
    findings: list[str],
    wish: str,
    pages: dict[str, Any] | None = None,
) -> str:
    from .draft import _data

    shown = {k: v for k, v in answer.items() if k in ("title", "note", "root", "inputs", "controls", "state")}
    return "\n\n".join(
        [
            guide(text, glass, language, pages),
            _data("screen", shown),
            _data("findings", findings),
            f"The person's wish: {json.dumps(wish, ensure_ascii=False)}",
        ]
    )


class Picture:
    """The picture for one call: a private file, and the media id the AI Task is handed it by; removed with `with`."""

    def __init__(self, hass: HomeAssistant, data: bytes, kind: str = "png") -> None:
        self.hass, self.data, self.kind = hass, data, kind
        self.id = secrets.token_urlsafe(24)
        self.path: Path | None = None

    async def __aenter__(self) -> dict[str, str]:
        def write() -> Path:
            fd, name = tempfile.mkstemp(prefix=f"{_own(self.hass)}{RUN}-", suffix=f".{self.kind}")  # mode 600
            with os.fdopen(fd, "wb") as out:
                out.write(self.data)
            return Path(name)

        self.path = await self.hass.async_add_executor_job(write)
        looks(self.hass).files[self.id] = self.path
        return {"media_content_id": f"media-source://{DOMAIN}/{self.id}", "media_content_type": f"image/{self.kind}"}

    async def __aexit__(self, *_exc: object) -> None:
        looks(self.hass).files.pop(self.id, None)
        if self.path:
            with contextlib.suppress(OSError):
                await self.hass.async_add_executor_job(self.path.unlink)


# --- the step -----------------------------------------------------------------------------


async def async_look(
    hass: HomeAssistant,
    *,
    msg: dict[str, Any],
    agent: str,
    context: Any,
    said: Any,
    who: tuple[int, str | None],
    draft_id: str,
    answer: dict[str, Any],
    allowed: set[str],
    glass: dict[str, Any],
) -> None:
    """Up to ROUNDS times: the picture of the shown screen, the AI's answer, and a valid change replaces the screen.
    The last valid screen always stands: nothing here raises to the person, and a failure ends the looking."""
    from . import draft as d

    drafts = hass.data[d.DRAFTS]
    state = looks(hass)
    wish, language = msg["wish"], msg["language"]
    text = await hass.async_add_executor_job(_guide_text)
    shown, now, why, keys, rounds, ended = answer, draft_id, "", [], 0, None
    refused, settled = False, False  # the last change was refused; the AI found nothing to change
    first, known, presses = (
        d.acts(answer),
        d._entities(answer),
        press_count(answer),
    )  # what the first drawing acts on and names: no change adds to it
    began = time.monotonic()

    def over_of(screen: dict[str, Any]) -> int:
        try:
            return d.spec_overflow(d.build(hass, screen, allowed, glass=glass), glass)
        except (d.Faults, LookupError, TypeError):
            return 0

    try:
        async with asyncio.timeout(TOTAL_S + (PNG_S + PAGE_S * (PAGES_MOST - 1)) * ROUNDS):
            for n in range(1, ROUNDS + 1):
                if time.monotonic() - began > TOTAL_S:
                    ended = "slow"
                    break
                code = "".join(secrets.choice(CODE) for _ in range(4))
                pages = pages_of(shown)
                got = await _picture(hass, said, who, now, n, code, pages)
                if got is None:
                    ended = "picture"
                    break
                if pages and not png_checked(got[0], glass, len(pages["values"])):
                    pages = None  # an editor left open since before an update draws the first page alone
                if not pages and not png_checked(got[0], glass):
                    ended = "picture_bad"
                    break
                rounds = n
                over = over_of(shown)  # a page that scrolls is told so, whatever the browser's own findings say
                findings = d.told(got[1], shown) + ([d.fit_fault(over, glass)] if over else [])
                async with Picture(hass, got[0]) as attachment:
                    reply = await d._ask(
                        hass,
                        agent,
                        prompt(text, glass, language, shown, findings, wish, pages),
                        context,
                        attachments=[attachment],
                        limit=CALL_S,
                        wants=("code", "cannot", "good", "patch"),
                    )
                if "code" not in reply or not same_code(reply["code"], code):
                    # It did not read the picture: one slip is not a verdict, two in a row mark it blind.
                    state.misses[agent] = state.misses.get(agent, 0) + 1
                    if state.misses[agent] >= BLIND_AFTER:
                        state.blind.add(agent)
                    ended = "cannot" if "cannot" in reply else "no_code" if "code" not in reply else "wrong_code"
                    break
                state.misses[agent] = 0
                if reply.get("good") is True or "patch" not in reply:
                    settled = True  # it looked and found nothing to change
                    break
                try:
                    patched = apply_patch(shown, reply["patch"])
                    await d._async_symbols(hass, patched, allowed)
                    spec = d.build(hass, patched, allowed, glass=glass)
                    if d._entities(patched) - known or d.acts(patched) - first:
                        raise ValueError("it adds a device or a control the first drawing did not have")
                    if press_count(patched) > presses:
                        raise ValueError("it adds a key, which could say something other than it does")
                    if (after := d.spec_overflow(spec, glass)) > over:
                        raise ValueError(f"{after - over} px taller than before")
                except (ValueError, LookupError, d.Faults) as err:
                    _LOGGER.debug("a change of a drawn screen was dropped: %s", err)
                    refused = True
                    continue  # the screen stays as it was; nothing of why is told back to the AI
                now = await drafts.async_put(now, wish, patched, spec=spec, glass=glass, replace=True)
                refused = False
                keys = changed_keys(shown, patched)
                why = " ".join(str(reply.get("why") or "").split())[:WHY_MOST]
                shown = patched
                said({"improved": {"screen": now, "why": why, "keys": keys}})
    except TimeoutError as err:
        _LOGGER.debug("the AI's second look ended: %r", err)
        ended = "slow"
    except d.Faults as err:  # an answer that is no JSON object, cut off or empty
        _LOGGER.debug("the AI's look answer was not usable: %s", err)
        ended = "not_json"
    except d.Failed as err:
        _LOGGER.debug("the AI's second look ended: %s", err.key)
        ended = {"ai_slow": "slow", "ai_cut_off": "cut_off", "ai_unfinished": "cut_off"}.get(err.key, "failed")
    finally:
        state.pending.pop(now, None)
    if ended is None and refused and not settled:
        ended = "refused"
    done = {"screen": now, "rounds": rounds, "improved": now != draft_id}
    final = over_of(shown)
    said({"looked": done | ({"ended": ended} if ended else {}) | ({"scrolls": final} if final else {})})
