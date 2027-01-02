"""The energy tile (display-fleet HA-45): the home's power flow, read from Home Assistant's own Energy preferences.

Solar, grid, battery and home are circles with their power now; each link to home carries the panel's `flow` dots,
whose speed is the power on it, drawn the way power runs (grid import or export, battery discharge or charge). The
individual devices drawing the most sit on home's fourth side, ranked by HA's templates as their readings change. A
tap on a circle opens the tile's sheet on the panel at once and asks HA for that sensor's last 24 hours, which the
recorder's hourly statistics answer through `lumilang.patch`. Nothing to set up: a source is drawn exactly where
the Energy preferences name a power sensor (`stat_rate`) for it.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from typing import Any

from homeassistant.components.energy.data import async_get_manager
from homeassistant.core import HomeAssistant, valid_entity_id

from . import icons
from .tiles import SHEET_EDGE, Build, Tile
from .values import calc, check, read

SOURCES = ("solar", "grid", "battery")
SIZES = ("2x2", "3x3")  # an energy tile's own; no other tile is 3x3
PEAK_W = 8000  # the power a link's dots run fastest at: one scale for every link, so their speeds compare
HOURS, BARS = 24, 12  # the history: the last 24 hours as 12 bars of two (a repeat counts 16 at most)
TONE = {"solar": "warn", "grid": "cool", "battery": "ok", "home": "accent", "device": "muted"}
GLYPH = {"solar": "sun", "grid": "plug", "battery": "battery-medium", "home": "house"}
MDI = {"solar": "solar-power", "grid": "transmission-tower", "battery": "home-battery", "home": "home"}
MAX_D = 18.0  # mm: a circle's largest diameter
READING_PX, GLYPH_PX = 54, 22  # a circle this wide holds a reading; this much wider, its glyph over it too
DEVICE_D = 5.0  # mm: the smallest device circle drawn; a tile with less room shows no devices
NAME_MM = 8.0  # mm: the narrowest room a device's name is written in
PAD_MM = 3.0  # the `tile` class's padding, both sides
MAX_ROUTES = 8  # lumilangcheck's route.json: the renderer routes this many lines a screen, hidden ones included
SCALE = "{'kW': 1000, 'MW': 1000000}"  # a power sensor's unit, to W


@dataclass(frozen=True)
class Setup:
    """The power sensors HA's Energy preferences name, by source; each device's with its name."""

    solar: tuple[str, ...] = ()
    grid: tuple[str, ...] = ()
    battery: tuple[str, ...] = ()
    devices: tuple[tuple[str, str], ...] = ()

    @property
    def empty(self) -> bool:
        return not (self.solar or self.grid or self.battery or self.devices)


def _live(rate: Any) -> bool:
    """Whether a `stat_rate` is an entity with a live state; an external statistic (`tibber:power`) is not."""
    return isinstance(rate, str) and valid_entity_id(rate)


def setup_of(prefs: dict[str, Any] | None, names: dict[str, str] | None = None) -> Setup:
    """`energy/get_prefs` as the tile reads it: each source's power sensors (HA's own normalised `stat_rate`, or a
    grid's `power` list in the older format) and each device's, named by the preferences or `names`."""
    if not prefs:
        return Setup()
    found: dict[str, list[str]] = {k: [] for k in SOURCES}
    for src in prefs.get("energy_sources") or []:
        if (kind := src.get("type")) in found:
            rates = [src.get("stat_rate"), *(p.get("stat_rate") for p in src.get("power") or [])]
            found[kind] += filter(_live, rates)
    names = names or {}
    devices = {
        (e := d["stat_rate"]): d.get("name") or names.get(e) or e.split(".", 1)[1]
        for d in prefs.get("device_consumption") or []
        if _live(d.get("stat_rate"))
    }
    return Setup(*(tuple(dict.fromkeys(found[k])) for k in SOURCES), tuple(devices.items()))


async def async_setup_of(hass: HomeAssistant) -> Setup:
    """The tile's sensors from the energy manager, as HA has them now (a dashboard never set up: none)."""
    if sample := getattr(hass, "sample_energy", None):  # a picture's (samples.py)
        return Setup(*(tuple(sample[k]) for k in SOURCES), tuple(tuple(d) for d in sample["devices"]))
    prefs = (await async_get_manager(hass)).data
    if not prefs:
        return Setup()
    rates = (d.get("stat_rate") for d in prefs.get("device_consumption") or [])
    return setup_of(dict(prefs), {e: st.name for e in rates if e and (st := hass.states.get(e))})


# --- templates ---------------------------------------------------------------------------------


def _watts(ids: tuple[str, ...]) -> str:
    """A template expression: the sensors' power summed, in W; a sensor without a number counts 0."""
    terms = [f"(states({e!r}) | float(0)) * {SCALE}.get(state_attr({e!r}, 'unit_of_measurement'), 1)" for e in ids]
    return " + ".join(terms) or "0"


def _text(b: Build, watts: str) -> str:
    """A template printing `watts`' size as HA's energy card does: `850 W`, `2.4 kW`."""
    dec = b.texts["decimal"]
    return (
        f"{{% set w = ({watts}) | abs | round(0) %}}"
        f"{{% if w < 1000 %}}{{{{ w | int }}}} W{{% else %}}"
        f"{{{{ ('%.1f' | format(w / 1000)) | replace('.', {dec!r}) }}}} kW{{% endif %}}"
    )


def _number(expr: str, prelude: str = "") -> dict[str, Any]:
    return {"template": f"{prelude}{{{{ ({expr}) | round(0) | int }}}}", "as": "number", "default": 0}


def _ranked(devices: tuple[tuple[str, str], ...]) -> str:
    """A template statement: `top`, the devices by their power now, largest first, each [watts, name, sensor]."""
    pairs = json.dumps([[e, n] for e, n in devices], ensure_ascii=False)
    return (
        f"{{% set ns = namespace(l=[]) %}}{{% for e, n in {pairs} %}}"
        f"{{% set ns.l = ns.l + [[(states(e) | float(0)) * {SCALE}.get(state_attr(e, 'unit_of_measurement'), 1),"
        f" n, e]] %}}{{% endfor %}}{{% set top = ns.l | sort(attribute='0', reverse=true) %}}"
    )


# --- layout ------------------------------------------------------------------------------------


@dataclass
class Spot:
    """A circle: its centre in % of the stage, its diameter in mm."""

    x: float
    y: float
    d: float


@dataclass
class Layout:
    spots: dict[str, Spot]  # solar, grid, battery, home
    devices: list[Spot]
    names: list[Spot]  # each device's name: its box's centre, and its width as `d`, all in % of the stage
    align: str  # the names' text-align
    ports: tuple[str, str]  # home's side the devices' links leave by, and the side they reach a device on


GAP = 1.5  # mm between circles
Arrangement = tuple[dict[str, Spot], list[Spot], list[Spot], str, tuple[str, str]]


def _square(w: float, h: float) -> Arrangement:
    """Two by two, no devices: a stage too small for three readings across (a round face)."""
    d = min((w - GAP) / 2, (h - GAP) / 2, MAX_D)
    x0, x1, y0, y1 = d / 2, w - d / 2, d / 2, h - d / 2
    spots = {"solar": Spot(x0, y0, d), "battery": Spot(x1, y0, d), "grid": Spot(x0, y1, d), "home": Spot(x1, y1, d)}
    return spots, [], [], "center", ("s", "n")


def _wide(w: float, h: float, devices: int) -> Arrangement:
    """Solar-home-battery down the middle, grid left; the devices in a column right, their names beside them."""
    dw = w * 0.58 if devices else w
    d = min((h - GAP) / 2, (dw - 2 * GAP) / 3, MAX_D)
    gx, hx = d / 2, dw - d / 2
    spots = {
        "grid": Spot(gx, h / 2, d),
        "solar": Spot((gx + hx) / 2, d / 2, d),
        "battery": Spot((gx + hx) / 2, h - d / 2, d),
        "home": Spot(hx, h / 2, d),
    }
    dd = min(d * 0.75, (h - GAP * (devices - 1)) / max(devices, 1))
    n = devices if dd >= DEVICE_D else 0
    cx = dw + 2 * GAP + dd / 2
    row = [Spot(cx, h * (k + 0.5) / max(n, 1), dd) for k in range(n)]
    left = cx + dd / 2 + 1.0
    names = [Spot((left + w) / 2, s.y, w - left) for s in row] if w - left >= NAME_MM else []
    return spots, row, names, "start", ("e", "w")


def _upright(w: float, h: float, devices: int, solar: bool) -> Arrangement:
    """Grid-home-battery across, solar above (none: they are the top row); the devices in a row below, named under."""
    dev_h = min(h * 0.3, 15.0) if devices else 0.0
    rows = 2 if solar else 1
    d = min((w - 2 * GAP) / 3, (h - dev_h - GAP * (rows - 1)) / rows, MAX_D)
    mid = d * 1.5 + GAP if solar else d / 2
    spots = {
        "solar": Spot(w / 2, d / 2, d),
        "grid": Spot(d / 2, mid, d),
        "home": Spot(w / 2, mid, d),
        "battery": Spot(w - d / 2, mid, d),
    }
    dd = min(d * 0.75, dev_h - 5.0, (w - GAP * (devices - 1)) / max(devices, 1))
    n = devices if dd >= DEVICE_D else 0
    row = [Spot(w * (k + 0.5) / max(n, 1), h - 4.5 - dd / 2, dd) for k in range(n)]
    names = [Spot(s.x, h - 2.0, w / n - 1.0) for s in row] if n and w / n - 1.0 >= NAME_MM else []
    return spots, row, names, "center", ("s", "n")


def layout(w: float, h: float, devices: int, solar: bool = True, px_per_mm: float = 0.0) -> Layout:
    """Where each circle sits on a `w` x `h` mm stage: home with solar, grid and battery round it, and the devices on
    its fourth side; a stage with no room for a device gives the four the room."""
    m = 0.8  # inside the stage's edge, where a ring's antialiasing would be cut
    iw, ih = w - 2 * m, h - 2 * m
    if iw >= 1.25 * ih:
        spots, row, names, align, ports = _wide(iw, ih, devices)
    elif (iw - 2 * GAP) / 3 * px_per_mm < READING_PX:
        spots, row, names, align, ports = _square(iw, ih)
    else:
        spots, row, names, align, ports = _upright(iw, ih, devices, solar)
    if devices and not row:
        return layout(w, h, 0, solar, px_per_mm)

    def pct(s: Spot, size: float | None = None) -> Spot:
        return Spot((s.x + m) * 100 / w, (s.y + m) * 100 / h, s.d if size is None else size * 100 / w)

    return Layout(
        {k: pct(s) for k, s in spots.items()}, [pct(s) for s in row], [pct(s, s.d) for s in names], align, ports
    )


def _mm(v: float) -> str:
    return f"{math.floor(v * 10) / 10:g}mm"


def _circle(nid: str, spot: Spot, tone: str, kids: list[dict[str, Any]], tap: Any = None) -> dict[str, Any]:
    return {
        "type": "col",
        "id": nid,
        "width": _mm(spot.d),
        "height": _mm(spot.d),
        "justify": "center",
        "align": "center",
        "at": {"x": round(spot.x, 1), "y": round(spot.y, 1)},
        "style": {
            "border-radius": _mm(spot.d / 2),
            "border-width": "0.6mm",
            "border-color": tone,
            "background-color": "surface-1",
        },
        **({"on": {"tap": tap}} if tap else {}),
        "children": kids,
    }


def _link(nid: str, src: str, dst: str, tone: str, key: str, hidden: Any = None) -> dict[str, Any]:
    """A line from `src` to `dst` whose dots run at the power `key` holds; listed before both, it paints under them."""
    return {
        "type": "line",
        "id": nid,
        "style": {"stroke-color": tone, "stroke-width": "0.6mm"},
        "route": {"from": src, "to": dst},
        "motion": {"kind": "flow", "count": 3, "value": {"$": key, "min": 0, "max": PEAK_W}},
        **({"hidden": hidden} if hidden is not None else {}),
    }


# --- the tile ----------------------------------------------------------------------------------


def tile(b: Build, span: int, setup: Setup | None, fill_mm: float = 0.0, dpi: int = 160) -> Tile:
    """The energy tile `b` asks for, on `setup`'s sensors, for a glass of `dpi`. `fill_mm`: the height it fills (a
    focus page, or a glass that shows one row); else it is as tall as its size's rows, or the rows the glass shows."""
    setup = setup or Setup()
    rows = 1 if fill_mm else max(1, min(int(b.size[-1]), b.rows_fit))
    if setup.empty:
        note = {"type": "label", "class": "state", "width": "fill", "text": b.texts["energy_none"]}
        return Tile({"type": "col", "class": "tile", "id": b.tid, "justify": "center", "children": [note]}, rows=rows)
    h = (fill_mm or rows * 12.0 + (rows - 1) * 2.0) - PAD_MM
    links = sum(1 if kind == "solar" else 2 for kind in SOURCES if getattr(setup, kind))
    slots = min(4 if fill_mm else 1 + rows, MAX_ROUTES - links)
    lay = layout(b.width_mm - PAD_MM, h, min(len(setup.devices), slots), bool(setup.solar), dpi / 25.4)
    return _Energy(b, setup, lay, dpi / 25.4).tile(rows)


class _Energy:
    """One energy tile's nodes, bindings, actions and sheet."""

    def __init__(self, b: Build, setup: Setup, lay: Layout, px_per_mm: float) -> None:
        self.b, self.setup, self.lay, self.px = b, setup, lay, px_per_mm
        self.mdi = b.icon.startswith("mdi:")
        self.links: list[dict[str, Any]] = []
        self.nodes: list[dict[str, Any]] = []
        self.bindings: dict[str, Any] = {}
        self.actions: dict[str, Any] = {}
        self.opens = 0  # circles whose tap opens the sheet: the sheet key's value is the circle's number

    def id(self, part: str) -> str:
        return f"{self.b.tid}e_{part}"

    def tile(self, rows: int) -> Tile:
        b, s = self.b, self.setup
        home = " + ".join(_watts(ids) for ids in (s.solar, s.grid, s.battery))
        self.bindings[b.key("home")] = {"template": _text(b, f"[{home}, 0] | max")}
        for kind in SOURCES:
            if getattr(s, kind):
                self._source(kind)
        spot = self.lay.spots["home"]
        self.nodes.append(_circle(self.id("home"), spot, TONE["home"], self._inside("home", b.key("home"), spot)))
        self._devices()
        stage = {"type": "box", "width": "fill", "height": "fill", "children": [*self.links, *self.nodes]}
        root = {"type": "col", "class": "tile", "id": b.tid, "style": {"route-gap": "1.5mm"}, "children": [stage]}
        k = b.key
        state = {k("sheet"): 0, k("hk"): 0, k("hv"): [], k("hz"): 2, k("hn"): "", k("hx"): ""}
        return Tile(root, self.bindings, self.actions, rows=rows, layers=[self._sheet()], state=state)

    def _holds(self, spot: Spot) -> bool:
        """Whether a circle holds a reading (`2.8 kW` in the `name` font) inside its ring."""
        return spot.d * self.px >= READING_PX

    def _inside(self, kind: str | None, key: str, spot: Spot) -> list[dict[str, Any]]:
        """A circle's insides: its glyph over its power where it has the room, the power alone, else the glyph."""
        value = [{"type": "label", "class": "name", "text": read(key)}] if self._holds(spot) else []
        if kind is None or (value and spot.d * self.px < READING_PX + GLYPH_PX):
            return value
        text = f"mdi:{MDI[kind]}" if self.mdi else icons.glyph(GLYPH[kind])
        return [{"type": "label", "class": ["glyph"], "text": text, "style": {"color": TONE[kind]}}, *value]

    def _opens(self, title: str, ids: Any) -> dict[str, Any]:
        """A circle's tap: the sheet opens on the panel at once, and HA is asked to fill it with `ids`' history under
        `title`, a template of the circle's name and its power now."""
        self.opens += 1
        verb = self.b.key(f"h{self.opens}")
        self.actions[verb] = history(self.b, self.opens, title, ids)
        return {"set": {self.b.key("sheet"): self.opens}, "emit": verb}

    def _source(self, kind: str) -> None:
        b, ids, spot = self.b, getattr(self.setup, kind), self.lay.spots[kind]
        w, src, home, tone = _watts(ids), self.id(kind), self.id("home"), TONE[kind]
        self.bindings[b.key(kind)] = {"template": _text(b, w)}
        tap = self._opens(f"{b.texts[f'energy_{kind}']} · {_text(b, w)}", list(ids))
        self.nodes.append(_circle(src, spot, tone, self._inside(kind, b.key(kind), spot), tap))
        into = b.key(f"{kind}_in")
        self.bindings[into] = _number(f"[{w}, 0] | max")
        if kind == "solar":
            self.links.append(_link(f"{src}_in", src, home, tone, into))
            return
        # Signed: + flows into home (import, discharge), - out of it (export, charge); the link drawn runs that way.
        out = b.key(f"{kind}_out")
        self.bindings[out] = _number(f"[-({w}), 0] | max")
        self.links.append(_link(f"{src}_in", src, home, tone, into, check(out, ">", 0)))
        self.links.append(_link(f"{src}_out", home, src, tone, out, check(out, "<", 1)))

    def _devices(self) -> None:
        """The devices drawing the most, one circle each; a circle too small for its reading has it by its name."""
        b, ranked = self.b, _ranked(self.setup.devices)
        for k, spot in enumerate(self.lay.devices):
            nid, top, key = self.id(f"d{k}"), f"top[{k}]", b.key(f"d{k}")
            name = f"{{{{ {top}[1] }}}}"
            inside = self._holds(spot)
            reading = _text(b, f"{top}[0]")
            self.bindings[key] = {"template": ranked + (reading if inside else f"{reading} · {name}")}
            self.bindings[b.key(f"d{k}_w")] = _number(f"{top}[0]", ranked)
            out, at = self.lay.ports
            self.links.append(
                _link(f"{nid}_in", f"{self.id('home')}.{out}", f"{nid}.{at}", TONE["device"], b.key(f"d{k}_w"))
            )
            tap = self._opens(f"{ranked}{name} · {reading}", f"{ranked}{{{{ [{top}[2]] }}}}")
            self.nodes.append(_circle(nid, spot, TONE["device"], self._inside(None, key, spot) if inside else [], tap))
            if k < len(self.lay.names):
                if inside:
                    self.bindings[b.key(f"d{k}_n")] = {"template": ranked + name}
                self.nodes.append(self._name(b.key(f"d{k}_n") if inside else key, self.lay.names[k]))

    def _name(self, key: str, box: Spot) -> dict[str, Any]:
        """A device's name, or its reading and name, beside its circle on a wide tile, under it on an upright one."""
        return {
            "type": "label",
            "class": "state",
            "text": read(key),
            "text-overflow": "ellipsis",
            "text-align": self.lay.align,
            "width": f"{math.floor(box.d)}%",
            "at": {"x": round(box.x, 1), "y": round(box.y, 1)},
        }

    def _sheet(self) -> dict[str, Any]:
        """The history sheet: the circle's name, power now and peak over 12 bars of two hours' mean power each, signed
        about a zero line; its body shows only once HA has answered for the circle tapped."""
        b, k = self.b, self.b.key
        bar = {
            "type": "box",
            "width": f"{round(70 / BARS)}%",
            "height": "{(abs(v - z) + 0.5) * 1%}",
            "at": {"x": calc(f"(i + 0.5) * {100 / BARS:g}"), "y": "{100 - (v + z) / 2}"},
            "style": {"background-color": "accent", "border-radius": "0.3mm"},
        }
        repeat = {"type": "repeat", "count": BARS, "binding": {"v": {"$": k("hv")}}, "children": [bar]}
        chart = {
            "type": "shapes",
            "width": "fill",
            "height": "16mm",
            "when": {"round": {"height": "7mm"}},
            "binding": {"z": {"$": k("hz")}},
            "children": [repeat],
        }
        close = {
            "type": "button",
            "id": f"{b.tid}s_x",
            "class": "feature",
            "text": icons.glyph("x"),
            "on": {"tap": {"set": {k("sheet"): 0}}},
        }
        head = {
            "type": "row",
            "width": "fill",
            "gap": "2mm",
            "align": "center",
            "children": [
                {"type": "label", "class": "name", "width": "fill", "text": read(k("hn"))},
                {"type": "label", "class": "state", "text": read(k("hx")), "when": {"round": {"hidden": True}}},
                close,
            ],
        }
        span = {"type": "label", "class": "state", "width": "fill", "text": b.texts["energy_day"]}
        body = {
            "type": "col",
            "width": "fill",
            "gap": "1mm",
            "hidden": calc(f"{k('hk')} != {k('sheet')}"),
            "children": [chart, span],
        }
        return {
            "id": f"{b.tid}s",
            "anchor": "bottom",
            "dismiss": "button",
            "hidden": check(k("sheet"), "<", 1),
            "root": {
                "type": "col",
                "width": "fill",
                "padding": "1.5mm",
                "gap": "1mm",
                "when": {"round": {"padding": "4mm"}},  # inside the round face's curve
                "style": SHEET_EDGE,
                "children": [head, body],
            },
        }


def history(b: Build, n: int, title: str, ids: Any) -> list[dict[str, Any]]:
    """The actions filling the sheet for circle `n`: the recorder's hourly mean power over the last 24 hours, in W,
    summed across `ids` and averaged in twos, sent as bars' tops in % of the chart (2 to 98) with the zero line `hz`,
    the `title` and the peak."""
    k = b.key
    hourly = (
        "{% set ns = namespace(v={}) %}{% for rows in h.statistics.values() %}{% for r in rows %}"
        "{% set ns.v = dict(ns.v, **{r.start: ns.v.get(r.start, 0) + (r.mean or 0)}) %}{% endfor %}{% endfor %}"
        "{% set s = (ns.v | dictsort | map(attribute='1') | list)[-" + str(HOURS) + ":] %}"
        "{% set o = namespace(l=[]) %}{% for j in range(0, s | length, 2) %}{% set p = s[j:j + 2] %}"
        "{% set o.l = o.l + [(p | sum) / (p | length)] %}{% endfor %}{{ o.l }}"
    )
    scale = (
        "{% set lo = ([v | min, 0] | min) if v else 0 %}{% set hi = [([v | max, 0] | max) if v else 1, lo + 1] | max %}"
    )
    pct = "* 96 / (hi - lo) + 2"
    tops = (
        f"{scale}{{% set o = namespace(l=[]) %}}{{% for x in v %}}{{% set o.l = o.l + [((x - lo) {pct}) | round(1)] %}}"
        "{% endfor %}{{ o.l }}"
    )
    peak = "{% set p = ([v | max, -(v | min)] | max) if v else 0 %}" + b.texts["energy_peak"].replace(
        "{power}", _text(b, "p")
    )
    return [
        {
            "action": "recorder.get_statistics",
            "data": {
                "start_time": f"{{{{ (now() - timedelta(hours={HOURS})).isoformat() }}}}",
                "statistic_ids": ids,
                "period": "hour",
                "types": ["mean"],
                "units": {"power": "W"},
            },
            "response_variable": "h",
        },
        {"variables": {"v": hourly}},
        {
            "action": "lumilang.patch",
            "data": {
                "device_id": "{{ device_id }}",
                "state": {
                    k("hv"): tops,
                    k("hz"): f"{scale}{{{{ ((0 - lo) {pct}) | round(1) }}}}",
                    k("hn"): title,
                    k("hx"): peak,
                    k("hk"): n,
                },
            },
        },
    ]
