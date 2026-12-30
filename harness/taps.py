"""The tap counter of the browser runs (HA-281): counts what a person does in every page and tab of a browser context
and fails a run above its limit, naming every step. The counter itself and the limits are the server's
(private-server contract/tap-counter.js and tap-limits.json), so the website and Home Assistant count alike.

    FFA_DIR=<server checkout> python harness/taps.py     # the counter's own test: it must be able to fail
"""  # @req HA-281

from __future__ import annotations

from collections.abc import Callable, Iterable
import json
import os
from pathlib import Path
import re
import sys
from typing import Any
from urllib.parse import quote

from playwright.sync_api import BrowserContext, Page, sync_playwright


def contract(ffa: Path | None = None) -> Path:
    return (ffa or Path(os.environ.get("FFA_DIR", "../private-server"))).resolve() / "contract"


class Taps:
    """`skip`: addresses that are not ours, such as the identity provider's own pages. Pages open before this one was
    made are not counted: make it first."""

    def __init__(self, ctx: BrowserContext, skip: Iterable[str] = (), ffa: Path | None = None) -> None:
        at = contract(ffa)
        self.limits: dict[str, dict[str, Any]] = json.loads((at / "tap-limits.json").read_text())
        self.steps: list[tuple[str, str]] = []
        self.skip = tuple(skip)
        self.lost: str | None = None
        self.counting = False
        self._leaving: set[Page] = set()
        ctx.expose_binding("__tapCount", self._count)
        ctx.add_init_script(path=str(at / "tap-counter.js"))
        ctx.on("page", self._watch)
        for page in ctx.pages:
            self._watch(page)

    def _count(self, source: dict[str, Any], kind: str, what: str) -> None:
        if self.counting and not source["page"].url.startswith(self.skip or ("\0",)):
            self.steps.append((kind, what))

    def _watch(self, page: Page) -> None:
        page.on("close", self._closed)

    def _closed(self, page: Page) -> None:
        if self.counting and page not in self._leaving and self.lost is None:
            self.lost = page.url

    def start(self) -> None:
        """The person begins here: what was done to get this far is not theirs."""
        self.steps, self.lost, self.counting = [], None, True

    def leave(self, page: Page, how: str = "close") -> None:
        """The person closes the tab or goes back by hand: one step."""
        self.steps.append(("left", how))
        if how == "back":
            page.go_back()
            return
        self._leaving.add(page)
        page.close()

    def count(self) -> tuple[int, int]:
        typed = sum(kind == "typed" for kind, _ in self.steps)
        return len(self.steps) - typed, typed

    def within(self, name: str, expected: Iterable[str]) -> str:
        """End the run: its steps as text, or AssertionError above the limit, for an unknown one or one for later, and
        when the steps are not the `expected` ones ("tap Share", a pattern each): a counter that sees nothing would
        pass every limit."""
        self.counting = False
        limit = self.limits.get(name)
        if limit is None:
            raise AssertionError(f'contract/tap-limits.json has no "{name}"')
        if limit.get("later"):
            raise AssertionError(f'"{name}" is for later: nothing counts it yet')
        if self.lost:
            raise AssertionError(f"{name}: a page was closed without leave(): {self.lost}")
        taps, typed = self.count()
        said = f"{name}: {taps} of {limit['taps']} taps, {typed} of {limit['typed']} fields typed in" + "".join(
            f"\n  {n}. {kind} {what}" for n, (kind, what) in enumerate(self.steps, 1)
        )
        if taps > limit["taps"] or typed > limit["typed"]:
            raise AssertionError(said)
        way = list(expected)
        if len(way) != len(self.steps) or not all(
            re.search(e, f"{kind} {what}") for e, (kind, what) in zip(way, self.steps, strict=True)
        ):
            raise AssertionError(f"{said}\n  these are not the steps of this way: {', '.join(way) or 'none'}")
        return said


HTML = (
    "<body style='height:4000px'><button id=a>One</button><button id=b>Two</button><input id=t name=title>"
    "<select id=s><option>x<option>y</select><div id=h></div><script>h.attachShadow({mode:'open'}).innerHTML="
    "'<button>Deep</button>'</script></body>"
)


def selftest() -> int:
    failures: list[str] = []

    def check(ok: bool, what: str) -> None:
        print(f"{'ok  ' if ok else 'FAIL'} {what}")
        if not ok:
            failures.append(what)

    with sync_playwright() as pw:
        exe = os.environ.get("E2E_CHROME")
        browser = pw.chromium.launch(**({"executable_path": exe} if exe else {}))

        def run(act: Callable[[Page, Taps], object]) -> Taps:
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
            taps = Taps(ctx)
            page = ctx.new_page()
            page.goto(f"data:text/html,{quote(HTML)}")
            taps.start()
            act(page, taps)
            if ctx.pages:
                ctx.pages[0].wait_for_timeout(100)
            return taps

        def fails(taps: Taps, name: str, *expected: str) -> str:
            try:
                taps.within(name, expected)
            except AssertionError as err:
                return str(err)
            return ""

        def scroll(page: Page, _: Taps) -> None:
            cdp = page.context.new_cdp_session(page)

            def touch(kind: str, *y: int) -> None:
                points = [{"x": 200, "y": at} for at in y]
                cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

            touch("touchStart", 700)
            for y in range(680, 200, -40):
                touch("touchMove", y)
            touch("touchEnd")
            page.wait_for_timeout(200)
            check(page.evaluate("scrollY") > 100, "  (the finger did scroll)")

        t = run(lambda p, _: p.tap("#a"))
        check(
            t.count() == (1, 0) and not fails(t, "open_link", "^tap One$"), "one tap is one, and within a limit of one"
        )
        check("not the steps" in fails(t, "open_link", "^tap Two$"), "another step than the expected one fails")
        t = run(lambda _p, _t: None)
        check("not the steps" in fails(t, "open_link", "^tap One$"), "a run that counted nothing fails")
        said = fails(run(lambda p, _: (p.tap("#a"), p.tap("#b"))), "open_link")
        check("1. tap One" in said and "2. tap Two" in said, "one tap too many fails and names every step")
        t = run(lambda p, _: p.fill("#t", "abc"))
        check(t.count() == (0, 1) and bool(fails(t, "share_signed_in")), "a field typed in fails a limit of none")
        check(
            run(lambda p, _: p.locator("#h button").tap()).steps == [("tap", "Deep")], "a tap in a shadow root counts"
        )
        check(run(lambda p, _: p.select_option("#s", "y")).count() == (1, 0), "an option of a native list counts")
        check(run(scroll).count() == (0, 0), "scrolling does not count")
        check(run(lambda p, x: x.leave(p)).count() == (1, 0), "a page left by hand counts")
        check("without leave" in fails(run(lambda p, _: p.close()), "open_link"), "a page closed any other way fails")
        check("has no" in fails(run(lambda _p, _t: None), "nothing"), "an unknown limit fails")
        check("later" in fails(run(lambda _p, _t: None), "share_public"), "a limit for later fails")
        browser.close()
    print(f"{len(failures)} FAILED" if failures else "all passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(selftest())
