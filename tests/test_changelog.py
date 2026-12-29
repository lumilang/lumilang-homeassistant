"""The changelog is a small file per pull request, written into CHANGELOG.md by the release."""  # @req HA-98

from __future__ import annotations

import importlib.util
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("changelog_script", ROOT / "scripts/changelog.py")
changelog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(changelog)
pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="needs git")

LOG = "# Changelog\n\nFormat: Keep a Changelog.\n\n## 0.1.0 — 2026-01-01\n\n### Added\n- first\n"


def git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "custom_components/lumilang").mkdir(parents=True)
    (tmp_path / "custom_components/lumilang/manifest.json").write_text('{"version": "0.2.0"}')
    (tmp_path / "CHANGELOG.md").write_text(LOG)
    (tmp_path / "changelog.d").mkdir()
    (tmp_path / "changelog.d/README.md").write_text("how\n")
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "base")
    git(tmp_path, "checkout", "-q", "-b", "work")
    return tmp_path


def commit(root: Path, **files: str) -> None:
    for name, text in files.items():
        path = root / name.replace("__", "/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "work")


def test_a_visible_change_needs_its_file(repo, capsys):
    commit(repo, custom_components__lumilang__x="x = 1\n")
    assert changelog.check("main", repo) == 1
    assert "adds no changelog.d/<slug>.<kind>.md" in capsys.readouterr().out
    commit(repo, **{"changelog.d__tile-rename.changed.md": "- A tile is renamed on the glass.\n"})
    assert changelog.check("main", repo) == 0


def test_a_change_nobody_sees_needs_none_or_nothing(repo):
    commit(repo, tests__test_x="x = 1\n")
    assert changelog.check("main", repo) == 0


def test_a_file_that_is_not_an_entry_is_refused(repo, capsys):
    commit(
        repo,
        **{
            "changelog.d__Bad Name.md": "- x\n",
            "changelog.d__no-bullet.fixed.md": "x\n",
            "changelog.d__why.none.md": "a\nb\n",
        },
    )
    assert changelog.check("main", repo) == 1
    out = capsys.readouterr().out
    assert (
        "Bad Name.md: the name is" in out
        and "no-bullet.fixed.md: starts with `- `" in out
        and "why.none.md: one line" in out
    )


def test_the_release_writes_the_files_in_order_and_removes_them(repo):
    commit(
        repo,
        **{
            "changelog.d__b-fix.fixed.md": "- Fixed b,\n  on two lines.\n",
            "changelog.d__a-new.added.md": "- Added a.\n",
            "changelog.d__c-new.added.md": "- Added c.\n",
            "changelog.d__d-need.action-required.md": "- Do this first.\n",
            "changelog.d__e-ci.none.md": "CI only\n",
        },
    )
    assert changelog.release("0.2.0", "2026-02-02", repo) == 0
    text = (repo / "CHANGELOG.md").read_text()
    assert text.startswith(
        "# Changelog\n\nFormat: Keep a Changelog.\n\n## 0.2.0 — 2026-02-02\n\n"
        "### Action required\n- Do this first.\n\n### Added\n- Added a.\n- Added c.\n\n"
        "### Fixed\n- Fixed b,\n  on two lines.\n\n## 0.1.0"
    )
    assert "CI only" not in text and sorted(p.name for p in (repo / "changelog.d").iterdir()) == ["README.md"]
    assert changelog.check_release(repo) == 0  # the manifest says 0.2.0
    commit(repo, **{"changelog.d__f.fixed.md": "- later\n"})
    assert changelog.check_release(repo) == 1


def test_the_release_pull_request_needs_no_file_of_its_own(repo):
    commit(repo, **{"changelog.d__a.added.md": "- A.\n"})
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "work")
    git(repo, "checkout", "-q", "-b", "release")
    changelog.release("0.2.0", "2026-02-02", repo)
    commit(repo, custom_components__lumilang__manifest_x="1")
    assert changelog.check("main", repo) == 0


def test_this_repository_holds_the_files_it_has_well_formed():
    assert [f for path in changelog.fragments() for f in changelog.faults(path)] == []


def test_a_pull_request_that_edits_the_changelog_itself_is_refused(repo, capsys):
    commit(repo, **{"CHANGELOG.md": LOG + "- hand written\n"})
    assert changelog.check("main", repo) == 1
    assert "written by the release" in capsys.readouterr().out


def test_the_release_refuses_lines_left_under_unreleased(repo):
    commit(
        repo,
        **{
            "CHANGELOG.md": LOG.replace("## 0.1.0", "## Unreleased\n\n- old\n\n## 0.1.0"),
            "changelog.d__a.added.md": "- A.\n",
        },
    )
    with pytest.raises(SystemExit, match="Unreleased holds lines"):
        changelog.release("0.2.0", "2026-02-02", repo)


def test_adopt_moves_a_branchs_unreleased_lines_into_files(repo, capsys):
    log = "# Changelog\n\nFormat.\n\n## Unreleased\n\n## 0.1.0 — 2026-01-01\n\n### Added\n- first\n"
    commit(repo, **{"CHANGELOG.md": log})
    git(repo, "checkout", "-q", "-b", "mine")
    mine = log.replace(
        "## Unreleased\n",
        "## Unreleased\n\n### Added\n- A thing.\n  It goes on.\n\n  A second paragraph.\n- Another.\n\n"
        "### Fixed\n- A fault.\n",
    ).replace("- first\n", "- first\n- edited into a release\n")
    commit(repo, **{"CHANGELOG.md": mine})
    base = subprocess.run(["git", "-C", str(repo), "rev-parse", "main"], capture_output=True, text=True).stdout.strip()
    base = subprocess.run(
        ["git", "-C", str(repo), "merge-base", "main", "mine"], capture_output=True, text=True
    ).stdout.strip()
    assert changelog.adopt("mine", base, "mine", repo) == 0
    assert (
        repo / "changelog.d/mine.added.md"
    ).read_text() == "- A thing.\n  It goes on.\n\n  A second paragraph.\n- Another.\n"
    assert (repo / "changelog.d/mine.fixed.md").read_text() == "- A fault.\n"
    assert [f for path in changelog.fragments(repo) for f in changelog.faults(path)] == []
    assert "not under Unreleased, left for you to place: - edited into a release" in capsys.readouterr().out


TAKE = ROOT / "scripts/take_main_in.sh"


@pytest.fixture
def clones(tmp_path):
    """origin (bare), a clone where work lands on main, and a clone on a branch written before the files."""
    env = {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.test",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.test",
        "PATH": "/usr/bin:/bin",
    }

    def run(where, *args):
        return subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True, env=env)

    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    landing, feature = tmp_path / "landing", tmp_path / "feature"
    subprocess.run(["git", "clone", "-q", str(origin), str(landing)], check=True, capture_output=True)
    page = landing / "custom_components/lumilang/frontend"
    page.mkdir(parents=True)
    (page / "displays.js").write_text("built 1\n")
    (landing / "src.txt").write_text("one\ntwo\nthree\n")
    (landing / "CHANGELOG.md").write_text(
        "# Changelog\n\nFormat.\n\n## Unreleased\n\n## 0.1.0 — 2026-01-01\n\n### Added\n- first\n"
    )
    run(landing, "add", "-A")
    run(landing, "commit", "-qm", "base")
    run(landing, "push", "-q", "origin", "main")
    subprocess.run(["git", "clone", "-q", str(origin), str(feature)], check=True, capture_output=True)
    run(feature, "checkout", "-q", "-b", "tile-names")
    (feature / "custom_components/lumilang/frontend/displays.js").write_text("built by the branch\n")
    (feature / "CHANGELOG.md").write_text(
        "# Changelog\n\nFormat.\n\n## Unreleased\n\n### Added\n- Tiles have names.\n\n"
        "## 0.1.0 — 2026-01-01\n\n### Added\n- first\n"
    )
    run(feature, "add", "-A")
    run(feature, "commit", "-qm", "the branch's work")
    # main moves on: the built files leave git, the changelog becomes files, a release is written
    run(landing, "rm", "-q", "custom_components/lumilang/frontend/displays.js")
    (landing / "scripts").mkdir()
    shutil.copy(ROOT / "scripts/changelog.py", landing / "scripts/changelog.py")
    (landing / "changelog.d").mkdir()
    (landing / "changelog.d/README.md").write_text("how\n")
    (landing / "CHANGELOG.md").write_text(
        "# Changelog\n\nFormat.\n\n## 0.2.0 — 2026-02-02\n\n### Fixed\n- A fix.\n\n"
        "## 0.1.0 — 2026-01-01\n\n### Added\n- first\n"
    )
    run(landing, "add", "-A")
    run(landing, "commit", "-qm", "main moves on")
    run(landing, "push", "-q", "origin", "main")
    return feature, landing, run, env


def take(feature, env):
    return subprocess.run(["bash", str(TAKE)], cwd=feature, capture_output=True, text=True, env=env)


def test_take_main_in_drops_the_built_file_and_moves_the_changelog_lines(clones):
    feature, landing, run, env = clones
    done = take(feature, env)
    assert done.returncode == 0, done.stderr
    assert "your built copies are deleted" in done.stderr
    assert run(feature, "ls-files", "custom_components/lumilang/frontend/displays.js").stdout == ""
    assert (feature / "changelog.d/tile-names.added.md").read_text() == "- Tiles have names.\n"
    assert (feature / "CHANGELOG.md").read_text() == (landing / "CHANGELOG.md").read_text()
    assert run(feature, "status", "--short").stdout == ""
    assert len(run(feature, "rev-list", "--parents", "-n1", "HEAD").stdout.split()) == 3  # a merge: no rebase
    assert "already has main" in take(feature, env).stderr  # a second run changes nothing


def test_take_main_in_refuses_a_dirty_tree_and_leaves_a_source_conflict_to_the_person(clones):
    feature, landing, run, env = clones
    (feature / "src.txt").write_text("changed here\n")
    refused = take(feature, env)
    assert refused.returncode == 1 and "commit or stash" in refused.stderr
    run(feature, "commit", "-qam", "edit")
    (landing / "src.txt").write_text("changed there\n")
    run(landing, "commit", "-qam", "edit the same line")
    run(landing, "push", "-q", "origin", "main")
    stopped = take(feature, env)
    assert stopped.returncode == 2 and "src.txt" in stopped.stderr and "resolve them" in stopped.stderr
    assert (feature / "changelog.d/tile-names.added.md").exists()  # what could be done is done; the merge stays open
    assert run(feature, "rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0


def test_a_release_that_bumps_the_version_may_write_the_changelog_itself(repo):
    manifest = "custom_components__lumilang__manifest.json"
    commit(repo, **{"CHANGELOG.md": LOG + "- hand written\n", manifest: '{"version": "0.3.0"}'})
    assert changelog.check("main", repo) == 0
