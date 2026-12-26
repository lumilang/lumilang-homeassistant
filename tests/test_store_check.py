"""The daily read of the public store (scripts/store_check.py, HA-30): red for a design no install accepts."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

from custom_components.lumilang.store import MAX_DOC, Store, StoreError

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "store_check.py"
spec = importlib.util.spec_from_file_location("store_check", SCRIPT)
store_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(store_check)

STORE = "https://store.example"
LIST = "/v1/items?kind=scene&limit=50"
ROOT = {"type": "label", "id": "a", "text": "12:00"}
CURRENT, OLD = {"lumilang": 1, "id": "clock", "root": ROOT}, {"facet": 1, "id": "clock", "root": ROOT}


def serve(monkeypatch, *pages: list[dict], version: dict | None = None, item: dict | None = None) -> dict[str, bytes]:
    """The store's answers for one design per document, a list page per argument; `version` and `item` add to each."""
    answers: dict[str, bytes] = {}
    number = 0
    for at, page in enumerate(pages):
        items = []
        for doc in page:
            number += 1
            raw = json.dumps(doc).encode()
            item_id, version_id = (f"{part * 8}-2222-4222-8222-{number:012d}" for part in "12")
            sha = hashlib.sha256(raw).hexdigest()
            latest = {"id": version_id, "seq": 1}
            items.append({"id": item_id, "slug": f"design-{number}", "latest": latest, **(item or {})})
            answer = {"blob": {"sha256": sha, "size": len(raw)}, "item": {"id": item_id}, "yanked_at": None}
            answers[f"/v1/versions/{version_id}"] = json.dumps(answer | (version or {})).encode()
            answers[f"/v1/blobs/{sha}"] = raw
        path = f"{LIST}&cursor=c{at}" if at else LIST
        answers[path] = json.dumps({"items": items, "next": f"c{at + 1}" if at + 1 < len(pages) else None}).encode()

    async def get(self, path: str, cap: int, headers=None) -> tuple[int, bytes, None]:
        if (answer := answers.get(path)) is None:
            raise StoreError("not_found")
        return 200, answer, None

    monkeypatch.setattr(Store, "_get", get)
    return answers


def test_a_store_of_current_designs_is_good(monkeypatch):
    serve(monkeypatch, [CURRENT], [{**CURRENT, "id": "second"}])
    assert store_check.report(STORE) == (True, f"{store_check.GOOD} 2 read from {STORE}.\n")


def test_one_design_in_the_old_format_on_a_later_page_is_named(monkeypatch):
    serve(monkeypatch, [CURRENT], [OLD])
    good, text = store_check.report(STORE)
    assert not good
    assert "1 of the 2 designs" in text and "`design-2`" in text and "'lumilang' must be 1" in text


@pytest.mark.parametrize(("pages", "said"), [([[]], "lists no design"), ([], "could not be read")])
def test_an_empty_store_or_none_is_not_good(monkeypatch, pages, said):
    serve(monkeypatch, *pages)
    good, text = store_check.report(STORE)
    assert not good and said in text


@pytest.mark.parametrize(
    ("version", "said"),
    [
        ({"yanked_at": "2026-01-01"}, "withdrawn"),
        ({"item": {"id": "another"}}, "another item"),
        ({"blob": {"sha256": "a" * 64, "size": MAX_DOC + 1}}, "too_big"),
        ({"blob": {"sha256": "a" * 64}}, "bad_answer"),
        ({"files": [{"role": "state", "sha256": "a" * 64, "size": 2}]}, "not_found"),
    ],
)
def test_what_an_install_refuses_beside_the_document_is_not_good(monkeypatch, version, said):
    serve(monkeypatch, [CURRENT], version=version)
    good, text = store_check.report(STORE)
    assert not good and said in text


@pytest.mark.parametrize(
    "answer",
    [
        b"<html>",
        b"[]",
        b"{}",
        b'{"items": {}, "next": null}',
        b'{"items": [], "next": 5}',
        b'{"items": [], "next": "c0"}',
    ],
)
def test_a_list_of_another_shape_is_not_good(monkeypatch, answer):
    answers = serve(monkeypatch, [CURRENT])
    answers[LIST] = answers[f"{LIST}&cursor=c0"] = answer
    assert store_check.report(STORE) == (False, f"The list of the store at {STORE} could not be read: bad_answer\n")


def test_a_list_without_its_next_page_field_is_not_good(monkeypatch):
    answers = serve(monkeypatch, [CURRENT])
    answers[LIST] = json.dumps({"items": json.loads(answers[LIST])["items"]}).encode()
    assert not store_check.report(STORE)[0]


def test_an_entry_the_integration_does_not_read_is_not_left_out(monkeypatch):
    serve(monkeypatch, [CURRENT], item={"latest": None})
    good, text = store_check.report(STORE)
    assert not good and "list entry" in text


def test_the_stores_text_is_one_short_code_span_a_line(monkeypatch):
    part = {"x\n\n::error::`@octocat": {"root": {"type": "nope"}}}
    documents = [{**CURRENT, "id": str(n), "components": part} for n in range(60)]
    serve(monkeypatch, documents, item={"slug": "a` @octocat" + "z" * 100_000})
    text = store_check.report(STORE)[1]
    assert len(text) < 65_000 and "and 10 more" in text
    lines = text.splitlines()[2:-1]
    assert len(lines) == 50 and all(line.startswith("- `") and line.count("`") == 4 for line in lines)
    assert all("@" not in outside for line in lines for outside in line.split("`")[::2])


def test_the_script_itself_reports_a_store_that_does_not_answer(tmp_path):
    out = tmp_path / "report.md"
    done = subprocess.run([sys.executable, SCRIPT, "--store", "http://127.0.0.1:1", "--report", out], timeout=60)
    assert done.returncode == 1 and "unreachable" in out.read_text(encoding="utf-8")
