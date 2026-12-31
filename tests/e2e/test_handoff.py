"""R-ai-handoff, HA-176: a design is handed to the person's own AI from the editor, in a real Home Assistant and a real
browser. The assistant's side is `fake_hub.Hub`: it takes the connection that waits and makes the requests the real hub
makes for an assistant. What the card says in each state is read off the page; with `HANDOFF_SHOTS=<dir>` each state is
also kept as a picture. The quiet state is waited for in real time (`QUIET_AFTER_S` and a tick).
"""

from __future__ import annotations

from collections.abc import Iterator
import os
from pathlib import Path
import re
import time
from typing import Any

from playwright.sync_api import Page
import pytest

from .fixtures import wait_for
from .test_usability import DESK, PHONE, _home, design, glass  # noqa: F401 - fixtures
from .test_virtual_panel import chrome, open_page  # noqa: F401 - a fixture

SHOTS = Path(os.environ["HANDOFF_SHOTS"]) if os.environ.get("HANDOFF_SHOTS") else None
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg=="
QUIET_WAIT = 135  # s: QUIET_AFTER_S (120) and the card's clock tick (5)


@pytest.fixture(scope="module")
def hub(stack, ha, glass) -> Iterator[Any]:  # noqa: F811 - `glass`: the first panel is what loads the integration
    if stack.backend != "native":  # the stand-in hub is on the host: a container's 127.0.0.1 is not it
        pytest.skip(
            "skipped in CI on purpose: the stand-in hub runs on the host, which a container's 127.0.0.1 is not, "
            "and the quiet state is waited for in real time (135 s), which the 10-minute e2e job has no room for. "
            "Run it for the head you merge, with E2E_BACKEND=native in a lab (requirements/HA-176.md)"
        )
    pytest.importorskip(
        "aiohttp", reason="the stand-in hub needs aiohttp, which the pinned e2e requirements do not carry"
    )
    from .fake_hub import Hub

    h = Hub().start()
    ha.ws(type="lumilang/settings/set", cloud_url=h.url)
    try:
        yield h
    finally:
        ha.ws(type="lumilang/settings/set", cloud_url="")
        h.stop()


def shot(page: Page, name: str, card_only: bool = True) -> None:
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        target = page.locator(".handoff").first if card_only else page
        target.screenshot(path=str(SHOTS / f"{name}.png")) if card_only else page.screenshot(
            path=str(SHOTS / f"{name}.png")
        )


def phase(page: Page) -> str:
    return page.locator(".handoff").first.get_attribute("data-phase") or ""


def until_phase(page: Page, want: str, timeout: float = 30) -> None:
    wait_for(lambda: phase(page) == want or None, f"the card to be {want!r} (it is {phase(page)!r})", timeout)


def open_card(page: Page) -> None:
    """The way to the card is in the AI line: a note where Home Assistant has no AI, else a quiet line."""
    page.locator(".ailine").get_by_role("button", name=re.compile("MCP")).first.click(timeout=60_000)


def test_a_design_is_handed_to_the_persons_own_ai_and_its_work_shows_live(stack, ha, chrome, hub, glass, design):  # noqa: F811
    design_id = design("Abcd", [{"entity": "light.kitchen"}, {"entity": "switch.coffee"}])
    ha.ws(type="lumilang/designs/assign", design_id=design_id, panel_ids=[glass.id])
    panel_name = next(p["name"] for p in ha.ws(type="lumilang/panels/list")["panels"] if p["panel_id"] == glass.id)
    page = _home(chrome, stack, f"/lumilang/design/{design_id}")
    page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    open_card(page)
    card = page.locator(".handoff").first
    card.wait_for()

    # 1. not signed in: the way in three steps, the prompt as its last, and the old dialog is not there
    until_phase(page, "signed_out")
    assert page.locator("#df-handoff-prompt").count() == 1
    assert page.get_by_role("dialog", name="Connect an assistant").count() == 0
    shot(page, "01-not-signed-in")
    with page.context.expect_page() as popup:
        card.get_by_role("button", name=re.compile("Sign in")).first.click()
    popup.value.close()

    # 2. signed in, a connection waits for the assistant
    wait_for(lambda: hub.waiting_grant(), "a connection that waits for the assistant", 60)
    until_phase(page, "never")
    shot(page, "02-never-connected")

    # 3. the assistant connects: the prompt stands alone, with the design and the panel in it
    grant = hub.arrive()
    until_phase(page, "waiting")
    prompt = page.locator("#df-handoff-prompt").inner_text()
    lines = prompt.split("\n")
    assert lines[0] == "Use the LumiLang MCP server to open this LumiLang design by its name. Show it to me first."
    assert lines[1] == f"Design: Abcd (id {design_id})"
    assert lines[2:] == [f"Panel: {panel_name}", "If I haven't said what to change, ask me once you have shown it."]
    assert "Your AI is connected. Send it this prompt:" in card.inner_text()
    card.get_by_role("button", name="Copy prompt").first.click()  # the second copies the example
    assert page.evaluate("navigator.clipboard.readText()") == prompt
    shot(page, "03-waiting-with-prompt")

    # 4. a call that names no design: connected, looking at the home (a call after the prompt showed counts)
    assert hub.ask(grant, "bindings.list")["ok"]
    until_phase(page, "home")
    shot(page, "04-looking-at-home")

    # 5. the call that reads this design: editing
    read = hub.ask(grant, "screens.read", name="Abcd")
    assert read["ok"] and read["result"]["kind"] == "design"
    until_phase(page, "editing")
    assert "Your AI is editing this design." in card.inner_text()
    shot(page, "05-editing")

    # 5a. a try with errors has no picture: the card says which errors, until a version comes (step 7)
    problems = [
        {"severity": "error", "code": "schema", "part": "Kitchen", "message": "`heigth`: not a property"},
        {"severity": "error", "code": "binding", "part": "Coffee", "message": "'x' is not declared"},
    ]
    marked = read["result"]["documents"][0]["id"]
    told = hub.ask(grant, "history.refused", document_id=marked, errors=2, findings=problems)
    assert told["ok"] and told["result"]["shown"] is True, told
    page.get_by_text("The last try has 2 problems").wait_for(timeout=10_000)
    shot(page, "05a-refused")

    # 6. nothing heard for the quiet period: the card says so and offers the prompt again, and says nothing of a finish
    time.sleep(QUIET_WAIT)
    until_phase(page, "quiet", 15)
    text = card.inner_text()
    assert "Nothing heard from your AI for a while." in text and page.locator("#df-handoff-prompt").count() == 1
    assert not re.search(r"\b(finished|stopped|thinking|done)\b", text, re.I)
    shot(page, "06-quiet")

    # 7. a version of this design arrives while the editor is open: no reload, and the design is untouched
    before = ha.ws(type="lumilang/designs/get", design_id=design_id)
    document = read["result"]["documents"][0]
    made = hub.ask(
        grant, "history.add", document=document, renderings=[{"board": "480x320", "png": PNG}], screen="Abcd"
    )
    assert made["ok"], made
    until_phase(page, "version")
    assert "Version 1 from your AI" in card.inner_text()
    page.locator(".handoff-refused").wait_for(state="detached", timeout=10_000)
    assert "Your design stays as it is." in card.inner_text()
    shot(page, "07-new-version")
    assert ha.ws(type="lumilang/designs/get", design_id=design_id)["rev"] == before["rev"]

    # 8. Keep: the review the person confirms, a screen file next to the design, the design as it was
    card.get_by_role("button", name="Keep as a design").click()
    dialog = page.get_by_role("dialog", name="Keep as a design")
    dialog.wait_for()
    page.wait_for_timeout(800)  # the dialog fades in
    if SHOTS:
        page.screenshot(path=str(SHOTS / "08-keep-review.png"))
    dialog.locator("button.btn", has_text="Keep as a design").last.click()
    wait_for(
        lambda: dialog.get_by_text(re.compile("screen file.* saved")).count() or None, "the claim to be applied", 30
    )
    dialog.locator("button.btn.text", has_text="Close").click()
    after = ha.ws(type="lumilang/designs/get", design_id=design_id)
    assert (after["rev"], after["pages"]) == (before["rev"], before["pages"])
    assert "Kept as a design of its own. Your design is unchanged." in card.inner_text()
    shot(page, "09-kept")
    page.context.close()


def test_the_page_design_with_ai_starts_with_the_card_and_a_choice_of_design(stack, ha, chrome, hub, design):  # noqa: F811
    design("Zebra", [{"entity": "light.kitchen"}])
    design("Abcd two", [{"entity": "switch.coffee"}])
    page = _home(chrome, stack, "/lumilang/ai")
    page.locator(".handoff").first.wait_for(timeout=60_000)
    assert page.get_by_text("Connection", exact=True).count() == 0  # the card has it
    page.locator("details.handoff > summary").click()  # one line where the home has versions
    assert (
        page.locator("#df-handoff-design").count() == 1
    )  # the person picks the design; the page no longer takes the first
    page.locator("#df-handoff-design").select_option(label="Zebra")
    wait_for(lambda: "Design: Zebra" in page.locator(".handoff").first.text_content() or None, "the card to name Zebra")
    shot(page, "10-page-design-with-ai", card_only=False)
    page.set_viewport_size(PHONE)
    shot(page, "11-page-phone", card_only=False)

    # a version that does not say which design it is of is not guessed: the person chooses (HA-148)
    grant = next(i for i, g in hub.grants.items() if g["claimed"])
    document = hub.ask(grant, "screens.read", name="Zebra")["result"]["documents"][0]
    shots = [{"board": "480x320", "png": PNG}]
    made = hub.ask(grant, "history.add", document={**document, "id": "scene"}, renderings=shots)
    assert made["ok"], made
    choice = page.get_by_label("This version belongs to")
    choice.wait_for(timeout=20_000)
    choice.scroll_into_view_if_needed()
    page.wait_for_timeout(1500)
    shot(page, "11a-belongs-phone", card_only=False)
    page.set_viewport_size(DESK)
    page.wait_for_timeout(500)
    shot(page, "11b-belongs", card_only=False)
    choice.select_option(label="Zebra")
    choice.wait_for(state="detached", timeout=10_000)
    page.context.close()


def test_the_card_speaks_german_with_design_panel_and_screen(stack, ha, chrome, hub, glass, design):  # noqa: F811
    """The first test's assistant is still connected: the card shows the prompt at once, as on every later visit."""
    design_id = design("Abcd de", [{"entity": "light.kitchen"}])
    ha.ws(type="lumilang/designs/assign", design_id=design_id, panel_ids=[glass.id])
    panel_name = next(p["name"] for p in ha.ws(type="lumilang/panels/list")["panels"] if p["panel_id"] == glass.id)
    page = open_page(chrome, stack, f"/lumilang/design/{design_id}", language="de")
    page.set_viewport_size(DESK)
    open_card(page)
    page.locator(".handoff").first.wait_for(timeout=60_000)
    until_phase(page, "waiting")
    prompt = page.locator("#df-handoff-prompt").inner_text()
    lines = prompt.split("\n")
    assert lines[0].startswith("Nutze den LumiLang-MCP-Server und öffne damit dieses LumiLang-Design")
    assert lines[1] == f"Design: Abcd de (Kennung {design_id})"
    assert lines[2] == f"Panel: {panel_name}"
    assert lines[3].startswith("Wenn ich nicht geschrieben habe, was sich ändern soll")
    text = page.locator(".handoff").first.inner_text()
    assert "Deine KI ist verbunden. Schick ihr diesen Prompt:" in text and "Display" not in text
    shot(page, "12-german")
    page.context.close()
