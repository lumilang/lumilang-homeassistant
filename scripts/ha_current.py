#!/usr/bin/env python3
"""HA-139: fails when a Home Assistant month release is out that the tests do not run.

    scripts/ha_current.py            read PyPI, compare with harness/stack.py's LATEST
    scripts/ha_current.py FILE.json  the same from a saved PyPI answer (the tests)

Exit 1 names the newest stable release and what to change; exit 0 says what is tested. A patch release inside the tested
month is said but does not fail. pytest-homeassistant-custom-component's newest Home Assistant is said too: the pytest
jobs cannot move past it.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
STABLE = re.compile(r"^(\d{4})\.(\d{1,2})\.(\d+)$")


def newest(index: dict) -> tuple[int, int, int]:
    """The newest stable release of a PyPI answer that was not yanked."""
    found = [
        tuple(map(int, m.groups()))
        for v, files in index["releases"].items()
        if (m := STABLE.match(v)) and files and not all(f.get("yanked") for f in files)
    ]
    return max(found)


def fetch(name: str) -> dict:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/json", timeout=30) as answer:
        return json.load(answer)


def verdict(index: dict, tested: str) -> tuple[bool, str]:
    top = newest(index)
    mine = tuple(map(int, tested.split(".")))
    text = ".".join(map(str, top))
    if top[:2] > mine[:2]:
        return False, (
            f"Home Assistant {text} is out; the tests run {tested}. Move LATEST (and PREVIOUS) in harness/stack.py "
            "with the image digest, the matrices in .github/workflows/e2e.yml and soak.yml, and store-e2e.yml."
        )
    if top > mine:
        return True, f"Home Assistant {text} is out; the tests run {tested}, the same month (a patch, not a failure)."
    return True, f"Home Assistant {text} is the newest; the tests run {tested}."


def main() -> int:
    tested = re.search(r'^LATEST = "([^"]+)"', (ROOT / "harness" / "stack.py").read_text(), re.M)[
        1
    ]  # no import: no packages here
    index = json.loads(Path(sys.argv[1]).read_text()) if len(sys.argv) > 1 else fetch("homeassistant")
    ok, said = verdict(index, tested)
    print(said)
    if len(sys.argv) < 2:
        try:
            phcc = fetch("pytest-homeassistant-custom-component")["info"]["requires_dist"] or []
            print(
                "pytest-homeassistant-custom-component supports:",
                next((r for r in phcc if r.startswith("homeassistant==")), "?"),
            )
        except OSError as error:  # said, never a failure of this check
            print(f"pytest-homeassistant-custom-component unread: {error}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
