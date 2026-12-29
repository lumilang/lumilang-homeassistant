"""The e2e tests read the emulator's log while it writes it."""

from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "harness"))

from lines import whole_lines


def test_a_half_written_line_is_not_read(tmp_path):
    log = tmp_path / "emulator.log"
    log.write_text('1.0 dump {"doc": "a"}\n2.0 dump {"doc": "b", "view": {"t0.busy": 0, ')
    assert whole_lines(log) == ['1.0 dump {"doc": "a"}']
