"""@req HA-139 The browser tests run in two parallel parts a Home Assistant version (.github/workflows/e2e.yml reads
tests/e2e/split.json); every test file of tests/e2e is in exactly one part, so a new file cannot stay unrun."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPLIT = json.loads((ROOT / "tests" / "e2e" / "split.json").read_text())


def test_every_e2e_test_file_runs_in_exactly_one_part():
    on_disk = sorted(f"tests/e2e/{p.name}" for p in (ROOT / "tests" / "e2e").rglob("test_*.py") if p.parent.name == "e2e")
    assert not [p for p in (ROOT / "tests" / "e2e").rglob("test_*.py") if p.parent.name != "e2e"], "a test file in a subfolder"
    listed = SPLIT["a"] + SPLIT["b"]
    assert sorted(listed) == on_disk, "a test file is in neither part, in both, or no longer exists: update tests/e2e/split.json"
    assert set(SPLIT) == {"a", "b"} and SPLIT["a"] and SPLIT["b"]


def test_the_workflow_runs_each_part_and_keeps_the_required_check_names():
    workflow = (ROOT / ".github" / "workflows" / "e2e.yml").read_text()
    assert 'tests/e2e/split.json' in workflow and "${{ matrix.part }}" in workflow
    for required in ("e2e (HA 2026.2.0)", "e2e (HA 2026.9.4)", "e2e (current)"):
        assert f"name: {required}\n" in workflow, f"no job reports {required}"
