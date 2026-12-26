"""No job runs on our runners, and no fork reaches a secret or a checkout of its code with a write token.

This holds every workflow edit to GitHub's runners and checks secrets, the privileged triggers, and shared workflows
pinned at a release. It cannot stop a fork's own edit of a workflow: the organisation's runner group does that.
"""

from __future__ import annotations

from pathlib import Path
import re
import subprocess

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.y*ml"))  # GitHub runs .yaml files too
# Events whose run holds the base repository's secrets or a write token even when a fork triggered it.
PRIVILEGED = {
    "pull_request_target", "issue_comment", "workflow_run", "pull_request_review_comment", "discussion_comment",
    "issues", "discussion", "fork", "watch",
}  # fmt: skip
SAME_REPOSITORY = "github.event.pull_request.head.repo.full_name == github.repository"
NOT_DEPENDABOT = "github.actor != 'dependabot[bot]'"  # its runs get no Actions secret either
ON_A_TAG_ONLY = "github.ref_type == 'tag'"
RUNS_ANYWAY = ("!cancelled()", "always()")
SHARED = re.compile(r"uses: lumilang/\.github/\.github/workflows/\S+@[0-9a-f]{40} # v(\d+)\.(\d+)\.(\d+)$", re.M)
PULL_REQUEST_CODE = re.compile(r"pull_request\.head|refs/pull/|github\.head_ref|merge_commit_sha")
HOSTED = "ubuntu-latest"
SHARED_HOSTED = f'["{HOSTED}"]'  # a shared workflow takes its runners as a JSON array
COMMIT_PIN = re.compile(r"@[0-9a-f]{40}$")


def _load(path: Path) -> tuple[set[str], dict, str]:
    """The workflow's events, its jobs, and the text of what every job inherits (env, defaults)."""
    workflow = yaml.safe_load(path.read_text("utf-8"))
    on = workflow.pop("on", workflow.pop(True, None))
    events = {on} if isinstance(on, str) else set(on or ())
    return events, workflow.pop("jobs", None) or {}, _text(workflow)


def _text(value) -> str:
    return yaml.safe_dump(value, width=10_000)


def test_there_are_workflows_to_check():
    assert len(WORKFLOWS) >= 5


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_a_privileged_trigger_reads_no_secret_and_checks_out_no_pull_request_code(path):
    events, jobs, shared = _load(path)
    if not events & PRIVILEGED:
        return
    assert "secrets" not in shared, f"{path.name}: its env hands a secret to a run a fork can start"
    for name, job in jobs.items():
        text = _text(job)
        assert "secrets" not in text, f"{path.name}: {name} hands a secret to a run a fork can start"
        for step in job.get("steps") or []:
            if str(step.get("uses", "")).startswith("actions/checkout"):
                ref = _text(step.get("with") or {})
                assert not PULL_REQUEST_CODE.search(ref), f"{path.name}: {name} checks out pull request code"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_a_job_with_a_secret_skips_a_forks_pull_request(path):
    events, jobs, shared = _load(path)
    if not {"pull_request", "pull_request_review"} & events:
        return
    assert "secrets" not in shared, f"{path.name}: a secret in its env reaches every job, a fork's included"
    for name, job in jobs.items():
        if "secrets" in _text({key: value for key, value in job.items() if key != "if"}):
            for guard in (SAME_REPOSITORY, NOT_DEPENDABOT):
                assert guard in str(job.get("if", "")), f"{path.name}: {name} runs without its secret unless: {guard}"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_a_shared_workflow_is_pinned_at_a_release_that_chooses_runners(path):
    _events, jobs, _shared = _load(path)
    called = [job["uses"] for job in jobs.values() if job.get("uses", "").startswith("lumilang/")]
    released = [tuple(map(int, version)) for version in SHARED.findall(path.read_text("utf-8"))]
    assert len(released) == len(called), f"{path.name}: {called} name no commit with its release in a comment"
    assert all(version >= (1, 1, 0) for version in released), f"{path.name}: {released}"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_every_job_runs_on_githubs_runners(path):
    """This repository is public, so no job of it asks for our runners, whatever started it."""
    _events, jobs, _shared = _load(path)
    for name, job in jobs.items():
        uses = job.get("uses", "")
        if uses.startswith("./"):  # a workflow of this repository, checked as its own file
            continue
        if uses:
            assert (job.get("with") or {}).get("runs-on") == SHARED_HOSTED, (
                f"{path.name}: {name} passes no {SHARED_HOSTED}"
            )
        else:
            assert job.get("runs-on") == HOSTED, f"{path.name}: {name} runs on {job.get('runs-on')}, not {HOSTED}"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_every_outside_action_and_workflow_is_pinned_at_a_commit(path):
    _events, jobs, _shared = _load(path)
    for name, job in jobs.items():
        for step in [job, *(job.get("steps") or [])]:
            uses = str(step.get("uses", ""))
            if uses and not uses.startswith("./"):
                assert COMMIT_PIN.search(uses), f"{path.name}: {name} uses {uses}, not pinned at a commit"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_a_workflow_grants_no_write_to_all_its_jobs(path):
    granted = yaml.safe_load(path.read_text("utf-8")).get("permissions")
    assert granted == "read-all" or (isinstance(granted, dict) and set(granted.values()) <= {"read", "none"}), (
        f"{path.name}: declare read-only or empty permissions at the top; a job asks for more"
    )


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_a_pull_requests_check_never_skips_because_its_dependency_failed(path):
    """GitHub counts a skipped required check as passed: a job that needs another runs anyway and reads its result."""
    events, jobs, _shared = _load(path)
    if "pull_request" not in events:
        return
    for name, job in jobs.items():
        needs, condition = job.get("needs") or [], str(job.get("if", ""))
        if not needs or ON_A_TAG_ONLY in condition:
            continue
        assert any(word in condition for word in RUNS_ANYWAY), f"{path.name}: {name} skips when {needs} fails"
        for needed in [needs] if isinstance(needs, str) else needs:
            read = _text([step for step in job.get("steps") or [] if "if" not in step])
            assert f"needs.{needed}.result" in read, f"{path.name}: {name} does not read how {needed} ended"


def test_a_pin_check_passes_only_with_its_build_or_with_untouched_pins(tmp_path):
    def git(*arguments):
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null")
        subprocess.run(["git", *identity, *arguments], cwd=tmp_path, check=True, capture_output=True)

    def verdict(result):
        script = ROOT / "scripts" / "pins_built.sh"
        return subprocess.run(["bash", str(script), result], cwd=tmp_path, capture_output=True).returncode

    pin = tmp_path / "deps" / "lumilang.json"
    pin.parent.mkdir()
    pin.write_text("1")
    git("init")
    git("add", ".")
    git("commit", "-m", "base")
    assert verdict("skipped") == 1, "no base to compare with proves nothing"
    (tmp_path / "README.md").write_text("a fork's change")
    git("add", ".")
    git("commit", "-m", "elsewhere")
    assert [verdict(result) for result in ("success", "skipped")] == [0, 0]
    assert [verdict(result) for result in ("failure", "cancelled", "")] == [1, 1, 1]
    pin.write_text("2")
    git("add", ".")
    git("commit", "-m", "the pin")
    assert verdict("skipped") == 1


def test_every_required_check_reports_in_the_merge_queue():
    """A workflow that holds a required check and skips `merge_group` would stop every merge."""
    for name in ("e2e.yml", "runner-choice.yml", "test.yml", "validate.yml"):
        events, _jobs, _shared = _load(ROOT / ".github" / "workflows" / name)
        assert "merge_group" in events, f"{name}: does not run in the merge queue"


def test_only_the_release_publish_job_writes_and_only_for_this_repositorys_tags():
    _events, jobs, shared = _load(WORKFLOWS[0].parent / "release.yml")
    assert "write" not in shared
    assert [name for name, job in jobs.items() if "write" in _text(job.get("permissions", {}))] == ["publish"]
    condition = jobs["publish"]["if"]
    assert ON_A_TAG_ONLY in condition
    assert "github.repository == 'lumilang/lumilang-homeassistant'" in condition


def test_the_checks_fail_on_the_workflows_they_guard_against(tmp_path):
    """The rules above, each fed a workflow that breaks it."""
    checkout = {"uses": "actions/checkout@v5", "with": {"ref": "${{ github.head_ref }}"}}
    cases = (
        (
            test_a_privileged_trigger_reads_no_secret_and_checks_out_no_pull_request_code,
            {"on": "pull_request_target", "jobs": {"a": {"steps": [checkout]}}},
        ),
        (
            test_a_job_with_a_secret_skips_a_forks_pull_request,
            {"on": "pull_request", "jobs": {"a": {"env": {"T": "${{ secrets.TOKEN }}"}}}},
        ),
        (
            test_a_job_with_a_secret_skips_a_forks_pull_request,
            {"on": "pull_request", "env": {"T": "${{ secrets.TOKEN }}"}, "jobs": {"a": {"if": SAME_REPOSITORY}}},
        ),
        (
            test_a_privileged_trigger_reads_no_secret_and_checks_out_no_pull_request_code,
            {"on": "issues", "jobs": {"a": {"env": {"T": "${{ secrets.TOKEN }}"}}}},
        ),
        (
            test_a_job_with_a_secret_skips_a_forks_pull_request,
            {"on": "pull_request", "jobs": {"a": {"if": SAME_REPOSITORY, "secrets": "inherit"}}},
        ),
        (
            test_a_shared_workflow_is_pinned_at_a_release_that_chooses_runners,
            {"on": "push", "jobs": {"a": {"uses": "lumilang/.github/.github/workflows/cla.yml@main"}}},
        ),
        (test_every_job_runs_on_githubs_runners, {"on": "push", "jobs": {"a": {"runs-on": ["self-hosted"]}}}),
        (test_every_job_runs_on_githubs_runners, {"on": "push", "jobs": {"a": {"runs-on": "${{ matrix.runner }}"}}}),
        (
            test_every_job_runs_on_githubs_runners,
            {"on": "push", "jobs": {"a": {"uses": "lumilang/.github/.github/workflows/cla.yml@v1.1.0"}}},
        ),
        (
            test_a_pull_requests_check_never_skips_because_its_dependency_failed,
            {"on": "pull_request", "jobs": {"a": {"needs": "b", "steps": [{"run": "true"}]}}},
        ),
        (
            test_every_outside_action_and_workflow_is_pinned_at_a_commit,
            {
                "on": "push",
                "jobs": {"a": {"permissions": {"contents": "write"}, "steps": [{"uses": "someone/release@v3"}]}},
            },
        ),
        (test_a_workflow_grants_no_write_to_all_its_jobs, {"on": "push", "jobs": {}}),
        (test_a_workflow_grants_no_write_to_all_its_jobs, {"on": "push", "permissions": {"contents": "write"}}),
    )
    for check, workflow in cases:
        path = tmp_path / f"{check.__name__}.yml"
        path.write_text(yaml.safe_dump(workflow))
        with pytest.raises(AssertionError):
            check(path)
