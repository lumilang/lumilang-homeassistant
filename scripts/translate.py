"""Fill a language's catalogues with Claude, at dev time (never at runtime, never in CI).

    ANTHROPIC_API_KEY=… python scripts/translate.py de [--catalogue editor] [--dry-run] [--batch 40]
    python scripts/translate.py de      # no key: through a signed-in Claude Code (`claude -p`), same prompt and schema
    python scripts/translate.py de --adopt legacy      # vouch for existing entries no sidecar knows (no network)

Translates the keys a language lacks, and those whose English changed since (i18n/meta/<catalogue>.<lang>.json holds
the sha each was made from). A `reviewed` entry whose English is unchanged is never touched. Each answer is checked as
CI checks it (ICU, placeholders, glossary, length budget); a failing one is asked again once, then left missing, so
English shows for it. Every written entry is `review: machine` until a person sets `reviewed`.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable
from datetime import date
import json
import os
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, os.path.dirname(__file__))
import i18n

MODEL = "claude-sonnet-5-5"
SCHEMA = {
    "type": "object",
    "properties": {
        "translations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"key": {"type": "string"}, "text": {"type": "string"}},
                "required": ["key", "text"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["translations"],
    "additionalProperties": False,
}


def todo(cat: i18n.Catalogue, lang: str) -> list[str]:
    """Keys to (re)translate: missing, or made from English that has changed since; never a reviewed, current one."""
    src, tr, meta = cat.source(), cat.target(lang), i18n.meta(cat, lang)
    out = []
    for key, en in src.items():
        if en.startswith("[%key:"):
            continue
        m = meta.get(key)
        if key not in tr or (m is not None and m["sha"] != i18n.sha(en)):
            out.append(key)
    return out


def system_prompt(lang: str, glossary: dict[str, Any]) -> str:
    terms = {t: v[lang] for t, v in glossary["terms"].items() if lang in v}
    return (
        "You translate the user interface of LumiLang, a Home Assistant integration for wall panels, "
        f"from English into the language with code {lang!r}.\n"
        f"Style: {glossary['style'].get(lang, 'natural, short, sentence case')}\n"
        "Messages are ICU MessageFormat: keep every {placeholder} exactly, keep plural/select structure and the "
        "`other` case (add the language's own plural categories where it needs them), keep # in plural cases, keep "
        "Markdown, backticks, arrows, units and code-like words (entity ids, keys in quotes or backticks) unchanged. "
        "An apostrophe next to a brace quotes it: keep such quoting.\n"
        f"Never translate these names: {', '.join(glossary['keep'])}.\n"
        f"Always translate these terms so: {json.dumps(terms, ensure_ascii=False)}.\n"
        "Each item has a note saying where the text shows; a `max` is a hard length budget in characters.\n"
        "Answer with one translation per given key."
    )


def items(cat: i18n.Catalogue, keys: Iterable[str]) -> list[dict[str, Any]]:
    src, ctx = cat.source(), i18n.context(cat)
    out = []
    for key in keys:
        note = i18n.note_for(ctx, key)
        args = sorted(i18n.icu_args(i18n.icu_parse(src[key])))
        out.append(
            {
                "key": key,
                "english": src[key],
                "note": note["note"],
                "placeholders": {a: ctx.get("placeholders", {}).get(a, "") for a in args},
                **({"max": note["max"]} if "max" in note else {}),
            }
        )
    return out


def ask(client: Any, lang: str, cat: i18n.Catalogue, batch: list[dict[str, Any]], glossary: dict[str, Any]) -> dict:
    """One request: the batch's translations by key (structured output, so the reply is the schema's JSON)."""
    reply = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        system=system_prompt(lang, glossary),
        messages=[
            {
                "role": "user",
                "content": f"Where these show: {cat.where}\n\n" + json.dumps(batch, ensure_ascii=False, indent=1),
            }
        ],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        extra_body={"fallbacks": "default"},
    )
    if reply.stop_reason in ("refusal", "max_tokens"):
        return {}
    text = next(b.text for b in reply.content if b.type == "text")
    return {t["key"]: t["text"] for t in json.loads(text)["translations"]}


def _run_claude(args: list[str], prompt: str) -> str:
    return subprocess.run(
        ["claude", *args],
        input=prompt,
        capture_output=True,
        text=True,
        check=True,
        cwd=tempfile.gettempdir(),
        timeout=900,
    ).stdout


class ClaudeCode:
    """Claude Code headless (its own sign-in, no API key) behind the SDK's `beta.messages.create` shape."""

    def __init__(self, run=_run_claude) -> None:
        self.run = run
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, *, model: str, system: str, messages: list[dict[str, str]], output_config: dict, **_: Any):
        schema = json.dumps(output_config["format"]["schema"])
        args = ["-p", "--model", model, "--output-format", "json", "--json-schema", schema, "--system-prompt", system]
        out = json.loads(self.run([*args, "--tools", ""], messages[0]["content"]))
        if out.get("is_error") or "structured_output" not in out:
            print(f"claude -p gave no structured output: {out.get('result')}", file=sys.stderr)
            return SimpleNamespace(stop_reason="refusal", content=[])  # ask() treats it as no answer
        return SimpleNamespace(
            stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(out["structured_output"]))]
        )


def translate(
    lang: str, catalogues: list[str], client: Any, batch_size: int = 40, dry_run: bool = False, log=print
) -> dict[str, dict[str, str]]:
    """Translate what `todo` finds; write each catalogue and its sidecar. Returns what failed, by catalogue."""
    glossary, failed = i18n.glossary(), {}
    for name in catalogues:
        cat = i18n.CATALOGUES[name]
        keys = todo(cat, lang)
        log(f"{name}.{lang}: {len(keys)} to translate")
        if dry_run or not keys:
            continue
        src, ctx = cat.source(), i18n.context(cat)
        target, meta, bad = cat.target(lang), i18n.meta(cat, lang), {}
        for i in range(0, len(keys), batch_size):
            pending = items(cat, keys[i : i + batch_size])
            for _attempt in (1, 2):
                got = ask(client, lang, cat, pending, glossary)
                retry = []
                for item in pending:
                    key = item["key"]
                    text = got.get(key)
                    why = (
                        ["no answer"]
                        if text is None
                        else i18n.check_entry(src[key], text, glossary["keep"], i18n.note_for(ctx, key).get("max"))
                    )
                    if why:
                        retry.append({**item, "rejected": text, "why": why})
                        continue
                    target[key] = text
                    meta[key] = {
                        "sha": i18n.sha(src[key]),
                        "review": "machine",
                        "by": MODEL,
                        "date": date.today().isoformat(),
                    }
                    bad.pop(key, None)
                if not retry:
                    break
                bad |= {r["key"]: "; ".join(r["why"]) for r in retry}
                pending = retry
        for key in bad:  # a stale entry that failed again: English shows rather than an outdated text
            if key in target and meta.get(key, {}).get("sha") != i18n.sha(src[key]):
                target.pop(key)
                meta.pop(key, None)
        cat.write(lang, target)
        i18n.write_meta(cat, lang, meta)
        log(f"{name}.{lang}: {len(keys) - len(bad)} written, {len(bad)} left missing")
        failed[name] = bad
    return failed


def adopt(lang: str, catalogues: list[str], by: str, log=print) -> None:
    """Vouch for entries that exist with no sidecar entry: unreviewed, made from today's English."""
    for name in catalogues:
        cat = i18n.CATALOGUES[name]
        src, meta = cat.source(), i18n.meta(cat, lang)
        new = {
            k: {"sha": i18n.sha(src[k]), "review": "machine", "by": by}
            for k in cat.target(lang)
            if k in src and k not in meta
        }
        i18n.write_meta(cat, lang, meta | new)
        log(f"{name}.{lang}: {len(new)} adopted as {by}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("lang")
    p.add_argument("--catalogue", action="append", choices=sorted(i18n.CATALOGUES), help="default: all")
    p.add_argument("--batch", type=int, default=40)
    p.add_argument("--dry-run", action="store_true", help="only say what would be translated")
    p.add_argument(
        "--adopt", metavar="BY", help="record existing entries without a sidecar entry, made BY (no network)"
    )
    a = p.parse_args()
    if a.lang in (i18n.SOURCE, i18n.PSEUDO):
        sys.exit(f"{a.lang} is not translated")
    cats = a.catalogue or list(i18n.CATALOGUES)
    if a.adopt:
        adopt(a.lang, cats, a.adopt)
        return
    client = None
    if not a.dry_run and not os.environ.get("ANTHROPIC_API_KEY") and shutil.which("claude"):
        client = ClaudeCode()
    elif not a.dry_run:
        try:
            import anthropic
        except ImportError:
            sys.exit("pip install anthropic (a dev tool; nothing ships it)")
        client = anthropic.Anthropic()  # ANTHROPIC_API_KEY, or a profile from `ant auth login`
    failed = translate(a.lang, cats, client, a.batch, a.dry_run)
    for name, bad in failed.items():
        for key, why in bad.items():
            print(f"left missing {name}.{a.lang} {key}: {why}")


if __name__ == "__main__":
    main()
