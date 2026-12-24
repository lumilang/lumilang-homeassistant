"""LumiLang's checker (lumilangcheck, from lumilang-tools) on what the integration sends a panel that announces
`inline_values`: no document it builds is refused.

The checker and a device manifest are read from the display-fleet checkout this tree sits in (`lumilang-tools/` and
`lumilang/manifest.example.json`), or from LUMILANGCHECK (the lumilangcheck package's directory) and
LUMILANG_MANIFEST."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import pytest

from custom_components.lumilang.tiles import states_as_while

from .documents import documents

HERE = Path(__file__).resolve().parent.parent.parent
PACKAGE = Path(os.environ.get("LUMILANGCHECK") or HERE / "lumilang-tools/packages/lumilangcheck")
MANIFEST = Path(os.environ.get("LUMILANG_MANIFEST") or HERE / "lumilang/manifest.example.json")
# (rule, where it may be): what the checker may still refuse. It may only shrink.
ALLOWED: list[tuple[str, str]] = []

RUNNER = """
import { readFileSync } from "node:fs";
const { check } = await import(process.argv[1]);
const manifest = JSON.parse(readFileSync(process.argv[2], "utf8"));
const out = [];
for (const line of readFileSync(process.argv[3], "utf8").split("\\n").filter(Boolean)) {
  const { label, doc } = JSON.parse(line);
  for (const f of check(doc, { manifest }).filter((f) => f.severity === "error"))
    out.push({ label, rule: f.rule, where: f.where ?? f.path ?? "", message: f.message });
}
process.stdout.write(JSON.stringify(out));
"""


def _knows_the_cap() -> bool:
    return (PACKAGE / "lumilangcheck.js").exists() and "inline_values" in (PACKAGE / "lumilangcheck.js").read_text(
        "utf-8"
    )


@pytest.mark.skipif(not (shutil.which("node") and MANIFEST.exists() and PACKAGE.exists()), reason="needs display-fleet")
def test_lumilangcheck_refuses_nothing_the_integration_sends() -> None:
    if not _knows_the_cap():
        pytest.skip("this lumilang-tools does not know inline_values")
    manifest = json.loads(MANIFEST.read_text("utf-8"))
    manifest["features"] = [*(f for f in manifest.get("features", []) if f != "inline_values"), "inline_values"]
    every = 1 if os.environ.get("LUMILANGCHECK_ALL") else 5
    whole = [(k, d) for k, d in sorted(documents().items()) if d.get("lumilang") == 1 and "root" in d][::every]
    assert len(whole) > 100
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "docs.jsonl").write_text(
            "".join(json.dumps({"label": k, "doc": states_as_while(d)}) + "\n" for k, d in whole)
        )
        (Path(tmp) / "manifest.json").write_text(json.dumps(manifest))
        run = subprocess.run(
            [
                "node",
                "--input-type=module",
                "-e",
                RUNNER,
                str(PACKAGE / "lumilangcheck.js"),
                f"{tmp}/manifest.json",
                f"{tmp}/docs.jsonl",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    assert run.returncode == 0, run.stderr[-800:]
    refused = [
        f for f in json.loads(run.stdout) if not any(f["rule"] == r and re.search(w, f["where"]) for r, w in ALLOWED)
    ]
    assert not refused, "\n".join(f"{f['label']}: {f['rule']} {f['where']}: {f['message']}" for f in refused[:20])
