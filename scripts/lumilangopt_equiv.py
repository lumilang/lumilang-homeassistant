#!/usr/bin/env python3
"""Write the optimiser's golden corpus out before and after, for frontend/perf/lumilangopt.mjs to draw on the pinned
renderer and compare pixel for pixel.

    python scripts/lumilangopt_equiv.py OUT [--passes notes,defaults,...] [--board]

The corpus: tests/fixtures/lumilangopt/ (art documents with their states, and passes.json, a document per pass) and
every tile golden (tests/golden), each as HA publishes it: parsed, and once more with its states as `while` looks
for a panel that has them; and tests/fixtures/write_out/, written out (write_out.py). Each goes to every board of
display.py's table (e-paper aside) at its own dpi. With `--board`, each board gets its own `after`: through the board
passes for the size classes the renderer resolves there.
"""

from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from custom_components.lumilang import display, lumilangopt, write_out  # noqa: E402
from custom_components.lumilang.lumilang import LumiLangError, parse_document  # noqa: E402
from custom_components.lumilang.tiles import states_as_while  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
HEAP_BOARD = "480x320"


def boards() -> list[dict]:
    seen, out = set(), []
    for d in display.BOARDS.values():
        key = (d.w, d.h, d.dpi, d.shape)
        if d.color == "rgb565" and key not in seen:
            seen.add(key)
            out.append({"size": f"{d.w}x{d.h}", "dpi": d.dpi, "shape": d.shape})
    return out


def corpus() -> list[tuple[str, dict, list[dict], bool]]:
    """(name, document, states, taps) of every document the gate draws."""
    out = []
    states = json.loads((FIXTURES / "lumilangopt" / "states.json").read_text())
    for f in sorted((FIXTURES / "lumilangopt").glob("*.lumi.json.gz")):
        name = f.name.removesuffix(".lumi.json.gz")
        out.append((name, json.loads(gzip.decompress(f.read_bytes())), states.get(name) or [{}], True))
    passes = json.loads((FIXTURES / "lumilangopt" / "passes.json").read_text())
    for name, doc in passes.items():
        if not name.startswith("_"):
            out.append((f"pass_{name}", doc, [doc.get("state") or {}], False))
    for f in sorted((FIXTURES / "write_out").glob("*.lumi.json")):
        written = json.loads(write_out.written_text(f.read_text()))
        out.append((f"written_{f.name.removesuffix('.lumi.json')}", written, [{}], True))
    for f in sorted((ROOT / "tests" / "golden").glob("*.json")):
        g = json.loads(f.read_text())
        if "document" in g:
            out.append((f"golden_{f.stem}", g["document"], [g.get("state") or {}], True))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--passes", default=",".join(lumilangopt.PASSES))
    ap.add_argument("--board", action="store_true", help="the board passes too, per board")
    a = ap.parse_args()
    passes = [p for p in a.passes.split(",") if p]
    a.out.mkdir(parents=True, exist_ok=True)
    classes = {}
    if a.board:  # the renderer's own classes for each board, as the panel announces them (display-fleet DEV-25)
        gate = ROOT / "frontend" / "perf" / "lumilangopt.mjs"
        found = subprocess.run(
            ["node", gate, "--classes", json.dumps(boards())], capture_output=True, text=True, check=True
        )
        classes = {size: lumilangopt.size_classes(text) for size, text in json.loads(found.stdout).items()}
    entries = []
    for name, doc, states, taps in corpus():
        try:
            source = parse_document(doc)
        except LumiLangError as err:
            print(f"{name}: not a document HA would send ({err}); drawn as written")
            source = doc
        variants = [(name, source)]
        looks = states_as_while(source)
        if looks is not source and looks != source:
            variants.append((f"{name}+while", looks))
        for vname, sent in variants:
            (a.out / f"{vname}.before.json").write_text(lumilangopt.compact(sent))
            if classes:
                after_files, reports = {}, {}
                for size, cls in classes.items():
                    after, report = lumilangopt.optimise(sent, passes, cls)
                    (a.out / f"{vname}.{size}.after.json").write_text(lumilangopt.compact(after))
                    after_files[size] = f"{vname}.{size}.after.json"
                    reports[size] = {k: v for k, v in report["passes"].items() if v}
            else:
                after, report = lumilangopt.optimise(sent, passes)
                (a.out / f"{vname}.after.json").write_text(lumilangopt.compact(after))
                after_files, reports = f"{vname}.after.json", {k: v for k, v in report["passes"].items() if v}
            entries.append(
                {
                    "name": vname,
                    "before": f"{vname}.before.json",
                    "after": after_files,
                    "states": states,
                    "boards": boards(),
                    "taps": taps,
                    "passes": reports,
                }
            )
    (a.out / "manifest.json").write_text(json.dumps({"heap_board": HEAP_BOARD, "documents": entries}, indent=1))
    print(f"{len(entries)} documents into {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
