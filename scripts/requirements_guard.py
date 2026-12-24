#!/usr/bin/env python3
"""Fail when a manifest requirement can clash with the Home Assistant installed here.

A custom integration installs into Core's environment, so a requirement that pins a package Core also uses breaks
Core or the integration (lumilang-ha docs/DEPENDENCIES.md). The Core set is the installed homeassistant's
dependency closure plus every package in its package_constraints.txt. Checked per requirement: (c) no == pin on a
Core package, (b) no range that excludes Core's own pin, (a) pip's resolver under Core's constraints, and no package
it would install pins a Core package exactly or replaces Core's version.

  python3 scripts/requirements_guard.py [--manifest PATH] [REQUIREMENT ...]   (REQUIREMENTs replace the manifest's)
Exit 1 and one line per offence. Needs homeassistant installed (pip install pytest-homeassistant-custom-component).
"""

from __future__ import annotations

import argparse
import importlib.metadata as md
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

MANIFEST = Path(__file__).resolve().parents[1] / "custom_components" / "lumilang" / "manifest.json"


def _closure(root: str) -> dict[str, Version]:
    """Name to installed version for root's dependency closure (extras and markers as installed)."""
    seen: dict[str, Version] = {}
    todo = [root]
    while todo:
        try:
            dist = md.distribution(todo.pop())
        except md.PackageNotFoundError:
            continue  # a marker-gated dependency this platform does not install
        name = canonicalize_name(dist.metadata["Name"])
        if name in seen:
            continue
        seen[name] = Version(dist.version)
        for line in dist.requires or ():
            req = Requirement(line)
            if req.marker is None or req.marker.evaluate({"extra": ""}):
                todo.append(req.name)
    return seen


def core_facts() -> tuple[set[str], dict[str, Version], Path, str]:
    """(Core names, Core's exact pins, constraints file, homeassistant version)."""
    dist = md.distribution("homeassistant")
    path = Path(str(dist.locate_file("homeassistant/package_constraints.txt")))
    names = set(_closure("homeassistant"))
    pins: dict[str, Version] = {}
    for raw in path.read_text().splitlines():
        line = raw.split("#")[0].strip()
        if not line or line.startswith("-"):
            continue
        req = Requirement(line)
        name = canonicalize_name(req.name)
        names.add(name)
        for spec in req.specifier:
            if spec.operator == "==":
                pins[name] = Version(spec.version)
    return names, pins, path, dist.version


def check_static(reqs: list[str], names: set[str], pins: dict[str, Version]) -> list[str]:
    """Rules (b) and (c), which need no network."""
    bad = []
    for line in reqs:
        try:
            req = Requirement(line)
        except InvalidRequirement:
            bad.append(f"{line!r}: not a requirement")
            continue
        name = canonicalize_name(req.name)
        if name not in names:
            continue
        if any(s.operator in ("==", "===") for s in req.specifier):
            bad.append(f"{line!r}: exact pin on {name}, which Home Assistant Core also uses; give a range (>=)")
        if name in pins and not req.specifier.contains(pins[name], prereleases=True):
            bad.append(f"{line!r}: Core pins {name}=={pins[name]}, which this excludes")
    return bad


def check_resolved(report: dict, names: set[str], core: dict[str, Version]) -> list[str]:
    """Rule (a) on pip's install report: nothing it adds pins a Core package or moves one."""
    bad = []
    for item in report.get("install", []):
        meta = item["metadata"]
        who = f"{meta['name']}=={meta['version']}"
        name = canonicalize_name(meta["name"])
        if name in core and Version(meta["version"]) != core[name]:
            bad.append(f"{who}: would replace Core's {name}=={core[name]}")
        for line in meta.get("requires_dist", []):
            req = Requirement(line)
            if req.marker is not None and not req.marker.evaluate({"extra": ""}):
                continue
            if canonicalize_name(req.name) in names and any(s.operator in ("==", "===") for s in req.specifier):
                bad.append(f"{who} requires {line!r}: exact pin on {canonicalize_name(req.name)}, which Core also uses")
    return bad


def resolve(reqs: list[str], constraints: Path) -> tuple[dict | None, str]:
    """pip's dry-run install report under Core's constraints, or (None, pip's last lines)."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp, "report.json")
        cmd = [sys.executable, "-m", "pip", "install", "--dry-run", "--quiet", "--no-input", "-c", str(constraints)]
        proc = subprocess.run([*cmd, "--report", str(out), *reqs], capture_output=True, text=True, check=False)
        if proc.returncode:
            return None, "\n".join(proc.stderr.strip().splitlines()[-6:])
        return json.loads(out.read_text()), ""


def check(reqs: list[str]) -> list[str]:
    names, pins, constraints, _ = core_facts()
    bad = check_static(reqs, names, pins)
    if bad:
        return bad  # a static offence is the reason; the resolver adds noise
    report, err = resolve(reqs, constraints)
    if report is None:
        return [f"pip cannot resolve {reqs} under Core's constraints: {err}"]
    return check_resolved(report, names, _closure("homeassistant"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest", type=Path, default=MANIFEST)
    ap.add_argument("requirement", nargs="*")
    args = ap.parse_args()
    reqs = args.requirement or json.loads(args.manifest.read_text()).get("requirements", [])
    bad = check(reqs)
    print(f"homeassistant {core_facts()[3]}: {len(reqs)} requirement(s), {len(bad)} offence(s)")
    for line in bad:
        print("  " + line)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
