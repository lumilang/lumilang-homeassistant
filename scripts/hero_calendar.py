"""The hero-calendar example's document, copied unchanged into the integration: the e-paper calendar screen (UI-117).

    python scripts/hero_calendar.py --check      # exit 1 unless the document is the pinned one
    python scripts/hero_calendar.py --from <display-fleet checkout> [--commit SHA]
                                                 # copy it from that commit, re-pin

The document is copied from a checkout at a commit and held to the sha256 recorded below, which only `--from` writes
(REG-7: fetched at a pin, never edited here). The scenarios (tests/fixtures/hero_calendar) are this repository's own,
with made-up events and dates; tests/test_calendar_screen.py holds `state_for` to each one's state.
`custom_components/lumilang/calendar_screen.py` reads the document and computes the state.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
SOURCE = "lumilang/examples/hero-calendar"
# file -> the folder it is copied into
TARGETS = {
    "hero-calendar.lumi.json": ROOT / "custom_components/lumilang/hero_calendar",
}
# The pin: display-fleet's commit and each file's sha256 there. Written by --from; edit nothing here by hand.
COMMIT = "5de0412169c34e2d2811af21f6323f1564cbdb1a"
SHA256 = {
    "hero-calendar.lumi.json": "f0b9da89a42eaaa77694c0207f4609e6ca35d7f7caa18befb792b6693ab4397f",
}


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check() -> list[str]:
    """What differs from the pin, in words; empty when the document is display-fleet's at COMMIT."""
    out = []
    for name, folder in TARGETS.items():
        path = folder / name
        if not path.exists():
            out.append(f"{path.relative_to(ROOT)} is missing")
        elif _digest(path.read_bytes()) != SHA256[name]:
            out.append(f"{path.relative_to(ROOT)} is not display-fleet@{COMMIT[:8]}'s {SOURCE}/{name}")
    return out


def copy(checkout: Path, commit: str) -> None:
    """The document from `checkout` at `commit`, unchanged, and the pin in this script rewritten to it."""
    sha = subprocess.run(
        ["git", "-C", str(checkout), "rev-parse", "--verify", f"{commit}^{{commit}}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    digests = {}
    for name, folder in TARGETS.items():
        data = subprocess.run(
            ["git", "-C", str(checkout), "show", f"{sha}:{SOURCE}/{name}"], check=True, capture_output=True
        ).stdout
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
        digests[name] = _digest(data)
    me = Path(__file__)
    text = re.sub(r'^COMMIT = "[0-9a-f]*"$', f'COMMIT = "{sha}"', me.read_text(), count=1, flags=re.M)
    for name, digest in digests.items():
        text = re.sub(rf'^(    "{re.escape(name)}": )"[^"]*",$', rf'\g<1>"{digest}",', text, count=1, flags=re.M)
    me.write_text(text)
    print(
        f"the hero calendar at display-fleet@{sha[:8]} in "
        + ", ".join(str(folder.relative_to(ROOT)) for folder in TARGETS.values())
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail unless the document is the pinned one")
    parser.add_argument("--from", dest="checkout", type=Path, help="a display-fleet checkout to copy it from")
    parser.add_argument("--commit", default=COMMIT, help="the display-fleet commit to copy (default: the pinned one)")
    args = parser.parse_args()
    if args.checkout:
        copy(args.checkout, args.commit)
        return 0
    wrong = check()
    for line in wrong:
        print(line, file=sys.stderr)
    if wrong:
        print(
            f"refresh with: python scripts/hero_calendar.py --from <display-fleet checkout> --commit {COMMIT}",
            file=sys.stderr,
        )
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
