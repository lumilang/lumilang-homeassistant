"""Each copy this repository holds of another LumiLang repository, against that repository's main.

    python3 scripts/vendor_fresh.py --built BUILT --tools TOOLS --interfaces SHA [--report FILE]
    python3 scripts/vendor_fresh.py --write-while TOOLS      # re-cut tests/fixtures/lumilang_while.schema.json

BUILT is scripts/lumilang_build.sh's output for lumilang-firmware's main, TOOLS a lumilang-tools checkout of main and
SHA lumilang-interfaces' main. A copy is behind when main would change its bytes; a new commit that builds the same
files is not. Exit 0 when every copy is fresh, 3 when one is behind (the report says which and how to refresh), else
an error. CI holds the pins on every push: vp_pin_check.py, lib_pin_check.py, lumilang_theme.py --check.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile

from lib_pin_check import COPY, unpinned
import lumilang_theme
from vp_pin_check import SHIPPED, bundle_json

ROOT = Path(__file__).resolve().parent.parent
WHILE = ROOT / "tests/fixtures/lumilang_while.schema.json"
SCHEMA = "packages/lumilangcheck/lumilang.schema.json"
BEHIND = 3
FRESH = "Every copy is fresh."  # the report's whole text then; vendor-fresh.yml closes its issue on it


def file_hashes(blob: bytes) -> dict[str, str]:
    """The sha256 of every file in a virtual-panel tarball but bundle.json, which names the firmware commit."""
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        return {
            member.name: hashlib.sha256(tar.extractfile(member).read()).hexdigest()  # type: ignore[union-attr]
            for member in tar.getmembers()
            if member.isfile() and member.name != "bundle.json"
        }


def while_cut(tools: Path) -> str:
    """The fixture cut from TOOLS' schema: `while` and every definition it reaches, its own `while_entry` kept."""
    schema = json.loads((tools / SCHEMA).read_text())
    fixture = json.loads(WHILE.read_text())
    kept = {"while_entry": fixture["$defs"]["while_entry"]}  # an entry's `state` is also a value string here
    commit = subprocess.run(
        ["git", "-C", str(tools), "rev-parse", "--short=7", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()
    definitions: dict = {}
    wanted = ["while"]
    while wanted:
        name = wanted.pop()
        if name not in definitions:
            definitions[name] = kept.get(name, schema["$defs"][name])
            wanted += re.findall(r"#/\$defs/([\w-]+)", json.dumps(definitions[name]))
    fixture["$comment"] = re.sub(r"lumilang-tools@[0-9a-f]+", f"lumilang-tools@{commit}", fixture["$comment"])
    fixture["$defs"] = dict(sorted(definitions.items()))
    return json.dumps(fixture, indent=2, ensure_ascii=False) + "\n"


def behind(built: Path, tools: Path, interfaces: str) -> list[str]:
    """One line per copy that main would change, with the command that refreshes it."""
    lines = []
    shipped, made = SHIPPED.read_bytes(), (built / "virtual-panel.tgz").read_bytes()
    ours, theirs = file_hashes(shipped), file_hashes(made)
    differ = sorted(name for name in ours.keys() | theirs.keys() if ours.get(name) != theirs.get(name))
    if differ:
        lines.append(
            f"- virtual-panel.tgz is {bundle_json(shipped)['fw']}, firmware main builds {bundle_json(made)['fw']}"
            f" ({', '.join(differ)} differ): set the commit in deps/lumilang.json's source to"
            f" {bundle_json(made)['commit']}, then"
            " `scripts/lumilang_build.sh FIRMWARE OUT && scripts/vp_pin_check.py OUT --refresh`, then set the two"
            " constants it prints"
        )
    ours = {path.name: path.read_bytes() for path in COPY.glob("ha-*.lib.json")} | unpinned(COPY)
    theirs = {path.name: path.read_bytes() for path in built.glob("ha-*.lib.json")} | unpinned(built)
    if ours != theirs:
        differ = sorted(name for name in ours.keys() | theirs.keys() if ours.get(name) != theirs.get(name))
        lines.append(
            f"- firmware main builds other bytes for {', '.join(differ)} in custom_components/lumilang/vendor:"
            " `scripts/lib_pin_check.py OUT --refresh`, and set LIB_HA_VERSION and LIB_HA_SHA256 if the ha library"
            " moved"
        )
    source = tools / lumilang_theme.SOURCE
    stale = [
        name
        for name in lumilang_theme.FILES
        if hashlib.sha256((source / name).read_bytes()).hexdigest() != lumilang_theme.SHA256[name]
    ]
    if stale:
        lines.append(
            f"- frontend/src/vendor/lumilang-theme ({', '.join(stale)}) is behind lumilang-tools main:"
            " `scripts/lumilang_theme.py --from TOOLS --commit origin/main && scripts/lumilang_theme.py`"
        )
    if json.loads(while_cut(tools))["$defs"] != json.loads(WHILE.read_text())["$defs"]:
        lines.append(
            f"- {WHILE.relative_to(ROOT)} is behind lumilang-tools main: `scripts/vendor_fresh.py --write-while TOOLS`"
        )
    pinned = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD:lumilang-interfaces"], check=True, capture_output=True, text=True
    ).stdout.strip()
    if pinned != interfaces:
        lines.append(
            f"- the lumilang-interfaces submodule is {pinned[:8]}, its main {interfaces[:8]}:"
            " `git -C lumilang-interfaces checkout origin/main`, then the register check"
        )
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--built", type=Path, help="scripts/lumilang_build.sh's output for lumilang-firmware's main")
    parser.add_argument("--tools", type=Path, help="a lumilang-tools checkout of main")
    parser.add_argument("--interfaces", help="lumilang-interfaces' main commit")
    parser.add_argument("--report", type=Path, help="also write the report here, as Markdown")
    parser.add_argument("--write-while", type=Path, metavar="TOOLS", help=f"re-cut {WHILE.name} from TOOLS")
    args = parser.parse_args()
    if args.write_while:
        WHILE.write_text(while_cut(args.write_while))
        return 0
    if not (args.built and args.tools and args.interfaces):
        parser.error("--built, --tools and --interfaces are all needed")
    lines = behind(args.built, args.tools, args.interfaces)
    report = "\n".join(["These copies are behind their source's main:", "", *lines]) if lines else FRESH
    print(report)
    if args.report:
        args.report.write_text(report + "\n")
    return BEHIND if lines else 0


if __name__ == "__main__":
    sys.exit(main())
