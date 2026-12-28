"""Every usability scenario (tests/usability/scenarios.yml) names requirements the register still holds, and every
browser test of one is there and agrees with the scenario's result."""

from __future__ import annotations

import ast
from pathlib import Path
import re

import yaml

ROOT = Path(__file__).resolve().parents[1]
BROWSER = "tests/e2e/test_usability.py"
RESULTS = {"pass", "fail", "not run"}


def _register() -> dict[str, str]:
    """Each of this register's ids with its status."""
    return {r["id"]: r["status"] for r in yaml.safe_load((ROOT / "requirements.yml").read_text())["requirements"]}


def _tests(path: str) -> dict[str, bool]:
    """Each test function of a file, and whether it is marked as an open fault."""
    tree = ast.parse((ROOT / path).read_text())
    return {
        f.name: any(getattr(getattr(d, "func", None), "id", "") == "open_fault" for d in f.decorator_list)
        for f in tree.body
        if isinstance(f, ast.FunctionDef) and f.name.startswith("test_")
    }


def problems(scenarios: list[dict], register: dict[str, str]) -> list[str]:
    out, named = [], set()
    ids = [s.get("id") for s in scenarios]
    out += [f"{i}: the id is used twice" for i in sorted(set(ids)) if ids.count(i) > 1]
    for s in scenarios:
        sid = s.get("id", "?")
        out += [f"{sid}: no {k}" for k in ("id", "title", "steps", "expected") if not s.get(k)]
        if not s.get("requirements"):
            out.append(f"{sid}: names no requirement")
        for req in s.get("requirements") or []:
            if req not in register:
                out.append(f"{sid}: {req} is not in requirements.yml")
            elif register[req] == "obsolete":
                out.append(f"{sid}: {req} is obsolete")
        run, result, tests = s.get("run"), s.get("result"), s.get("tests") or []
        if run not in ("browser", "fresh-eyes") or result not in RESULTS:
            out.append(f"{sid}: run is browser or fresh-eyes, result one of {sorted(RESULTS)}")
        if (run == "browser") != bool(tests):
            out.append(f"{sid}: a browser scenario names its tests, and only it")
        faults = []
        for test in tests:
            path, _, name = test.partition("::")
            found = _tests(path) if (ROOT / path).is_file() else {}
            if name not in found:
                out.append(f"{sid}: no such test {test}")
                continue
            named.add(test)
            faults.append(found[name])
        if faults and any(faults) != (result == "fail"):
            out.append(f"{sid}: result {result!r} disagrees with the open_fault marks of its tests")
    out += [f"{BROWSER}::{n} belongs to no scenario" for n in _tests(BROWSER) if f"{BROWSER}::{n}" not in named]
    return out


def _scenarios() -> list[dict]:
    return yaml.safe_load((ROOT / "tests" / "usability" / "scenarios.yml").read_text())["scenarios"]


def test_every_scenario_is_linked_to_requirements_the_register_holds() -> None:
    assert problems(_scenarios(), _register()) == []


def test_the_check_refuses_a_scenario_without_a_requirement_or_with_a_gone_one() -> None:
    scenarios, register = _scenarios(), _register()
    first = scenarios[0]
    gone = first["requirements"][0]
    assert f"{first['id']}: {gone} is not in requirements.yml" in problems(
        scenarios, {k: v for k, v in register.items() if k != gone}
    )
    assert f"{first['id']}: {gone} is obsolete" in problems(scenarios, register | {gone: "obsolete"})
    assert f"{first['id']}: names no requirement" in problems([first | {"requirements": []}, *scenarios[1:]], register)


def test_the_fresh_eyes_brief_names_only_scenarios_that_exist() -> None:
    ids = {s["id"] for s in _scenarios()}
    text = (ROOT / "tests" / "usability" / "FRESH_EYES.md").read_text()
    assert set(re.findall(r"\b(?:S\d+i?|E\d+)\b", text)) <= ids
