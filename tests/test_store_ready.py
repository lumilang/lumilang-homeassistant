"""HA-168: what the Marketplace catalog (hacs/default) reads from this repository is in place."""

from __future__ import annotations

import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = json.loads((ROOT / "custom_components/lumilang/manifest.json").read_text())
CATEGORIES = {  # homeassistant/components/homeassistant/strings.json of Core, the top level; a dot adds a subcategory
    "ai_voice",
    "appliances_cleaning",
    "blinds_curtains",
    "buttons_remotes",
    "climate",
    "computers_network",
    "diy_makers",
    "energy",
    "finance",
    "garden_plants",
    "health_wellbeing",
    "helpers",
    "hubs_protocols",
    "lighting",
    "local_services",
    "media_entertainment",
    "messaging_notifications",
    "news_social_media",
    "other_ecosystems",
    "pets",
    "plugs_switches",
    "presence_location",
    "productivity_information",
    "security_safety",
    "sensors",
    "vehicles_transport",
    "water",
    "weather_alerts",
}
CONNECTIVITY = {
    "bluetooth",
    "cloud",
    "dali",
    "dect",
    "enocean",
    "esphome",
    "homekit",
    "host",
    "infrared",
    "insteon",
    "knx",
    "lorawan",
    "matter",
    "modbus",
    "mqtt",
    "network",
    "onewire",
    "rf",
    "serial",
    "x10",
    "zigbee",
    "zwave",
}


def test_the_manifest_has_what_the_catalog_requires():
    for key in ("domain", "name", "version", "documentation", "issue_tracker", "codeowners"):
        assert MANIFEST.get(key), key
    assert 1 <= len(MANIFEST["categories"]) <= 3
    assert len(set(MANIFEST["categories"])) == len(MANIFEST["categories"])
    assert {c.split(".")[0] for c in MANIFEST["categories"]} <= CATEGORIES
    assert MANIFEST["connectivity"] and set(MANIFEST["connectivity"]) <= CONNECTIVITY


def test_the_catalog_reads_the_brand_icon_and_the_zip():
    hacs = json.loads((ROOT / "hacs.json").read_text())
    assert hacs["name"] and hacs["zip_release"] is True and hacs["filename"] == "lumilang.zip"
    assert hacs["hide_default_branch"] is True, "main has no release zip: offered as a version, it cannot install"
    assert (ROOT / "custom_components/lumilang/brand/icon.png").is_file()


def test_the_action_ignores_no_check():
    workflow = (ROOT / ".github/workflows/validate.yml").read_text()
    assert "hacs/action@" in workflow
    assert not re.search(r"^\s*ignore:", workflow, re.M), "the catalog takes no ignored check"


def test_the_readme_survives_being_shown_elsewhere():
    """HACS and the Marketplace render the README away from the repository: a relative path goes nowhere there."""
    readme = (ROOT / "README.md").read_text()
    prose = re.sub(r"```.*?```", "", readme, flags=re.S)
    for target in re.findall(r"\]\(([^)\s]+)", prose) + re.findall(r'(?:src|href|srcset)="([^"]+)"', prose):
        assert target.startswith(("https://", "#")), f"relative target in the README: {target}"
    assert prose.count("ha-marketplace:exclude-start") == prose.count("ha-marketplace:exclude-end") >= 1
    assert "## What goes to the internet" in readme
