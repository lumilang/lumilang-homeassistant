"""A document as a panel can draw it: `ticks`, `needle`, `scale` and every `use` written out before it is sent, and the
colours and fonts written on a node in its `style`.

The panel's engine reads none of the four, and paint in `style` alone. That step is lumilang-tools' own
(vendor/write-out.js, built from deps/lumilang.json by scripts/write_out_build.mjs, CI's library-pin job checks it), run
in QuickJS (the manifest's quickjs-ng). @req HA-101
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from functools import lru_cache
import json
import logging
from pathlib import Path
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN
from .library import LIB_HA_VERSION
from .lumilang import LumiLangError, bound_components

_LOGGER = logging.getLogger(__name__)
VENDOR = Path(__file__).parent / "vendor"
SCRIPT = VENDOR / "write-out.js"
LIBRARIES = (VENDOR / "std-2.3.0.lib.json", VENDOR / f"ha-{LIB_HA_VERSION}.lib.json")
MEMORY = 128 << 20
STACK = 512 << 10  # an executor thread has 1 MiB on Alpine: past it the process dies, below it the document is refused
SECONDS = 20
FAILED = "it holds `scale`, `ticks`, `needle` or library parts, which could not be written out for the panel"
# What lumilang-tools' `liftPaint` moves into a node's `style`, and the nodes that have one (its schema's; held to it by
# tests/test_paint_on_node.py).
PAINT = frozenset(  # words, as the schema names them
    """arc-color arc-knob arc-mode arc-width background-color background-opacity border-color border-radius border-width
    clip color fill-alpha fill-angle fill-blur fill-color fill-count fill-dither fill-glow fill-glow-at fill-grain
    fill-jitter fill-level fill-pattern fill-pitch fill-seed font gradient-direction gradient-shape gradient-to
    gradient-via gradient-via-at opacity route-gap scale-color scale-tick-length scale-width shadow-blur shadow-color
    shadow-opacity shadow-spread shadow-x shadow-y stroke-color stroke-width track-color""".split()  # noqa: SIM905
)
STYLED = frozenset(
    """arc bar box button col face image input label line path polygon polyline row scale shapes slider solid spacer
    toggle""".split()  # noqa: SIM905
)
# A line's `trend` was called `poc-trend`. Panels on older software, the store and the checking service know that name
# alone, newer ones read both (LumiLang's FMT-4: not before 2027-07-01), so every document leaves with it.
TREND, TREND_BEFORE = "trend", "poc-trend"
_CAPITAL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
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


@lru_cache(maxsize=2048)
def _paint(key: str, kind: str) -> bool:
    key = _CAPITAL.sub("-", key).replace("_", "-").lower()
    return key in PAINT or (kind == "arc" and key in ("from", "to"))


def painted(value: Any) -> bool:
    """Whether a node has colours or fonts beside its `style`, where the panel does not look for them."""
    if isinstance(value, list):
        return any(painted(item) for item in value)
    if not isinstance(value, dict):
        return False
    if isinstance(kind := value.get("type"), str) and kind in STYLED:
        sizes = value.get("when")
        patches = [p for p in sizes.values() if isinstance(p, dict)] if isinstance(sizes, dict) else []
        if any(_paint(key, kind) for keys in (value, *patches) for key in keys):
            return True
    return any(painted(item) for item in value.values())


def _named_before(node: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(node.get(TREND), dict) or TREND_BEFORE in node:
        return node
    return {TREND_BEFORE if key == TREND else key: item for key, item in node.items()}


def trend_before(value: Any) -> Any:
    """`value` with every line's `trend` under the name older software reads; the same object where it has none."""
    if isinstance(value, list):
        items = [trend_before(item) for item in value]
        return value if all(new is old for new, old in zip(items, value, strict=True)) else items
    if not isinstance(value, dict):
        return value
    out = {key: trend_before(item) for key, item in value.items()}
    if out.get("type") == "line":
        if isinstance(sizes := out.get("when"), dict):
            out["when"] = {name: _named_before(p) if isinstance(p, dict) else p for name, p in sizes.items()}
        out = _named_before(out)
    return value if out == value else out


def press_as_tap(value: Any) -> Any:
    """`value` with an action under `on.press`, which no panel runs, under `on.tap`, as the website reads it; one
    beside a tap stays. The same object where there is none: what the panel is sent changes, never the kept document."""
    if isinstance(value, list):
        items = [press_as_tap(item) for item in value]
        return value if all(new is old for new, old in zip(items, value, strict=True)) else items
    if not isinstance(value, dict):
        return value
    out = {key: press_as_tap(item) for key, item in value.items()}
    on = out.get("on")
    if "type" in out and isinstance(on, dict) and "tap" not in on:
        press = on.get("press")
        if isinstance(press, str) or (isinstance(press, dict) and ("set" in press or "emit" in press)):
            out["on"] = {("tap" if key == "press" else key): action for key, action in on.items()}
    return value if all(out[key] is value[key] for key in value) else out


@lru_cache(maxsize=8)
def written_text(text: str) -> str:
    """The document `text` written out, as JSON. In an executor: it takes a tenth of a second and more."""
    import quickjs  # loaded only once a document needs it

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


async def async_write_out(hass: HomeAssistant, document: dict[str, Any], strict: bool = False) -> dict[str, Any]:
    """`document` for a panel: itself when it holds nothing to write out; a WriteOutError says why it can't be. One that
    only has paint on its nodes goes as it is where that can't be moved (it draws without it), unless `strict`."""
    document = trend_before(document)
    needed = needs_writing(document)
    if not needed and not painted(document):
        return document
    try:
        return await _async_written(hass, document)
    except WriteOutError as err:
        if needed or strict:
            raise
        _LOGGER.warning("%s: colours or fonts written on its elements are not drawn: %s", document.get("id"), err)
        return document


async def _async_written(hass: HomeAssistant, document: dict[str, Any]) -> dict[str, Any]:
    async with hass.data.setdefault(WRITING, asyncio.Lock()):  # one engine's memory at a time
        text = json.dumps(document, separators=(",", ":"))
        try:
            written = Written(trend_before(json.loads(await hass.async_add_executor_job(written_text, text))))
        except ImportError as err:  # not installed (`hass --skip-pip`) or not for this system
            raise WriteOutError(f"{FAILED}: the package quickjs-ng cannot be loaded ({err})") from err
    try:
        # A library part becomes an instance, and one inside a component stands as often as the component: ten times
        # what a file may hold.
        bound_components(written, times=10)
    except LumiLangError as err:
        raise WriteOutError(str(err)) from err
    return written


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
