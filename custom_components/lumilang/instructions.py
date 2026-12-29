"""What the AI is told: the generated texts of lumilang/private-mcp (`instructions/`), kept here as they were made.

`draft_page_guide.md` (a page), `draft_guide.md` (a dashboard card) and `assist_guide.md` (Assist) are generated: never edited here. Each starts with a
stamp line, `<!-- lumilang-instructions <version> <surface> core:<hash> text:<hash> -->`, which is kept for the trail and never sent."""

from __future__ import annotations

import hashlib
from pathlib import Path
import re

STAMP = re.compile(r"\A<!-- lumilang-instructions (\S+) (\S+) core:([0-9a-f]{8}) text:([0-9a-f]{12}) -->\n")


def without_stamp(text: str) -> str:
    """The text as the model reads it."""
    return STAMP.sub("", text, count=1)


def stamp_of(text: str) -> tuple[str, str, str, str] | None:
    """(version, surface, core hash, text hash) of a generated text, or None."""
    found = STAMP.match(text)
    return found.groups() if found else None  # type: ignore[return-value]


def text_hash(text: str) -> str:
    """The hash its stamp carries: the first 12 hex digits of the sha-256 of the text after the stamp."""
    return hashlib.sha256(without_stamp(text).encode()).hexdigest()[:12]


def read_guide(name: str) -> str:
    """One generated text of this directory, without its stamp."""
    return without_stamp((Path(__file__).parent / name).read_text("utf-8"))
