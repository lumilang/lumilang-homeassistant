"""The manifest's requirements cannot clash with the Home Assistant installed here (docs/DEPENDENCIES.md)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re

from packaging.requirements import Requirement
import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("requirements_guard", ROOT / "scripts" / "requirements_guard.py")
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

REQUIREMENTS = json.loads(guard.MANIFEST.read_text())["requirements"]
NAMES, PINS, CONSTRAINTS, HA_VERSION = guard.core_facts()
CORE = guard._closure("homeassistant")
# What pip reports for amqtt==0.12.1: it pins websockets exactly, and cffi.
AMQTT = {
    "install": [
        {"metadata": {"name": "amqtt", "version": "0.12.1", "requires_dist": ["websockets==15.0.1", "cffi==2.0.0"]}},
        {"metadata": {"name": "websockets", "version": "15.0.1", "requires_dist": []}},
    ]
}


def test_manifest_requirements_pass() -> None:
    assert guard.check(REQUIREMENTS) == []


def test_every_package_is_in_the_manifest_and_none_is_installed_while_running():
    """Nothing is installed behind Home Assistant's back (docs/DEPENDENCIES.md)."""
    code = {path.name: path.read_text("utf-8") for path in guard.MANIFEST.parent.rglob("*.py")}
    asks = re.compile(r"async_process_requirements|install_package|\bpip\b.*\binstall\b|\buv\b.*\binstall\b")
    assert [name for name, text in code.items() if asks.search(text)] == []
    assert "import quickjs" in code["write_out.py"] and any(r.startswith("quickjs-ng==") for r in REQUIREMENTS)


def test_the_tests_run_with_the_manifests_quickjs() -> None:
    pin = next(r for r in REQUIREMENTS if r.startswith("quickjs-ng=="))
    files = sorted((ROOT / "tests" / "requirements").glob("ha-*.txt"))
    assert files and all(pin in path.read_text("utf-8").splitlines() for path in files)


def test_core_pin_of_paho_satisfies_the_manifest() -> None:
    paho = next(Requirement(r) for r in REQUIREMENTS if Requirement(r).name == "paho-mqtt")
    assert "paho-mqtt" in PINS, f"homeassistant {HA_VERSION} no longer pins paho-mqtt"
    assert paho.specifier.contains(PINS["paho-mqtt"]), f"Core pins paho-mqtt=={PINS['paho-mqtt']}"


def test_exact_pin_on_a_core_package_fails() -> None:
    bad = guard.check_static(["websockets==15.0.1"], NAMES, PINS)
    assert len(bad) == 1
    assert "exact pin on websockets" in bad[0]
    assert "'websockets==15.0.1'" in bad[0]


def test_range_that_excludes_core_pin_fails() -> None:
    assert any("Core pins paho-mqtt" in b for b in guard.check_static(["paho-mqtt<2"], NAMES, PINS))


def test_a_package_that_pins_a_core_package_fails() -> None:
    bad = guard.check_resolved(AMQTT, NAMES, CORE)
    assert any("amqtt==0.12.1 requires 'websockets==15.0.1'" in b for b in bad)


def test_amqtt_fails_through_the_real_resolver() -> None:
    bad = guard.check(["amqtt==0.12.1"])
    if bad and bad[0].startswith("pip cannot resolve") and "connect" in bad[0].lower():
        pytest.skip("no package index reachable")
    assert any("websockets==15.0.1" in b for b in bad), bad
