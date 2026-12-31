"""A design does not reach an address for its icons on its own (HA-170): not where it is only looked at, and on the
browser panel not in the home, where a note says so once. The browser's own requests are counted."""

from __future__ import annotations

import json
from typing import Any

from playwright.sync_api import Page

from .fixtures import wait_for
from .test_usability import _home
from .test_virtual_panel import ChromePanel, chrome  # noqa: F401 - chrome is a fixture

HOME = "http://10.9.8.7/icons/"  # made up
OUTSIDE = "https://icons.example/set/"
NOTE = "This design takes icons from an address the browser does not ask. Icons from there are not shown here."


def screen(name: str, provider: str) -> dict[str, Any]:
    icon = {"type": "image", "src": "mdi:zebra-crossing-made-up", "alt": "An icon", "width": 48, "height": 48}
    return {
        "lumilang": 1,
        "id": name,
        "icons": {"provider": provider},
        "root": {"type": "col", "children": [{"type": "label", "text": name}, icon]},
    }


def asked_of(page: Page) -> list[str]:
    asked: list[str] = []

    def answer(route: Any) -> None:
        asked.append(route.request.url)
        route.fulfill(status=404, headers={"Access-Control-Allow-Origin": "*"})

    for where in ("http://10.*/**", "https://icons.example/**"):
        page.route(where, answer)
    return asked


def test_the_browser_panel_asks_no_address_in_the_home_for_icons_and_says_so_once(stack, ha, chrome):  # noqa: F811
    p = ChromePanel(stack, ha, chrome)
    try:
        asked = asked_of(p.page)
        wait_for(lambda: p.page.locator("lumilang-panel canvas").count(), "the panel's glass", 60)
        ha.call("lumilang.show", device_id=p.device_id, document=screen("Home icons", HOME))
        wait_for(lambda: (p.doc or {}).get("id") == "Home icons", "the document on the panel", 30)
        p.page.wait_for_timeout(5000)
        assert asked == []
        p.page.get_by_text(NOTE).wait_for(timeout=5_000)
        p.page.get_by_role("button", name="OK").click()
        p.page.get_by_text(NOTE).wait_for(state="detached", timeout=5_000)
        ha.call("lumilang.show", device_id=p.device_id, document=screen("Other icons", OUTSIDE))
        for _ in range(60):  # those out on the internet are asked for, as before
            if asked:
                break
            p.page.wait_for_timeout(500)
        assert asked and all(url.startswith(OUTSIDE) for url in asked)
    finally:
        p.close()


def test_a_design_that_is_only_looked_at_asks_no_address_for_its_icons(stack, ha, chrome):  # noqa: F811
    p = ChromePanel(stack, ha, chrome)  # a panel to connect it to: the sheet draws the design at its size
    page = _home(chrome, stack)
    try:
        asked = asked_of(page)
        page.get_by_role("button", name="Connect a design").click()
        sheet = page.get_by_role("dialog")
        for provider in (OUTSIDE, HOME):
            if provider is HOME:  # a design that was read has folded its text away
                sheet.get_by_text("Another design", exact=True).click()
            sheet.locator("textarea").fill(json.dumps(screen("Looked at", provider)))
            sheet.locator("canvas, img").first.wait_for(timeout=60_000)
            page.wait_for_timeout(5000)
        assert asked == []
    finally:
        page.context.close()
        p.close()
