"""The outline of any Material Design icon, read from the files Home Assistant's own frontend ships.

hass_frontend/static/mdi holds all 7,447 of them as SVG paths in some fifty parts of about 60 KB, cut by name; Home
Assistant 2026.2 to 2026.12 carry the same ones. A part is read off the event loop when a name in it is first asked
for, and only the names asked for are kept. Where the files are missing, or a name is none of theirs, there is no
outline and the icon is drawn by the nearest one the panel holds (vector_icons.py).  @req HA-280"""

from __future__ import annotations

from collections.abc import Iterable
from importlib.util import find_spec
import json
import logging
import math
from pathlib import Path
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util.hass_dict import HassKey

_LOGGER = logging.getLogger(__name__)

NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
KEPT = 1024  # outlines held, about 0.5 KB each; past it the oldest go
COMMANDS_MAX, BYTES_MAX = 255, 8192  # what the engine takes of one path (lumilang-engine SPEC.md, Path)
_ARGS = {"m": 2, "l": 2, "h": 1, "v": 1, "c": 6, "s": 4, "q": 4, "t": 2, "a": 7, "z": 0}
_NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_GAP = re.compile(r"[\s,]*")


def _commands(d: str) -> Iterable[tuple[str, list[float]]]:
    """Path data as (letter, numbers); an arc's two flags are one digit each and may touch what follows."""
    at, letter = _GAP.match(d).end(), ""  # type: ignore[union-attr]
    while at < len(d):
        if d[at].isalpha():
            letter, at = d[at], at + 1
        if letter.lower() not in _ARGS or not letter:
            raise ValueError(f"path data at {at}")
        values: list[float] = []
        for k in range(_ARGS[letter.lower()]):
            at = _GAP.match(d, at).end()  # type: ignore[union-attr]
            if letter in "aA" and k in (3, 4):
                found = re.compile("[01]").match(d, at)
            else:
                found = _NUMBER.match(d, at)
            if found is None:
                raise ValueError(f"path data at {at}: no number")
            values.append(float(found[0]))
            at = found.end()
        yield letter, values
        letter = {"M": "L", "m": "l", "Z": "", "z": ""}.get(letter, letter)
        at = _GAP.match(d, at).end()  # type: ignore[union-attr]


def _arc(x0: float, y0: float, v: list[float], x: float, y: float) -> Iterable[list[float]]:
    """An elliptical arc (SVG F.6.5) as curves of at most a quarter turn."""
    rx, ry, phi = abs(v[0]), abs(v[1]), math.radians(v[2])
    if (x0, y0) == (x, y):
        return
    if not rx or not ry:
        yield [x0, y0, x, y, x, y]
        return
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (x0 - x) / 2, (y0 - y) / 2
    x1, y1 = cp * dx + sp * dy, cp * dy - sp * dx
    if (lam := (x1 / rx) ** 2 + (y1 / ry) ** 2) > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    den = (rx * y1) ** 2 + (ry * x1) ** 2
    co = math.sqrt(max(0.0, ((rx * ry) ** 2 - den) / den)) * (-1 if bool(v[3]) == bool(v[4]) else 1)
    cxp, cyp = co * rx * y1 / ry, -co * ry * x1 / rx
    cx, cy = cp * cxp - sp * cyp + (x0 + x) / 2, sp * cxp + cp * cyp + (y0 + y) / 2
    start = math.atan2((y1 - cyp) / ry, (x1 - cxp) / rx)
    turn = math.atan2((-y1 - cyp) / ry, (-x1 - cxp) / rx) - start
    if v[4] and turn < 0:
        turn += 2 * math.pi
    elif not v[4] and turn > 0:
        turn -= 2 * math.pi
    n = max(1, math.ceil(abs(turn) / (math.pi / 2) - 1e-9))
    step = turn / n
    k = 4 / 3 * math.tan(step / 4)

    def on(t: float) -> tuple[float, float, float, float]:
        c, s = math.cos(t), math.sin(t)
        return (
            cx + rx * c * cp - ry * s * sp,
            cy + rx * c * sp + ry * s * cp,
            -rx * s * cp - ry * c * sp,
            ry * c * cp - rx * s * sp,
        )

    for i in range(n):
        ax, ay, adx, ady = on(start + i * step)
        bx, by, bdx, bdy = on(start + (i + 1) * step)
        end = [x, y] if i == n - 1 else [bx, by]
        yield [ax + k * adx, ay + k * ady, bx - k * bdx, by - k * bdy, *end]


def _absolute(d: str) -> Iterable[tuple[str, list[float]]]:
    """Path data as absolute M, L, C and Z."""
    x = y = sx = sy = 0.0
    curve: tuple[float, float] | None = None  # the last cubic's second handle, and the last quadratic's one
    quad: tuple[float, float] | None = None
    is_open = False
    for letter, v in _commands(d):
        kind = letter.upper()
        ox, oy = (x, y) if letter.islower() else (0.0, 0.0)
        last_curve, last_quad, curve, quad = curve, quad, None, None
        if kind == "Z":
            if is_open:
                yield "Z", []
            x, y, is_open = sx, sy, False
            continue
        if kind == "M":
            x, y = sx, sy = v[0] + ox, v[1] + oy
            is_open = True
            yield "M", [x, y]
            continue
        if not is_open:
            sx, sy, is_open = x, y, True
            yield "M", [x, y]
        if kind in "LHV":
            x, y = (v[0] + ox if kind != "V" else x), (v[-1] + oy if kind != "H" else y)
            yield "L", [x, y]
            continue
        if kind == "A":
            to = (v[5] + ox, v[6] + oy)
            for c in _arc(x, y, v, *to):
                yield "C", c
            x, y = to
            continue
        p = [n + (oy if i % 2 else ox) for i, n in enumerate(v)]
        if kind in "QT":
            qx, qy = p[:2] if kind == "Q" else (2 * x - last_quad[0], 2 * y - last_quad[1]) if last_quad else (x, y)
            quad, (ex, ey) = (qx, qy), p[-2:]
            p = [x + 2 / 3 * (qx - x), y + 2 / 3 * (qy - y), ex + 2 / 3 * (qx - ex), ey + 2 / 3 * (qy - ey), ex, ey]
        else:
            if kind == "S":
                p = [*((2 * x - last_curve[0], 2 * y - last_curve[1]) if last_curve else (x, y)), *p]
            curve = (p[2], p[3])
        yield "C", p
        x, y = p[-2:]


def outline(d: str) -> str:
    """SVG path data as a LumiLang path's `d` on the 24-unit view: absolute M, L, C and Z, three decimals, a letter
    only where it changes (lumilang-tools' lumilang-icons writes the same). ValueError where it is none a panel draws."""
    out, last, count = "", "", 0
    for letter, values in _absolute(d):
        count += 1
        words = [("%.3f" % (math.floor(v * 1000 + 0.5) / 1000)).rstrip("0").rstrip(".") for v in values]
        words = ["0" if w == "-0" else w for w in words]
        head = letter if letter != last or letter in "MZ" else "" if words[0][0] == "-" else " "
        out += head + "".join(w if not i or w[0] == "-" else f" {w}" for i, w in enumerate(words))
        last = letter
    if not out or count > COMMANDS_MAX or len(out) > BYTES_MAX:
        raise ValueError(f"an outline of {count} commands, {len(out)} bytes")
    return out


def _folder() -> Path | None:
    """Home Assistant's own icon files; None on an install without its frontend."""
    try:
        spec = find_spec("hass_frontend")
    except (ImportError, ValueError):
        return None
    for place in (spec.submodule_search_locations or []) if spec else []:
        if (folder := Path(place) / "static" / "mdi").is_dir():
            return folder
    return None


class Outlines:
    """The outlines asked for so far, by name without `mdi:`; None for a name that has none."""

    def __init__(self, folder: Path | None = None) -> None:
        self._folder = folder
        self._parts: list[tuple[str, str]] | None = None  # each part's first name and file; [] without the files
        self._kept: dict[str, str | None] = {}

    def _open(self) -> list[tuple[str, str]]:
        try:
            if (folder := self._folder or _folder()) is None:
                raise FileNotFoundError("hass_frontend/static/mdi")
            self._folder = folder
            parts = json.loads((folder / "iconMetadata.json").read_text("utf-8"))["parts"]
            return [(str(p.get("start", "")), str(p["file"])) for p in parts]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
            _LOGGER.warning("Home Assistant's icon files cannot be read, panels draw their own few icons: %s", err)
            return []

    def _read(self, names: set[str]) -> dict[str, str | None]:
        """Blocking: the outlines of `names`, each part of the files read once."""
        if self._parts is None:
            self._parts = self._open()
        found: dict[str, str | None] = dict.fromkeys(names)
        files: dict[str, list[str]] = {}
        for name in names:
            if file := next((f for start, f in reversed(self._parts) if start <= name), None):
                files.setdefault(file, []).append(name)
        for file, wanted in files.items():
            try:
                part: Any = json.loads((self._folder / f"{Path(file).name}.json").read_text("utf-8"))  # type: ignore[operator]
            except (OSError, ValueError) as err:
                _LOGGER.warning("Home Assistant's icon file %s cannot be read: %s", file, err)
                continue
            for name in wanted:
                if isinstance(d := part.get(name), str):
                    try:
                        found[name] = outline(d)
                    except ValueError as err:
                        _LOGGER.debug("mdi:%s is no outline a panel draws: %s", name, err)
        return found

    async def async_get(self, hass: HomeAssistant, names: Iterable[str]) -> dict[str, str]:
        """The outlines of those `names` that have one."""
        asked = {n for n in names if len(n) <= 80 and NAME.fullmatch(n)}
        if missing := asked - self._kept.keys():
            self._kept |= await hass.async_add_executor_job(self._read, missing)
        out = {n: d for n in sorted(asked) if (d := self._kept.get(n))}
        while len(self._kept) > KEPT:
            self._kept.pop(next(iter(self._kept)))
        return out


OUTLINES: HassKey[Outlines] = HassKey("lumilang_outlines")


async def async_outlines(hass: HomeAssistant, names: Iterable[str]) -> dict[str, str]:
    """The outlines of `names` (without `mdi:`), those Home Assistant ships."""
    return await hass.data.setdefault(OUTLINES, Outlines()).async_get(hass, names)
