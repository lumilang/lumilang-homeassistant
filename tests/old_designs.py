"""Designs as people made them with earlier releases, and what a panel shows of one: for test_from_0_4_11.py, and for
writing what 0.4.12 showed of them (fixtures/pages_v0.4.12.json)."""  # @req HA-311

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
import json
from pathlib import Path
import random
import re
from typing import Any

from custom_components.lumilang.display import Display

from .test_spec import CTX

FIXTURES = Path(__file__).parent / "fixtures"
GLASSES = {
    "800x480": Display(800, 480, 133, nodes=200),
    "1280x800": Display(1280, 800, 96, nodes=32767),
    "480x320": Display(480, 320, 165, nodes=200),
    "320x240": Display(320, 240, 143, nodes=200),
    "round 466": Display(466, 466, 326, "round", nodes=200),
    "card": Display(331, 375, 119, nodes=200, card="pages"),
    **{f"card {w}x{h}": Display(w, h, 119, nodes=200, card="pages") for w, h in ((331, 247), (500, 311), (331, 439))},
}
# A house of six designs, each device one of test_spec.py's under a name of its own.
HOUSE = {
    "light.ceiling": "light.kitchen", "light.floor": "light.kitchen", "light.reading": "light.kitchen",
    "light.bedside": "light.kitchen", "light.bedroom": "light.kitchen", "climate.lounge": "climate.living",
    "climate.bedroom": "climate.living", "cover.bedroom": "cover.blind", "switch.machine": "switch.coffee",
    "sensor.lounge": "sensor.outside", "sensor.bedroom": "sensor.outside", "sensor.power": "sensor.outside",
    "sensor.damp": "sensor.humidity",
}  # fmt: skip


def _t(entity: str, size: str | None = None, **more: Any) -> dict[str, Any]:
    return {"entity": entity, **({"size": size} if size else {}), **more}


_LOUNGE = [
    _t("light.ceiling", "2x1"), _t("light.floor", "2x1"), _t("climate.lounge", "2x1"), _t("switch.machine", at=[3, 4]),
    _t("sensor.lounge"), _t("sensor.damp", "2x2"), _t("light.reading"),
]  # fmt: skip
_BEDROOM = [
    _t("climate.bedroom", "2x1"), _t("cover.bedroom", "2x1"), _t("light.bedside", "2x1"), _t("sensor.bedroom"),
    _t("sensor.power", at=[1, 3]),
]  # fmt: skip
_ALL = [
    _t("light.ceiling", "2x1"), _t("light.floor"), _t("light.reading"), _t("light.bedside"),
    _t("climate.lounge", "2x1"), _t("climate.bedroom", "2x1"), _t("cover.bedroom", "2x1"), _t("sensor.lounge"),
    _t("sensor.bedroom"), _t("sensor.power", "2x1"), _t("switch.machine"),
]  # fmt: skip


def _valued(spec: dict[str, Any]) -> dict[str, Any]:
    """Its values in today's form, as 0.4.12 read them."""
    return json.loads(json.dumps(spec).replace('{"$": "k"}', '"{k}"'))


DESIGNS: dict[str, dict[str, Any]] = {
    "two rooms": {"pages": [{"title": "Lounge", "tiles": _LOUNGE}, {"title": "Bedroom", "tiles": _BEDROOM}]},
    "two rooms, titled": {"header": "title", "pages": [{"title": "Lounge", "tiles": _LOUNGE}]},
    "no header": {"header": "none", "pages": [{"title": "Lounge", "tiles": _LOUNGE[:3]}]},
    "whole house": {"layout": "sections", "pages": [{"title": "Home", "tiles": _ALL}]},
    "bedside": {
        "layout": "bedside",
        "pages": [{"title": "Night", "tiles": [_t("light.bedside", "2x1"), _t("light.bedroom"), _t("cover.bedroom")]}],
    },
    "night and day": {
        "pages": [
            {"title": "Night", "layout": "bedside", "tiles": [_t("light.bedroom"), _t("cover.bedroom")]},
            {"title": "Day", "tiles": [_t("light.ceiling", "2x1"), _t("switch.machine")]},
        ]
    },
    "filled heating": {
        "pages": [
            {"title": "Heating", "fill": True, "tiles": [_t("climate.lounge", "2x2")]},
            {"title": "Light", "tiles": [_t("light.ceiling", "2x1"), _t("switch.machine")]},
        ]
    },
} | {
    f"{file} {design['name']}": _valued(design["spec"])
    for file in ("v1", "v2", "v0.4.11")
    for design in json.loads((FIXTURES / f"designs_{file}.json").read_text("utf-8"))["data"]["designs"].values()
}


def context() -> Any:
    more = {new: replace(CTX.entities[was], entity_id=new, name=new) for new, was in HOUSE.items()}
    return replace(CTX, entities=CTX.entities | more)


# Glasses and cards of many sizes, by name, and the rows of a low card, which since 0.4.12 are fewer and high enough for
# a tile's icon and texts: with its header and without (None: as many as in 0.4.11).
PLACED: dict[str, tuple[Display, tuple[int, int] | None]] = {
    name: (Display(w, h, dpi, nodes=32767), None)
    for name, w, h, dpi in (
        ("2.4 in", 320, 240, 167), ("3.5 in", 480, 320, 165), ("4 in", 480, 480, 170), ("4.3 in", 800, 480, 217),
        ("5 in", 1280, 720, 294), ("7 in", 800, 480, 133), ("7 in upright", 480, 800, 133), ("7 in HD", 1280, 720, 210),
        ("8 in", 1280, 800, 189), ("8 in upright", 800, 1280, 189), ("10 in", 1280, 800, 149), ("bar", 1280, 400, 154),
        ("10 in low", 1024, 600, 118), ("10 in upright", 800, 1280, 149), ("tablet", 1024, 768, 132),
    )
} | {
    f"card {w}x{h} {pages}": (Display(w, h, 119, nodes=32767, card=pages), rows)
    for w in (240, 331, 500, 700)
    for h, pages, rows in (
        (247, "one", None), (375, "one", None), (247, "pages", (3, 4)), (311, "pages", (4, 5)), (375, "pages", None),
        (439, "pages", None),
    )
}  # fmt: skip


def placed() -> Iterator[dict[str, Any]]:
    """Designs in the grid, the most common layout: tiles of every size, some in a cell of their own, on one to three
    pages. What 0.4.11 made of them is fixtures/cells_v0.4.11.json: [page, column, row, columns, rows] of each tile,
    without its limits of a page's parts: past three dimmers or heatings it put the next on a screen of its own."""
    sizes, r = (None, None, "1x1", "2x1", "2x1", "2x2"), random.Random(11)
    small = [_t("sensor.lounge"), _t("switch.machine")]
    yield {"pages": [{"tiles": [_t("light.ceiling"), _t("climate.lounge", "2x1"), *small]}]}  # the sensor fills a gap
    for n in range(23):
        names, pages = r.sample(list(HOUSE), len(HOUSE)), []
        for _ in range(r.choice((1, 1, 2, 3))):
            tiles = [_t(names.pop(), r.choice(sizes)) for _ in range(min(len(names), r.randint(1, 7)))]
            for t in tiles if n % 3 == 2 else ():
                t |= {"at": [r.randint(0, 3), r.randint(0, 3)]} if r.random() < 0.4 else {}
            pages.append({"tiles": tiles} | ({"fill": True} if n % 4 == 3 and len(tiles) > 1 else {}))
        yield {"pages": pages, "header": ("status", "title", "none")[n % 3]}


def _over(document: dict[str, Any], page: int) -> str:
    """What the line over the tiles reads on a page."""
    heads = [k for k in document["root"]["children"] if k.get("id") == "head"]
    gone = [re.findall(r"floor\(page\) >= (\d+) && floor\(page\) < (\d+)", str(k.get("hidden"))) for k in heads]
    if any(int(a) <= page < int(b) for spans in gone for a, b in spans):
        return "none"
    head = json.dumps(heads)
    return "clock" if "g.time" in head else "title" if '"text"' in head else "none"


def seen(page: Callable[[int], dict[str, Any]]) -> dict[str, Any]:
    """The tiles of each page a person turns to, what stands over it, and what each device can be told from there."""
    shown = [page(0)]
    shown += [page(n) for n in range(1, shown[0]["pages"])]
    does: dict[str, set[str]] = {}
    for one in shown:
        for name, steps in one["actions"].items():
            if entity := one["tiles"].get(name.split(".")[0]):
                does.setdefault(entity, set()).update(s["action"].split("{{")[0] for s in steps if "action" in s)
    return {
        "pages": [[t["index"] for t in p] for p in shown[0]["placed"]],
        "over": [_over(one["document"], n) for n, one in enumerate(shown)],
        "does": {k: sorted(v) for k, v in sorted(does.items())},
    }
