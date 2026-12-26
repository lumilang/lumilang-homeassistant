#!/usr/bin/env python3
"""Every design the public store lists, fetched and checked by the integration's own store code, as an install does it.

    python scripts/store_check.py [--store https://lumilang.ai] [--report FILE]

Read-only and with no account; it stops where an install would write the file. Exit 0: every design is accepted. Exit 1:
one is refused, the list is empty or the store does not answer; the report (Markdown, also printed) names each. Needs an
environment with Home Assistant (tests/requirements/). Run daily by .github/workflows/store-check.yml. @req HA-30
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from pathlib import Path
import sys
import tempfile
from typing import Any
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import SERVER_SOFTWARE

from custom_components.lumilang.store import MAX_ENTRIES, Store, StoreError, row
from custom_components.lumilang.store_browse import async_ports

GOOD = "Every design is accepted."
MOST_NAMED = 50  # refused designs a report names; GitHub refuses an issue body over 65,536 characters


def quoted(value: Any) -> str:
    """The store's text as a short code span: no mention, markup or line of its own in an issue or a log."""
    text = "".join(c if c.isprintable() else " " for c in str(value)).replace("`", "'")
    return f"`{text[:200].strip() or '-'}`"


def reason(err: StoreError) -> str:
    return f"{err.code}: {quoted(err.__cause__)}" if err.code == "bad_document" and err.__cause__ else err.code


async def scenes(store: Store) -> list[Any]:
    """Every listed scene, page by page and unfiltered: the integration's own list leaves out what it can't read."""
    found: list[Any] = []
    query: dict[str, Any] = {"kind": "scene", "limit": MAX_ENTRIES}
    seen = {None}
    while True:
        page = await store._json(f"/v1/items?{urlencode(query)}")
        # A page without `next` may hide the designs after it.
        if not isinstance(page.get("items"), list) or "next" not in page:
            raise StoreError("bad_answer")
        found += page["items"]
        if not (cursor := page["next"]):
            return found
        if not isinstance(cursor, str) or cursor in seen:
            raise StoreError("bad_answer")
        seen.add(cursor)
        query["cursor"] = cursor


async def refusal(store: Store, item: Any) -> str | None:
    """Why an install refuses this design (store_install.async_install), or None."""
    if (listed := row(item)) is None:
        return "the list entry is not one the integration reads"
    try:
        got = await store.async_fetch(listed["version"])
        if got.item != listed["id"]:
            return "its version names another item"
        if got.yanked:
            return "its version is withdrawn"
        await async_ports(store, got)
    except StoreError as err:
        return reason(err)
    return None


async def read(address: str) -> tuple[int, list[tuple[Any, str]]]:
    """How many designs the store lists, and each one refused with why."""
    with tempfile.TemporaryDirectory() as config:
        hass = HomeAssistant(config)
        try:
            # Home Assistant's own session needs its network component set up; this one sends the same User-Agent.
            async with aiohttp.ClientSession(headers={"User-Agent": SERVER_SOFTWARE}) as session:
                store = Store(hass, address, session)
                items = await scenes(store)
                return len(items), [(item, why) for item in items if (why := await refusal(store, item))]
        finally:
            await hass.async_stop(force=True)


def report(address: str) -> tuple[bool, str]:
    try:
        count, bad = asyncio.run(read(address))
    except StoreError as err:
        return False, f"The list of the store at {address} could not be read: {err.code}\n"
    if not count:
        return False, f"The store at {address} lists no design.\n"
    if not bad:
        return True, f"{GOOD} {count} read from {address}.\n"
    lines = [f"{len(bad)} of the {count} designs at {address} cannot be installed:", ""]
    lines += [
        f"- {quoted(item.get('slug') if isinstance(item, dict) else item)}: {why}" for item, why in bad[:MOST_NAMED]
    ]
    if len(bad) > MOST_NAMED:
        lines.append(f"- and {len(bad) - MOST_NAMED} more")
    return False, "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", default="https://lumilang.ai")
    ap.add_argument("--report", type=Path)
    a = ap.parse_args()
    logging.disable(logging.WARNING)  # the integration logs a refusal in the store's own words; the report quotes them
    good, text = report(a.store.rstrip("/"))
    if a.report:
        a.report.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
