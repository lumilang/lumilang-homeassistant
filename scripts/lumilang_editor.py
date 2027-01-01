"""lumilang-tools' checker and language server, vendored into the screen editor's code field (frontend/src/codeeditor).

    python scripts/lumilang_editor.py                                   # check the copy against its pin
    python scripts/lumilang_editor.py --from <lumilang-tools checkout>  # copy from that checkout and re-pin

The files are copies without their `@req` markers, which point into lumilang-tools' register, not this one. PIN.json
holds the commit and each file's sha256, written only by --from. lumilang-tools is private, so CI checks the hashes,
not the source."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "frontend/src/vendor/lumilang-editor"
PIN = VENDOR / "PIN.json"

# What the editor's bundle reads (vite.editor.config.ts), as paths under lumilang-tools' packages/.
FILES = [
    "lumilang-format/format.js",
    *(
        f"lumilang-lsp/{n}.js"
        for n in [
            "colour",
            "components",
            "expr",
            "hover",
            "inline",
            "locate",
            "lsp",
            "refs",
            "semantic",
            "tokens",
            "tree",
            "value",
            "xml",
        ]
    ),
    *(
        f"lumilangcheck/{n}.js"
        for n in [
            "data.browser",
            "draft07",
            "fixops",
            "fnumber",
            "fvalue",
            "hitshape",
            "icons",
            "looks",
            "lower",
            "lumiexpr",
            "lumilangcheck",
            "lumilangexpand",
            "lumilanglib",
            "lumilangnames",
            "lumilangwalk",
            "lumilangwords",
            "paintonnode",
            "prune",
            "schemacheck",
            "specialise",
            "themecontract",
            "touch",
            "unfence",
            "valuesyntax",
            "writtenfixes",
        ]
    ),
    *(
        f"lumilangcheck/{n}.json"
        for n in [
            "contract.schema",
            "globals",
            "kind-keys",
            "library.schema",
            "lumilang.schema",
            "motion",
            "old-form-exceptions",
            "route",
            "theme-contract.schema",
            "theme-contract",
            "touch",
            "written-words",
        ]
    ),
]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def drift() -> list[str]:
    """What differs from the pin, in words; empty when the copy is what --from wrote."""
    pinned: dict[str, str] = json.loads(PIN.read_text())["files"]
    there = {p.relative_to(VENDOR).as_posix() for p in VENDOR.rglob("*") if p.is_file() and p != PIN}
    out = [f"{n} is not pinned" for n in sorted(there - set(pinned))]
    out += [f"{n} is missing" for n in sorted(set(pinned) - there)]
    out += [f"{n} differs from its pin" for n in sorted(set(pinned) & there) if _sha(VENDOR / n) != pinned[n]]
    out += [f"{n} is listed in FILES and not pinned" for n in FILES if n not in pinned]
    return out


def copy(checkout: Path) -> None:
    commit = subprocess.check_output(["git", "-C", str(checkout), "rev-parse", "HEAD"], text=True).strip()
    for old in sorted(VENDOR.rglob("*"), reverse=True):
        old.rmdir() if old.is_dir() else old.unlink()
    for name in FILES:
        (VENDOR / name).parent.mkdir(parents=True, exist_ok=True)
        (VENDOR / name).write_bytes(re.sub(rb" ?@req [A-Z]+-\d+", b"", (checkout / "packages" / name).read_bytes()))
    pin = {"commit": commit, "files": {n: _sha(VENDOR / n) for n in sorted(FILES)}}
    PIN.write_text(json.dumps(pin, indent=2) + "\n")
    print(f"lumilang-editor at lumilang-tools@{commit[:8]}: {len(FILES)} files")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from", dest="checkout", type=Path)
    args = ap.parse_args()
    if args.checkout:
        copy(args.checkout)
        return 0
    wrong = drift()
    for line in wrong:
        print(line, file=sys.stderr)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
