"""Every document the integration builds from its own emitters, by label, for the dialect and pin tests.

The compiler's fixture designs on every board (scripts/browser_compiler.py's cases, what the editor's twin is held to),
one tile of every kind (tests/golden), the alert and identify layers, and the starter screens. Documents are the
compiler's own form: what `dialect.for_board` is given before a board's announce decides."""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import sys
from typing import Any

from custom_components.lumilang import alerts, display as displays, identify, library, templates
from custom_components.lumilang.spec import Context, compile_spec

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests/golden"

ALERTS = {
    "bare": {"title": "Door", "buttons": []},
    "flash": {"title": "Door", "text": "Someone is at the door", "buttons": [], "flash": True, "icon": "bell"},
    "answers": {"title": "Door", "text": "Open it?", "buttons": [{"title": "Open", "action": "open"}], "icon": "bell"},
    "camera": {"title": "Door", "text": "Front", "buttons": [], "camera": True, "flash": True},
}


def documents() -> dict[str, dict[str, Any]]:
    """{label: document}; deterministic, so a digest of each can be pinned."""
    sys.path.insert(0, str(ROOT / "scripts"))
    from browser_compiler import cases

    out: dict[str, dict[str, Any]] = {}
    for name, runs in cases().items():
        for run in runs:
            for page, screen in enumerate(run["screens"]):
                out[f"design:{name}:{run['board']}:{run['glass']}:{page}"] = screen["document"]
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
