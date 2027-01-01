"""@req HA-203: on the browser panel's page no button lies over the glass, so every control of the glass can be tapped.

The page's own buttons (the menu, the "scaled" note's button) sit in a strip above the glass. Measured in Chrome at
320, 390 and 600 px wide, portrait and landscape, on a square and a round glass; and a real touch on the control in
the glass's top right corner reaches Home Assistant (before, the menu button lay over it).
Chrome: $E2E_CHROME (chrome or chrome-headless-shell), else the system Chrome.
"""

from __future__ import annotations

from collections.abc import Iterator
import json
import os
import threading
from typing import Any

from playwright.sync_api import Browser, Page, sync_playwright
import pytest
import websocket

from . import touch
from .fixtures import wait_for
from .test_virtual import add_virtual
from .test_virtual_panel import Mirror, keep_when_failing, render

# (width, height): 320, 390 and 600 px wide, upright, and the same turned
VIEWS = [(320, 568), (568, 320), (390, 844), (844, 390), (600, 960), (960, 600)]
GLASSES = {
    "square": {"w": 480, "h": 480, "dpi": 160, "shape": "rect"},
    "round": {"w": 466, "h": 466, "dpi": 160, "shape": "round"},
}
# Every visible button or link of the page's own, and the glass: their boxes in the page's pixels.
MEASURE = """(host) => {
    if (!host.shadowRoot) return { glass: null, buttons: [] };
    const root = host.shadowRoot;
    const canvas = root.querySelector("canvas");
    const box = (e) => { const r = e.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; };
    const shown = (e) => e.getClientRects().length > 0 && !e.closest("[hidden]") && !e.closest(".size");
    return { glass: canvas && shown(canvas) ? box(canvas) : null,
        buttons: [...root.querySelectorAll("button, a")].filter(shown)
            .map((e) => ({ name: e.className || e.tagName, ...box(e) })) };
}"""

# What the page heard of a finger, and on what: a tap that does not arrive says where it ended.
HEARD = """() => { window.__heard = []; for (const k of ["pointerdown", "pointerup", "pointercancel"])
    window.addEventListener(k, (e) =>
        window.__heard.push(`${k} ${e.composedPath()[0].tagName} ${e.clientX},${e.clientY}`), true); }"""


@pytest.fixture(scope="module")
def chrome() -> Iterator[Browser]:
    with sync_playwright() as pw:
        exe = os.environ.get("E2E_CHROME")
        browser = pw.chromium.launch(**({"executable_path": exe} if exe else {"channel": "chrome"}))
        try:
            yield browser
        finally:
            browser.close()


def page_at(chrome: Browser, stack, panel_id: str, width: int, height: int) -> Page:
    tokens = {
        "access_token": stack.token,
        "token_type": "Bearer",
        "expires_in": 1800,
        "refresh_token": "",
        "expires": 4102444800000,
        "hassUrl": stack.url,
        "clientId": stack.url + "/",
    }
    context = chrome.new_context(viewport={"width": width, "height": height}, has_touch=True)
    context.add_init_script(f"localStorage.setItem('hassTokens', {json.dumps(json.dumps(tokens))})")
    page = context.new_page()
    keep_when_failing(context, page, stack.token)
    page.goto(stack.url + f"/lumilang?panel={panel_id}")
    return page


@pytest.fixture(scope="module")
def vpanel(ha) -> Iterator[tuple[str, str]]:
    """A browser panel showing a thermostat (its + and - at the glass's top right), and its device id."""
    ha.rest(
        "POST",
        "/api/states/climate.living",
        {
            "state": "heat",
            "attributes": {
                "temperature": 20,
                "min_temp": 7,
                "max_temp": 35,
                "target_temp_step": 0.5,
                "current_temperature": 19,
                "friendly_name": "Living",
                "hvac_modes": ["heat", "off"],
                "supported_features": 385,
            },
        },
    )
    entry, panel_id = add_virtual(ha)
    device = next(d["id"] for d in ha.ws(type="config/device_registry/list") if entry in d["config_entries"])
    ha.call("lumilang.show", True, device_id=device, spec={"title": "t", "tiles": ["climate.living"]})
    try:
        yield entry, panel_id
    finally:
        ha.rest("DELETE", f"/api/config/config_entries/entry/{entry}")


def measure(page: Page) -> dict[str, Any]:
    """The glass's box and every visible button's, in page pixels (the panel lies inside HA's shadow roots)."""
    host = page.locator("lumilang-panel")
    return wait_for(lambda: host.count() and (m := host.evaluate(MEASURE))["glass"] and m, "the glass drawn", 60)


def overlaps(a: dict[str, float], b: dict[str, float]) -> bool:
    return (
        a["x"] < b["x"] + b["w"] - 0.5
        and b["x"] < a["x"] + a["w"] - 0.5
        and a["y"] < b["y"] + b["h"] - 0.5
        and b["y"] < a["y"] + a["h"] - 0.5
    )


@pytest.mark.parametrize("glass", GLASSES)
@pytest.mark.parametrize(("width", "height"), VIEWS)
def test_no_button_of_the_page_lies_over_the_glass(stack, ha, chrome, vpanel, width, height, glass):
    _, panel_id = vpanel
    ha.ws(type="lumilang/virtual/size", panel_id=panel_id, size=GLASSES[glass])
    page = page_at(chrome, stack, panel_id, width, height)
    try:
        found = measure(page)
        over = [b["name"] for b in found["buttons"] if overlaps(b, found["glass"])]
        assert over == [], f"{over} lie over the glass {found['glass']} at {width}x{height}"
        assert any("kebab" in b["name"] for b in found["buttons"]), "the menu button is on the page, outside the glass"
    finally:
        page.context.close()


@pytest.mark.parametrize(("width", "height"), [(390, 844), (844, 390), (320, 568)])
def test_the_control_in_the_glass_top_right_corner_can_be_tapped(stack, ha, chrome, vpanel, width, height):
    _, panel_id = vpanel
    ha.ws(type="lumilang/virtual/size", panel_id=panel_id, size=None)  # the glass is the window's size
    emits: list[dict[str, Any]] = []
    sock = websocket.create_connection(stack.url.replace("http", "ws", 1) + "/api/websocket", timeout=30)
    sock.recv()
    sock.send(json.dumps({"type": "auth", "access_token": stack.token}))
    sock.recv()
    sock.send(json.dumps({"id": 1, "type": "subscribe_events", "event_type": "lumilang_emit"}))
    sock.settimeout(None)

    def read() -> None:
        while True:
            try:
                msg = json.loads(sock.recv())
            except Exception:  # closed at the end of the test
                return
            if msg.get("type") == "event":
                emits.append(msg["event"]["data"])

    threading.Thread(target=read, daemon=True).start()
    page = page_at(chrome, stack, panel_id, width, height)
    try:
        mirror = Mirror(stack, panel_id)
        # Home Assistant's own launch screen covers the whole page while it fades out (class "removing", 250 ms) and
        # takes a press that lands then: the glass never hears it, and only the release reaches it.
        page.wait_for_selector("#ha-launch-screen", state="detached", timeout=60_000)
        measure(page)
        screen = page.locator("lumilang-panel")
        wait_for(lambda: mirror.doc.get("id"), "the screen on the panel", 60)

        def compiled_for_the_glass() -> dict[str, Any] | None:
            """The frame once the panel draws the screen Home Assistant compiled for this window's glass. A browser
            panel is first sent the screen the broker retains, made for the glass the last window had; its own
            announce then has Home Assistant compile and send another. A tap before that lands on a screen that is
            replaced under the finger (and its place was worked out on the old one)."""
            frame = render(screen, ha, panel_id, mirror.doc, mirror.state, mirror.theme)
            shown = frame["widgets"]
            head = next((w for w in shown if w["name"] == "head"), None)
            # a screen made for another glass is off-centre or wider than this one
            fills = head and head["x"] >= 0 and head["w"] >= 0.9 * shown[0]["w"]
            return frame if frame["differ"] == 0 and fills else None

        frame = wait_for(compiled_for_the_glass, "the screen compiled for this glass, drawn", 60)
        widget = next(w for w in frame["widgets"] if w["name"] == "t0.up")
        x, y, scale = frame["box"]
        top_right = (x + widget["cx"] * scale, y + widget["cy"] * scale)
        # in the glass's top row, and upright (a phone) at its right end, where the menu button used to lie
        assert top_right[1] < 200 and (width > height or top_right[0] > width * 0.6), f"the + key: {top_right}"
        page.evaluate(HEARD)
        doc_at = mirror.doc_at
        touch.tap(page, *top_right, hold=0.1)
        try:
            wait_for(lambda: any(e["verb"].startswith("t0.") for e in emits), "the tap reaching Home Assistant", 20)
        except TimeoutError as err:
            heard, replaced = page.evaluate("window.__heard"), mirror.doc_at != doc_at
            raise AssertionError(f"{err}; tapped {top_right}, {heard=}, screen {replaced=}, {emits=}") from err
    finally:
        sock.close()
        page.context.close()
