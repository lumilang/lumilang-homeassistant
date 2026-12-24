"""What ships (custom_components/lumilang: the integration, its bundles, a HACS or release package) carries no test
or debug machinery: no touch-surface overlay or its helper (they stay in display-fleet-private), no test hooks."""

from __future__ import annotations

from pathlib import Path

import pytest

SHIPPED = Path(__file__).resolve().parents[1] / "custom_components" / "lumilang"
# Markers of test-only or debug code: the private touch overlay and helper, harness hooks, maps, fixtures.
FORBIDDEN = (
    "data-lumilang-",
    "lumilang_touch",
    "touch_surfaces",
    "window.__api",
    "__df_test",
    "fake-bundle",
    "sourceMappingURL",
)


@pytest.mark.parametrize("path", sorted(SHIPPED.rglob("*.js")) + sorted(SHIPPED.rglob("*.py")), ids=lambda p: p.name)
def test_no_test_or_debug_machinery_ships(path):
    text = path.read_text(errors="replace")
    assert [m for m in FORBIDDEN if m in text] == []


def test_no_test_files_ship():
    assert [
        p.name for p in SHIPPED.rglob("*") if p.name.startswith("test_") or p.name.endswith((".test.ts", ".map"))
    ] == []
