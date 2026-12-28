"""A log another process is writing, read line by line."""

from __future__ import annotations

from pathlib import Path


def whole_lines(log: Path) -> list[str]:
    """Its lines, without one it has only half written."""
    return [line[:-1] for line in log.read_text().splitlines(keepends=True) if line.endswith("\n")]
