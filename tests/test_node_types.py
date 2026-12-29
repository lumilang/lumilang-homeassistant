"""HA-181: the element types Home Assistant accepts are the engine's, and a screen with a text field is not refused."""

from __future__ import annotations

import json
import re

from custom_components.lumilang.lumilang import NODE_TYPES, parse_document
from custom_components.lumilang.write_out import SCRIPT


def test_a_screen_with_a_text_field_is_accepted():
    doc = {"lumilang": 1, "id": "t", "root": {"type": "col", "children": [{"type": "input", "id": "i"}]}}
    assert parse_document(json.dumps(doc))["root"]["children"][0]["type"] == "input"


def test_the_types_are_the_vendored_engines():
    """A type the engine learns fails here, not for a person whose screen file uses it."""
    import quickjs

    text, found = re.subn(
        r"var (\w+)=\{\$schema", r"var \1=globalThis.SCHEMA={$schema", SCRIPT.read_text("utf-8"), count=1
    )
    assert found == 1
    engine = quickjs.Context()
    engine.eval(text)
    defs = json.loads(engine.eval("JSON.stringify(SCHEMA)"))["$defs"]
    engine_types = {k.split("_", 1)[1] for k in defs if k.startswith("node_")}
    assert engine_types == NODE_TYPES
