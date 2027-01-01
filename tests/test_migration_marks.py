"""What reads an older release's data is marked with the release and the day it may go, and is called from marked lines
only. Past that day this prints a reminder; it never fails for it."""  # @req HA-311

from __future__ import annotations

import ast
from datetime import date
from pathlib import Path
import re
import warnings

ROOT = Path(__file__).resolve().parent.parent
MARK = re.compile(r"MIGRATION\(from \d+\.\d+\.\d+, remove after (\d{4}-\d\d-\d\d)\)")
MODULE = "from_0_4_11"


def _sources() -> dict[Path, list[str]]:
    found = [*(ROOT / "custom_components/lumilang").glob("*.py"), *(ROOT / "frontend/src").rglob("*.ts*")]
    return {path: path.read_text("utf-8").splitlines() for path in found}


def _unmarked(lines: list[str]) -> list[int]:
    """The lines that use something of the module without the mark."""
    names = {
        name.asname or name.name
        for node in ast.walk(ast.parse("\n".join(lines)))
        if isinstance(node, ast.ImportFrom) and node.module == MODULE
        for name in node.names
    }
    uses = re.compile(rf"\b({'|'.join([MODULE, *sorted(names)])})\b")
    return [n for n, line in enumerate(lines, 1) if uses.search(line) and not MARK.search(line)]


def test_every_mark_names_a_release_and_a_day() -> None:
    days = set()
    for path, lines in _sources().items():
        for n, line in enumerate(lines, 1):
            if "MIGRATION(" in line:
                mark = MARK.search(line)
                assert mark, f"{path.name}:{n}: {line.strip()}"
                days.add(date.fromisoformat(mark[1]))
    for day in sorted(days):
        if date.today() > day:
            warnings.warn(f"what is marked to go after {day} can go: see {MODULE}.py", stacklevel=1)


def test_only_marked_lines_call_what_is_to_go() -> None:
    for path, lines in _sources().items():
        if path.suffix == ".py" and path.stem != MODULE:
            assert not _unmarked(lines), path.name
        elif path.suffix != ".py":
            uses = [x for x in lines if re.search(r"design\.older\b|\bolder\?:", x)]
            assert all(map(MARK.search, uses)), path.name


def test_an_unmarked_call_is_found() -> None:
    mark = "MIGRATION(from 0.4.11, remove after 2027-07-01)"
    assert _unmarked([f"from .{MODULE} import design as old  # {mark}", "old({})"]) == [2]
