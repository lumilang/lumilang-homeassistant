"""The daily read of the public store (scripts/store_check.py, HA-30): red for a design no install accepts."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "store_check.py"
spec = importlib.util.spec_from_file_location("store_check", SCRIPT)
store_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(store_check)

STORE = "https://store.example"
ROOT = {"type": "label", "id": "a", "text": "12:00"}
CURRENT, OLD = {"lumilang": 1, "id": "clock", "root": ROOT}, {"facet": 1, "id": "clock", "root": ROOT}


def serve(monkeypatch, *pages: list[dict]) -> None:
    """The store's answers for one design per document, a list page per argument."""
    answers: dict[str, bytes] = {}
    number = 0
    for at, page in enumerate(pages):
        items = []
        for doc in page:
            number += 1
            raw, version = json.dumps(doc).encode(), f"22222222-2222-4222-8222-{number:012d}"
            sha = hashlib.sha256(raw).hexdigest()
            items.append(
                {"id": version, "slug": f"design-{number}", "title": "Clock", "latest": {"id": version, "seq": 1}}
            )
            answers[f"/v1/versions/{version}"] = json.dumps({"blob": {"sha256": sha}}).encode()
            answers[f"/v1/blobs/{sha}"] = raw
        path = "/v1/items?kind=scene&limit=50" + (f"&cursor=c{at}" if at else "")
        answers[path] = json.dumps({"items": items, "next": f"c{at + 1}" if at + 1 < len(pages) else None}).encode()

    def fetch(url: str) -> bytes:
        if (answer := answers.get(url.removeprefix(STORE))) is None:
            raise OSError(f"404: {url}")
        return answer

    monkeypatch.setattr(store_check, "fetch", fetch)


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
