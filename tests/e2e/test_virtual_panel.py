"""The browser panel in one headless Chrome: display-fleet's render.wasm and panel.js on the relay, as HA serves them.

Steps 3-5 of the acceptance tests run here with `panel` the sidebar page (/lumilang?panel=<id>): its render
reports come from Chrome, its taps are clicks on its canvas. Step 2 adds it from the menu, and a card mirrors the
emulated panel. What the canvas shows is compared with render.wasm's own frame of the same document and state.
Chrome: $E2E_CHROME (chrome or chrome-headless-shell), else the system Chrome.
"""

from __future__ import annotations

from collections.abc import Iterator
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
import time
from typing import Any
import zipfile

from playwright.sync_api import Browser, BrowserContext, Locator, Page, sync_playwright
import pytest
import websocket

from . import touch
from .fixtures import Panel, keep, wait_for
from .test_acceptance import (  # noqa: F401 - collected here again, against the browser panel
    test_step3_a_gone_entity_raises_a_repair_that_replaces_it,
    test_step3_a_refused_screen_raises_a_repair_with_the_reason,
    test_step4_a_device_trigger_fires_on_a_tap,
    test_step4_page_patch_and_select,
    test_step5_a_saved_file_is_on_the_panel_within_2_s,
)
from .test_virtual import add_virtual, kitchen  # noqa: F401 - kitchen is a fixture

VIEW = {"width": 800, "height": 480}
# render.wasm once, cold, as the render harness draws: the widgets' boxes, and how many pixels the canvas differs by.
RENDER = """async (el, { url, doc, state, theme, w, h, dpi, shape }) => {
    const { run, timeGlobals } = await import(url + "wasi.js");
    const module = await WebAssembly.compile(await (await fetch(url + "render.wasm")).arrayBuffer());
    const args = ["render", "--size", `${w}x${h}`, "--dpi", String(dpi), "--shape", shape, "--nav", "gesture",
        "--scale", "1", "--seed", "1", "--doc", "/doc.lumi.json", "--raw", "/f"];
    if (state) args.push("--state", state);
    if (theme) args.push("--theme-msg", theme);
    // The time the header shows (display-fleet HA-50): the panel's from this browser's clock, as the glass's is fed.
    const declared = JSON.parse(doc).globals;
    if (declared && timeGlobals) {
        const fed = Object.entries(timeGlobals()).filter(([k]) => k in declared);
        args.push("--globals", JSON.stringify(Object.fromEntries(fed)));
    }
    const out = await run(module, { args, files: new Map([["doc.lumi.json", new TextEncoder().encode(doc)]]) });
    const rgb = out.files.get(`f-${w}x${h}.rgb`);
    const c = el.shadowRoot.querySelector("canvas");
    let differ = null;
    if (!c.hidden && rgb && c.width === w && c.height === h) {
        const px = c.getContext("2d").getImageData(0, 0, w, h).data;
        differ = 0;
        for (let i = 0, j = 0; i < rgb.length; i += 3, j += 4)
            if (px[j] !== rgb[i] || px[j + 1] !== rgb[i + 1] || px[j + 2] !== rgb[i + 2]) differ++;
    }
    const b = c.getBoundingClientRect();
    return { code: out.code, differ, box: [b.x, b.y, b.width / (c.width || 1)],
        widgets: out.stdout.split("\\n").filter((l) => l.startsWith("@@W ")).map((l) => JSON.parse(l.slice(4))) };
}"""
PUBLISH = """([id, leaf, payload]) => document.querySelector("home-assistant").hass.connection.sendMessagePromise(
    { type: "lumilang/virtual/publish", panel_id: id, leaf, payload, retain: true })"""


@pytest.fixture(scope="module")
def chrome() -> Iterator[Browser]:
    with sync_playwright() as pw:
        exe = os.environ.get("E2E_CHROME")
        browser = pw.chromium.launch(**({"executable_path": exe} if exe else {"channel": "chrome"}))
        try:
            yield browser
        finally:
            browser.close()


def scrub(path: Path, secret: str) -> None:
    """The trace at `path` with the test login's token written out of every file in it (its requests carry it)."""
    if not secret:
        raise ValueError("no token to scrub")
    with zipfile.ZipFile(path) as zin:
        parts = [(i, zin.read(i)) for i in zin.infolist()]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
        for info, data in parts:
            out.writestr(info, data.replace(secret.encode(), b"[token]"))


def keep_when_failing(context: BrowserContext, page: Page, secret: str) -> None:
    """A failing test leaves a trace, a screenshot and (see `open_page`) the console in $E2E_ARTIFACTS, which CI uploads
    when a job fails; with no such folder, nothing is recorded. A test has failed when its context is closed with an
    exception in flight, as the tests' `finally` does it."""
    if not (out := os.environ.get("E2E_ARTIFACTS")):
        return
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.environ.get("PYTEST_CURRENT_TEST", "test").split(" ")[0])[-120:]
    context.tracing.start(screenshots=True, snapshots=True)
    close = context.close

    def closing(**kw: Any) -> None:
        try:
            if sys.exc_info()[0] is None:
                context.tracing.stop()
            else:
                Path(out).mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(Path(out) / f"failed-{name}.png"))
                kept = Path(out) / f"failed-{name}.zip"
                with tempfile.TemporaryDirectory() as tmp:  # outside the uploaded folder until it is scrubbed
                    made = Path(tmp) / kept.name
                    context.tracing.stop(path=str(made))
                    scrub(made, secret)
                    shutil.move(str(made), kept)
        except Exception as err:  # a trace that cannot be kept must not change what the test says
            print(f"no trace kept: {err}")
            (Path(out) / f"failed-{name}.zip").unlink(missing_ok=True)
        close(**kw)

    context.close = closing  # type: ignore[method-assign]


def open_page(chrome: Browser, stack, path: str, language: str | None = None) -> Page:
    """`path` in a fresh tab, logged in with the stack's token as the frontend stores a login, in `language`."""
    tokens = {
        "access_token": stack.token,
        "token_type": "Bearer",
        "expires_in": 1800,
        "refresh_token": "",
        "expires": 4102444800000,
        "hassUrl": stack.url,
        "clientId": stack.url + "/",
    }
    context = chrome.new_context(viewport=VIEW, has_touch=True)
    context.add_init_script(f"localStorage.setItem('hassTokens', {json.dumps(json.dumps(tokens))})")
    if language:  # the frontend's own choice under Profile → Language
        context.add_init_script(f"localStorage.setItem('selectedLanguage', {json.dumps(json.dumps(language))})")
    page = context.new_page()
    keep_when_failing(context, page, stack.token)
    log: list[str] = []
    page.on("console", lambda m: log.append(f"{m.type}: {m.text}"))
    page.on("pageerror", lambda e: log.append(f"pageerror: {e}"))
    page.on("close", lambda _: keep(f"chrome-{path.strip('/').replace('/', '_').split('?')[0]}.log", "\n".join(log)))
    page.goto(stack.url + path)
    return page


def render(screen: Locator, ha, panel_id: str, doc: dict, state: dict, theme: str | None = None) -> dict[str, Any]:
    """render.wasm's frame of `doc`, `state` and the `dn/lumilang/theme` the panel applied at its glass, against what
    `screen`'s canvas shows."""
    info = ha.ws(type="lumilang/virtual/bundle", panel_id=panel_id)  # the glass is what the panel announced
    arg = {"url": info["url"], "doc": json.dumps(doc), "state": json.dumps(state) if state else None, "theme": theme}
    arg |= info["display"]
    return screen.evaluate(RENDER, arg)


def _text(theme: dict[str, Any]) -> str | None:
    """A parsed dn/lumilang/theme as the renderer takes it; none when the panel was sent none."""
    return json.dumps(theme) if theme else None


class Mirror:
    """A panel's `dn/` as HA sends it, over the relay's read-only mirror: doc, state with patches merged, when."""

    def __init__(self, stack, panel_id: str) -> None:
        self.doc: dict[str, Any] = {}
        self.state: dict[str, Any] = {}
        self.theme: str | None = None  # the dn/lumilang/theme text; a renderer that takes it applies it (UI-61)
        self.doc_at = 0.0
        self.sock = websocket.create_connection(stack.url.replace("http", "ws", 1) + "/api/websocket", timeout=30)
        self.sock.recv()
        self.sock.send(json.dumps({"type": "auth", "access_token": stack.token}))
        assert json.loads(self.sock.recv())["type"] == "auth_ok"
        self.sock.send(json.dumps({"id": 1, "type": "lumilang/virtual/mirror", "panel_id": panel_id}))
        assert json.loads(self.sock.recv())["success"]
        self.sock.settimeout(None)  # a quiet minute is not a dead relay
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        while True:
            try:
                ev = json.loads(self.sock.recv()).get("event") or {}
            except (websocket.WebSocketException, OSError, ValueError):
                return
            body = json.loads(ev["payload"]) if ev.get("payload") else {}
            if ev.get("leaf") == "dn/lumilang/doc":
                self.doc, self.doc_at = body, time.monotonic()
            elif ev.get("leaf") == "dn/lumilang/theme":
                self.theme = ev.get("payload") or None
            elif ev.get("leaf") == "dn/lumilang/state":
                self.state = body
            elif ev.get("leaf") == "dn/lumilang/patch":
                self.state = {k: v for k, v in {**self.state, **body}.items() if v is not None}

    def close(self) -> None:
        self.sock.close()


class ChromePanel(Mirror):
    """The sidebar page in Chrome, with what the acceptance tests ask of the emulated panel."""

    show = Panel.show

    def __init__(self, stack, ha, chrome: Browser) -> None:
        self.ha = ha
        self.entry_id, self.id = add_virtual(ha)
        self.device_id = next(
            d["id"] for d in ha.ws(type="config/device_registry/list") if self.entry_id in d["config_entries"]
        )
        super().__init__(stack, self.id)
        # Answered before the page opens: a new panel's sheet would lie over what the tests tap (HA-155).
        ha.ws(type="lumilang/virtual/size", panel_id=self.id, size=None)
        self.page = open_page(chrome, stack, f"/lumilang?panel={self.id}")
        self.screen = self.page.locator("lumilang-panel")

    def frame(self) -> dict[str, Any]:
        return render(self.screen, self.ha, self.id, self.doc, self.state, self.theme)

    def command(self, line: str) -> None:
        """`tap <node>`: a real touch where render.wasm lays that node out, held as a finger holds it."""
        verb, node = line.split()
        assert verb == "tap", line
        frame = self.frame()
        widget = next(w for w in frame["widgets"] if w["name"] == node)
        x, y, scale = frame["box"]
        touch.tap(self.page, x + widget["cx"] * scale, y + widget["cy"] * scale)

    def publish(self, leaf: str, payload: str) -> None:
        self.page.evaluate(PUBLISH, [self.id, leaf, payload])

    def close(self) -> None:
        super().close()
        self.page.context.close()
        self.ha.rest("DELETE", f"/api/config/config_entries/entry/{self.entry_id}")


def _built(ha, entry_id: str) -> str | None:
    """The id of the document the panel last reported building, per HA."""
    report = ha.rest("GET", f"/api/diagnostics/config_entry/{entry_id}")["data"]["panel"]["data"]["report"] or {}
    return report.get("id") if report.get("t") == "built" else None


@pytest.fixture(scope="module")
def panel(stack, ha, chrome) -> Iterator[ChromePanel]:
    p = ChromePanel(stack, ha, chrome)
    try:
        wait_for(lambda: p.doc.get("id") and _built(ha, p.entry_id) == p.doc["id"], "Chrome building HA's screen", 60)
        yield p
    finally:
        p.close()


def test_step2_chrome_shows_its_room_as_render_wasm_draws_it(stack, ha, chrome, kitchen):  # noqa: F811
    p = ChromePanel(stack, ha, chrome)
    try:
        ha.ws(type="config/device_registry/update", device_id=p.device_id, area_id=kitchen)
        wait_for(lambda: _built(ha, p.entry_id) == "ha_kitchen", "Chrome building the room's screen", 60)
        ha.call("light.turn_on", entity_id="light.kitchen")  # colour, so a swapped channel shows
        wait_for(lambda: p.state.get("t0.on") == 1, "the light on in the panel's state")
        frame = wait_for(lambda: (f := p.frame())["differ"] == 0 and f, "the canvas equal to render.wasm's frame")
        assert frame["code"] == 0 and any(w["name"] == "t0" for w in frame["widgets"])
        if out := os.environ.get("E2E_ARTIFACTS"):
            p.page.screenshot(path=os.path.join(out, "chrome-room.png"))
        online = next(
            e["entity_id"]
            for e in ha.ws(type="config/entity_registry/list")
            if e["device_id"] == p.device_id and e["entity_id"].startswith("binary_sensor.")
        )
        wait_for(lambda: ha.state(online)["state"] == "on", "online")
        p.page.close()
        wait_for(lambda: ha.state(online)["state"] == "off", "offline once the tab closes", timeout=5)
    finally:
        ha.call("light.turn_off", entity_id="light.kitchen")
        p.close()


def test_a_mirror_card_shows_the_emulated_panels_screen(stack, ha, chrome, tmp_path):
    emulated = Panel(stack, ha, tmp_path, "e2e-mirror", "Mirror panel")
    board = None
    try:
        emulated.accept_discovery()
        assert emulated.show("mirror", "light.kitchen", "switch.coffee")["t"] == "built"
        board = ha.ws(type="lovelace/dashboards/create", url_path="e2e-mirror", title="Mirror", mode="storage")
        card = {"type": "custom:lumilang-card", "mirror": emulated.id}
        view = {"path": "m", "panel": True, "cards": [card]}
        ha.ws(type="lovelace/config/save", url_path="e2e-mirror", config={"views": [view]})
        page = open_page(chrome, stack, "/e2e-mirror/m")
        screen = page.locator("lumilang-card")
        screen.wait_for(timeout=60_000)
        frame = wait_for(
            lambda: (
                (f := render(screen, ha, emulated.id, emulated.doc, emulated.state, _text(emulated.theme)))["differ"]
                == 0
                and f
            ),
            "the mirror card equal to render.wasm's frame of the emulated panel's screen",
        )
        assert frame["code"] == 0
        # On a phone the panel is wider than the card: the picture shrinks to it, whole.
        page.set_viewport_size({"width": 360, "height": 780})
        size = """c => {
            const canvas = c.shadowRoot.querySelector('canvas'), v = canvas.getBoundingClientRect();
            const h = c.getBoundingClientRect();
            return {left: v.left - h.left, over: v.right - h.right, shown: v.width, panel: canvas.width};
        }"""
        wait_for(
            lambda: (b := screen.evaluate(size))["panel"] > b["shown"] and b["left"] >= -0.5 and b["over"] <= 0.5,
            "the whole panel inside a card narrower than it",
        )
        page.context.close()
    finally:
        emulated.close()
        if board:
            ha.ws(type="lovelace/dashboards/delete", dashboard_id=board["id"])
        if emulated.entry_id:
            ha.rest("DELETE", f"/api/config/config_entries/entry/{emulated.entry_id}")
