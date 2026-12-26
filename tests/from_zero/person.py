"""What a person does at Home Assistant's pages: only what is on the screen, by the words on it."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import re
import time

from empty_home import EmptyHome
from ha import wait_for
from playwright.sync_api import Browser, Error as BrowserError, Locator, Page
import pytest

# Every text a page draws, open shadow roots and slots included, in reading order.
SCREEN = """() => {
    const out = [], range = document.createRange();
    const walk = (node) => {
        if (node.nodeType === 3) {
            const text = node.textContent.trim(), around = node.parentElement;
            if (!text || (around && ["STYLE", "SCRIPT"].includes(around.tagName))) return;
            if (around && getComputedStyle(around).visibility === "hidden") return;
            range.selectNodeContents(node);
            const box = range.getBoundingClientRect();
            if (box.width && box.height) out.push(text);
        }
        const inside = node.shadowRoot ? node.shadowRoot.childNodes
            : node.tagName === "SLOT" && node.assignedNodes().length ? node.assignedNodes() : node.childNodes;
        for (const child of inside) walk(child);
    };
    walk(document.body);
    return out.join("\\n");
}"""
SETUP_STEPS = (r"ESP board", r"LumiLang.s own broker", r"^Submit$", r"^(Finish|Skip and finish)$")


def keep(name: str, content: bytes) -> None:
    """A file for whoever reads a failed run."""
    if folder := os.environ.get("E2E_ARTIFACTS"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        (Path(folder) / name).write_bytes(content)


FIXED: list[str] = []  # the faults whose known_fault block held


@contextmanager
def known_fault(fault: str) -> Iterator[None]:
    """The block states what the person should get and does not yet. Only the decisive step belongs in it: a step before
    it that breaks is a new fault and fails the test."""
    try:
        yield
    except (AssertionError, BrowserError) as err:
        pytest.xfail(f"{fault}: {str(err).splitlines()[0]}")
    FIXED.append(fault)


class Person:
    """One browser tab, signed in once; `refused` collects every LumiLang file the pages asked for in vain."""

    def __init__(self, browser: Browser, home: EmptyHome) -> None:
        self.home, self.refused = home, []
        self.page: Page = browser.new_context(viewport={"width": 1280, "height": 900}, locale="en-GB").new_page()
        self.page.set_default_timeout(15_000)
        self.page.on("response", lambda r: r.status >= 400 and "lumilang" in r.url and self.refused.append(r.url))

    def picture(self, name: str) -> None:
        keep(f"{name}.png", self.page.screenshot())
        keep(f"{name}.txt", f"{self.page.url}\n{self.reads()}".encode())

    def open(self, path: str) -> None:
        self.page.goto(self.home.url + path)

    def reads(self) -> str:
        return self.page.evaluate(SCREEN)

    def sees(self, text: str, within: float = 20) -> str:
        """The screen once `text` (a pattern) is on it."""

        def screen() -> str | None:
            now = self.reads()
            return now if re.search(text, now, re.MULTILINE) else None

        try:
            return wait_for(screen, text, within)
        except TimeoutError:
            raise AssertionError(f"/{text}/ is not on the screen after {within} s:\n{self.reads()[-1500:]}") from None

    def button(self, name: str) -> Locator:
        """A button by the words on it, or a link that looks like one."""
        link = self.page.get_by_role("link", name=name, exact=True)
        return self.page.get_by_role("button", name=name, exact=True).or_(link).locator("visible=true").last

    def creates_a_home(self) -> None:
        """Home Assistant's own welcome, every question at its suggestion."""
        self.open("/")
        self.button("Create my smart home").click()
        for field, answer in (("name", "Newcomer"), ("username", "newcomer")):
            self.page.locator(f"input[name={field}]").fill(answer)
        for field in ("password", "password_confirm"):
            self.page.locator(f"input[name={field}]").fill("nothing-behind-it")
        self.button("Create account").click()
        # Which questions follow depends on whether Home Assistant could look up where it is.
        self.sees("Home location|country your home is in", 40)
        deadline = time.monotonic() + 60
        while not re.search("All set!", self.reads()):
            assert time.monotonic() < deadline, f"the welcome does not end:\n{self.reads()[-1500:]}"
            if (forward := self.page.get_by_role("button", name="Next", exact=True).locator("visible=true")).count():
                forward.last.click()
            time.sleep(0.5)
        self.button("Finish").click()
        self.page.wait_for_url(re.compile("/home|/lovelace"))
        # The harness restarts Home Assistant and asks it questions as this person.
        self.home.token = self.page.evaluate("JSON.parse(localStorage.hassTokens).access_token")

    def adds_lumilang(self) -> None:
        """Settings → Devices & services → Add integration → LumiLang, each question at its first sensible answer."""
        self.open("/config/integrations/dashboard")
        self.button("Add integration").click()
        self.sees("^Airthings$")  # the brands are listed: the dialog, not the page behind it, has the last text field
        self.page.get_by_role("textbox").locator("visible=true").last.fill("LumiLang")
        self.page.get_by_text("LumiLang", exact=True).locator("visible=true").last.click()
        self.sees("ESP board")
        pressed: set[str] = set()
        while (step := self._setup_step(pressed)) is not None:
            pressed.add(step)

    def _setup_step(self, pressed: set[str]) -> str | None:
        """Press the dialog's next step and name it; none once no further one appears. Its Close is no step."""
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            for step in SETUP_STEPS:
                for find in (
                    self.page.get_by_role("button", name=re.compile(step)),
                    self.page.get_by_text(re.compile(step)),
                ):
                    if step not in pressed and (seen := find.locator("visible=true")).count():
                        seen.last.click()
                        return step
            time.sleep(0.2)
        return None

    def in_sidebar(self, name: str) -> bool:
        self.open("/config/dashboard")
        self.sees("^Overview$")
        return re.search(f"^{name}$", self.reads(), re.MULTILINE) is not None

    def presses(self, name: str) -> None:
        self.button(name).click()

    def opens_the_found_panel(self, name: str) -> None:
        """Settings → Devices & services → the card Home Assistant shows for the panel it found."""
        self.open("/config/integrations/dashboard")
        self.sees(name, 40)
        card = self.page.locator("ha-config-flow-card").filter(has_text=name)
        card.get_by_text("Add", exact=True).locator("visible=true").last.click()
        self.sees("Code")

    def types_the_code(self, code: str, field: str = "Code", button: str = "Submit") -> None:
        self.page.get_by_role("textbox", name=field).locator("visible=true").last.fill(code)
        self.presses(button)
