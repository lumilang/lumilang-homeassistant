"""Say whether a check that reads the private pins can carry its verdict from the pull request's base.

A run without LUMILANG_READ_TOKEN (Dependabot's, a fork's) cannot fetch the private submodules or build the pinned
renderer. Where the diff touches none of a check's inputs, nothing the check reads has moved since the base, so the
check says so and passes; where the diff touches one, this refuses, and the check then fails instead of skipping away
as a green required check (display-fleet CI-14: a check that cannot run is a failure, not a skip). Either way the
verdict is written to the job summary, so a check that did not run for real is accounted for where a reader looks.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys

# Each guard: what its check claims, every path the check reads, and whether a new `@req` marker also invalidates it.
GUARDS = {
    "pins": {
        "claim": "the shipped renderer and `ha` library are what deps/lumilang.json builds",
        "inputs": (
            ".github/workflows/lumilang.yml",
            "custom_components/lumilang/frontend.py",
            "custom_components/lumilang/library.py",
            "custom_components/lumilang/vendor/",
            "deps/lumilang.json",
            "scripts/lib_pin_check.py",
            "scripts/lumilang_build.sh",
            "scripts/vp_pin_check.py",
        ),
        "markers": False,
    },
    "register": {
        "claim": "every @req marker resolves in this register and the one lumilang-interfaces pins",
        "inputs": ("lumilang-interfaces", "reqtrace.yml", "requirements.yml", "requirements/"),
        "markers": True,
    },
}


def changed_paths(base: str, head: str) -> list[str]:
    """Every path the diff touches, as git names it (a submodule as its own path)."""
    diff = subprocess.run(["git", "diff", "--name-only", base, head], capture_output=True, text=True, check=True)
    return [line for line in diff.stdout.splitlines() if line]


def reads_input(path: str, inputs: tuple[str, ...]) -> bool:
    """Whether a changed path is one of the check's inputs, or lies inside one of its folders."""
    return any(path == entry or path.startswith(entry if entry.endswith("/") else entry + "/") for entry in inputs)


def adds_marker(base: str, head: str) -> bool:
    """An added `@req` line needs the register check even where the register files themselves stand still."""
    diff = subprocess.run(["git", "diff", "-U0", base, head], capture_output=True, text=True, check=True)
    return any(
        line.startswith("+") and not line.startswith("+++") and "@req" in line for line in diff.stdout.splitlines()
    )


def absent_inputs(guard: dict) -> list[str]:
    """Inputs this tree no longer holds: a renamed or deleted one would widen the carry without anyone noticing."""
    return [entry for entry in guard["inputs"] if not Path(entry.rstrip("/")).exists()]


def say(lines: list[str]) -> None:
    """Print the verdict and put it in the job summary, so a check that did not run for real is still accounted for."""
    text = "\n".join(lines)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf8") as handle:
            handle.write(f"```\n{text}\n```\n")


def verdict(name: str, guard: dict, base: str, head: str) -> tuple[bool, list[str]]:
    """Whether the check can be carried, and the lines that state why."""
    # Only a pull request has a base whose own run decided this; a push to main checks for real.
    event = os.environ.get("GITHUB_EVENT_NAME", "pull_request")
    if event != "pull_request":
        return False, [f"{name}: a {event} has no base verdict to carry, so the check runs."]
    absent = absent_inputs(guard)
    if absent:
        return False, [
            f"{name}: {', '.join(absent)} is no longer in the tree, so this guard has stopped covering the check.",
            "Correct the paths in scripts/ci_carryover.py before relying on it again.",
        ]
    touched = sorted(path for path in changed_paths(base, head) if reads_input(path, guard["inputs"]))
    if touched:
        return False, [f"{name}: the diff changes {', '.join(touched)}, so {guard['claim']} must be checked again."]
    if guard["markers"] and adds_marker(base, head):
        return False, [f"{name}: the diff adds an @req marker, so {guard['claim']} must be checked again."]
    base_sha = subprocess.run(["git", "rev-parse", base], capture_output=True, text=True, check=True).stdout.strip()
    return True, [
        f"{name}: carried from {base_sha}.",
        f"That {guard['claim']} is what the base was checked for, and the diff moves none of its inputs:",
        *(f"  {entry}" for entry in guard["inputs"]),
        "This states what did not change; it does not re-check the base's own verdict.",
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("guard", choices=sorted(GUARDS), help="the check whose verdict would be carried")
    parser.add_argument(
        "--base",
        default="HEAD^1",
        help="the commit to carry from; a pull request is checked out as its merge commit, so its first parent",
    )
    parser.add_argument("--head", default="HEAD", help="the commit under test")
    args = parser.parse_args()
    carried, lines = verdict(args.guard, GUARDS[args.guard], args.base, args.head)
    say(lines)
    return 0 if carried else 1


if __name__ == "__main__":
    sys.exit(main())
