"""The e2e panel emulator reads value strings at a tap, as the panel does: `set` and `checked`."""

from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from panel_emulator import checked, number


def test_a_value_string_is_one_expression_over_state() -> None:
    assert number("{1 - on}", {"on": 1}) == 0
    assert number("{clamp(sp + 1, 5, 9)}", {"sp": 9}) == 9
    assert number(3, {}) == 3


def test_checked_reads_a_value_string_or_a_written_back_key() -> None:
    state = {"t0.on": 1, "t0.sel": 2, "t1.on": 0}
    assert checked({"checked": "{on == 1}"}, state, "t0.") is True
    assert checked({"checked": "{on == 1}"}, state, "t1.") is False
    assert checked({"checked": "{sel == 3}"}, state, "t0.") is False
    assert checked({"checked": {"$": "on"}}, state, "t0.") is True
    assert checked({}, state, "t0.") is False
