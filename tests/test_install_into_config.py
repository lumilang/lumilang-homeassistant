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


@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_a_checkout_without_the_built_page_is_refused(tmp_path):
    """The Displays page is built, not committed: a tree from git without it installs a Home Assistant with no page."""
    tree, config = tmp_path / "tree", tmp_path / "config"
    (tree / "custom_components/lumilang").mkdir(parents=True)
    config.mkdir()
    (tree / "custom_components/lumilang/manifest.json").write_text(json.dumps({"version": "9.9.9"}))
    git = ["git", "-C", str(tree), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "x", "--no-verify"], check=True)
    run = subprocess.run([str(SCRIPT), str(tree), str(config)], capture_output=True, text=True)
    assert run.returncode != 0 and "no built Displays page" in run.stderr and "build_frontend.sh" in run.stderr
    assert not (config / "custom_components").exists()


def test_a_missing_config_dir_is_refused(tmp_path):
    run = subprocess.run([str(SCRIPT), str(ROOT), str(tmp_path / "nope")], capture_output=True, text=True)
    assert run.returncode != 0 and "no config dir" in run.stderr


def test_a_folder_from_git_has_no_page_to_read(tmp_path, monkeypatch):
    monkeypatch.setattr(frontend, "HERE", tmp_path)
    assert frontend._read_page() is None
    (tmp_path / "displays.js").write_bytes(b"page")
    assert frontend._read_page() == b"page"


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


def _fake_curl(tmp_path, *, release: bool):
    """A `curl` that answers GitHub's three addresses from files, so the tag path runs without a network."""
    import io
    import tarfile
    import zipfile

    served = tmp_path / "served"
    served.mkdir()
    with zipfile.ZipFile(served / "release.zip", "w") as archive:
        archive.writestr("manifest.json", json.dumps({"version": "9.9.9"}))
        archive.writestr("frontend/displays.js", "built")
        archive.writestr(".installed-from", "0123456789abcdef\nv9.9.9\n")
    tree = io.BytesIO()
    with tarfile.open(fileobj=tree, mode="w:gz") as tar:
        data = json.dumps({"version": "9.9.9"}).encode()
        info = tarfile.TarInfo("repo-abc/custom_components/lumilang/manifest.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    (served / "tree.tgz").write_bytes(tree.getvalue())
    (served / "sha").write_text("abcdef0123456789\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    curl = bin_dir / "curl"
    release_answer = (
        f'cp {served / "release.zip"} "$out"'
        if release
        else 'echo "curl: (22) The requested URL returned error: 404" >&2; exit 22'
    )
    curl.write_text(
        "#!/bin/bash\nout=''; url=''\n"
        'while [ $# -gt 0 ]; do case "$1" in -o) out=$2; shift;; http*) url=$1;; esac; shift; done\n'
        f'case "$url" in\n  */releases/download/*) {release_answer};;\n'
        f"  */commits/*) cat {served / 'sha'};;\n  */tarball/*) cat {served / 'tree.tgz'};;\n  *) exit 22;;\nesac\n"
    )
    curl.chmod(0o755)
    return bin_dir


def test_a_tag_installs_the_releases_zip(tmp_path):
    config = tmp_path / "config"
    config.mkdir()
    env = {"PATH": f"{_fake_curl(tmp_path, release=True)}:/usr/bin:/bin"}
    run = subprocess.run([str(SCRIPT), "v9.9.9", str(config)], capture_output=True, text=True, env=env)
    assert run.returncode == 0, run.stderr
    assert "installed lumilang 9.9.9 (v9.9.9 @ 0123456789ab)" in run.stdout
    assert (config / "custom_components/lumilang/frontend/displays.js").read_text() == "built"


def test_a_ref_with_no_release_and_no_built_page_is_refused_with_a_way_out(tmp_path):
    config = tmp_path / "config"
    config.mkdir()
    env = {"PATH": f"{_fake_curl(tmp_path, release=False)}:/usr/bin:/bin"}
    run = subprocess.run([str(SCRIPT), "some-branch", str(config)], capture_output=True, text=True, env=env)
    assert run.returncode == 1
    assert (
        "no built Displays page" in run.stderr
        and "no release zip for some-branch" in run.stderr
        and "404" in run.stderr
    )
    assert "download lumilang.zip" in run.stderr and "build_frontend.sh" in run.stderr
    assert not (config / "custom_components").exists()
