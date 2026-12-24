"""Real touch in Chrome for the e2e browser tests: CDP Input.dispatchTouchEvent, as frontend/perf/touchkit.mjs does."""

from __future__ import annotations

import time

from playwright.sync_api import Page


def tap(page: Page, x: float, y: float, hold: float = 0.12) -> None:
    """A finger down for `hold` s: longer than the renderer's 33 ms pointer read, so the panel sees the press."""
    cdp = page.context.new_cdp_session(page)
    try:
        point = {"x": x, "y": y, "id": 1, "radiusX": 4, "radiusY": 4, "force": 1}
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]})
        time.sleep(hold)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    finally:
        cdp.detach()
