"""The tiles made from tile_kinds.json.  @req HA-313"""

from __future__ import annotations

import json

import pytest

from custom_components.lumilang import tile_kinds, tiles


@pytest.mark.parametrize("bound", ["{{ 1 }}", "30", None])
def test_a_text_a_device_reports_never_stands_in_a_template(bound):
    """Its bounds are written into the service call's templates: only a number is taken, anything else is the default."""
    e = tiles.Entity("humidifier.h", "H", attributes={"humidity": 40, "min_humidity": bound, "max_humidity": bound})
    t = tile_kinds.build("fan", tiles.Build("t0", e, "2x1", 60.0, "H", "mdi:x"))
    sent = json.dumps(t.actions["t0.lvl"])
    assert "{{ 1 }}" not in sent and ", 0 | int] | max, 100 | int] | min" in sent
