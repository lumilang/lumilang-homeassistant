"""Prints exactly what the integration sends the AI for a wish (run through tests/show_instructions.py).

The guide of the surface, the request with the room of the glass, the shared devices of a made-up home as data, and the
wish."""

import asyncio
import json
import os
from pathlib import Path

import pytest

from custom_components.lumilang import draft, icons
from custom_components.lumilang.instructions import read_guide, request_of

from .test_draft import home, ws  # noqa: F401

BOARDS = {
    "320x240": (320, 240, 167),
    "480x320": (480, 320, 165),
    "800x480": (800, 480, 133),
    "480x480": (480, 480, 170),
}
WHAT = "the instructions the integration passes to the AI task (the guide, the request, the devices as data, the wish)"


@pytest.mark.skipif(not os.environ.get("LUMILANG_SHOW_OUT"), reason="run by tests/show_instructions.py")
async def test_show(home):  # noqa: F811
    surface, wish, board = os.environ["LUMILANG_SHOW"].split("\u0001")
    w, h, dpi = BOARDS[board]
    page = surface == "ha-page"
    guide, start = request_of(read_guide("draft_page_guide.md" if page else "draft_guide.md"))
    guide = guide.replace("{{ICONS}}", " ".join(sorted(icons.MDI_SUBSET)))
    glass = {"w": w, "h": h, "dpi": dpi} if page else None
    text = draft.prompt(guide, home, wish, 400, "en", glass=glass, start=start)
    await asyncio.to_thread(
        Path(os.environ["LUMILANG_SHOW_OUT"]).write_text, json.dumps([{"name": WHAT, "text": text}])
    )
