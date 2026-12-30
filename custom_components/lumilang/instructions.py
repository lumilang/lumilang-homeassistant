"""What the AI is told: the generated texts of lumilang/private-mcp (`instructions/`), kept here as they were made.

`draft_page_guide.md` (a page), `draft_guide.md` (a dashboard card) and `assist_guide.md` (Assist) are generated:
never edited here. Each starts with a stamp line (version, surface, core hash and text hash in an HTML comment),
which is kept for the trail and never sent."""

from __future__ import annotations

from collections.abc import Callable
import hashlib
from pathlib import Path
import re
import secrets

STAMP = re.compile(r"\A<!-- lumilang-instructions (\S+) (\S+) core:([0-9a-f]{8}) text:([0-9a-f]{12}) -->\n")


REQUEST = re.compile(r"\n*<!-- request\n(.*?)\n-->\n?", re.S)


def request_of(text: str, pick: Callable[[int], int] = secrets.randbelow) -> tuple[str, str]:
    """The guide without its request block, and the lines that end the request for a new page: how to weigh ideas, and a
    start drawn by chance (which idea, how the parts weigh), so that one wish does not always become one screen."""
    if not (found := REQUEST.search(text)):
        return text, ""
    lines = dict(line.split(": ", 1) for line in found[1].splitlines())
    weights = lines["weight"].split(" | ")
    start = lines["start"].format(idea=pick(4) + 1, weight=weights[pick(len(weights))])
    return text[: found.start()] + "\n" + text[found.end() :], f"{lines['weigh']}\n{start}"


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
