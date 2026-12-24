"""display-fleet's weather-epaper example, copied unchanged into the integration: the e-paper weather screen (HA-67).

    python scripts/weather_screen.py --check      # exit 1 unless the files are the pinned ones
    python scripts/weather_screen.py --from <display-fleet checkout> [--commit SHA]
                                                  # copy them from that commit, re-pin

The screen is the example's three files: the LumiLang document, its bindings and its state. display-fleet is private, so
CI does not fetch it; the files are copied from a checkout at a commit and held to the sha256 recorded below, which only
`--from` writes (display-fleet REG-7: fetched at a pin, never edited here; the lumilang-theme files are held the same
way). `custom_components/lumilang/weather_screen.py` reads them and binds the screen to a weather entity.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "custom_components/lumilang/weather_epaper"
SOURCE = "lumilang/examples/weather-epaper"
FILES = ("weather-epaper.lumi.json", "weather-epaper.bindings.json", "weather-epaper.state.json")
# The pin: display-fleet's commit and each file's sha256 there. Written by --from; edit nothing here by hand.
COMMIT = "00f4c51974fcd4892eeb49e52f828db56fd97050"
SHA256 = {
    "weather-epaper.lumi.json": "fab5e41ca5804216541dd6201119cbe046e00a247cec5f9bfeca4a72c041b3fa",
    "weather-epaper.bindings.json": "081265996e90a04c11ceba6d8374011bd757725cd4612c5863720f79bbb29eb0",
    "weather-epaper.state.json": "6a3c9ea4b4655b95d77c8311932a7c17851ce15db027a43d1f10c7a0cf56a422",
}


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check() -> list[str]:
    """What differs from the pin, in words; empty when the files are display-fleet's at COMMIT."""
    out = []
    for name in FILES:
        path = TARGET / name
        if not path.exists():
            out.append(f"{path.relative_to(ROOT)} is missing")
        elif _digest(path.read_bytes()) != SHA256[name]:
            out.append(f"{path.relative_to(ROOT)} is not display-fleet@{COMMIT[:8]}'s {SOURCE}/{name}")
    return out


def copy(checkout: Path, commit: str) -> None:
    """Each file from `checkout` at `commit`, unchanged, and the pin in this script rewritten to it."""
    sha = subprocess.run(
        ["git", "-C", str(checkout), "rev-parse", "--verify", f"{commit}^{{commit}}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    TARGET.mkdir(parents=True, exist_ok=True)
    digests = {}
    for name in FILES:
        data = subprocess.run(
            ["git", "-C", str(checkout), "show", f"{sha}:{SOURCE}/{name}"], check=True, capture_output=True
        ).stdout
        (TARGET / name).write_bytes(data)
        digests[name] = _digest(data)
    me = Path(__file__)
    text = re.sub(r'^COMMIT = "[0-9a-f]*"$', f'COMMIT = "{sha}"', me.read_text(), count=1, flags=re.M)
    for name, digest in digests.items():
        text = re.sub(rf'^(    "{re.escape(name)}": )"[^"]*",$', rf'\g<1>"{digest}",', text, count=1, flags=re.M)
    me.write_text(text)
    print(f"the weather screen at display-fleet@{sha[:8]} in {TARGET.relative_to(ROOT)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail unless the files are the pinned ones")
    parser.add_argument("--from", dest="checkout", type=Path, help="a display-fleet checkout to copy them from")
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
            f"refresh with: python scripts/weather_screen.py --from <display-fleet checkout> --commit {COMMIT}",
            file=sys.stderr,
        )
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
