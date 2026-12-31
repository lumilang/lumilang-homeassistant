#!/usr/bin/env python3
"""The release asset: custom_components/lumilang as lumilang.zip, its files at the zip's root (HACS `zip_release`).

    python3 scripts/release_zip.py OUT.zip [--tag vX.Y.Z]

The same tree gives the same bytes. `.installed-from` (commit, then the tag or branch) goes in with it, so Displays →
Panels and the diagnostics name what is installed. With --tag the tag must be `v` and manifest.json's version.
@req HA-98
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "custom_components" / "lumilang"
# The camera simulator is a test tool and never ships: its domain in a released file refuses the release. @req PLG-99
TEST_ONLY = b"fake_camera"
FIXED_TIME = (2026, 1, 1, 0, 0, 0)
# Built from frontend/, not committed (scripts/build_frontend.sh); a zip without them has no Displays page: refused.
BUILT = ("frontend/displays.js", "frontend/editor.js")
LEGAL = ("LICENSE", "NOTICE")  # zip entries carry no build time, so two builds of one tree are identical


def version() -> str:
    return json.loads((SOURCE / "manifest.json").read_text("utf-8"))["version"]


def files() -> list[Path]:
    """Every file of the integration but caches; a symlink is refused, since a zip would drop or follow it."""
    found = []
    for path in sorted(SOURCE.rglob("*")):
        if "__pycache__" in path.parts or path.relative_to(SOURCE).as_posix() in (".installed-from", *LEGAL):
            continue
        if path.is_symlink():
            raise SystemExit(f"{path.relative_to(SOURCE)} is a symlink; the release copies files only")
        if path.is_file():
            if TEST_ONLY in path.relative_to(SOURCE).as_posix().encode() or TEST_ONLY in path.read_bytes():
                raise SystemExit(f"{path.relative_to(SOURCE)} names the test-only {TEST_ONLY.decode()}; it never ships")
            found.append(path)
    return found


def provenance(tag: str | None) -> str:
    commit = (
        os.environ.get("GITHUB_SHA")
        or subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    )
    ref = (
        tag
        or os.environ.get("GITHUB_REF_NAME")
        or subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "--abbrev-ref", "HEAD"], text=True).strip()
    )
    return f"{commit}\n{ref}\n"


def build(out: Path, tag: str | None) -> int:
    if tag is not None and tag != f"v{version()}":
        raise SystemExit(f"tag {tag} is not v{version()}, the version manifest.json holds; bump one of them")
    for name in BUILT:
        if not (SOURCE / name).is_file():
            raise SystemExit(
                f"{name} is not built; run scripts/build_frontend.sh first (the release carries it, git does not)"
            )
    out.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:

        def add(name: str, data: bytes) -> None:
            entry = zipfile.ZipInfo(name, FIXED_TIME)
            entry.external_attr = 0o644 << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, data)

        for path in files():
            add(path.relative_to(SOURCE).as_posix(), path.read_bytes())
            count += 1
        # The licence and the third-party notices travel with every copy, as the AGPL and the MIT parts ask.
        for name in LEGAL:
            add(name, (ROOT / name).read_bytes())
        add(".installed-from", provenance(tag).encode())
    print(f"{out}: lumilang {version()}, {count} files, {out.stat().st_size} B")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--tag")
    arguments = parser.parse_args()
    return build(arguments.out, arguments.tag)


if __name__ == "__main__":
    sys.exit(main())
