"""The editor's own compiler (frontend/src/compile, display-fleet HA-1) against this integration's.

The browser reads the Python compiler's tables from data.json, so that must be this tree's. A templated binding's
value in the browser is the tile builder's own reading of it, shown until HA's values arrive: values.json records what
HA renders each template to for the fixture states (the clock's and a running timer's depend on the time: left out),
and frontend/test/compile.test.ts holds the browser's readings to it. The documents themselves are held to the Python
compiler by CI's `parity` job (scripts/browser_compiler.py --parity)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

from custom_components.lumilang import display as displays, spec as specs
from custom_components.lumilang.bindings import async_values, parse_bindings
from custom_components.lumilang.designs import spec_of

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts/browser_compiler.py"
VALUES = ROOT / "frontend/test/values.json"
TIMED = ("now()",)


def test_data_json_is_this_trees_compiler() -> None:
    run = subprocess.run([sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True, check=False)
    assert run.returncode == 0, run.stderr


def test_board_catalogue_fixture_is_the_boards_a_design_can_target() -> None:
    """frontend/perf/layouts.mjs fills every board of this file; it may not lag the catalogue."""
    assert json.loads((ROOT / "tests/fixtures/board_catalogue.json").read_text("utf-8")) == displays.catalogue()


async def test_template_values_as_ha_renders_them(hass) -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    from browser_compiler import FIXTURES, _context

    fx = json.loads(FIXTURES.read_text("utf-8"))
    for s in fx["states"]:
        hass.states.async_set(s["entity_id"], s["state"], s["attributes"])
    ctx = _context(fx, None)
    out: dict[str, dict[str, object]] = {}
    for board, design in (
        ("dlc35010r", "every_kind"),
        ("esp32_8048s070c", "every_kind"),
        ("dlc35010r", "camera_tiles"),
    ):
        display = displays.BOARDS[board]
        full = specs.SPEC_SCHEMA(spec_of(fx["designs"][design]))
        page, pages, got = 0, 1, {}
        while page < pages:
            screen = specs.compile_spec(full, display, ctx, None, page)
            templated = {
                k: b
                for k, b in screen["bindings"].items()
                if "template" in b and not any(t in b["template"] for t in TIMED)
            }
            got |= async_values(hass, parse_bindings(hass, templated))
            pages, page = screen["pages"], page + 1
        out[board if design == "every_kind" else f"{design}:{board}"] = dict(sorted(got.items()))
    text = json.dumps(out, ensure_ascii=False, indent=1) + "\n"
    if os.environ.get("UPDATE_VALUES"):
        VALUES.write_text(text, "utf-8")
    assert VALUES.read_text("utf-8") == text, "stale: UPDATE_VALUES=1 python -m pytest tests/test_browser_compiler.py"
