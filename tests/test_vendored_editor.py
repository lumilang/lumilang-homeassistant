"""The vendored checker and language server are what their pin says (scripts/lumilang_editor.py)."""

import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "lumilang_editor", Path(__file__).parents[1] / "scripts/lumilang_editor.py"
)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def test_the_editor_copy_is_its_pin():
    assert MOD.drift() == []
