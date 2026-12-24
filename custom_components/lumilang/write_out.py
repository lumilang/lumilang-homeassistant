"""A document as a panel can draw it: `ticks`, `needle`, `scale` and every `use` written out before it is sent.

The panel's engine reads none of the four; the sender writes them as plain nodes. That step is lumilang-tools' own
(vendor/write-out.js, built from deps/lumilang.json by scripts/write_out_build.mjs, CI's library-pin job checks it), run
in QuickJS. The package for that is installed the first time a document needs it, so a system it cannot be installed on
loses these documents, with the reason, and nothing else. @req HA-101
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from functools import lru_cache
import json
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.requirements import RequirementsNotFound, async_process_requirements
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN
from .library import LIB_HA_VERSION
from .lumilang import LumiLangError

REQUIREMENT = "quickjs-ng==0.18.0.2"
VENDOR = Path(__file__).parent / "vendor"
SCRIPT = VENDOR / "write-out.js"
LIBRARIES = (VENDOR / "std-2.3.0.lib.json", VENDOR / f"ha-{LIB_HA_VERSION}.lib.json")
MEMORY = 128 << 20
STACK = 512 << 10  # an executor thread has 1 MiB on Alpine: past it the process dies, below it the document is refused
SECONDS = 20
FAILED = "it holds `scale`, `ticks`, `needle` or library parts, which could not be written out for the panel"
WRITING: HassKey[asyncio.Lock] = HassKey(f"{DOMAIN}_writing")


class WriteOutError(LumiLangError):
    """A document that cannot be written out for a panel."""


class Written(dict[str, Any]):
    """A document as it came out of the write-out: nothing in it is left to write out, whatever its data looks like."""


def needs_writing(value: Any) -> bool:
    """Whether a document, or a part of one, holds something only a sender reads."""
    if isinstance(value, list):
        return any(needs_writing(item) for item in value)
    if not isinstance(value, dict):
        return False
    kind = value.get("type")
    if kind == "scale" or (kind == "line" and ("ticks" in value or "needle" in value)):
        return True
    return ("lumilang" in value and "use" in value) or any(needs_writing(item) for item in value.values())


@lru_cache(maxsize=8)
def written_text(text: str) -> str:
    """The document `text` written out, as JSON. In an executor: it takes a tenth of a second and more."""
    import quickjs  # installed only once a document needs it

    libraries = [json.loads(path.read_text(encoding="utf-8")) for path in LIBRARIES]
    engine = quickjs.Context()  # one for each document: it belongs to its thread, and its memory goes with it
    engine.set_memory_limit(MEMORY)
    engine.set_max_stack_size(STACK)
    engine.set_time_limit(SECONDS)
    try:
        engine.eval(SCRIPT.read_text(encoding="utf-8"))
        answer = json.loads(engine.get("writeOut")(text, json.dumps(libraries)))
    except (quickjs.JSException, quickjs.StackOverflow) as err:
        reason = str(err).partition("\n")[0]
        raise WriteOutError(f"{FAILED}: it is too large or nests too deeply ({reason})") from err
    if problems := answer.get("problems"):
        first = problems[0]
        more = f" (and {len(problems) - 1} more)" if len(problems) > 1 else ""
        raise WriteOutError(f"{first['path']}: {first['message']}{more}")
    return json.dumps(answer["document"], separators=(",", ":"))


async def async_write_out(hass: HomeAssistant, document: dict[str, Any]) -> dict[str, Any]:
    """`document` for a panel: itself when it holds nothing to write out; a WriteOutError says why it can't be."""
    if not needs_writing(document):
        return document
    try:
        async with hass.data.setdefault(WRITING, asyncio.Lock()):  # one engine's memory at a time
            await async_process_requirements(hass, DOMAIN, [REQUIREMENT])
            text = json.dumps(document, separators=(",", ":"))
            return Written(json.loads(await hass.async_add_executor_job(written_text, text)))
    except (RequirementsNotFound, ImportError) as err:
        raise WriteOutError(
            f"{FAILED}: Home Assistant could not install {REQUIREMENT}. Check its internet connection and restart it"
        ) from err


async def async_readable(hass: HomeAssistant, document: dict[str, Any]) -> dict[str, Any]:
    """`document` with its library parts' own keys to be read, or as it is when it can't be written out."""
    try:
        return await async_write_out(hass, document)
    except WriteOutError:
        return document


class Order:
    """Which of a panel's screens stands when writing one out took a while. @req HA-101

    One asked for gives way to a later one asked for. A refresh of the screen shown gives way to any other screen, and
    to a later refresh that was quicker."""

    def __init__(self) -> None:
        self._last = 0  # every screen gets the next number
        self._asked = 0  # of the last one asked for
        self._shown = 0  # of the one asked for that is on the panel
        self._drawn = 0  # of what was last put there, a refresh too

    def start(self, refresh: bool) -> Callable[[], bool]:
        """For a screen about to be written out: call the answer when it is, to put it up unless it is outdated."""
        self._last += 1
        number, shown = self._last, self._shown
        if not refresh:
            self._asked = number

        def stands() -> bool:
            if (self._shown != shown or self._drawn > number) if refresh else self._asked != number:
                return False
            self._drawn = number
            if not refresh:
                self._shown = number
            return True

        return stands

    def clear(self) -> None:
        """The screen was taken off: nothing started before this goes up."""
        self.start(refresh=False)()
