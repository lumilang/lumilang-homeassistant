"""One empty Home Assistant and one person at its browser, for a whole run (scripts/from-zero.sh).  @req HA-106"""

from __future__ import annotations

from collections.abc import Iterator
import os
from pathlib import Path
import sys

import pytest

if os.environ.get("FROM_ZERO") != "1":  # a unit run has neither Chromium nor a Home Assistant to start
    collect_ignore_glob = ["*"]
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "harness"))
    from empty_home import EmptyHome
    from playwright.sync_api import sync_playwright

    from .person import FIXED, Person

    @pytest.fixture(scope="session")
    def home() -> Iterator[EmptyHome]:
        empty = EmptyHome(os.environ.get("E2E_BACKEND", "auto")).up()
        try:
            yield empty
        finally:
            _keep("home-assistant.log", empty.log())
            for log in empty.workdir.glob("panel-*.log"):
                _keep(log.name, log.read_text())
            empty.down()

    @pytest.fixture(scope="session")
    def person(home: EmptyHome) -> Iterator[Person]:
        with sync_playwright() as playwright:
            executable = os.environ.get("E2E_CHROME")
            browser = playwright.chromium.launch(**({"executable_path": executable} if executable else {}))
            try:
                yield Person(browser, home)
            finally:
                browser.close()

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(item, call):
        report = yield
        if call.when == "call" and call.excinfo and (someone := item.funcargs.get("person")):
            someone.picture(item.name)
        return report

    def pytest_terminal_summary(terminalreporter) -> None:
        """Which known faults the run met, and which are gone: their `known_fault` line is then deleted."""
        for report in terminalreporter.getreports("xfailed"):
            terminalreporter.write_line(f"KNOWN FAULT {report.wasxfail.removeprefix('reason: ')}")
        for fault in FIXED:
            line = f"{fault} is fixed here: delete its known_fault line in tests/from_zero"
            terminalreporter.write_line(f"::warning::{line}" if os.environ.get("GITHUB_ACTIONS") else line)

    def _keep(name: str, text: str) -> None:
        if folder := os.environ.get("E2E_ARTIFACTS"):
            Path(folder).mkdir(parents=True, exist_ok=True)
            (Path(folder) / name).write_text(text)
