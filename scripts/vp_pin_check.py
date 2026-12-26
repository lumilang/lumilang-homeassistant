"""Fail unless the shipped renderer (custom_components/lumilang/vendor/virtual-panel.tgz) is the pinned one and is what
deps/lumilang.json builds.

Offline: the tarball hashes to frontend.py's VIRTUAL_SHA256 and its bundle.json names VIRTUAL_FW. With BUILT
(scripts/lumilang_build.sh's output): that build's bundle.json names the same sha256 for every file; its version ends in
the firmware commit, which may move without changing a file. `--refresh BUILT` copies the build in and prints the two constants to set.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "custom_components/lumilang/frontend.py"
SHIPPED = ROOT / "custom_components/lumilang/vendor/virtual-panel.tgz"


def constants(path: Path) -> dict[str, str]:
    """The module's top-level string constants, read without importing Home Assistant."""
    tree = ast.parse(path.read_text())
    return {
        t.id: n.value.value
        for n in tree.body
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
        for t in n.targets
        if isinstance(t, ast.Name)
    }


def bundle_json(blob: bytes) -> dict:
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        return json.load(tar.extractfile("bundle.json"))  # type: ignore[arg-type]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("built", type=Path, nargs="?", help="scripts/lumilang_build.sh's output directory")
    parser.add_argument("--refresh", action="store_true", help=f"copy the built renderer to {SHIPPED}")
    args = parser.parse_args()
    if args.refresh:
        blob = (args.built / "virtual-panel.tgz").read_bytes()
        SHIPPED.write_bytes(blob)
        print(f'VIRTUAL_FW = "{bundle_json(blob)["fw"]}"\nVIRTUAL_SHA256 = "{hashlib.sha256(blob).hexdigest()}"')
        return 0
    c = constants(FRONTEND)
    blob = SHIPPED.read_bytes()
    sha, meta = hashlib.sha256(blob).hexdigest(), bundle_json(blob)
    if sha != c["VIRTUAL_SHA256"]:
        print(f"{SHIPPED.name} hashes to {sha}, VIRTUAL_SHA256 is {c['VIRTUAL_SHA256']}")
        return 1
    if meta["fw"] != c["VIRTUAL_FW"]:
        print(f"{SHIPPED.name} is {meta['fw']}, VIRTUAL_FW is {c['VIRTUAL_FW']}")
        return 1
    if args.built:
        built = bundle_json((args.built / "virtual-panel.tgz").read_bytes())
        ours = {n: f["sha256"] for n, f in meta["files"].items()}
        theirs = {n: f["sha256"] for n, f in built["files"].items()}
        if ours != theirs:
            differ = sorted(n for n in ours.keys() | theirs.keys() if ours.get(n) != theirs.get(n))
            print(f"deps/lumilang.json builds {built['fw']}, shipped {meta['fw']}; files that differ: {differ}")
            print("run scripts/vp_pin_check.py --refresh BUILT and set the two constants it prints")
            return 1
    built = ", as deps/lumilang.json builds it" if args.built else ""
    print(f"the shipped renderer is {meta['fw']}: {len(blob)} B, sha256 {sha}{built}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
