"""A tile's name and the page title are changed on the glass (HA-213), in a real browser on a real Home Assistant: with
the mouse and the keyboard at 1280 px, with a finger at 390 px. What is saved is read back from Home Assistant.
"""

from __future__ import annotations

from collections.abc import Iterator
import re

from playwright.sync_api import Page, expect
import pytest

from .fixtures import wait_for
from .test_camera_tile import keep as _keep
from .test_usability import PHONE, _editor, _home, _tile, design  # noqa: F401 - design is a fixture
from .test_virtual import add_virtual
from .test_virtual_panel import chrome  # noqa: F401 - chrome is a fixture

LONG = "The lamp over the long table in the kitchen that also lights the window seat and half of the corridor"
FIELD = "input.inline-name"


@pytest.fixture(scope="module", autouse=True)
def loaded(ha) -> Iterator[None]:
    """An entry, which is what loads lumilang and its commands on a fresh Home Assistant."""
    entry_id, _ = add_virtual(ha)
    yield
    ha.rest("DELETE", f"/api/config/config_entries/entry/{entry_id}")


def _saved(ha, design_id: str) -> dict:
    return ha.ws(type="lumilang/designs/get", design_id=design_id)


def _typed(page: Page, text: str, key: str = "Enter") -> None:
    page.locator(FIELD).wait_for()
    page.keyboard.type(text)  # over the selected text
    page.keyboard.press(key)
    page.locator(FIELD).wait_for(state="detached")


def test_a_name_is_changed_on_the_glass_with_mouse_and_keyboard(stack, ha, chrome, design):  # noqa: F811
    made = design(
        "Rename", [{"entity": "light.kitchen", "size": "2x1"}, {"tile": "clock", "size": "2x1"}], header="title"
    )
    page = _editor(chrome, stack, made)
    try:
        name = page.locator("#df-t-name")
        _tile(page, 0).click()
        page.locator(".name-hit:not(.title)").wait_for()  # the marked name
        _keep(page, "rename-marked.png")
        page.locator(".name-hit:not(.title)").click()
        _typed(page, "Reading corner")
        expect(name).to_have_value("Reading corner")
        _tile(page, 0).focus()
        page.keyboard.press("F2")
        _typed(page, "Nothing of this", "Escape")
        expect(name).to_have_value("Reading corner")
        page.keyboard.press("F2")  # the focus is back on the tile
        _typed(page, LONG)
        expect(name).to_have_value(LONG)
        page.get_by_role("button", name="Undo", exact=True).click()
        expect(name).to_have_value("Reading corner")
        page.get_by_role("button", name="Redo", exact=True).click()
        expect(name).to_have_value(LONG)
        _keep(page, "rename-long.png")
        # A press in another field ends the name and has the focus: what is typed next goes there.
        _tile(page, 0).focus()
        page.keyboard.press("F2")
        page.locator(FIELD).wait_for()
        page.keyboard.type("Window seat")
        name.click()
        page.wait_for_timeout(300)
        expect(name).to_have_value("Window seat")
        expect(name).to_be_focused()
        page.get_by_role("button", name="Undo", exact=True).click()
        expect(name).to_have_value(LONG)
        # The page's title, in the header's band.
        page.locator(".band-pen").click()
        _typed(page, "Kitchen table")
        # A clock shows the time and no name: nothing on it says it can be renamed.
        _tile(page, 1).click()
        page.locator(".tile.hit.sel[data-index='1']").wait_for()
        page.wait_for_timeout(500)
        assert page.locator(".name-hit:not(.title)").count() == 0 and page.locator(".tile-pen").count() == 0
        page.keyboard.press("F2")
        page.wait_for_timeout(300)
        assert page.locator(FIELD).count() == 0
        page.get_by_role("button", name=re.compile("^Save")).first.click()
        wait_for(lambda: _saved(ha, made)["pages"][0]["tiles"][0].get("name") == LONG, "the whole name saved", 20)
        assert _saved(ha, made)["pages"][0]["title"] == "Kitchen table"
    finally:
        page.context.close()


def test_a_name_is_changed_with_a_finger_at_phone_width(stack, ha, chrome, design):  # noqa: F811
    made = design(
        "Rename phone", [{"entity": "light.kitchen", "size": "2x1"}, {"entity": "input_boolean.coffee", "size": "2x1"}]
    )
    page = _home(chrome, stack, f"/lumilang/design/{made}", PHONE)
    try:
        page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
        _tile(page, 0).tap()
        keys = page.locator(".selkeys button")
        wait_for(lambda: keys.count() == 2, "Rename and Edit under the glass", 10)
        for box in (keys.nth(0).bounding_box(), keys.nth(1).bounding_box()):
            assert box and box["x"] >= 0 and box["x"] + box["width"] <= PHONE["width"] and box["height"] >= 40
        keys.nth(0).tap()
        page.locator(FIELD).wait_for()
        page.keyboard.type("Table lamp")
        _keep(page, "rename-phone.png")
        _tile(page, 1).tap()  # leaving the field keeps what was typed, on the tile it was typed for
        page.locator(FIELD).wait_for(state="detached")
        page.get_by_role("button", name=re.compile("^Save")).first.tap()
        wait_for(lambda: _saved(ha, made)["pages"][0]["tiles"][0].get("name") == "Table lamp", "the name saved", 20)
        assert "name" not in _saved(ha, made)["pages"][0]["tiles"][1]
    finally:
        page.context.close()
