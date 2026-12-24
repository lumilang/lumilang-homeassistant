"""The quality scale file (#247): every rule of Home Assistant's scale has an honest status, and the Bronze rules
marked done are held here where a test can hold them."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from homeassistant.util.yaml import load_yaml

ROOT = Path(__file__).resolve().parent.parent / "custom_components" / "lumilang"
# script/hassfest/quality_scale.py of Home Assistant 2026.10, tier by tier
BRONZE = {
    "action-setup", "appropriate-polling", "brands", "common-modules", "config-flow", "config-flow-test-coverage",
    "dependency-transparency", "docs-actions", "docs-conditions", "docs-high-level-description",
    "docs-installation-instructions", "docs-removal-instructions", "docs-triggers", "entity-event-setup",
    "entity-unique-id", "has-entity-name", "runtime-data", "test-before-configure", "test-before-setup",
    "unique-config-entry",
}  # fmt: skip
SILVER = {
    "action-exceptions", "config-entry-unloading", "docs-configuration-parameters", "docs-installation-parameters",
    "entity-unavailable", "integration-owner", "log-when-unavailable", "parallel-updates", "reauthentication-flow",
    "test-coverage",
}  # fmt: skip
GOLD = {
    "devices", "diagnostics", "discovery", "discovery-update-info", "docs-data-update", "docs-examples",
    "docs-known-limitations", "docs-supported-devices", "docs-supported-functions", "docs-troubleshooting",
    "docs-use-cases", "dynamic-devices", "entity-category", "entity-device-class", "entity-disabled-by-default",
    "entity-translations", "exception-translations", "icon-translations", "reconfiguration-flow", "repair-issues",
    "stale-devices",
}  # fmt: skip
PLATINUM = {"async-dependency", "inject-websession", "strict-typing"}


def _rules() -> dict[str, dict]:
    raw = load_yaml(str(ROOT / "quality_scale.yaml"))["rules"]
    return {k: v if isinstance(v, dict) else {"status": v} for k, v in raw.items()}


def test_every_rule_has_a_status_and_a_reason_when_it_is_not_done():
    rules = _rules()
    assert set(rules) == BRONZE | SILVER | GOLD | PLATINUM
    for name, rule in rules.items():
        assert rule["status"] in ("done", "todo", "exempt"), name
        if rule["status"] == "exempt":
            assert rule.get("comment"), f"{name}: say why it does not apply"


def test_config_flow_every_field_has_a_description():
    """Bronze config-flow: each field of each step has a data_description."""
    strings = json.loads((ROOT / "strings.json").read_text("utf-8"))
    missing = [
        f"{section}.{step}.{field}"
        for section in ("config", "options")
        for step, body in strings[section]["step"].items()
        for field in body.get("data", {})
        if field not in body.get("data_description", {})
    ]
    assert not missing


def test_every_entity_has_a_name_from_its_device_and_a_unique_id():
    """Bronze has-entity-name and entity-unique-id: every entity class of a platform is a PanelEntity."""
    platforms = ("binary_sensor", "button", "event", "number", "select", "sensor")
    for platform in platforms:
        tree = ast.parse((ROOT / f"{platform}.py").read_text("utf-8"))
        for cls in (
            n
            for n in tree.body
            if isinstance(n, ast.ClassDef)
            and n.name.endswith(("Entity", "Sensor", "Button", "Select", "Brightness", "Event"))
        ):
            if cls.name.endswith("Description"):
                continue
            bases = {b.id for b in cls.bases if isinstance(b, ast.Name)}
            assert bases & {"PanelEntity", "HealthSensor", "ReadingEntity"}, f"{platform}.{cls.name}"


# HACS's hacs.json keys (hacs/integration custom_components/hacs/utils/validate.py, HACS_MANIFEST_JSON_SCHEMA)
HACS_KEYS = {
    "name", "content_in_root", "zip_release", "filename", "hide_default_branch", "country", "homeassistant", "hacs",
    "persistent_directory", "render_readme",
}  # fmt: skip


def test_hacs_json_and_the_manifest_are_what_hacs_reads():
    """What HACS's `hacsjson` and `integration_manifest` checks read, held offline too (validate.yml runs HACS itself)."""
    hacs = json.loads((ROOT.parent.parent / "hacs.json").read_text("utf-8"))
    assert isinstance(hacs.get("name"), str) and hacs["name"] and set(hacs) <= HACS_KEYS
    assert isinstance(hacs.get("render_readme", False), bool)
    assert all(p.isdigit() for p in hacs["homeassistant"].split("."))
    manifest = json.loads((ROOT / "manifest.json").read_text("utf-8"))
    for key in ("domain", "name", "documentation", "issue_tracker", "codeowners", "version"):
        assert manifest.get(key), key
    assert manifest["domain"] == ROOT.name
