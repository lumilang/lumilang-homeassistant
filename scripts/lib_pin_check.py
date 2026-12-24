"""Fail unless the pinned ha library (library.py's LIB_HA_VERSION, LIB_HA_SHA256), the std library and the write-out
(write_out.py) are what deps/lumilang.json builds.

BUILT is scripts/lumilang_build.sh's output: lumilang-engine's lumilang/lib/ha at that pin, built by lumilang-tools'
lumilanglib. Its file must be ha-<LIB_HA_VERSION>.lib.json, hash to LIB_HA_SHA256 and equal the copy the
integration ships in custom_components/lumilang/vendor (#157). The std library and write-out.js there must be the built
ones too, byte for byte (#55). `--refresh` writes the built files there; the pin is then moved by hand.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import sys

from vp_pin_check import constants

ROOT = Path(__file__).resolve().parent.parent
LIBRARY = ROOT / "custom_components/lumilang/library.py"
COPY = ROOT / "custom_components/lumilang/vendor"
UNPINNED = ("std-*.lib.json", "write-out.js")  # held to the build alone: no constant names their bytes


def unpinned(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for pattern in UNPINNED for path in folder.glob(pattern)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("built", type=Path, help="scripts/lumilang_build.sh's output directory")
    parser.add_argument("--refresh", action="store_true", help="copy the built library to " + str(COPY))
    args = parser.parse_args()
    c = constants(LIBRARY)
    version, sha = c["LIB_HA_VERSION"], c["LIB_HA_SHA256"]
    found = sorted(args.built.glob("ha-*.lib.json"))
    if [p.name for p in found] != [f"ha-{version}.lib.json"]:
        print(f"the pin builds {', '.join(p.name for p in found) or 'no library'}, not ha-{version}.lib.json")
        return 1
    blob = found[0].read_bytes()
    built = hashlib.sha256(blob).hexdigest()
    if args.refresh:
        for old in COPY.glob("ha-*.lib.json"):
            old.unlink()
        (COPY / found[0].name).write_bytes(blob)
        for name in unpinned(COPY):
            (COPY / name).unlink()
        for name, content in unpinned(args.built).items():
            (COPY / name).write_bytes(content)
        print(f"wrote {COPY / found[0].name}: {len(blob)} B, sha256 {built}; set LIB_HA_SHA256 to it")
        return 0
    if built != sha:
        print(f"ha {version} built from deps/lumilang.json hashes to {built}, LIB_HA_SHA256 is {sha}")
        return 1
    if (COPY / found[0].name).read_bytes() != blob:
        print(f"{COPY / found[0].name} is not the built library: run with --refresh")
        return 1
    if len(unpinned(args.built)) != len(UNPINNED) or unpinned(args.built) != unpinned(COPY):
        print(f"the std library or write-out.js in {COPY} is not the built one: run with --refresh")
        return 1
    print(f"ha {version} built from deps/lumilang.json is the pin: {len(blob)} B, sha256 {sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
