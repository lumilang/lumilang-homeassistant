"""A tile's name and the page title are changed on the glass (HA-213), in a real browser on a real Home Assistant: with
the mouse and the keyboard at 1280 px, with a finger at 390 px. What is saved is read back from Home Assistant.
"""

from __future__ import annotations

from collections.abc import Iterator
import re
import time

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


def test_a_title_typed_on_one_page_stays_with_it_when_the_page_is_swiped_away(stack, ha, chrome, design):  # noqa: F811
    tiles = [[{"entity": e, "size": "2x1"}] for e in ("light.kitchen", "input_boolean.coffee")]
    made = design("Rename swipe", *tiles, header="title")
    page = _home(chrome, stack, f"/lumilang/design/{made}", PHONE)
    try:
        page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
        page.locator(".band-pen").tap()
        page.locator(FIELD).wait_for()
        page.keyboard.type("Typed here")
        glass = page.locator(".glass").first.bounding_box()
        cdp = page.context.new_cdp_session(page)
        y = glass["y"] + glass["height"] * 0.8
        for step in range(12):  # a finger from the right edge to the left; it does not take the focus from the field
            x = glass["x"] + glass["width"] * (0.9 - 0.8 * step / 11)
            kind = "touchStart" if step == 0 else "touchMove"
            cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x, "y": y, "id": 1}]})
            time.sleep(0.02)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        wait_for(lambda: "2" in page.locator(".pg-at").inner_text(), "the second page", 10)
        page.locator(FIELD).wait_for(state="detached")
        page.get_by_role("button", name=re.compile("^Save")).first.tap()
        titles = ["Typed here", "Page 2"]
        wait_for(lambda: [p["title"] for p in _saved(ha, made)["pages"]] == titles, "the title on its page", 20)
    finally:
        page.context.close()


def test_a_selected_tile_is_dragged_by_its_name_and_its_keys_leave_the_tile_above_alone(stack, ha, chrome, design):  # noqa: F811
    made = design(
        "Rename drag", [{"entity": "input_boolean.coffee", "size": "2x1"}, {"entity": "light.kitchen", "size": "2x1"}]
    )
    page = _editor(chrome, stack, made)
    try:
        above, below = _tile(page, 0).bounding_box(), _tile(page, 1).bounding_box()
        _tile(page, 1).click(position={"x": 8, "y": 8})
        name = page.locator(".name-hit:not(.title)")
        name.wait_for()
        # Outside the round keys that are seen, the tile above answers for itself.
        page.mouse.click(above["x"] + above["width"] - 40, above["y"] + above["height"] - 9)
        page.wait_for_timeout(400)
        assert page.locator(".glass .tile.hit").count() == 2
        page.locator(".tile.hit.sel[data-index='0']").wait_for()
        _tile(page, 1).click(position={"x": 8, "y": 8})
        name.wait_for()
        box = name.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        for step in range(1, 13):
            page.mouse.move(x, y + (above["y"] - below["y"] - 6) * step / 12)
            page.wait_for_timeout(30)
        page.wait_for_timeout(300)
        page.mouse.up()
        page.wait_for_timeout(500)
        assert page.locator(FIELD).count() == 0  # a drag does not open the field
        page.get_by_role("button", name=re.compile("^Save")).first.click()
        order = ["light.kitchen", "input_boolean.coffee"]

        def placed() -> bool:
            tiles = _saved(ha, made)["pages"][0]["tiles"]
            rows = sorted(tiles, key=lambda t: (t.get("at") or [0, tiles.index(t)])[1])
            return [t["entity"] for t in rows] == order

        wait_for(placed, "the tile dragged up by its name", 20)
    finally:
        page.context.close()


def test_a_name_being_typed_is_kept_when_another_tile_is_dragged_with_a_finger(stack, ha, chrome, design):  # noqa: F811
    """A long press does not take the focus from the field: the drop must not write over the name."""
    entities = ("light.kitchen", "input_boolean.coffee", "input_boolean.hall")
    made = design("Rename and drag", [{"entity": e, "size": "2x1"} for e in entities])
    page = _home(chrome, stack, f"/lumilang/design/{made}", PHONE)
    try:
        page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
        _tile(page, 0).tap()
        page.locator(".selkeys button").first.tap()
        page.locator(FIELD).wait_for()
        page.keyboard.type("Typed by me")
        start, end = _tile(page, 1).bounding_box(), _tile(page, 2).bounding_box()
        x, y = start["x"] + 20, start["y"] + start["height"] / 2
        cdp = page.context.new_cdp_session(page)

        def finger(kind: str, *at: float) -> None:
            points = [{"x": at[0], "y": at[1], "id": 1}] if at else []
            cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

        finger("touchStart", x, y)
        page.wait_for_timeout(600)
        for step in range(1, 13):
            finger("touchMove", x, y + (end["y"] - start["y"] + 6) * step / 12)
            page.wait_for_timeout(30)
        page.wait_for_timeout(300)
        finger("touchEnd")
        page.wait_for_timeout(500)
        page.get_by_role("button", name=re.compile("^Save")).first.tap()

        def saved() -> bool:
            tiles = _saved(ha, made)["pages"][0]["tiles"]
            named = {t["entity"]: t.get("name") for t in tiles}
            moved = [t["entity"] for t in tiles] != list(entities) or any(t.get("at") for t in tiles)
            return moved and named == {"light.kitchen": "Typed by me", entities[1]: None, entities[2]: None}

        wait_for(saved, "the move and the name", 20)
    finally:
        page.context.close()
