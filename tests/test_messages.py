"""Every error, abort and repair a user reads follows display-fleet's lumilang-tools/MESSAGES.md.

Machine-judged on strings.json: what and why at most 25 words; a repair's description has a **Fix:**
whose first sentence is at most 15 words; no requirement id, issue number or code call. Plain English,
units and the fix being one action are judged in review. An exception is a key in
message_exceptions.json with its reason; an entry that no longer breaks a rule fails, so it is removed.
"""

from __future__ import annotations

import json
from pathlib import Path
import re

from custom_components.lumilang import repairs

ROOT = Path(__file__).parent.parent / "custom_components" / "lumilang"
EXCEPTIONS = json.loads((Path(__file__).parent / "message_exceptions.json").read_text())
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z*`(])")
JARGON = re.compile(r"\b[A-Z]{2,5}-\d+\b|#\d+\b|\b[a-z]+_[a-z_]+\(")
READ = ("error", "abort", "exceptions", "issues")
# hassfest's RE_URL (script/hassfest/translations.py), which CI alone runs: a URL goes in a placeholder.
URL = re.compile(
    r"((ftp|ftps|scp|http|https|mqtt|mqtts|socket|socks5)://|www\.)[a-z0-9]+([\-.][a-z0-9]+)*\.[a-z]{2,5}",
    re.IGNORECASE,
)


def _words(text: str) -> int:
    return len([w for w in re.sub(r"{\w+}", " X ", text).split() if re.search(r"\w", w)])


def _first(text: str) -> str:
    return SENTENCE.split(text.strip(), 1)[0]


def _leaves(tree: dict, path: tuple = ()) -> dict[tuple, str]:
    out: dict[tuple, str] = {}
    for k, v in tree.items():
        out.update(_leaves(v, (*path, k)) if isinstance(v, dict) else {(*path, k): v})
    return out


def breaches(strings: dict) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for path, text in _leaves(strings).items():
        if not any(p in READ for p in path) or text.startswith("[%key:") or path[-2:-1] == ("data",):
            continue
        paras = [p.strip() for p in text.split("\n\n")]
        main = re.sub(r"^\*\*[\w ]+:\*\*\s*", "", paras[0])
        fix = next((p[len("**Fix:**") :] for p in paras if p.startswith("**Fix:**")), None)
        found = []
        if _words(_first(main)) > 25:
            found.append("what and why over 25 words")
        if path[0] == "issues" and len(path) == 3 and path[2] == "description" and fix is None:
            found.append("a repair with no **Fix:**")
        if fix is not None and _words(_first(fix)) > 15:
            found.append("a fix over 15 words")
        if m := JARGON.search(main):
            found.append(f"names {m.group(0)}")
        if found:
            out["/".join(path)] = found
    return out


def test_user_messages_meet_the_standard():
    found = breaches(json.loads((ROOT / "strings.json").read_text()))
    new = {k: v for k, v in found.items() if k not in EXCEPTIONS}
    gone = sorted(set(EXCEPTIONS) - set(found))
    assert not new, f"shorten these, or add the key and its reason to tests/message_exceptions.json: {new}"
    assert not gone, f"these meet the standard now; remove them from tests/message_exceptions.json: {gone}"


def test_the_check_fires():
    bad = {
        "config": {"abort": {"x": " ".join(["word"] * 26)}},
        "issues": {"y": {"title": "Fine", "description": "**Why:** see UI-2."}},
    }
    assert breaches(bad) == {
        "config/abort/x": ["what and why over 25 words"],
        "issues/y/description": ["a repair with no **Fix:**", "names UI-2"],
    }


def test_no_translation_holds_a_url():
    for path in (ROOT / "strings.json", *sorted((ROOT / "translations").glob("*.json"))):
        held = [k for k, text in _leaves(json.loads(path.read_text())).items() if URL.search(text)]
        assert not held, f"{path.name}: {held}"


def test_every_refusal_kind_has_its_repair_text():
    issues = json.loads((ROOT / "strings.json").read_text())["issues"]
    for kind in {*repairs.REFUSAL_KIND.values(), "image", "settings", "app"}:
        assert f"{repairs.SCREEN_REFUSED}_{kind}" in issues, kind
    assert repairs.refusal_key({"what": "patch", "why": "no_memory"}) == "screen_refused_memory"
    assert repairs.refusal_key({"what": "state/cluster", "why": "no_memory"}) == "screen_refused_memory"
    assert repairs.refusal_key({"what": "image", "why": "header"}) == "screen_refused_image"
    assert repairs.refusal_key({"what": "doc", "why": "something_new"}) == "screen_refused"
