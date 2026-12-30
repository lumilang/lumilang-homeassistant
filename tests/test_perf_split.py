"""@req HA-139 The browser checks of frontend/perf run in parallel parts (frontend/perf/parts.json; the matrix job
perf-part in .github/workflows/test.yml); the required job `perf` is green only when every part is. No check is lost:
each call of the old single job is in a part, and a new check file in frontend/perf that is in none fails this test."""

import json
from pathlib import Path
import re

import yaml

ROOT = Path(__file__).resolve().parent.parent
PERF = ROOT / "frontend" / "perf"
PARTS = json.loads((PERF / "parts.json").read_text())["parts"]
WORKFLOW = yaml.safe_load((ROOT / ".github" / "workflows" / "test.yml").read_text())
COMMANDS = [c["run"] for cmds in PARTS.values() for c in cmds]

# The calls of the old job `perf` (2026-12-30), same commands and arguments; aifit is split by --lang, the two together
# are the old call. Taking a check out is done here, on purpose, in the pull request that says why.
BEFORE = [
    "npm run perf -- --check",
    "node perf/idle10.mjs",
    "node perf/dnd.mjs",
    "node perf/firstpicture.mjs --check",
    "node perf/touch.mjs",
    "node perf/layouts.mjs",
    "node perf/aifit.mjs --lang en",
    "node perf/aifit.mjs --lang de",
    "node perf/room.mjs",
    "node perf/navigation.mjs --check",
    "node perf/placement.mjs",
    "node perf/placement.mjs --phone",
    "node perf/resize.mjs",
    "node perf/resize.mjs --phone",
    "node perf/scrollers.mjs",
    "node perf/themes.mjs",
    "node perf/libtile.mjs",
    "node perf/epaper.mjs",
    "node perf/setup.mjs --out perf/out/setup",
    "node perf/pseudo.mjs",
    "bash perf/edges.sh",
]
# The old `if:` of each: a check that ran after an earlier failure still does.
RUNS_AFTER_FAILURE = {
    "node perf/idle10.mjs": "always",
    "node perf/firstpicture.mjs --check": "not-cancelled",
    "node perf/touch.mjs": "not-cancelled",
    "node perf/pseudo.mjs": "not-cancelled",
    "bash perf/edges.sh": "not-cancelled",
}


def test_every_call_of_the_old_job_is_in_exactly_one_part():
    assert sorted(COMMANDS) == sorted(BEFORE), "a call was added, dropped or changed: update BEFORE in the same PR"


def test_a_call_keeps_its_old_condition():
    for cmd, when in RUNS_AFTER_FAILURE.items():
        [entry] = [c for cmds in PARTS.values() for c in cmds if c["run"] == cmd]
        assert entry.get("when") == when, cmd
    for cmds in PARTS.values():
        for c in cmds:
            assert c.get("when", "success") == RUNS_AFTER_FAILURE.get(c["run"], "success"), c["run"]


def test_every_check_file_is_in_a_part():
    """A file of frontend/perf is in a part, or run by another job, or a helper another file imports."""
    named = " ".join(COMMANDS) + (PERF / "edges.sh").read_text()
    elsewhere = " ".join(p.read_text() for p in (ROOT / ".github" / "workflows").glob("*.yml") if p.name != "test.yml")
    elsewhere += (ROOT / ".github" / "workflows" / "test.yml").read_text().split("  perf-part:")[0]
    elsewhere += " ".join(p.read_text() for p in (ROOT / "scripts").glob("*.py"))
    named += " perf/part.mjs perf/run.mjs"  # the runner itself; run.mjs is what `npm run perf` runs
    sources = {p.name: p.read_text() for p in PERF.glob("*.mjs")}
    for name in sorted(sources):
        pattern = rf"""from\s+["']\./{re.escape(name)}["']"""
        imported = any(re.search(pattern, text) for other, text in sources.items() if other != name)
        placed = f"perf/{name}" in named or f"perf/{name}" in elsewhere or imported
        assert placed, f"frontend/perf/{name} is in no part of frontend/perf/parts.json: add it, or CI never runs it"


def test_the_two_languages_of_aifit_are_both_run():
    langs = sorted(m.group(1) for c in COMMANDS if (m := re.fullmatch(r"node perf/aifit\.mjs --lang (\w+)", c)))
    assert langs == ["de", "en"]
    languages = re.search(r'\["en", "de"\]\.filter', (PERF / "aifit.mjs").read_text())
    assert languages, "aifit's languages changed: list them in parts.json"


def test_edges_runs_every_board_and_the_merge():
    script = (PERF / "edges.sh").read_text()
    boards = re.search(r"BOARDS = \{([^}]*)\}", (PERF / "edges.mjs").read_text()).group(1)
    for board in re.findall(r"(\w+):\s*['\"]", boards):
        assert board in script, f"edges.sh does not run {board}"
    assert "--merge" in script


def test_the_workflow_runs_each_part_and_the_required_job_needs_all():
    jobs = WORKFLOW["jobs"]
    assert jobs["perf-part"]["strategy"]["matrix"]["part"] == list(PARTS), "matrix and parts.json differ"
    assert jobs["perf-part"]["strategy"]["fail-fast"] is False
    assert jobs["perf-part"]["name"] != "perf"
    perf = jobs["perf"]
    assert perf["needs"] == "perf-part" and perf["if"] == "${{ always() }}", "`perf` runs always, needs every part"
    assert [s["run"] for s in perf["steps"]] == ['test "${{ needs.perf-part.result }}" = success']
    uploads = [s for s in jobs["perf-part"]["steps"] if "upload-artifact" in str(s.get("uses"))]
    assert [u["with"]["name"] for u in uploads] == ["perf-${{ matrix.part }}"]
    assert "node perf/part.mjs ${{ matrix.part }}" in [s.get("run") for s in jobs["perf-part"]["steps"]]
