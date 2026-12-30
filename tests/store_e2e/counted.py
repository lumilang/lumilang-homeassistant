"""The counted runs (HA-281): sharing, opening a link and putting it on a panel in a real browser, against a real Home
Assistant and a real server, each within its limit of taps and typed fields (harness/taps.py).

    FFA_DIR=<server checkout> python tests/store_e2e/counted.py     # out/store-e2e/<time>-counted/
"""  # @req HA-281

from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import quote

from PIL import Image
from playwright.sync_api import Page, expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))

from story import (
    CLIMATE,
    LAMP,
    LATEST,
    PERSONAS,
    ROOT,
    T_C,
    Hub,
    Run,
    Stack,
    Story,
    assistant_version,
    login_init,
    text,
    until,
)
from taps import Taps


def stub_sign_in(page: Page) -> None:
    """The identity provider's own page, which no limit counts."""
    anna = PERSONAS["anna"]
    page.fill('input[name="name"]', anna.name)
    page.fill('input[name="email"]', anna.email)
    page.locator("form button").first.click()


class Counted:
    def __init__(self, story: Story) -> None:
        self.s = story
        ctx = story.browser.new_context(
            viewport={"width": 390, "height": 844},
            has_touch=True,
            is_mobile=True,
            permissions=["clipboard-read", "clipboard-write"],
        )
        ctx.add_init_script(login_init(story.stack))
        self.ctx = ctx
        self.taps = Taps(ctx, skip=[f"{story.hub.url}/stub/"], ffa=story.hub.ffa_dir)
        self.link = ""

    def _design(self, name: str) -> Page:
        made = self.s.ha.ws(
            type="lumilang/designs/create",
            name=name,
            board="dlc35010r",
            pages=[{"tiles": [{"entity": LAMP}, {"entity": T_C}]}],
        )
        page = self.ctx.new_page()
        page.goto(f"{self.s.stack.url}/lumilang/design/{made['id']}")
        page.locator("lumilang-displays").wait_for(timeout=60000)
        page.wait_for_timeout(2000)
        return page

    def _share(self, page: Page, limit: str, first: bool) -> dict:
        app = page.locator("lumilang-displays")
        self.taps.start()
        app.get_by_role("button", name="Share", exact=True).tap()
        go = app.locator(".share-go")
        expect(go).to_be_enabled(timeout=30000)
        page.wait_for_timeout(700)  # the sheet has slid in
        self.s.run.shot(page, f"{limit}-1-sheet")
        with self.ctx.expect_page() as opened:
            go.tap()
        tab = opened.value
        done = tab.locator("[data-copy]").first
        for _ in range(8):  # what stands in the way, one page at a time, until the link is there
            step = tab.locator('input[name="email"], button[value="approve"], form button, [data-copy]').first
            try:
                step.wait_for(timeout=45000)
            except Exception:
                self.s.run.shot(tab, f"{limit}-stuck-tab")
                self.s.run.shot(page, f"{limit}-stuck-ha")
                raise
            if done.count():
                break
            if tab.locator('input[name="email"]').count():
                stub_sign_in(tab)
            else:
                yes = tab.locator('button[value="approve"]')
                self.s.run.shot(tab, f"{limit}-2-{len(self.taps.steps)}")
                (yes if yes.count() else tab.locator("form button")).first.tap()
            tab.wait_for_load_state()
            tab.wait_for_timeout(500)
        self.link = until(lambda: tab.evaluate("navigator.clipboard.readText()"), 10) or ""
        self.s.run.shot(tab, f"{limit}-3-link")
        first_steps = ["^tap Continue$", "^tap Approve$"] if first else []
        said = self.taps.within(limit, ["^tap Share$", "^tap Continue$", *first_steps, "^tap Confirm and copy link$"])
        shared = until(lambda: app.get_by_label("Share link").input_value(timeout=2000), 20)
        self.s.run.shot(page, f"{limit}-4-shared")
        ok = self.link.startswith(self.s.hub.url) and bool(shared)
        tab.close()
        page.close()
        return {"pass": ok, "actual": f"{said}\nclipboard {self.link.rsplit('/', 1)[0]}/…; shown in HA: {bool(shared)}"}

    def first_time(self) -> dict:
        return self._share(self._design("Counted one"), "share_first_time", True)

    def signed_in(self) -> dict:
        return self._share(self._design("Counted two"), "share_signed_in", False)

    def open_link(self) -> dict:
        page = self.ctx.new_page()
        # A page of its own, not set_content: that takes the counter's listeners off, and nothing would be counted.
        page.goto(f"data:text/html,{quote(f'<a href="{self.link}">a message</a>')}")
        self.taps.start()
        page.locator("a").tap()
        page.wait_for_url(f"{self.link}*")
        picture = page.locator("img").first
        picture.wait_for(timeout=30000)
        drawn = until(lambda: picture.evaluate("i => i.naturalWidth > 0"), 20)
        shot = self.s.run.shot(page, "open_link")
        said = self.taps.within("open_link", ["^tap a message$"])
        body = text(page.locator("body"))
        page.close()
        return {"pass": bool(drawn) and "Counted" in body, "actual": f"{said}\n{body[:160]}", "shot": shot}

    def put_on_panel(self) -> dict:
        page = self.ctx.new_page()
        page.goto(f"{self.s.stack.url}/lumilang/store")
        app = page.locator("lumilang-displays")
        paste = app.get_by_role("button", name="Paste link")
        paste.wait_for(timeout=60000)
        page.evaluate("t => navigator.clipboard.writeText(t)", self.link)
        self.taps.start()
        paste.tap()
        app.get_by_role("button", name="Put on a panel").tap(timeout=30000)
        put = app.get_by_role("button", name="Put on this panel")
        expect(put).to_be_enabled(timeout=30000)
        self.s.run.shot(page, "put_on_panel-1")
        put.tap()
        note = until(lambda: (x := text(app.locator(".adopt-form [role=status]"))) and "Shown on" in x and x, 20) or ""
        shot = self.s.run.shot(page, "put_on_panel-2")
        said = self.taps.within("put_on_panel", ["^tap Paste link$", "^tap Put on a panel$", "^tap Put on this panel$"])
        page.close()
        return {"pass": "Shown on" in note, "actual": f"{said}\n{note}", "shot": shot}

    def make_yours(self) -> dict:
        """A design open in Community Designs becomes my copy on the panel, and opens where it is changed (HA-284)."""
        page = self.ctx.new_page()
        page.goto(f"{self.s.stack.url}/lumilang/store")
        app = page.locator("lumilang-displays")
        paste = app.get_by_role("button", name="Paste link")
        paste.wait_for(timeout=60000)
        page.evaluate("t => navigator.clipboard.writeText(t)", self.link)
        paste.tap()
        make = app.get_by_role("button", name="Make it yours").last  # the sheet's, over the page's cards
        make.wait_for(timeout=30000)
        page.wait_for_timeout(700)  # the sheet has slid in
        self.s.run.shot(page, "make_yours-1-design")
        self.taps.start()
        make.tap()
        go = app.get_by_role("button", name="Make my copy")
        expect(go).to_be_enabled(timeout=30000)
        self.s.run.shot(page, "make_yours-2-sheet")
        go.tap()
        said_it = app.get_by_text("Your copy is on")
        said_it.wait_for(timeout=30000)
        page.wait_for_url("**/lumilang/design/**", timeout=30000)
        page.wait_for_timeout(2000)
        shot = self.s.run.shot(page, "make_yours-3-copy")
        said = self.taps.within("make_yours_ha", ["^tap Make it yours$", "^tap Make my copy$"])
        note = text(said_it)
        page.close()
        return {"pass": True, "actual": f"{said}\n{note}", "shot": shot}

    def with_a_photo(self) -> dict:
        """A photo added in the sheet is on the design's page: no limit counts it, a photo is an extra."""
        page = self._design("Counted three")
        app = page.locator("lumilang-displays")
        app.get_by_role("button", name="Share", exact=True).tap()
        expect(app.locator(".share-go")).to_be_enabled(timeout=30000)
        app.locator(".share-photos > summary").tap()
        jpeg = io.BytesIO()
        Image.new("RGB", (640, 480), (90, 120, 150)).save(jpeg, "JPEG")
        photo = {"name": "wall.jpg", "mimeType": "image/jpeg", "buffer": jpeg.getvalue()}
        app.locator(".share-photos input[type=file]").set_input_files([photo])
        app.get_by_label("What the photo shows").fill("On the wall")
        with self.ctx.expect_page() as opened:
            app.locator(".share-go").tap()
        tab = opened.value
        tab.locator('button[value="approve"]').tap(timeout=45000)
        tab.locator("[data-copy]").first.wait_for(timeout=30000)
        tab.goto(app.get_by_label("Share link").input_value(timeout=30000))
        photo_there = tab.get_by_role("img", name="On the wall")
        photo_there.scroll_into_view_if_needed(timeout=10000)
        drawn = until(lambda: photo_there.evaluate("i => i.naturalWidth > 0"), 10)
        shot = self.s.run.shot(tab, "with_a_photo")
        failed = app.locator(".alert.warn").count()
        tab.close()
        page.close()
        return {"pass": bool(drawn) and not failed, "actual": "the photo is on the design's page", "shot": shot}

    def play(self) -> None:
        r = self.s.run
        r.step("T1", "Share a design the first time, no account linked", self.first_time)
        r.step("T2", "Share a design, signed in", self.signed_in)
        r.step("T3", "Open the link from a message", self.open_link)
        r.step("T4", "Paste the link and put it on a panel", self.put_on_panel)
        r.step("T5", "Share a design with a photo", self.with_a_photo)
        if "make_yours_ha" in self.taps.limits:  # an older server has no limit for it
            r.step("T6", "Make a shared design one's own", self.make_yours)


def main() -> int:
    out = Path(os.environ.get("E2E_OUT") or ROOT / "out" / "store-e2e" / time.strftime("%Y%m%d-%H%M%S-counted"))
    run = Run(out)
    hub = Hub(Path(os.environ.get("FFA_DIR", ROOT.parent / "private-server")).resolve()).up()
    stack = Stack(os.environ.get("HA_VERSION", LATEST), "native", install=str(ROOT))
    stack.seed = {".storage/lumilang.assist_history": json.dumps(assistant_version())}
    try:
        stack.up()
        with sync_playwright() as pw:
            exe = os.environ.get("E2E_CHROME")
            browser = pw.chromium.launch(**({"executable_path": exe} if exe else {}))
            story = Story(run, hub, stack, browser)
            story.setup_home()
            Counted(story).play()
            browser.close()
    finally:
        with contextlib.suppress(OSError):
            (out / "ha.log").write_text(stack.log())
        stack.down()
        hub.down(keep=out)
        (out / "results.md").write_text(run.table(f"# Counted runs ({CLIMATE and time.strftime('%Y-%m-%d %H:%M')})"))
    return 0 if run.rows and all(r["pass"] for r in run.rows) else 1


if __name__ == "__main__":
    sys.exit(main())
