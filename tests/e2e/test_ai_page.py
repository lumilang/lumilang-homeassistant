"""A saved AI screen as a page of a design, and a drawing in it changed with AI, in real Home Assistant and a browser.

Home Assistant's own ai_task component asks the stub entity of harness/config's e2e_agent, which answers what the test
queued; the draft, its keeping on a dashboard, the design format and the page the editor adds are the integration's
and the shipped editor's own. @req HA-174
"""

from __future__ import annotations

from collections.abc import Iterator
import json
import os
from pathlib import Path
import time

import pytest
import websocket

from .fixtures import wait_for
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
    "controls": {**SECOND["controls"], "turn_on": {"entity": "lock.front", "do": "unlock"}},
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
        assert got["format"] == 4 and drawing["tile"] == "lumilang" and drawing["made"]["draft"] == saved
        assert got["pages"][0]["tiles"][0]["entity"] == "light.kitchen", "the person's own page is as it was"

        # Try it: the page is there to turn to.
        page.get_by_role("button", name="Try it").click()
        page.get_by_text("Kitchen light").first.wait_for(timeout=30_000)
        _shot(page, "4-try")
        page.get_by_role("button", name="Edit layout").click()

        # Change with AI: the answer is a draft; Undo takes it back and the stored design is the old one.
        agent.answers(SECOND)
        _change(page, "Make the level big and add On and Off keys")
        page.get_by_text("The AI's change is in the design as a draft").wait_for(timeout=60_000)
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
        page.get_by_text("The AI's change is in the design as a draft").wait_for(timeout=60_000)
        page.get_by_role("button", name="Keep").click()
        page.get_by_role("button", name="Save").click()
        kept = wait_for(
            lambda: (d := _stored(ha, mine))["pages"][1]["tiles"][0]["made"]["draft"] != saved and d,
            "the change saved",
            20,
        )
        tile = kept["pages"][1]["tiles"][0]
        assert (
            kept["format"] == 4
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


def test_an_answer_that_would_unlock_is_refused_and_changes_nothing(stack, ha, agent, saved, mine, chrome):  # noqa: F811
    page = _home(chrome, stack, f"/lumilang/design/{mine}")
    try:
        page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
        _add(page)
        agent.answers(OPENS, OPENS)
        _change(page, "Unlock the front door when I tap On")
        page.get_by_text("did not make a drawing that could be used").wait_for(timeout=60_000)
        _shot(page, "7-refused")
        page.get_by_role("button", name="Not now").click()
        page.get_by_role("button", name="Save").click()
        got = wait_for(lambda: (d := _stored(ha, mine)) and len(d["pages"]) == 2 and d, "the design saved", 20)
        assert got["pages"][1]["tiles"][0]["made"]["draft"] == saved and "unlock" not in json.dumps(got)
    finally:
        page.context.close()
