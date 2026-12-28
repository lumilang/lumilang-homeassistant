"""The usability chain holds: requirement, story, scenario, test or brief, result (scripts/usability.py)."""

from __future__ import annotations

import copy
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "usability.py"
spec = importlib.util.spec_from_file_location("usability", SCRIPT)
usability = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usability)


@pytest.fixture
def chain() -> dict:
    return copy.deepcopy(usability.load())


def test_every_link_of_the_chain_holds(chain) -> None:
    assert usability.problems(chain) == []


def _broken(chain: dict, message: str) -> None:
    assert message in usability.problems(chain)


def test_a_story_without_a_requirement_or_with_a_gone_one_fails(chain) -> None:
    story = chain["stories"][0]
    gone = story["requirements"][0]
    register = chain["register"]
    chain["register"] = {k: v for k, v in register.items() if k != gone}
    _broken(chain, f"{story['id']}: {gone} is not in requirements.yml")
    chain["register"] = register | {gone: register[gone] | {"status": "obsolete"}}
    _broken(chain, f"{story['id']}: {gone} is obsolete")
    story["requirements"] = []
    _broken(chain, f"{story['id']}: names no requirement")


def test_a_scenario_without_a_story_fails(chain) -> None:
    scenario = chain["scenarios"][0]
    scenario["story"] = "US-99"
    _broken(chain, f"{scenario['id']}: there is no story US-99")
    del scenario["story"]
    _broken(chain, f"{scenario['id']}: names no story")


def test_a_story_without_a_test_or_brief_fails(chain) -> None:
    story = chain["stories"][0]["id"]
    chain["scenarios"] = [s for s in chain["scenarios"] if s["story"] != story]
    _broken(chain, f"{story}: has no scenario, so no test or brief")
    chain = usability.load()
    browser = next(s for s in chain["scenarios"] if s["run"] == "browser")
    browser["tests"] = []
    _broken(chain, f"{browser['id']}: a browser scenario names no test")
    person = next(s for s in chain["scenarios"] if s["run"] == "fresh-eyes")
    chain["brief"] = ""
    _broken(chain, f"{person['id']}: FRESH_EYES.md does not name it, so it has no brief")


def test_a_result_for_a_gone_scenario_fails(chain) -> None:
    chain["runs"][0]["results"]["S99"] = "pass"
    _broken(chain, f"{chain['runs'][0]['id']}: a result for S99, which is no scenario")


def test_the_latest_result_on_a_release_is_not_taken_from_the_source_tree() -> None:
    runs = [
        {"id": "R1", "kind": "browser", "target": "release v1", "results": {"S1": "fail"}},
        {"id": "R2", "kind": "browser", "target": "source abc", "results": {"S1": "pass"}},
    ]
    assert usability.latest(runs, "S1", release=True)[0] == "fail"
    assert usability.latest(runs, "S1")[0] == "pass"
    assert usability.latest(runs, "S2") == ("not run", "")


def test_an_expected_failure_is_a_failed_scenario_and_a_skip_is_no_result(tmp_path) -> None:
    report = tmp_path / "r.xml"
    report.write_text(
        '<testsuites><testsuite><testcase classname="t.a" name="test_x[en]"/>'
        '<testcase classname="t.a" name="test_x[de]"><skipped type="pytest.xfail"/></testcase>'
        '<testcase classname="t.a" name="test_y"><skipped type="pytest.skip"/></testcase></testsuite></testsuites>'
    )
    found = usability.outcomes(report)
    assert found == {"t/a.py::test_x": "fail", "t/a.py::test_y": "not run"}
    scenarios = [{"id": "S1", "tests": ["t/a.py::test_x"]}, {"id": "S2", "tests": ["t/a.py::test_y"]}]
    assert usability.results_of(scenarios, found) == {"S1": "fail"}


def test_a_run_whose_setup_failed_counts_for_nothing(tmp_path) -> None:
    report = tmp_path / "r.xml"
    assert usability.broken(report)
    report.write_text('<testsuites><testsuite><testcase classname="t.a" name="test_x"/></testsuite></testsuites>')
    assert not usability.broken(report)
    report.write_text(
        '<testsuites><testsuite><testcase classname="t.a" name="test_x"><error/></testcase></testsuite></testsuites>'
    )
    assert usability.broken(report)
