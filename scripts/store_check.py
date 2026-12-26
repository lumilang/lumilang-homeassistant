#!/usr/bin/env python3
"""Every design the public store lists, read by this checkout's own parser, as a person's install reads it.

    python scripts/store_check.py [--store https://lumilang.ai] [--report FILE]

Read-only and with no account. Exit 0: every design is accepted. Exit 1: one is refused, the list is empty or the store
does not answer; the report (Markdown, also printed) names each. Needs an environment with Home Assistant
(tests/requirements/). Run daily by .github/workflows/store-check.yml. @req HA-30
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from urllib.parse import quote
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from custom_components.lumilang.lumilang import LumiLangError, parse_document
from custom_components.lumilang.store import row

GOOD = "Every design is accepted."


def fetch(url: str) -> bytes:
    with urlopen(url, timeout=20) as answer:
        return answer.read()


def scenes(store: str) -> list[dict]:
    """Every listed scene, page by page."""
    found: list[dict] = []
    cursor = ""
    while True:
        page = json.loads(
            fetch(f"{store}/v1/items?kind=scene&limit=50" + (f"&cursor={quote(cursor)}" if cursor else ""))
        )
        found += page["items"]
        cursor = page.get("next") or ""
        if not cursor:
            return found


def refusal(store: str, item: dict) -> str | None:
    """Why a person cannot use this design, or None."""
    if row(item) is None:
        return "the list entry is not one the integration reads"
    blob = json.loads(fetch(f"{store}/v1/versions/{item['latest']['id']}"))["blob"]["sha256"]
    raw = fetch(f"{store}/v1/blobs/{blob}")
    if hashlib.sha256(raw).hexdigest() != blob:
        return "the bytes do not match their address"
    try:
        parse_document(raw.decode())
    except (UnicodeDecodeError, LumiLangError) as err:
        return str(err)
    return None


def report(store: str) -> tuple[bool, str]:
    try:
        items = scenes(store)
        bad = [(item, why) for item in items if (why := refusal(store, item))]
    except (OSError, ValueError, KeyError, TypeError) as err:
        return False, f"The store at {store} could not be read: {type(err).__name__}: {err}\n"
    if not items:
        return False, f"The store at {store} lists no design.\n"
    if not bad:
        return True, f"{GOOD} {len(items)} read from {store}.\n"
    lines = [f"- `{item.get('slug')}` (version {item['latest'].get('seq')}): {why}" for item, why in bad]
    return False, f"{len(bad)} of the {len(items)} designs at {store} cannot be installed:\n\n" + "\n".join(
        lines
    ) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", default="https://lumilang.ai")
    ap.add_argument("--report", type=Path)
    a = ap.parse_args()
    good, text = report(a.store.rstrip("/"))
    if a.report:
        a.report.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
