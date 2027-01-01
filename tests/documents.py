"""Every document the integration builds from its own emitters, by label, for the dialect and pin tests.

The fixture designs (tests/fixtures/browser_compiler.json) on every board, page by page and in each glass's colours,
one tile of every kind (tests/golden), the alert and identify layers, and the starter screens. Documents are the
compiler's own form: what `dialect.for_board` is given before a board's announce decides."""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
from typing import Any

from custom_components.lumilang import (
    alerts,
    display as displays,
    identify,
    library,
    styles,
    templates,
    theme as looks,
    tiles,
)
from custom_components.lumilang.designs import spec_of
from custom_components.lumilang.spec import SPEC_SCHEMA, Context, compile_spec

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests/golden"
FX = json.loads((ROOT / "tests/fixtures/browser_compiler.json").read_text("utf-8"))
LIB = library.Library.parse(
    (ROOT / f"custom_components/lumilang/vendor/ha-{library.LIB_HA_VERSION}.lib.json").read_bytes()
)
# A glass's colours: an HA look worn dark or light, the seed look's message, or none.
GLASSES = {
    "dark": looks.message(None, "dark"),
    "light": looks.message(None, "light"),
    "seed": {"seed": "#009ac7"},
    None: None,
}

ALERTS = {
    "bare": {"title": "Door", "buttons": []},
    "flash": {"title": "Door", "text": "Someone is at the door", "buttons": [], "flash": True, "icon": "bell"},
    "answers": {"title": "Door", "text": "Open it?", "buttons": [{"title": "Open", "action": "open"}], "icon": "bell"},
    "camera": {"title": "Door", "text": "Front", "buttons": [], "camera": True, "flash": True},
}


def context(lib: library.Library | None = LIB, design: str = "") -> Context:
    """The fixture house: its entities with their devices, its words, scripts and outlines."""
    entities = {
        s["entity_id"]: tiles.Entity(
            s["entity_id"],
            s["attributes"].get("friendly_name") or s["entity_id"],
            s["attributes"].get("icon"),
            s["attributes"].get("device_class"),
            dict(s["attributes"]),
        )
        for s in FX["states"]
    }
    for entity_id, at in FX["registry"]["entities"].items():  # its device, as spec.py `_devices_of`
        device = FX["registry"]["devices"][at["device_id"]]
        entities[entity_id].device_id = at["device_id"]
        entities[entity_id].device = device.get("name_by_user") or device["name"]
    texts = tiles.TEXTS | FX["texts"] | FX["design_texts"].get(design, {})
    return Context(entities, FX["translations"], FX["temp_unit"], texts, lib, FX["scripts"], outlines=FX["outlines"])


def documents() -> dict[str, dict[str, Any]]:
    """{label: document}; deterministic, so a digest of each can be pinned."""
    out: dict[str, dict[str, Any]] = {}
    plain = displays.BOARDS["dlc35010r"]
    boards = {b["id"]: displays.BOARDS[b["id"]] for b in displays.catalogue()}
    boards["dlc35010r+caps"] = replace(plain, caps=frozenset(library.CAPS | {"mdi", styles.SOFT_CAP}))
    for name, design in FX["designs"].items():
        ctx, full = context(design=name), SPEC_SCHEMA(spec_of(design))
        for board, glass in boards.items():
            for worn in FX["glasses"].get(name, [None]):
                page, pages = 0, 1
                while page < pages:
                    screen = compile_spec(full, glass, ctx, None, page, GLASSES[worn])
                    out[f"design:{name}:{board}:{worn}:{page}"] = screen["document"]
                    page, pages = page + 1, screen["pages"]
    for path in sorted(GOLDEN.glob("*.json")):
        golden = json.loads(path.read_text("utf-8"))
        for n, screen in enumerate(golden.get("screens", [golden])):
            out[f"golden:{path.stem}:{n}"] = screen["document"]
    for board, glass in displays.BOARDS.items():
        glass = replace(glass, caps=frozenset(library.CAPS | {"mdi"}))
        for variant, data in ALERTS.items():
            out[f"alert:{board}:{variant}"] = {"layers": [alerts.layer({"flash": False, **data}, glass, "OK")]}
        out[f"identify:{board}"] = {"layers": [identify.layer("Kitchen", "tap")]}
        for template, options in (
            ("lights", {"entities": ["light.bed_light", "light.kitchen_lights"]}),
            ("climate", {"entity": "climate.heatpump"}),
            ("media", {"entity": "media_player.living_room"}),
        ):
            spec = templates.build(template, options)
            out[f"starter:{template}:{board}"] = compile_spec(spec, glass, Context())["document"]
    return out
