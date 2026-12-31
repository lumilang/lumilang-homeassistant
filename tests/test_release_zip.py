"""Journey 1 without HACS: the release zip holds the integration as checked in, and installs by hand."""  # @req HA-98

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "custom_components" / "lumilang"
SCRIPT = ROOT / "scripts" / "release_zip.py"
VERSION = json.loads((SOURCE / "manifest.json").read_text())["version"]
pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="needs git")


def build(out: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), str(out), *args], capture_output=True, text=True)


def test_the_zip_holds_every_file_at_its_root_and_the_same_tree_gives_the_same_bytes(tmp_path):
    assert build(tmp_path / "a.zip", "--tag", f"v{VERSION}").returncode == 0
    assert build(tmp_path / "b.zip", "--tag", f"v{VERSION}").returncode == 0
    assert (tmp_path / "a.zip").read_bytes() == (tmp_path / "b.zip").read_bytes()
    expected = {
        path.relative_to(SOURCE).as_posix()
        for path in SOURCE.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.name != ".installed-from"
    }
    with zipfile.ZipFile(tmp_path / "a.zip") as archive:
        assert set(archive.namelist()) == expected | {".installed-from", "LICENSE", "NOTICE"}
        assert archive.read("LICENSE") == (ROOT / "LICENSE").read_bytes()
        assert json.loads(archive.read("manifest.json"))["version"] == VERSION
        assert archive.read(".installed-from").decode().split("\n")[1] == f"v{VERSION}"


def test_every_file_goes_in_unchanged_the_vendored_renderer_and_library_too(tmp_path):
    """vendor/ (the virtual panel and the ha library the editor draws from with no network) by sha256 like the rest."""
    assert build(tmp_path / "a.zip").returncode == 0
    with zipfile.ZipFile(tmp_path / "a.zip") as archive:
        for path in SOURCE.rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts and path.name != ".installed-from":
                name = path.relative_to(SOURCE).as_posix()
                zipped, tree = (hashlib.sha256(data).hexdigest() for data in (archive.read(name), path.read_bytes()))
                assert zipped == tree, name


def test_a_tree_without_the_built_page_is_refused(tmp_path):
    """displays.js and editor.js are built (scripts/build_frontend.sh), not in git: a zip without them is no release."""
    tree = tmp_path / "tree"
    (tree / "scripts").mkdir(parents=True)
    (tree / "custom_components/lumilang/frontend").mkdir(parents=True)
    shutil.copy(SCRIPT, tree / "scripts" / SCRIPT.name)
    (tree / "custom_components/lumilang/manifest.json").write_text(json.dumps({"version": "9.9.9"}))
    (tree / "custom_components/lumilang/frontend/editor.js").write_text("// built")
    for name in ("LICENSE", "NOTICE"):
        (tree / name).write_text(name)
    env = {"GITHUB_SHA": "0" * 40, "GITHUB_REF_NAME": "x", "PATH": "/usr/bin:/bin"}

    def run() -> subprocess.CompletedProcess:
        command = [sys.executable, str(tree / "scripts" / SCRIPT.name), str(tmp_path / "x.zip")]
        return subprocess.run(command, capture_output=True, text=True, env=env)

    refused = run()
    assert (
        refused.returncode != 0
        and "frontend/displays.js is not built" in refused.stderr
        and "build_frontend.sh" in refused.stderr
    )
    (tree / "custom_components/lumilang/frontend/displays.js").write_text("// built")
    assert run().returncode == 0


def test_a_tag_that_is_not_the_manifest_version_is_refused(tmp_path):
    run = build(tmp_path / "x.zip", "--tag", "v0.0.0-not-this")
    assert run.returncode != 0 and f"v{VERSION}" in run.stderr and not (tmp_path / "x.zip").exists()


def test_the_install_script_unpacks_the_zip_into_custom_components(tmp_path):
    assert build(tmp_path / "lumilang.zip", "--tag", f"v{VERSION}").returncode == 0
    config = tmp_path / "config"
    config.mkdir()
    run = subprocess.run(
        [str(ROOT / "scripts" / "install_into_config.sh"), str(tmp_path / "lumilang.zip"), str(config)],
        capture_output=True,
        text=True,
        check=True,
    )
    installed = config / "custom_components" / "lumilang"
    assert f"installed lumilang {VERSION} (v{VERSION} @ " in run.stdout
    assert (installed / "manifest.json").read_bytes() == (SOURCE / "manifest.json").read_bytes()
    assert (installed / ".installed-from").read_text().split()[1] == f"v{VERSION}"


def test_a_zip_that_is_not_a_release_is_refused(tmp_path):
    with zipfile.ZipFile(tmp_path / "other.zip", "w") as archive:
        archive.writestr("manifest.json", "{}")
    config = tmp_path / "config"
    config.mkdir()
    run = subprocess.run(
        [str(ROOT / "scripts" / "install_into_config.sh"), str(tmp_path / "other.zip"), str(config)],
        capture_output=True,
        text=True,
    )
    assert run.returncode != 0 and "not a lumilang release zip" in run.stderr
    assert not (config / "custom_components" / "lumilang").exists()


def test_the_camera_simulator_never_ships(tmp_path, monkeypatch):  # @req PLG-99
    sys.path.insert(0, str(SCRIPT.parent))
    import release_zip

    fake = tmp_path / "lumilang"
    shutil.copytree(SOURCE, fake, ignore=shutil.ignore_patterns("__pycache__"))
    (fake / "camera_test.py").write_text("DOMAIN = 'fake_camera'\n")
    monkeypatch.setattr(release_zip, "SOURCE", fake)
    with pytest.raises(SystemExit, match="fake_camera"):
        release_zip.files()


def test_a_tag_publishes_a_pre_release_and_not_the_latest():  # @req HA-98
    """HACS, the Marketplace and the README's download take the latest release: a new one is offered to nobody else."""
    text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    steps = yaml.safe_load(text)["jobs"]["publish"]["steps"]
    (publish,) = [s["with"] for s in steps if "action-gh-release" in s.get("uses", "")]
    assert publish["prerelease"] is True and publish["make_latest"] == "false"
