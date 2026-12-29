#!/usr/bin/env python3
"""The usability chain (tests/usability/README.md): requirement, user story, scenario, test or brief, result.

    python3 scripts/usability.py chain                          # the chain with the latest result of each requirement
    python3 scripts/usability.py check                          # fails on a broken link
    python3 scripts/usability.py run --release v0.4.2 --record  # the browser scenarios against that published release
    python3 scripts/usability.py run                            # ... against this checkout
    python3 scripts/usability.py serve --release v0.4.2         # a Home Assistant with it, for a fresh-eyes tester

`run` and `serve` need what scripts/e2e.sh and scripts/from-zero.sh need: harness/requirements.txt, a Chrome
(E2E_CHROME), and Docker or E2E_BACKEND=native with HASS_BIN (Home Assistant --ha) and HASS_BIN_NEWEST (the newest
one harness/stack.py pins, for the run from an empty Home Assistant).
"""

from __future__ import annotations

import argparse
import ast
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from xml.etree import ElementTree

import yaml

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "tests" / "usability"
BROWSER = "tests/e2e/test_usability.py"
RELEASES = "https://github.com/lumilang/lumilang-homeassistant/releases/download"
RESULTS = ("pass", "difficult", "fail", "not possible")
KINDS = ("browser", "fresh-eyes", "informed")
WORST = ("fail", "not possible", "difficult", "not run", "pass")


def load(folder: Path = FOLDER) -> dict:
    return {
        "stories": yaml.safe_load((folder / "stories.yml").read_text())["stories"],
        "scenarios": yaml.safe_load((folder / "scenarios.yml").read_text())["scenarios"],
        "runs": yaml.safe_load((folder / "results.yml").read_text())["runs"],
        "brief": (folder / "FRESH_EYES.md").read_text(),
        "register": {r["id"]: r for r in yaml.safe_load((ROOT / "requirements.yml").read_text())["requirements"]},
    }


def test_names(path: str) -> list[str]:
    """The test functions of a file."""
    if not (ROOT / path).is_file():
        return []
    tree = ast.parse((ROOT / path).read_text())
    return [f.name for f in tree.body if isinstance(f, ast.FunctionDef) and f.name.startswith("test_")]


def _twice(items: list[dict]) -> list[str]:
    ids = [i.get("id") for i in items]
    return [f"{i}: the id is used twice" for i in sorted(set(ids), key=str) if ids.count(i) > 1]


def problems(chain: dict) -> list[str]:
    stories, scenarios, runs = chain["stories"], chain["scenarios"], chain["runs"]
    register, brief = chain["register"], chain["brief"]
    out = _twice(stories) + _twice(scenarios) + _twice(runs)
    by_story = {s["id"]: s for s in stories}

    def requirements(item: dict) -> list[str]:
        named = item.get("requirements") or []
        if not named:
            out.append(f"{item['id']}: names no requirement")
        for req in named:
            if req not in register:
                out.append(f"{item['id']}: {req} is not in requirements.yml")
            elif register[req]["status"] == "obsolete":
                out.append(f"{item['id']}: {req} is obsolete")
        return named

    for story in stories:
        out += [f"{story['id']}: no {k}" for k in ("who", "goal", "why", "accepts") if not story.get(k)]
        named = requirements(story)
        own = [s for s in scenarios if s.get("story") == story["id"]]
        if not own:
            out.append(f"{story['id']}: has no scenario, so no test or brief")
        proven = {r for s in own for r in s.get("requirements") or []}
        out += [f"{story['id']}: no scenario proves {r}" for r in named if own and r not in proven]
    used = set()
    for s in scenarios:
        sid = s["id"]
        out += [f"{sid}: no {k}" for k in ("title", "steps", "expected") if not s.get(k)]
        named = requirements(s)
        if not s.get("story"):
            out.append(f"{sid}: names no story")
        elif s["story"] not in by_story:
            out.append(f"{sid}: there is no story {s['story']}")
        else:
            out += [
                f"{sid}: {r} is not a requirement of {s['story']}"
                for r in named
                if r not in (by_story[s["story"]].get("requirements") or [])
            ]
        how, tests = s.get("run"), s.get("tests") or []
        if how == "browser":
            if not tests:
                out.append(f"{sid}: a browser scenario names no test")
        elif how == "fresh-eyes":
            if not re.search(rf"\b{sid}\b", brief):
                out.append(f"{sid}: FRESH_EYES.md does not name it, so it has no brief")
        else:
            out.append(f"{sid}: run is browser or fresh-eyes")
        for test in tests:
            path, _, name = test.partition("::")
            used.add(test)
            if name not in test_names(path):
                out.append(f"{sid}: no such test {test}")
    out += [f"{BROWSER}::{n} belongs to no scenario" for n in test_names(BROWSER) if f"{BROWSER}::{n}" not in used]
    ids = {s["id"] for s in scenarios}
    out += [f"FRESH_EYES.md: no scenario {i}" for i in sorted(set(re.findall(r"\b(?:S\d+[a-z]?|E\d+)\b", brief)) - ids)]
    for run in runs:
        if run.get("kind") not in KINDS or not run.get("target") or not run.get("date"):
            out.append(f"{run['id']}: a run has a date, a target and a kind of {KINDS}")
        for sid, result in (run.get("results") or {}).items():
            if sid not in ids:
                out.append(f"{run['id']}: a result for {sid}, which is no scenario")
            if result not in RESULTS:
                out.append(f"{run['id']}: {sid} is {result!r}, not one of {RESULTS}")
    return out


def latest(runs: list[dict], sid: str, release: bool = False) -> tuple[str, str]:
    """The last recorded result of a scenario and the run that gave it; with `release`, only against a release."""
    for run in reversed(runs):
        if sid in (run.get("results") or {}) and (not release or run["target"].startswith("release ")):
            return run["results"][sid], f"{run['id']}, {run['target']}, {run['kind']}"
    return "not run", ""


def _number(req: str) -> int:
    return int(req.rsplit("-", 1)[1])


def chain_text(chain: dict) -> str:
    stories, scenarios, runs = chain["stories"], chain["scenarios"], chain["runs"]
    out = [
        "Results against a released package; an older result from elsewhere is named as such.",
        "A requirement's result is that of its scenarios, not of every line under its accepts.",
    ]
    for req in sorted({r for s in stories for r in s["requirements"]}, key=_number):
        own = [s for s in scenarios if req in s["requirements"]]
        states = [latest(runs, s["id"], release=True)[0] for s in own]
        count = ", ".join(f"{states.count(w)} {w}" for w in WORST if w in states)
        verdict = min(states, key=WORST.index, default="not run")
        out += ["", f"{req} {chain['register'][req]['title']}", f"  latest on a release: {verdict} ({count})"]
        for story in (s for s in stories if req in s["requirements"]):
            mine = [s for s in own if s["story"] == story["id"]]
            if not mine:
                continue
            out.append(f"  {story['id']} As {story['who']}, I want to {story['goal']}, {story['why']}.")
            for s in mine:
                result, source = latest(runs, s["id"], release=True)
                if result == "not run":
                    before, where = latest(runs, s["id"])
                    result += f" (before: {before}, {where})" if where else " (never run)"
                else:
                    result += f" ({source})"
                how = ", ".join(t.partition("::")[2] for t in s.get("tests") or []) or "FRESH_EYES.md"
                out.append(f"    {s['id']} {s['title']}: {how} -> {result}")
    return "\n".join(out)


def fetch(tag: str, into: Path) -> tuple[Path, str]:
    """The published zip of a release, checked against its published sum."""
    into.mkdir(parents=True, exist_ok=True)
    zipped = into / "lumilang.zip"
    urllib.request.urlretrieve(f"{RELEASES}/{tag}/lumilang.zip", zipped)
    with urllib.request.urlopen(f"{RELEASES}/{tag}/lumilang.zip.sha256") as answer:
        published = answer.read().decode().split()[0]
    found = hashlib.sha256(zipped.read_bytes()).hexdigest()
    if found != published:
        raise SystemExit(f"{tag}: the zip's sha256 {found} is not the published {published}")
    return zipped, found


def outcomes(report: Path) -> dict[str, str]:
    """Each test of a JUnit report as pass, fail or not run; an expected failure is a fail."""
    found: dict[str, str] = {}
    if not report.is_file():
        return found
    for case in ElementTree.parse(report).iter("testcase"):
        path = case.get("classname", "").replace(".", "/") + ".py"
        key = f"{path}::{case.get('name', '').partition('[')[0]}"
        skipped = case.find("skipped")
        if case.find("failure") is not None or case.find("error") is not None:
            now = "fail"
        elif skipped is not None:
            now = "fail" if skipped.get("type") == "pytest.xfail" else "not run"
        else:
            now = "pass"
        if key not in found or WORST.index(now) < WORST.index(found[key]):
            found[key] = now
    return found


def broken(report: Path) -> bool:
    """No report, or a test that never got to run: its expected failures say nothing about the product."""
    if not report.is_file():
        return True
    return any(case.find("error") is not None for case in ElementTree.parse(report).iter("testcase"))


def results_of(scenarios: list[dict], found: dict[str, str]) -> dict[str, str]:
    """A scenario fails when a test of it fails, and passes only when every test of it ran and passed."""
    out = {}
    for s in scenarios:
        states = [found.get(t, "not run") for t in s.get("tests") or []]
        if "fail" in states:
            out[s["id"]] = "fail"
        elif states and all(x == "pass" for x in states):
            out[s["id"]] = "pass"
    return out


def pytest(report: Path, confcutdir: str, tests: list[str], env: dict[str, str]) -> int:
    command = [sys.executable, "-m", "pytest", "-p", "no:homeassistant", "-p", "no:cacheprovider"]
    command += ["--confcutdir", confcutdir, "-q", "-rxX", f"--junitxml={report}", "-o", "junit_family=xunit1", *tests]
    return subprocess.run(command, cwd=ROOT, env={**os.environ, **env}).returncode


def newest_ha() -> str:
    return re.search(r'^NEWEST = "([^"]+)"', (ROOT / "harness" / "stack.py").read_text(), re.M)[1]


def native() -> bool:
    backend = os.environ.get("E2E_BACKEND", "auto")
    if backend != "auto":
        return backend == "native"
    return not shutil.which("docker") or subprocess.run(["docker", "info"], capture_output=True).returncode != 0


def run(tag: str | None, ha: str, record: bool) -> int:
    if not os.environ.get("HASS_BIN_NEWEST") and native():
        sys.exit("set HASS_BIN_NEWEST: the from-zero run is recorded as the newest Home Assistant")
    chain = load()
    work = Path(tempfile.mkdtemp(prefix="lumilang-usability-"))
    extra = {t for s in chain["scenarios"] for t in s.get("tests") or [] if not t.startswith(f"{BROWSER}::")}
    others = sorted(t for t in extra if t.startswith("tests/e2e/"))
    env, zero, target = {"E2E": "1", "HA_VERSION": ha}, {"FROM_ZERO": "1"}, ""
    if tag:
        zipped, digest = fetch(tag, work)
        env |= {"E2E_INSTALL": str(zipped), "USABILITY_RELEASE": tag}
        zero["FROM_ZERO_ZIP"] = str(zipped)
        target = f"release {tag} (lumilang.zip sha256 {digest[:12]})"
    codes = [pytest(work / "e2e.xml", "tests/e2e", [BROWSER, *others], env)]
    if newest := os.environ.get("HASS_BIN_NEWEST"):
        zero["HASS_BIN"] = newest
    # One story from an empty Home Assistant, each step on the last one's: the whole file runs.
    codes.append(pytest(work / "zero.xml", "tests/from_zero", ["tests/from_zero"], zero))
    if bad := [name for name in ("e2e", "zero") if broken(work / f"{name}.xml")]:
        print(f"\nnothing recorded: the setup of the {' and the '.join(bad)} run failed; reports in {work}")
        return 2
    found = outcomes(work / "e2e.xml") | outcomes(work / "zero.xml")
    results = results_of(chain["scenarios"], found)
    missing = sorted(s["id"] for s in chain["scenarios"] if s.get("tests") and s["id"] not in results)
    print(f"\n{json.dumps(results)}\nbrowser scenarios without a result: {', '.join(missing) or 'none'}")
    print(f"reports in {work}")
    if record and results:
        head = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], text=True).strip()
        dirty = subprocess.check_output(["git", "-C", str(ROOT), "status", "--porcelain"], text=True).strip()
        number = 1 + max(_number(f"x-{r['id'][1:]}") for r in chain["runs"])
        target = target or f"source {head}{' with uncommitted changes' if dirty else ''}"
        note = f"scripts/usability.py, tests at {head}{' with uncommitted changes' if dirty else ''}."
        with (FOLDER / "results.yml").open("a") as out:
            out.write(
                f"\n  - id: R{number}\n    date: {date.today()}\n    kind: browser\n    target: {json.dumps(target)}\n"
                f"    ha: {json.dumps(f'{ha}, from empty {newest_ha()}')}\n    note: {json.dumps(note)}\n"
                f"    results: {{{', '.join(f'{k}: {v}' for k, v in results.items())}}}\n"
            )
        print(f"recorded as R{number} in tests/usability/results.yml")
    return max(codes)


def serve(tag: str | None, ha: str) -> int:
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}  # the address is read from a log as often as from a terminal
    if tag:
        env["E2E_INSTALL"] = str(fetch(tag, Path(tempfile.mkdtemp(prefix="lumilang-usability-")))[0])
    return subprocess.run([sys.executable, str(ROOT / "harness/stack.py"), "serve", "--ha", ha], env=env).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("chain", "check", "run", "serve"))
    parser.add_argument("--release", metavar="vX.Y.Z", help="the published package instead of this checkout")
    parser.add_argument("--ha", default="2026.9.4", help="Home Assistant version of the browser scenarios")
    parser.add_argument("--record", action="store_true", help="append the run to tests/usability/results.yml")
    a = parser.parse_args()
    if a.command == "run":
        return run(a.release, a.ha, a.record)
    if a.command == "serve":
        return serve(a.release, a.ha)
    chain = load()
    found = problems(chain)
    if a.command == "chain" and not found:
        print(chain_text(chain))
    else:
        print("\n".join(found) or "ok: every link of the chain holds")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
