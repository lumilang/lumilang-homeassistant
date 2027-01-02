"""A released file is downloaded once and kept (scripts/release_file.py): GitHub's count is about homes, not tests."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import sys
import urllib.error

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import release_file

BODY = b"the released file"
SUM = hashlib.sha256(BODY).hexdigest()


@pytest.fixture
def github(monkeypatch, tmp_path):
    """GitHub's answers by the end of their address; what was asked is in the list returned."""
    asked: list[str] = []
    release = {"assets": [{"name": "lumilang.zip", "digest": f"sha256:{SUM}"}]}
    answers = {
        "/tags/v1.2.3": json.dumps(release).encode(),
        "lumilang.zip": BODY,
        "lumilang.zip.sha256": f"{SUM}  x".encode(),
    }

    def read(url: str, **_headers: str) -> bytes:
        asked.append(url.rsplit("/", 1)[-1])
        found = next((answer for end, answer in answers.items() if url.endswith(end)), 404)
        if isinstance(found, int):
            raise urllib.error.HTTPError(url, found, "no", {}, io.BytesIO())
        return found

    monkeypatch.setattr(release_file, "read", read)
    monkeypatch.setenv("LUMILANG_RELEASES", str(tmp_path))
    asked_and_answers = type("GitHub", (), {"asked": asked, "answers": answers})
    return asked_and_answers


def downloads(github) -> int:
    return github.asked.count("lumilang.zip")


def test_the_second_use_downloads_nothing(github, tmp_path):
    first, second = release_file.kept("v1.2.3"), release_file.kept("v1.2.3")
    assert first == second and first.read_bytes() == BODY
    assert downloads(github) == 1
    assert len((tmp_path / "downloads.tsv").read_text().splitlines()) == 1


def test_a_damaged_copy_is_fetched_again(github):
    release_file.kept("v1.2.3").write_bytes(b"half")
    assert release_file.kept("v1.2.3").read_bytes() == BODY and downloads(github) == 2


@pytest.mark.parametrize("before", [True, False], ids=["kept", "nothing kept"])
def test_when_the_api_refuses_the_kept_or_published_sum_decides(github, before):
    if before:
        release_file.kept("v1.2.3")
    github.answers["/tags/v1.2.3"] = 403
    assert release_file.kept("v1.2.3").read_bytes() == BODY and downloads(github) == 1


def test_a_file_that_is_not_the_published_one_is_refused_and_not_kept(github, tmp_path):
    github.answers["lumilang.zip"] = b"another"
    with pytest.raises(SystemExit, match="is not the published"):
        release_file.kept("v1.2.3")
    assert not (tmp_path / "v1.2.3" / "lumilang.zip").exists()


@pytest.mark.parametrize("tag", ["v9.9.9", "main", "../v1.2.3"])
def test_what_is_no_release_is_refused(github, tag):
    with pytest.raises(SystemExit):
        release_file.kept(tag)
    assert downloads(github) == 0
