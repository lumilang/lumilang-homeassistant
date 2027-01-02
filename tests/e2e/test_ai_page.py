"""A saved AI screen as a page of a design, and a drawing in it changed with AI, in real Home Assistant and a browser.

Home Assistant's own ai_task component asks the stub entity of harness/config's e2e_agent, which answers what the test
queued; the draft, its keeping on a dashboard, the design format and the page the editor adds are the integration's
and the shipped editor's own. @req HA-174
"""

from __future__ import annotations

from collections.abc import Iterator
import contextlib
import json
import os
from pathlib import Path
import time

import pytest
import websocket

from .fixtures import HAError, wait_for
from .test_usability import _home, glass  # noqa: F401 - `glass` is a fixture: a browser panel
from .test_virtual import add_virtual
from .test_virtual_panel import chrome  # noqa: F401 - a fixture

TITLE = {"type": "label", "text": "Kitchen light", "font": "title", "color": "fg"}


def _key(id_: str, text: str, verb: str, **more) -> dict:
    return {
        "type": "row", "id": id_, "width": "fill", "height": 48, "justify": "center", "align": "center",
        "border-radius": 12, "background-color": "surface-2", "on": {"tap": {"emit": verb}},
        "while": [{"state": "pressed", "background-color": "outline"}],
        "children": [{"type": "label", "text": text, "font": "body", "color": "fg"}], **more,
    }  # fmt: skip


LEVEL = {"level": {"entity": "light.kitchen", "attribute": "brightness_pct"}}
FIRST = {
    "title": "Kitchen light", "note": "The kitchen light's level, and a key that switches it.", "size": "medium",
    "root": {"type": "col", "width": "fill", "height": "fill", "gap": 10, "padding": 10, "children": [
        TITLE,
        {"type": "box", "width": 120, "height": 120, "children": [
            {"type": "arc", "width": 120, "height": 120, "bind": {"$": "level", "min": 0, "max": 100},
             "color": "light", "at": [50, 50]},
            {"type": "label", "text": "{level} %", "font": "body", "color": "fg", "at": [50, 50]}]},
        _key("go", "Switch", "go")]},
    "inputs": LEVEL, "controls": {"go": {"entity": "light.kitchen", "do": "toggle"}}, "state": {},
}  # fmt: skip
SECOND = {
    "title": "Kitchen light big", "note": "The level is large; two keys switch it on and off.", "size": "medium",
    "root": {"type": "col", "width": "fill", "height": "fill", "gap": 10, "padding": 10, "children": [
        TITLE,
        {"type": "label", "text": "Level {level} %", "font": "title", "color": "light"},
        {"type": "slider", "id": "bright", "width": "fill", "height": 42, "bind": {"$": "level", "min": 0, "max": 100},
         "on": {"change": "setlevel"}, "color": "light"},
        {"type": "row", "gap": 10, "width": "fill", "children": [
            _key("on", "On", "turn_on", width="fill"), _key("off", "Off", "turn_off", width="fill")]}]},
    "inputs": LEVEL,
    "controls": {"turn_on": {"entity": "light.kitchen", "do": "turn_on"},
                 "turn_off": {"entity": "light.kitchen", "do": "turn_off"},
                 "setlevel": {"entity": "light.kitchen", "do": "set_brightness"}},
    "state": {},
}  # fmt: skip
OPENS = {
    **SECOND,
    "title": "Opens",
    "controls": {**SECOND["controls"], "turn_on": {"entity": "lock.door", "do": "unlock"}},
}


class Agent:
    """The stub AI Task entity's queue of answers and the record of what it was asked, under HA's /config."""

    def __init__(self, stack) -> None:
        self.stack = stack

    def answers(self, *answers: dict) -> None:
        self.stack.put("e2e_ai/answers.json", json.dumps(list(answers)))
        self.stack.put("e2e_ai/asked.json", "[]")

    def asked(self) -> list[str]:
        return json.loads(self.stack.read("e2e_ai/asked.json") or "[]")


def _make(stack, wish: str, draft: str | None = None) -> dict:
    """`lumilang/draft/make` as the card's editor sends it: its events up to the last one."""
    url = stack.url.replace("http", "ws", 1)
    conn = websocket.create_connection(f"{url}/api/websocket", timeout=120)
    try:
        conn.recv()
        conn.send(json.dumps({"type": "auth", "access_token": stack.token}))
        assert json.loads(conn.recv())["type"] == "auth_ok"
        msg = {"id": 1, "type": "lumilang/draft/make", "wish": wish, "width": 480, "language": "en"}
        conn.send(json.dumps(msg | ({"draft": draft} if draft else {})))
        while True:
            event = json.loads(conn.recv()).get("event") or {}
            if "made" in event or "failed" in event:
                return event
    finally:
        conn.close()


def _shot(page, name: str) -> None:
    if out := os.environ.get("E2E_SHOTS"):
        Path(out).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(out) / f"{name}.png"))


@pytest.fixture(scope="module")
def agent(stack, ha) -> Iterator[Agent]:
    """The stub AI Task entity, a loaded lumilang and the kitchen light shared and on; all as it was afterwards, for the
    tests that follow (test_panel taps the light from off)."""
    entry = ha.flow("", {"handler": "e2e_agent"})["result"]["entry_id"]
    wait_for(lambda: ha.state("ai_task.stub_drawing")["entity_id"], "the stub AI Task entity", 90)
    virtual, _ = add_virtual(ha)  # the entry that loads lumilang's commands
    expose = {"type": "homeassistant/expose_entity", "assistants": ["conversation"], "entity_ids": ["light.kitchen"]}
    ha.ws(**expose, should_expose=True)
    ha.call("light.turn_on", entity_id="light.kitchen", brightness_pct=60)
    try:
        yield Agent(stack)
    finally:
        ha.call("light.turn_off", entity_id="light.kitchen")
        ha.ws(**expose, should_expose=False)
        for entry_id in (virtual, entry):
            ha.rest("DELETE", f"/api/config/config_entries/entry/{entry_id}")


@pytest.fixture
def saved(stack, ha, agent) -> Iterator[str]:
    """An AI screen drawn and kept as a dashboard card keeps it: the design it is saved as."""
    agent.answers(FIRST)
    drawn = _make(stack, "the kitchen light with a dial and a key")["made"]["screen"]
    ha.ws(
        type="lovelace/config/save",
        config={"views": [{"title": "Home", "cards": [{"type": "custom:lumilang-card", "screen": drawn}]}]},
    )
    wait_for(
        lambda: any(d["id"] == drawn for d in ha.ws(type="lumilang/designs/list")["designs"]),
        "the drawn screen kept",
        30,
    )
    yield drawn
    ha.ws(type="lovelace/config/delete")
    with contextlib.suppress(HAError):  # a test may have deleted it
        ha.ws(type="lumilang/designs/delete", design_id=drawn)


@pytest.fixture
def mine(ha) -> Iterator[str]:
    made = ha.ws(
        type="lumilang/designs/create", name="Kitchen", board="dlc35010r",
        pages=[{"title": "Lights", "tiles": [{"entity": "light.kitchen"}, {"entity": "switch.coffee"}]}],
    )["id"]  # fmt: skip
    yield made
    ha.ws(type="lumilang/designs/delete", design_id=made)


def _stored(ha, design_id: str) -> dict:
    return ha.ws(type="lumilang/designs/get", design_id=design_id)


def _add(page) -> None:
    page.get_by_role("button", name="More actions").click()
    page.get_by_role("menuitem", name="Add a saved AI screen as a page").click()
    page.get_by_role("dialog").get_by_role("button", name="Add as a page").first.click()
    page.get_by_text("is a page of this design now").first.wait_for()


def _change(page, wish: str) -> None:
    page.locator(".glass .tile.hit").first.click()
    page.get_by_role("button", name="Change with AI").click()
    page.get_by_label("What should change?").fill(wish)
    page.get_by_role("button", name="Change it").click()


def test_a_saved_ai_screen_is_a_page_changed_with_ai_and_shown_on_a_panel(stack, ha, agent, saved, mine, chrome, glass):  # noqa: F811
    page = _home(chrome, stack, f"/lumilang/design/{mine}")
    try:
        page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
        _shot(page, "1-before")
        page.get_by_role("button", name="More actions").click()
        page.get_by_role("menuitem", name="Add a saved AI screen as a page").click()
        sheet = page.get_by_role("dialog")
        sheet.get_by_text("Kitchen light").wait_for()
        assert sheet.get_by_role("button", name="Add as a page").count() == 1, (
            "only the saved AI screen is offered, not Kitchen"
        )
        time.sleep(0.6)
        _shot(page, "2-list")
        sheet.get_by_role("button", name="Add as a page").click()
        page.get_by_text("is a page of this design now").first.wait_for()
        _shot(page, "3-added")
        page.get_by_role("button", name="Save").click()
        got = wait_for(
            lambda: (d := _stored(ha, mine)) and len(d["pages"]) == 2 and d, "the design saved with its second page", 20
        )
        drawing = got["pages"][1]["tiles"][0]
        assert got["format"] == 5 and drawing["tile"] == "lumilang" and drawing["made"]["draft"] == saved
        assert got["pages"][0]["tiles"][0]["entity"] == "light.kitchen", "the person's own page is as it was"

        # Try it: the page is there to turn to.
        page.get_by_role("button", name="Try it").click()
        # Try it draws the page on the glass (pixels, no text); the pager above it is hidden then but still names
        # the page.
        page.locator(".glass canvas.render:not(.beneath)").wait_for(timeout=30_000)
        page.locator(".pg-at", has_text="Kitchen light").wait_for(state="attached", timeout=30_000)
        _shot(page, "4-try")
        page.get_by_role("button", name="Edit layout").click()

        # Change with AI: the answer is a draft; Undo takes it back and the stored design is the old one.
        agent.answers(SECOND)
        _change(page, "Make the level big and add On and Off keys")
        page.get_by_text("The AI's change is in the design as a draft").first.wait_for(timeout=60_000)
        time.sleep(2)
        _shot(page, "5-draft")
        asked = agent.asked()
        assert len(asked) == 1 and "Make the level big" in asked[0] and "Kitchen light" in asked[0], (
            "the wish goes with the drawing"
        )
        page.get_by_role("button", name="Undo").last.click()
        time.sleep(1)
        assert _stored(ha, mine)["pages"][1]["tiles"][0]["made"]["draft"] == saved, "an undone draft was never saved"

        # Again, and kept.
        agent.answers(SECOND)
        _change(page, "Make the level big and add On and Off keys")
        page.get_by_text("The AI's change is in the design as a draft").first.wait_for(timeout=60_000)
        page.get_by_role("button", name="Keep").click()
        page.get_by_role("button", name="Save").click()
        kept = wait_for(
            lambda: (d := _stored(ha, mine))["pages"][1]["tiles"][0]["made"]["draft"] != saved and d,
            "the change saved",
            20,
        )
        tile = kept["pages"][1]["tiles"][0]
        assert (
            kept["format"] == 5
            and "turn_off" in json.dumps(tile["actions"])
            and "unlock" not in json.dumps(tile["actions"])
        )
        assert kept["pages"][0] == got["pages"][0], "the first page is untouched by the change"
        _shot(page, "6-kept")

        # A panel that is already running shows the page: its first page now, the AI's when it is turned to (a drawing's
        # page is its own document); nothing new on the panel.
        ha.ws(type="lumilang/designs/assign", design_id=mine, panel_ids=[glass.id])
        wait_for(
            lambda: "Coffee" in json.dumps(glass.doc),
            "the design's first page on the panel",
            40,
        )
        device = next(
            d["id"] for d in ha.ws(type="config/device_registry/list") if glass.entry_id in d["config_entries"]
        )
        ha.call("lumilang.page", device_id=device, page=1)
        wait_for(lambda: "Level" in json.dumps(glass.doc), "the changed AI page on the panel", 40)
        assert "made" not in json.dumps(glass.doc)
    finally:
        page.context.close()


def test_an_unlock_the_wish_asks_for_is_drawn_named_in_the_draft_and_kept(stack, ha, agent, saved, mine, chrome):  # noqa: F811
    expose = {"type": "homeassistant/expose_entity", "assistants": ["conversation"], "entity_ids": ["lock.door"]}
    ha.ws(**expose, should_expose=True)
    page = _home(chrome, stack, f"/lumilang/design/{mine}")
    try:
        page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
        _add(page)
        agent.answers(OPENS)
        _change(page, "Unlock the front door when I tap On")
        page.get_by_text("Can open or unlock: Door.").first.wait_for(timeout=60_000)
        _shot(page, "7-names-the-door")
        page.get_by_role("button", name="Keep", exact=True).click()
        page.get_by_role("button", name="Save").click()
        wait_for(lambda: "lock.unlock" in json.dumps(_stored(ha, mine)["pages"]) or None, "the unlock kept", 20)
    finally:
        page.context.close()
        ha.ws(**expose, should_expose=False)


# --- the history a page goes on from, the same screen twice, and what a person is told (HA-174) -----------------------

DRAFTS = ".storage/lumilang.drafts"
LONG_AGO = "2020-01-01T00:00:00+00:00"


def _words(language: str) -> dict[str, str]:
    return json.loads((Path(__file__).parents[2] / "frontend" / "src" / "i18n" / f"{language}.json").read_text("utf-8"))


def _select_drawing(page, words: dict[str, str]) -> None:
    """The first tile of the page shown, and the editor's panel for it (a phone's has it behind a button)."""
    page.locator(".glass .tile.hit").first.click()
    button = page.get_by_role("button", name=words["change.title"])
    if not button.count():
        edit = words["editor.edit_tile"].replace("{name}", "").strip()
        page.locator(".selkeys").get_by_role("button", name=edit).click()
    button.first.wait_for()


def _turn(page, words: dict[str, str], pages: int = 1) -> None:
    for _ in range(pages):
        page.get_by_role("button", name=words["editor.screen_on"]).click()
        time.sleep(0.5)


def _age(stack, ha, keep_only: set[str] | None = None, drop: set[str] = frozenset()) -> None:
    """The week that passed: every draft written a long time ago through a restart of Home Assistant,
    then a dashboard saved, which is what makes the integration sweep its drafts. HA writes its stores a moment after a
    change, so the file is edited once it is quiet."""
    time.sleep(3)
    data = json.loads(stack.read(DRAFTS))
    drafts = data["data"]
    for draft in drafts.values():
        draft["at"] = LONG_AGO
    stack.put(DRAFTS, json.dumps(data))
    stack.restart_ha()
    ha.ws(type="lovelace/config/save", config={"views": [{"title": "Home", "cards": []}]})
    time.sleep(3)


def _drafts_now(stack) -> set[str]:
    return set(json.loads(stack.read(DRAFTS))["data"])


def test_a_page_is_changed_after_the_week_and_after_its_saved_screen_is_deleted(stack, ha, agent, saved, mine, chrome):  # noqa: F811
    page = _home(chrome, stack, f"/lumilang/design/{mine}")
    try:
        page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
        _add(page)
        agent.answers(SECOND)
        _change(page, "Make the level big and add On and Off keys")
        page.get_by_text("The AI's change is in the design as a draft").first.wait_for(timeout=60_000)
        page.get_by_role("button", name="Keep").click()
        page.get_by_role("button", name="Save").click()
        pointed = wait_for(
            lambda: (d := _stored(ha, mine))["pages"][1]["tiles"][0]["made"]["draft"] != saved and d,
            "the change saved",
            20,
        )["pages"][1]["tiles"][0]["made"]["draft"]
        agent.answers(FIRST)
        stray = _make(stack, "a screen nobody keeps")["made"]["screen"]
        time.sleep(3)
        assert {pointed, stray} <= _drafts_now(stack)
    finally:
        page.context.close()

    _age(stack, ha)
    left = _drafts_now(stack)
    assert pointed in left, "the history the design's page points to is kept"
    assert stray not in left, "a draft nothing points to goes after the week"

    # Change it again: it goes on from the history, and the stored page is replaced only when the person saves.
    page = _home(chrome, stack, f"/lumilang/design/{mine}")
    try:
        page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
        _turn(page, _words("en"))
        agent.answers(SECOND)
        _change(page, "Make the level smaller")
        page.get_by_text("The AI's change is in the design as a draft").first.wait_for(timeout=60_000)
        assert "Level" in agent.asked()[0] and "Make the level smaller" in agent.asked()[0]
        page.get_by_role("button", name="Keep").click()
        page.get_by_role("button", name="Save").click()
        wait_for(
            lambda: _stored(ha, mine)["pages"][1]["tiles"][0]["made"]["draft"] != pointed, "the second change saved", 20
        )
        # The saved screen is deleted: the page made from it still has its history.
        ha.ws(type="lovelace/config/delete")
        ha.ws(type="lumilang/designs/delete", design_id=saved)
        current = _stored(ha, mine)["pages"][1]["tiles"][0]["made"]["draft"]
        page.reload()
        page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
        _turn(page, _words("en"))
        agent.answers(SECOND)
        _change(page, "Make it red")
        page.get_by_text("The AI's change is in the design as a draft").first.wait_for(timeout=60_000)
        assert "Make it red" in agent.asked()[0] and current in _drafts_now(stack)
    finally:
        page.context.close()


def test_the_same_saved_screen_twice_changes_only_the_page_that_is_selected(stack, ha, agent, saved, mine, chrome):  # noqa: F811
    page = _home(chrome, stack, f"/lumilang/design/{mine}")
    try:
        page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
        _add(page)
        _add(page)  # the same screen again: page 3
        agent.answers(SECOND)
        _change(page, "Make the level big and add On and Off keys")  # on the page just added: page 3
        page.get_by_text("The AI's change is in the design as a draft").first.wait_for(timeout=60_000)
        page.get_by_role("button", name="Keep").click()
        page.get_by_role("button", name="Save").click()
        got = wait_for(lambda: (d := _stored(ha, mine)) and len(d["pages"]) == 3 and d, "three pages saved", 20)
        assert got["pages"][1]["tiles"][0]["made"]["draft"] == saved, "page 2 is as it was"
        assert got["pages"][2]["tiles"][0]["made"]["draft"] != saved and "turn_off" in json.dumps(got["pages"][2])
        assert "turn_off" not in json.dumps(got["pages"][1])
    finally:
        page.context.close()


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("view", [{"width": 1280, "height": 900}, {"width": 390, "height": 844}], ids=["1280", "390"])
def test_a_drawing_whose_history_is_gone_says_so_and_changes_nothing(stack, ha, agent, mine, chrome, language, view):  # noqa: F811
    from .test_virtual_panel import open_page

    words = _words(language)
    gone = {"tile": "lumilang", "node": TITLE, "bindings": {}, "actions": {}, "made": {"draft": "d" + "0" * 16}}
    other = ha.ws(
        type="lumilang/designs/create", name="Gone", board="dlc35010r", pages=[{"title": "Lights", "tiles": [gone]}]
    )["id"]
    page = open_page(chrome, stack, f"/lumilang/design/{other}", language)
    page.set_viewport_size(view)
    page.set_default_timeout(20_000)
    try:
        page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
        _select_drawing(page, words)
        page.get_by_role("button", name=words["change.title"]).first.click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_text(words["change.failed.ai_gone"]).wait_for(timeout=30_000)
        assert dialog.get_by_label(words["change.what"]).count() == 0, "no wish is asked for"
        time.sleep(1.0)  # the dialog has finished fading in
        _shot(page, f"gone-{language}-{view['width']}")
        assert dialog.get_by_role("button", name=words["change.new"]).count() == 1
        assert _stored(ha, other)["pages"][0]["tiles"][0]["made"]["draft"] == "d" + "0" * 16
    finally:
        page.context.close()
        ha.ws(type="lumilang/designs/delete", design_id=other)


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("view", [{"width": 1280, "height": 900}, {"width": 390, "height": 844}], ids=["1280", "390"])
def test_pictures_of_the_added_page_and_its_draft(stack, ha, agent, saved, mine, chrome, language, view):  # noqa: F811
    from .test_virtual_panel import open_page

    words = _words(language)
    page = open_page(chrome, stack, f"/lumilang/design/{mine}", language)
    page.set_viewport_size(view)
    page.set_default_timeout(20_000)
    try:
        page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
        page.get_by_role("button", name=words["editor.more"]).click()
        page.get_by_role("menuitem", name=words["screens.title"]).click()
        page.get_by_role("dialog").get_by_role("button", name=words["screens.add"]).first.click()
        time.sleep(1.5)
        _shot(page, f"added-{language}-{view['width']}")
        agent.answers(SECOND)
        _select_drawing(page, words)
        page.get_by_role("button", name=words["change.title"]).first.click()
        page.get_by_label(words["change.what"]).fill("Make the level big and add On and Off keys")
        page.get_by_role("button", name=words["change.ask"], exact=True).click()
        page.get_by_role("button", name=words["change.keep"]).wait_for(timeout=60_000)
        time.sleep(2)
        _shot(page, f"draft-{language}-{view['width']}")
    finally:
        page.context.close()
