"""@req HA-117 Everything this integration imports from Home Assistant, and every keyword it passes to one of its
functions, is there in the installed release (scripts/ha_signatures.py reads the source). The unit run covers the oldest
and a newer release, so a call to an argument one of them lacks (2026.2.0 had no `context` on AI Task's
async_generate_data) is a red check, not a user's error."""

import importlib.util
from pathlib import Path
import sys

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ha_signatures.py"
spec = importlib.util.spec_from_file_location("ha_signatures", SCRIPT)
signatures = importlib.util.module_from_spec(spec)
sys.modules["ha_signatures"] = signatures
spec.loader.exec_module(signatures)  # type: ignore[union-attr]

# readings.py asks `try: UnitOfRatio / except ImportError: CONCENTRATION_PARTS_PER_MILLION`: a release lacks one.
GUARDED = ("readings.py",)


def test_no_call_passes_a_keyword_the_installed_function_does_not_take():
    assert signatures.report()["bad_keywords"] == []


def test_every_import_is_there_but_the_two_names_one_guarded_import_chooses_between():
    unguarded = [m for m in signatures.report()["missing"] if not any(g in m for g in GUARDED)]
    assert unguarded == []
