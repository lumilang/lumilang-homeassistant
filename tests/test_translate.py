"""scripts/translate.py against a stubbed Claude: what it asks for, what it writes, what it refuses to write."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import translate

import i18n


class Flat(i18n.Catalogue):
    """A catalogue in tmp_path, so the test touches no real file."""

    def __init__(self, folder: Path, source: dict[str, str]) -> None:
        object.__setattr__(self, "name", "t")
        object.__setattr__(self, "where", "a test")
        object.__setattr__(self, "folder", folder)
        (folder / "en.json").write_text(json.dumps(source))

    def source(self):
        return json.loads((self.folder / "en.json").read_text())

    def languages(self):
        return ["de"]

    def target(self, lang):
        p = self.folder / f"{lang}.json"
        return json.loads(p.read_text()) if p.exists() else {}

    def write(self, lang, flat):
        (self.folder / f"{lang}.json").write_text(json.dumps(self.ordered(flat)))


class Claude:
    """Answers each request from `answers` (key -> list of texts, one per ask); records the requests."""

    def __init__(self, answers: dict[str, list[str]]) -> None:
        self.answers, self.requests = answers, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.requests.append(kw)
        batch = json.loads(kw["messages"][0]["content"].split("\n\n", 1)[1])
        out = [{"key": i["key"], "text": self.answers[i["key"]].pop(0)} for i in batch if self.answers.get(i["key"])]
        text = json.dumps({"translations": out})
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)])


@pytest.fixture
def cat(tmp_path, monkeypatch):
    monkeypatch.setattr(i18n, "I18N", tmp_path / "i18n")
    (tmp_path / "i18n").mkdir()
    (tmp_path / "i18n" / "glossary.json").write_text(
        json.dumps({"keep": ["Home Assistant"], "terms": {"panel": {"de": "Panel"}}, "style": {"de": "du"}})
    )
    (tmp_path / "i18n" / "context").mkdir()
    (tmp_path / "i18n" / "context" / "t.json").write_text(
        json.dumps(
            {
                "prefixes": {"": "A label."},
                "keys": {"short": {"note": "A button.", "max": 6}},
                "placeholders": {"n": "a number"},
            }
        )
    )
    c = Flat(
        tmp_path,
        {
            "hello": "Hello",
            "count": "{n, plural, one {# panel} other {# panels}}",
            "ha": "Home Assistant's panel",
            "short": "Go",
        },
    )
    monkeypatch.setitem(i18n.CATALOGUES, "t", c)
    return c


def test_it_translates_what_is_missing_and_marks_it_machine(cat):
    claude = Claude(
        {
            "hello": ["Hallo"],
            "count": ["{n, plural, one {# Panel} other {# Panels}}"],
            "ha": ["Panel von Home Assistant"],
            "short": ["Los"],
        }
    )
    assert translate.translate("de", ["t"], claude) == {"t": {}}
    assert cat.target("de") == {
        "hello": "Hallo",
        "count": "{n, plural, one {# Panel} other {# Panels}}",
        "ha": "Panel von Home Assistant",
        "short": "Los",
    }
    meta = i18n.meta(cat, "de")
    assert meta["hello"]["review"] == "machine" and meta["hello"]["by"] == "claude-sonnet-5-5"
    assert meta["hello"]["sha"] == i18n.sha("Hello")
    req = claude.requests[0]
    assert req["model"] == "claude-sonnet-5-5" and req["output_config"]["format"]["type"] == "json_schema"
    assert "Home Assistant" in req["system"] and '"panel": "Panel"' in req["system"] and "du" in req["system"]
    sent = {i["key"]: i for i in json.loads(req["messages"][0]["content"].split("\n\n", 1)[1])}
    assert sent["short"]["max"] == 6 and sent["short"]["note"] == "A label. A button."
    assert sent["count"]["placeholders"] == {"n": "a number"}


def test_a_bad_answer_is_asked_again_once_then_left_missing(cat):
    claude = Claude(
        {
            "hello": ["Hallo {x}", "Hallo"],  # a placeholder English lacks, then right
            "count": ["{n, plural, one {# Panel}}", "{n, plural, one {# Panel}}"],  # no `other`, twice
            "ha": ["Panel von HA"],  # the kept name translated, and no second answer
            "short": ["Loslegen jetzt"],  # over its budget
        }
    )
    failed = translate.translate("de", ["t"], claude)["t"]
    assert cat.target("de") == {"hello": "Hallo"}
    assert set(failed) == {"count", "ha", "short"} and "other" in failed["count"]
    assert len(claude.requests) == 2
    retry = json.loads(claude.requests[1]["messages"][0]["content"].split("\n\n", 1)[1])
    assert {r["key"] for r in retry} == {"hello", "count", "ha", "short"} and all(r["why"] for r in retry)


def test_stale_entries_are_redone_and_reviewed_current_ones_never(cat):
    cat.write("de", {"hello": "Hallo", "count": "{n, plural, other {# Panels}}", "ha": "Alt", "short": "Los"})
    i18n.write_meta(
        cat,
        "de",
        {
            "hello": {"sha": i18n.sha("Hello"), "review": "reviewed"},  # current and reviewed: kept
            "count": {"sha": i18n.sha("Hello"), "review": "reviewed"},  # English changed since: redone
            "ha": {"sha": i18n.sha("Home Assistant's panel"), "review": "machine"},  # current: kept
        },
    )  # "short" has no sidecar entry: someone's own, left alone
    assert translate.todo(cat, "de") == ["count"]
    claude = Claude({"count": ["{n, plural, one {# Panel} other {# Panels}}"]})
    translate.translate("de", ["t"], claude)
    assert (
        cat.target("de")["count"] == "{n, plural, one {# Panel} other {# Panels}}"
        and cat.target("de")["hello"] == "Hallo"
    )
    assert i18n.meta(cat, "de")["count"]["review"] == "machine" and i18n.stale(cat, "de") == {"short": "no meta entry"}


def test_a_stale_entry_that_fails_again_is_removed_so_english_shows(cat):
    cat.write("de", {"count": "{n, plural, other {# Panels}}"})
    i18n.write_meta(cat, "de", {"count": {"sha": "old", "review": "machine"}})
    translate.translate("de", ["t"], Claude({}), batch_size=10)
    assert "count" not in cat.target("de") and "count" not in i18n.meta(cat, "de")


def test_dry_run_and_adopt_need_no_client(cat, capsys):
    assert translate.translate("de", ["t"], None, dry_run=True) == {}
    assert "t.de: 4 to translate" in capsys.readouterr().out
    cat.write("de", {"hello": "Hallo"})
    translate.adopt("de", ["t"], "legacy")
    assert i18n.meta(cat, "de") == {"hello": {"sha": i18n.sha("Hello"), "review": "machine", "by": "legacy"}}


def test_without_a_key_claude_code_gets_the_same_request_and_its_structured_output_is_used(cat):
    calls = []

    def run(args, prompt):
        calls.append((args, prompt))
        keys = [i["key"] for i in json.loads(prompt.split("\n\n", 1)[1])]
        de = {
            "hello": "Hallo",
            "count": "{n, plural, one {# Panel} other {# Panels}}",
            "ha": "Panel von Home Assistant",
            "short": "Los",
        }
        return json.dumps(
            {"is_error": False, "structured_output": {"translations": [{"key": k, "text": de[k]} for k in keys]}}
        )

    assert translate.translate("de", ["t"], translate.ClaudeCode(run)) == {"t": {}}
    assert cat.target("de")["count"] == "{n, plural, one {# Panel} other {# Panels}}"
    args = calls[0][0]
    assert args[args.index("--model") + 1] == translate.MODEL
    assert json.loads(args[args.index("--json-schema") + 1]) == translate.SCHEMA
    assert "Home Assistant" in args[args.index("--system-prompt") + 1]
    failing = translate.ClaudeCode(lambda a, p: json.dumps({"is_error": True, "result": "not logged in"}))
    reply = failing.beta.messages.create(model="m", system="s", messages=[{"content": "x"}], output_config=req_format())
    assert reply.stop_reason == "refusal"  # ask() reads it as no answer: retried once, then left missing


def req_format():
    return {"format": {"type": "json_schema", "schema": translate.SCHEMA}}
