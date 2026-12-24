"""Journey 1: scripts/install_into_config.sh installs one ref, keeps the old copy, and says what it installed."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang import frontend
from custom_components.lumilang.const import DOMAIN

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "install_into_config.sh"
VERSION = json.loads((ROOT / "custom_components/lumilang/manifest.json").read_text())["version"]


@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_installs_a_checkout_backs_up_the_old_copy_and_names_the_commit(tmp_path):
    sha = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    run = lambda: subprocess.run([str(SCRIPT), str(ROOT), str(tmp_path)], capture_output=True, text=True, check=True)  # noqa: E731
    first = run().stdout
    assert f"installed lumilang {VERSION} (" in first and f"@ {sha[:12]})" in first
    installed = tmp_path / "custom_components" / "lumilang"
    assert (installed / "manifest.json").exists() and not list(installed.rglob("__pycache__"))
    assert (installed / ".installed-from").read_text().split()[0] == sha
    second = run().stdout
    backups = list((tmp_path / "lumilang_backups").iterdir())
    assert len(backups) == 1 and backups[0].name.endswith(sha[:12]) and f"previous copy: {backups[0]}" in second
    assert sorted(p.name for p in (tmp_path / "custom_components").iterdir()) == ["lumilang"]


def test_a_missing_config_dir_is_refused(tmp_path):
    run = subprocess.run([str(SCRIPT), str(ROOT), str(tmp_path / "nope")], capture_output=True, text=True)
    assert run.returncode != 0 and "no config dir" in run.stderr


def test_about_reads_version_and_installed_commit(tmp_path, monkeypatch):
    (tmp_path / "frontend").mkdir()
    (tmp_path / "manifest.json").write_text(json.dumps({"version": "9.9.9"}))
    monkeypatch.setattr(frontend, "HERE", tmp_path / "frontend")
    assert frontend._read_about() == {"version": "9.9.9", "sha": None, "ref": None}
    (tmp_path / ".installed-from").write_text("abc123\nv9.9.9\n")
    assert frontend._read_about() == {"version": "9.9.9", "sha": "abc123", "ref": "v9.9.9"}


async def test_about_over_the_websocket(hass, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/about"})
    assert (await client.receive_json())["result"]["version"] == VERSION
