"""A check that reads the private pins reaches a verdict without them (scripts/ci_carryover.py).

Dependabot's runs, and a fork's, get no LUMILANG_READ_TOKEN, so the pin and register checks cannot build or fetch what
they compare against. Each case here builds a real repository and runs the script over it, so the git plumbing is
proved too: a diff that moves none of a check's inputs carries the base's verdict, and anything else refuses, which
makes the check fail rather than skip away as a green required check.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts/ci_carryover.py"
# Every path the two guards name, so the tree the script looks at is as complete as the repository's.
INPUTS = (
    ".github/workflows/lumilang.yml",
    "custom_components/lumilang/frontend.py",
    "custom_components/lumilang/library.py",
    "custom_components/lumilang/vendor/virtual-panel.tgz",
    "deps/lumilang.json",
    "scripts/lib_pin_check.py",
    "scripts/lumilang_build.sh",
    "scripts/vp_pin_check.py",
    "lumilang-interfaces/tools/reqtrace.py",
    "reqtrace.yml",
    "requirements.yml",
    "requirements/HA-3.md",
    "frontend/package-lock.json",
)


def commit(repo: Path, message: str) -> None:
    # Signing and hooks are off: a runner whose global git config sets either would fail these commits.
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "commit", "-q", "--no-verify", "-m", message], cwd=repo, check=True
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository holding every guard input, with one base commit."""
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    for name, value in (("user.email", "ci@example.invalid"), ("user.name", "ci")):
        subprocess.run(["git", "config", name, value], cwd=tmp_path, check=True)
    for entry in INPUTS:
        path = tmp_path / entry
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("base\n")
    commit(tmp_path, "base")
    return tmp_path


def carryover(repo: Path, guard: str, event: str = "pull_request") -> tuple[int, str]:
    """The script's exit code and what it said, run as the workflow runs it."""
    # GITHUB_STEP_SUMMARY is dropped so these runs do not write eleven verdicts into the pytest job's own summary.
    env = {key: value for key, value in os.environ.items() if key != "GITHUB_STEP_SUMMARY"}
    done = subprocess.run(
        [sys.executable, str(SCRIPT), guard],
        cwd=repo,
        env=env | {"GITHUB_EVENT_NAME": event},
        capture_output=True,
        text=True,
    )
    return done.returncode, done.stdout


def change(repo: Path, entry: str, text: str = "changed\n") -> None:
    (repo / entry).write_text(text)
    commit(repo, f"change {entry}")


@pytest.mark.parametrize("guard", ["pins", "register"])
def test_a_dependency_bump_carries_the_base_verdict_for_every_guard(repo: Path, guard: str) -> None:
    change(repo, "frontend/package-lock.json")
    code, said = carryover(repo, guard)
    assert code == 0, said
    assert "carried from" in said
    assert "does not re-check the base's own verdict" in said


@pytest.mark.parametrize(
    "entry",
    ["deps/lumilang.json", "custom_components/lumilang/vendor/virtual-panel.tgz", "scripts/vp_pin_check.py"],
)
def test_a_diff_touching_a_pin_input_refuses_so_the_check_runs_or_fails(repo: Path, entry: str) -> None:
    change(repo, entry)
    code, said = carryover(repo, "pins")
    assert code == 1
    assert entry in said and "must be checked again" in said


@pytest.mark.parametrize("entry", ["requirements.yml", "requirements/HA-3.md", "reqtrace.yml"])
def test_a_diff_touching_a_register_input_refuses(repo: Path, entry: str) -> None:
    change(repo, entry)
    code, said = carryover(repo, "register")
    assert code == 1
    assert entry in said and "must be checked again" in said


def test_an_added_req_marker_refuses_the_register_but_not_the_pins(repo: Path) -> None:
    change(repo, "frontend/package-lock.json", "# @req HA-3\n")
    code, said = carryover(repo, "register")
    assert code == 1 and "adds an @req marker" in said
    assert carryover(repo, "pins")[0] == 0


def test_a_push_to_main_never_carries(repo: Path) -> None:
    change(repo, "frontend/package-lock.json")
    code, said = carryover(repo, "pins", event="push")
    assert code == 1
    assert "no base verdict to carry" in said


def test_a_guard_whose_input_left_the_tree_refuses_instead_of_widening(repo: Path) -> None:
    (repo / "deps/lumilang.json").unlink()
    commit(repo, "the pin moves house")
    code, said = carryover(repo, "pins")
    assert code == 1
    assert "no longer in the tree" in said
