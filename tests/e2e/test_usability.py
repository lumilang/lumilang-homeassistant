"""The editor's usability scenarios a machine can judge (tests/usability/scenarios.yml), as a person does them.

Run them with scripts/usability.py. A test marked `open_fault` states what the requirement asks for and fails
today: it is a strict expected failure, so the fix that turns it green must also remove the mark and close the fault in
tests/usability/.
"""

from __future__ import annotations

from collections.abc import Iterator
import json
import os
import re
import time
from typing import Any

from playwright.sync_api import Browser, Locator, Page
import pytest

from .fixtures import ROOT, wait_for
from .test_virtual import add_virtual
from .test_virtual_panel import ChromePanel, chrome, open_page  # noqa: F401 - chrome is a fixture
from .touch import tap

SCREEN = ROOT / "tests" / "usability" / "lounge.lumi.json"
DESK = {"width": 1280, "height": 900}
PHONE = {"width": 390, "height": 844}
MANIFEST = ROOT / "custom_components" / "lumilang" / "manifest.json"


def _home(browser: Browser, stack, path: str = "/lumilang", view: dict | None = None) -> Page:
    page = open_page(browser, stack, path)
    page.set_viewport_size(view or DESK)
    page.set_default_timeout(20_000)
    return page


def _toggle(ha, entity: str) -> str:
    return ha.state(entity)["state"]


def _called(ha, entity: str) -> str:
    return ha.state(entity)["attributes"].get("friendly_name", entity)


@pytest.fixture(scope="module")
def glass(stack, ha, chrome) -> Iterator[ChromePanel]:  # noqa: F811
    """A browser panel: what the person looks at and touches."""
    p = ChromePanel(stack, ha, chrome)
    try:
        yield p
    finally:
        p.close()


def _name(ha, glass) -> str:
    return next(p["name"] for p in ha.ws(type="lumilang/panels/list")["panels"] if p["panel_id"] == glass.id)


def _open(sheet: Locator, key: str) -> Locator:
    """The line of one value or button in the Connect sheet, opened by a press on it where it is shut."""
    line = sheet.locator(f'[data-row="{key}"]')
    head = line.locator(".crow-head")
    head.wait_for()
    if head.get_attribute("aria-expanded") != "true":
        head.click()
    line.get_by_role("searchbox").wait_for()
    return line


def _pick(sheet: Locator, key: str, choice: str, name: str) -> None:
    """Opens a line, types the device's name and presses it in the list; the line then says it. A device Home Assistant
    filled in by itself is on the line already, and no choice."""
    line = _open(sheet, key)
    source = line.locator(".crow-head .from")
    line.get_by_role("searchbox").fill(name)
    line.get_by_text(re.compile(r"^\d+ match(es)?$")).wait_for()
    offered = line.locator(f'[data-choice="{choice}"]')
    if offered.count():
        offered.click()
    wait_for(lambda: name in source.inner_text(), f"{name} on the line of {key}", 5)


def _connect(page: Page, ha, glass, values: dict[str, str], buttons: dict[str, str], look: bool = True) -> None:
    """Choose in the open Connect sheet what fills each value and button, then press its show button; with `look`,
    after the sheet has answered the last choice, as a person who reads it does."""
    sheet = page.get_by_role("dialog")
    panel = sheet.locator("label", has_text="Panel").locator("select")
    if panel.count():
        panel.select_option(glass.id)
    for key, entity in values.items():
        _pick(sheet, key, entity, _called(ha, entity))
    for verb, control in buttons.items():
        _pick(sheet, verb, control, _called(ha, ".".join(control.split(".")[:2])))
    if look:
        page.wait_for_timeout(2000)  # the sheet asks Home Assistant again after each choice and fits units and scales
    sheet.get_by_role("button", name="Allow and show").click()


VALUES = {"lamp_level": "light.kitchen", "set_temp": "climate.living"}
BUTTONS = {"coffee.toggle": "switch.coffee.toggle", "lamp.dim": "light.kitchen.brightness",
           "entrance.unlock": "lock.door.unlock"}  # fmt: skip


@pytest.fixture(scope="module")
def connected(stack, ha, chrome, glass) -> Iterator[ChromePanel]:  # noqa: F811
    """The made-up lounge screen, imported from its file and connected by hand in the sheet; "Fan boost" left alone."""
    ha.call("light.turn_on", entity_id="light.kitchen", brightness=128)
    ha.call("climate.set_temperature", entity_id="climate.living", temperature=20)
    ha.call("switch.turn_off", entity_id="switch.coffee")
    ha.call("lock.lock", entity_id="lock.door")
    page = _home(chrome, stack)
    try:
        page.get_by_role("button", name="Import from file").click()
        page.locator("#df-imp-file").set_input_files(str(SCREEN))
        page.get_by_role("button", name="Import", exact=True).click()
        page.get_by_role("dialog").locator("[data-row]").first.wait_for()
        _connect(page, ha, glass, VALUES, BUTTONS)
        wait_for(lambda: glass.doc.get("id") == "lounge", "the lounge screen on the panel", 30)
        wait_for(lambda: glass.state.get("lamp_level") is not None, "its values")
    finally:
        page.context.close()
    yield glass


def test_s00_the_panels_page_names_the_installed_version(stack, ha, chrome, glass):  # noqa: F811
    # @req HA-98
    release = os.environ.get("USABILITY_RELEASE")
    want = release.removeprefix("v") if release else json.loads(MANIFEST.read_text())["version"]
    page = _home(chrome, stack, "/lumilang/panels")
    try:
        foot = page.get_by_text(re.compile(r"LumiLang \d+\.\d+\.\d+")).first.inner_text()
        assert f"LumiLang {want}" in foot
        if release:  # loaded from the release's zip, not from this checkout
            assert f"· {release} @" in foot
    finally:
        page.context.close()


def test_s01_displays_lists_the_added_panel_and_what_it_shows(stack, ha, chrome, connected):  # noqa: F811
    page = _home(chrome, stack)
    try:
        row = page.locator(".prow2", has_text=_name(ha, connected))
        row.get_by_text("Online").wait_for()
        assert "lounge" in row.inner_text().lower()
    finally:
        page.context.close()


def test_s02_s03_an_imported_file_shows_my_devices_numbers(connected):
    """Imported from its file (S2): a lamp at 128 of 255 reads 50 %, the thermostat its target temperature (S3)."""
    assert connected.state["lamp_level"] == 50
    assert float(connected.state["set_temp"]) == 20.0


def test_s04_the_button_lists_hold_every_device_that_can_run_them(stack, ha, chrome, connected):  # noqa: F811
    page = _home(chrome, stack)
    try:
        page.get_by_role("button", name="Connect a design").click()
        sheet = page.get_by_role("dialog")
        sheet.locator("textarea").fill(SCREEN.read_text())
        line = _open(sheet, "coffee.toggle")
        search = line.get_by_role("searchbox")
        states = ha.rest("GET", "/api/states")
        for domain in ("light", "switch"):
            for entity in (s["entity_id"] for s in states if s["entity_id"].startswith(f"{domain}.")):
                if _state_ok(states, entity):  # by typing its name, as every one that is not a likely match
                    search.fill(_called(ha, entity))
                    line.locator(f'[data-choice="{entity}.toggle"]').wait_for(timeout=5_000)
    finally:
        page.context.close()


def _state_ok(states: list[dict], entity: str) -> bool:
    return next(s["state"] for s in states if s["entity_id"] == entity) not in ("unavailable", "unknown")


def test_s04_a_tap_acts_on_exactly_the_chosen_device(ha, connected):
    before = {e: _toggle(ha, e) for e in ("light.kitchen", "lock.door")}
    ha.call("switch.turn_off", entity_id="switch.coffee")
    connected.command("tap coffee")
    wait_for(lambda: _toggle(ha, "switch.coffee") == "on", "the coffee switch on")
    assert {e: _toggle(ha, e) for e in before} == before


def test_s05_what_is_not_connected_is_dimmed_and_says_so(ha, connected):
    nodes = {n.get("id"): n for n in connected.doc["root"]["children"]}
    plain = {k: v for k, v in nodes["coffee"].items() if k not in ("id", "text", "on")}
    dim = {k: v for k, v in nodes["spare"].items() if k not in ("id", "text", "on")}
    assert dim != plain, "the unconnected button looks like a connected one"
    before = _toggle(ha, "switch.coffee")
    connected.command("tap spare")
    try:
        wait_for(lambda: "Not allowed yet" in json.dumps(connected.doc), "the panel saying so", 10)
        assert _toggle(ha, "switch.coffee") == before
        connected.command("tap no")
        wait_for(lambda: connected.doc.get("id") == "lounge", "the screen back", 30)
    finally:
        wait_for(lambda: connected.doc.get("id") == "lounge", "the screen back", 30)


def test_s06_a_change_in_home_assistant_is_on_the_panel_within_2_s(ha, connected):
    ha.call("light.turn_on", entity_id="light.kitchen", brightness=64)
    wait_for(lambda: connected.state.get("lamp_level") == 25, "25 % on the panel", 2)


def test_s15_unlocking_asks_on_the_panel_first(ha, connected):
    ha.call("lock.lock", entity_id="lock.door")
    wait_for(lambda: _toggle(ha, "lock.door") == "locked", "locked")
    connected.command("tap unlock")
    wait_for(lambda: connected.doc.get("id") == "ha.ask", "the question on the panel", 10)
    assert _toggle(ha, "lock.door") == "locked"
    time.sleep(1.5)  # a new question takes no yes for 0.8 s, so a double tap answers nothing
    connected.command("tap yes")
    wait_for(lambda: _toggle(ha, "lock.door") == "unlocked", "unlocked after the yes")
    wait_for(lambda: connected.doc.get("id") == "lounge", "the screen back", 30)


def test_s16_an_unavailable_device_is_named_as_such_on_the_panel(ha, connected):
    try:
        ha.rest(
            "POST", "/api/states/light.kitchen", {"state": "unavailable", "attributes": {"friendly_name": "Kitchen"}}
        )
        wait_for(lambda: "Kitchen: Unavailable" in json.dumps(connected.doc), "the panel naming it", 15)
    finally:
        ha.call("light.turn_on", entity_id="light.kitchen", brightness=128)
    wait_for(lambda: "Unavailable" not in json.dumps(connected.doc), "the words gone once it is back", 15)


def test_s07_connecting_again_moves_a_button_to_the_new_device(stack, ha, chrome, connected):  # noqa: F811
    ha.call("input_boolean.turn_off", entity_id="input_boolean.hall")
    ha.call("switch.turn_off", entity_id="switch.coffee")
    page = _home(chrome, stack)
    try:
        page.locator(".prow2", has_text=_name(ha, connected)).get_by_role("button", name="Change design").click()
        page.get_by_role("button", name="Connect lounge").click()
        page.get_by_role("dialog").locator("[data-row]").first.wait_for()
        _connect(page, ha, connected, {}, {"coffee.toggle": "input_boolean.hall.toggle"})
    finally:
        page.context.close()

    def moved() -> bool:
        connected.command("tap coffee")
        time.sleep(1)
        return _toggle(ha, "input_boolean.hall") == "on"

    wait_for(moved, "the new device acting", 20)
    assert _toggle(ha, "switch.coffee") == "off"


def test_s03_a_press_right_after_choosing_still_fits_the_value(stack, ha, chrome, connected):  # noqa: F811
    ha.call("light.turn_on", entity_id="light.kitchen", brightness=128)
    page = _home(chrome, stack)
    try:
        page.get_by_role("button", name="Connect a design").click()
        sheet = page.get_by_role("dialog")
        sheet.locator("textarea").fill(SCREEN.read_text())
        sheet.locator("[data-row]").first.wait_for()
        sheet.locator("input[maxlength='80']").fill("hasty")
        _connect(page, ha, connected, VALUES, BUTTONS, look=False)
        wait_for(lambda: connected.state.get("lamp_level") is not None, "the screen's values")
        page.wait_for_timeout(2000)
        assert connected.state["lamp_level"] == 50
    finally:
        page.context.close()


# The tile editor: a display made through the API, then worked on by hand.


@pytest.fixture
def design(ha) -> Iterator[Any]:
    """Makes displays for one test and deletes them after it."""
    made: list[str] = []

    def make(name: str, *pages: list[dict], **spec: Any) -> str:
        spec_pages = [{"title": f"Page {n + 1}", "tiles": list(tiles)} for n, tiles in enumerate(pages)]
        made.append(ha.ws(type="lumilang/designs/create", name=name, board="dlc35010r", pages=spec_pages, **spec)["id"])
        return made[-1]

    yield make
    for design_id in made:
        ha.ws(type="lumilang/designs/delete", design_id=design_id)


def _editor(browser: Browser, stack, design_id: str) -> Page:
    page = _home(browser, stack, f"/lumilang/design/{design_id}")
    page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
    return page


def _tile(page: Page, index: int):
    return page.locator(f".glass .tile.hit[data-index='{index}']").first


def test_s09_s12_the_clock_can_be_removed_and_offers_only_its_own_settings(stack, ha, chrome, design):  # noqa: F811
    page = _editor(chrome, stack, design("Usability clock", [{"tile": "clock"}, {"entity": "light.kitchen"}]))
    try:
        _tile(page, 0).click()
        page.get_by_role("button", name="Remove tile").wait_for()
        assert page.get_by_role("button", name="Change", exact=True).count() == 0
        for picker in ("#df-tap option", "#df-hold option"):
            assert not [o for o in page.locator(picker).all_text_contents() if o in ("Toggle", "More info")]
        page.get_by_role("button", name="Remove tile").click()
        page.get_by_role("button", name="Hide the time").click()
        assert page.locator("#df-d-header").input_value() == "none"
    finally:
        page.context.close()


def test_s08_a_device_is_added_to_a_display(stack, ha, chrome, design):  # noqa: F811
    page = _editor(chrome, stack, design("Usability add", [{"entity": "light.kitchen"}]))
    try:
        page.locator("input[type=search] >> visible=true").first.fill("Coffee")
        page.locator('[role=listitem][aria-label^="Coffee,"] >> visible=true').first.click()
        _tile(page, 1).wait_for()
    finally:
        page.context.close()


def test_s13_try_it_asks_once_and_then_switches_the_lamp(stack, ha, chrome, design):  # noqa: F811
    ha.call("light.turn_off", entity_id="light.kitchen")
    page = _editor(chrome, stack, design("Usability try", [{"entity": "light.kitchen"}]))
    try:
        box = _tile(page, 0).bounding_box()
        page.get_by_role("button", name="Try it").click()
        page.wait_for_timeout(1500)
        at = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        tap(page, *at)
        page.get_by_role("dialog").wait_for()
        page.wait_for_timeout(1000)  # the rest of a double tap is no answer
        assert ha.state("light.kitchen")["state"] == "off"
        page.get_by_role("button", name="Yes, control devices").click()
        page.get_by_role("dialog").wait_for(state="hidden")
        page.wait_for_timeout(500)
        assert ha.state("light.kitchen")["state"] == "off", "the tap that asked is not carried out"
        tap(page, *at)
        wait_for(lambda: ha.state("light.kitchen")["state"] == "on", "the lamp the second tap switches", 10)
        page.get_by_role("button", name="Look only").click()
        page.wait_for_timeout(300)
        tap(page, *at)
        page.get_by_text("This tap would").first.wait_for()
        assert ha.state("light.kitchen")["state"] == "on"
    finally:
        page.context.close()


def test_s11_a_second_page_is_reached_by_swiping_the_panel(ha, glass, design):
    # @req HA-60
    # No header: its clock would change the picture by itself.
    two = design("Usability pages", [{"entity": "light.kitchen"}], [{"entity": "switch.coffee"}], header="none")
    ha.ws(type="lumilang/designs/assign", design_id=two, panel_ids=[glass.id])
    wait_for(lambda: glass.doc.get("id") not in (None, "lounge", "ha.ask"), "the two pages on the panel", 30)
    page = glass.page
    canvas = glass.screen.locator("canvas")
    page.wait_for_timeout(2000)
    first = canvas.evaluate("c => c.toDataURL()")
    box = canvas.bounding_box()
    y = box["y"] + box["height"] * 0.8
    cdp = page.context.new_cdp_session(page)
    xs = [box["x"] + box["width"] * (0.9 - 0.08 * i) for i in range(11)]
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": xs[0], "y": y}]})
    for x in xs[1:]:
        time.sleep(0.02)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": y}]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    cdp.detach()
    page.wait_for_timeout(2000)
    assert canvas.evaluate("c => c.toDataURL()") != first, "the panel still shows page 1"


def test_s18_quick_picks_leave_the_panel_on_the_last_one(stack, ha, chrome, glass, design):  # noqa: F811
    # @req HA-121
    names = ["Usability one", "Usability two"]
    for name, entity in zip(names, ("light.kitchen", "switch.coffee"), strict=True):
        design(name, [{"entity": entity, "name": f"{name} tile"}])
    page = _home(chrome, stack)
    try:
        cdp = page.context.new_cdp_session(page)
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": 4})
        row = page.locator(".prow2", has_text=_name(ha, glass))
        for name in [*names, *names, names[1], names[0]]:
            row.get_by_role("button", name="Change design").click()
            page.get_by_role("option", name=name).click()
            page.get_by_role("dialog").wait_for(state="hidden")
        wait_for(lambda: f"{names[0]} tile" in json.dumps(glass.doc), "the last pick on the panel", 20)
        time.sleep(3)
        assert f"{names[0]} tile" in json.dumps(glass.doc)
    finally:
        page.context.close()


def test_s17_connect_works_by_touch_at_phone_width(stack, ha, chrome, glass):  # noqa: F811
    """S2 to S4 on a 390 px touch screen. No on-screen keyboard: headless Chrome has none."""
    # @req HA-151
    tokens = {"access_token": stack.token, "token_type": "Bearer", "expires_in": 1800, "refresh_token": "",
              "expires": 4102444800000, "hassUrl": stack.url, "clientId": stack.url + "/"}  # fmt: skip
    context = chrome.new_context(viewport=PHONE, has_touch=True, is_mobile=True)
    context.add_init_script(f"localStorage.setItem('hassTokens', {json.dumps(json.dumps(tokens))})")
    page = context.new_page()
    page.set_default_timeout(20_000)
    try:
        page.goto(stack.url + "/lumilang")
        page.get_by_role("button", name="Connect a design").tap()
        sheet = page.get_by_role("dialog")
        sheet.locator("textarea").fill(SCREEN.read_text().replace('"lounge"', '"phone"'))
        line = sheet.locator('[data-row="coffee.toggle"]')
        line.locator(".crow-head").tap()
        search = line.get_by_role("searchbox")
        search.tap()
        search.press_sequentially("coffee", delay=50)
        assert search.input_value() == "coffee" and search.is_visible(), "the filter box went while typing"
        show = sheet.get_by_role("button", name="Show", exact=False).last.bounding_box()
        assert show["x"] >= 0 and show["x"] + show["width"] <= PHONE["width"], "the show button is off the screen"
        _connect(page, ha, glass, VALUES, BUTTONS)
        wait_for(lambda: glass.doc.get("id") == "phone", "the screen on the panel", 30)
    finally:
        context.close()


# What the walk through the editor and the Panels page found (tests/usability/RUNS.md, run 1).


def test_e01_the_old_panels_address_shows_the_added_panels_under_panels(stack, ha, chrome, glass):  # noqa: F811
    # @req HA-134 HA-162
    page = _home(chrome, stack, "/lumilang/panels")
    try:
        page.wait_for_url(re.compile(r"/lumilang/?$"))
        page.locator(".prow2", has_text=_name(ha, glass)).wait_for()
        assert page.locator(".empty-p").count() == 0, "an empty waiting section"
        assert "panels" in [h.strip().lower() for h in page.locator("h2.sect").all_inner_texts()]
    finally:
        page.context.close()


def test_e02_showing_on_a_closed_browser_panel_says_it_is_not_open(stack, ha, chrome, design):  # noqa: F811
    entry_id, panel_id = add_virtual(ha)
    page = None
    try:
        design("Usability closed", [{"entity": "light.kitchen"}])
        name = wait_for(
            lambda: next(
                (p["name"] for p in ha.ws(type="lumilang/panels/list")["panels"] if p["panel_id"] == panel_id), 0
            ),
            "the closed panel listed",
        )
        page = _home(chrome, stack)
        page.locator(".prow2", has_text=name).last.get_by_role("button", name="Change design").click()
        page.get_by_role("option", name="Usability closed").click()
        page.wait_for_timeout(2000)
        assert page.get_by_text("not open", exact=False).count() > 0
        assert page.get_by_role("link", name="Open it").get_attribute("href") == f"?panel={panel_id}"
    finally:
        if page:
            page.context.close()
        ha.rest("DELETE", f"/api/config/config_entries/entry/{entry_id}")


def test_e03_the_offer_to_restore_unsaved_changes_says_what_differs(stack, ha, chrome, design):  # noqa: F811
    design_id = design("Usability draft", [{"entity": "light.kitchen"}, {"entity": "switch.coffee"}])
    page = _editor(chrome, stack, design_id)
    try:
        _tile(page, 1).click()
        page.get_by_role("button", name="Remove tile").click()
        page.wait_for_timeout(2000)
        page.reload()
        offer = page.get_by_role("status").filter(has_text="unsaved changes")
        offer.wait_for(timeout=60_000)
        assert "tile" in offer.inner_text().lower()
    finally:
        page.context.close()


def test_e04_a_layout_without_sizes_gives_the_reason_once(stack, ha, chrome, design):  # noqa: F811
    page = _editor(chrome, stack, design("Usability focus", [{"entity": "light.kitchen"}], layout="focus"))
    try:
        _tile(page, 0).click()
        page.locator(".sizes").wait_for()
        assert page.locator(".sizes button.off").count() > 0
        assert page.locator(".sizes .why").count() == 0
    finally:
        page.context.close()


def test_e08_a_connected_screen_file_is_listed_under_displays(stack, ha, chrome, connected):  # noqa: F811
    page = _home(chrome, stack)
    try:
        page.get_by_role("button", name="Open lounge", exact=False).or_(
            page.locator(".dcard", has_text="lounge")
        ).first.wait_for()
    finally:
        page.context.close()


def test_e09_change_design_says_what_each_choice_holds(stack, ha, chrome, glass, design):  # noqa: F811
    design("Usability holds", [{"entity": "switch.coffee"}])
    page = _home(chrome, stack)
    try:
        page.locator(".prow2", has_text=_name(ha, glass)).get_by_role("button", name="Change design").click()
        choice = page.get_by_role("option", name="Usability holds")
        choice.wait_for()
        assert "Coffee" in choice.inner_text()
    finally:
        page.context.close()


# Editing a screen that was imported (HA-150).

HALLWAY = ROOT / "tests" / "usability" / "hallway.lumi.json"


def _shot(page: Page, name: str) -> None:
    """A picture of what the person sees, where USABILITY_SHOTS names a folder."""
    if folder := os.environ.get("USABILITY_SHOTS"):
        page.screenshot(path=f"{folder}/{name}.png")


@pytest.fixture(scope="module")
def hallway(stack, ha, chrome, glass) -> Iterator[ChromePanel]:  # noqa: F811
    """A screen with a clock and one button, imported from its file and connected in the sheet."""
    page = _home(chrome, stack)
    try:
        page.get_by_role("button", name="Import from file").click()
        page.locator("#df-imp-file").set_input_files(str(HALLWAY))
        page.get_by_role("button", name="Import", exact=True).click()
        page.get_by_role("dialog").locator("[data-row]").first.wait_for()
        _connect(page, ha, glass, {}, {"coffee.toggle": "switch.coffee.toggle"})
        wait_for(lambda: glass.doc.get("id") == "hallway", "the hallway screen on the panel", 30)
    finally:
        page.context.close()
    yield glass


def _edit(page: Page, ha, glass):
    """From the panel's row on the Designs page into the screen's editor."""
    row = page.locator(".prow2", has_text=_name(ha, glass))
    row.get_by_role("button", name="Edit", exact=True).click()
    sheet = page.get_by_role("dialog")
    sheet.locator("[data-parts]").wait_for()
    return sheet


def _ids(glass) -> list[str]:
    return [n.get("id") for n in glass.doc["root"]["children"]]


def test_s08i_a_device_is_added_to_an_imported_screen(stack, ha, chrome, hallway):  # noqa: F811
    ha.call("input_boolean.turn_off", entity_id="input_boolean.hall")
    page = _home(chrome, stack)
    try:
        sheet = _edit(page, ha, hallway)
        sheet.locator("input[type=search]").fill("input_boolean.hall")
        sheet.locator("[data-devices] button", has_text="input_boolean.hall").click()
        sheet.get_by_role("textbox", name="{hall}").wait_for()
        page.wait_for_timeout(2000)  # the preview is drawn
        _shot(page, "s08i-added")
        assert "hall" not in _ids(hallway), "nothing reaches the panel before Save"
        sheet.get_by_role("button", name="Allow 1 button and save").click()
        wait_for(lambda: "hall" in _ids(hallway), "the new button on the panel", 30)
        wait_for(lambda: hallway.state.get("hall") == "off", "its state")
        assert _ids(hallway)[:3] == ["time", "greeting", "coffee"]
        page.wait_for_timeout(1000)
        hallway.command("tap hall")
        wait_for(lambda: _toggle(ha, "input_boolean.hall") == "on", "the input boolean on")
        wait_for(lambda: hallway.state.get("hall") == "on", "the new state on the panel")
        _shot(hallway.page, "s08i-panel")
    finally:
        page.context.close()


def test_s09i_the_clock_is_removed_from_an_imported_screen_and_can_be_put_back(stack, ha, chrome, hallway):  # noqa: F811
    page = _home(chrome, stack)
    try:
        sheet = _edit(page, ha, hallway)
        _shot(page, "s09i-before")
        sheet.get_by_role("button", name="Remove Clock").click()
        sheet.get_by_role("button", name="Remove Clock").wait_for(state="detached")
        sheet.get_by_role("button", name="Undo").click()
        sheet.get_by_role("button", name="Remove Clock").click()
        sheet.get_by_role("button", name="Remove Clock").wait_for(state="detached")
        page.wait_for_timeout(2000)
        _shot(page, "s09i-removed")
        sheet.get_by_role("button", name="Save", exact=True).click()
        wait_for(lambda: "time" not in _ids(hallway), "no clock on the panel", 30)
        assert "{g.time" not in json.dumps(hallway.doc)  # nothing shows the time any more
        assert "coffee" in _ids(hallway)
        _shot(hallway.page, "s09i-panel")
        sheet.locator("[data-versions] li").first.get_by_role("button", name="Restore").click()
        wait_for(lambda: "time" in _ids(hallway), "the clock put back", 30)
        _shot(page, "s09i-restored")
        sheet.get_by_role("tab", name="Code").click()
        page.wait_for_timeout(1500)
        _shot(page, "code-tab")
    finally:
        page.context.close()


def test_e13_the_device_page_and_displays_lead_to_each_other(stack, ha, chrome, glass):  # noqa: F811
    """HA-153: "Visit" on the panel's device page opens its page in Designs, and the page leads back."""
    device = next(p["device_id"] for p in ha.ws(type="lumilang/panels/list")["panels"] if p["panel_id"] == glass.id)
    page = _home(chrome, stack, f"/config/devices/device/{device}")
    try:
        page.get_by_role("link", name="Visit").click()
        page.wait_for_url(f"**/lumilang/panels/{glass.id}")
        page.get_by_role("heading", name=_name(ha, glass)).wait_for()
        _shot(page, "e13-page")
        page.get_by_role("link", name="Device settings").click()
        page.wait_for_url(f"**/config/devices/device/{device}")
    finally:
        page.context.close()


def test_e15_what_every_panel_shares_is_set_in_displays(stack, ha, chrome, glass):  # noqa: F811
    """HA-157: a setting for every panel is changed in Designs → Settings, and stays."""
    page = _home(chrome, stack)
    try:
        page.get_by_role("button", name="Settings", exact=True).last.click()
        store = page.get_by_role("region", name="Read a store")
        store.get_by_role("textbox").fill("http://127.0.0.1:9")
        store.get_by_role("button", name="Save").click()
        page.get_by_text("Saved", exact=True).wait_for()
        _shot(page, "e15-settings")
        assert ha.ws(type="lumilang/settings/get")["store_url"] == "http://127.0.0.1:9"
    finally:
        ha.ws(type="lumilang/settings/set", store_url="")
        page.context.close()


def test_e16_a_panels_page_holds_its_settings(stack, ha, chrome, glass):  # noqa: F811
    """HA-158: its picture, model and look, name and room are on the panel's page, and a change there is HA's own."""

    def device() -> dict:
        ours = next(p for p in ha.ws(type="lumilang/panels/list")["panels"] if p["panel_id"] == glass.id)
        return next(d for d in ha.ws(type="config/device_registry/list") if d["id"] == ours["device_id"])

    area = ha.ws(type="config/area_registry/create", name="Attic")["area_id"]
    before = device()["area_id"]
    page = _home(chrome, stack, f"/lumilang/panels/{glass.id}")
    try:
        page.locator(".live lumilang-card canvas").wait_for()
        page.get_by_role("region", name="Model and look").get_by_label("Panel model").wait_for()
        place = page.get_by_role("region", name="Name and room")
        assert place.get_by_label("Name").input_value() == _name(ha, glass)
        place.get_by_label("Room").select_option(area)
        place.get_by_role("button", name="Save").click()
        page.get_by_text("Saved", exact=True).wait_for()
        _shot(page, "e16-page")
        assert device()["area_id"] == area
    finally:
        ha.ws(type="config/device_registry/update", device_id=device()["id"], area_id=before)
        ha.ws(type="config/area_registry/delete", area_id=area)
        page.context.close()


@pytest.fixture
def rooms(ha, glass) -> Iterator[tuple[str, str]]:
    """Two rooms: one for a display's new devices, and one the panel stands in."""
    ids = [
        ha.ws(type="config/area_registry/create", name=name)["area_id"] for name in ("Usability den", "Usability attic")
    ]
    device = next(p["device_id"] for p in ha.ws(type="lumilang/panels/list")["panels"] if p["panel_id"] == glass.id)
    before = next(d["area_id"] for d in ha.ws(type="config/device_registry/list") if d["id"] == device)
    ha.ws(type="config/device_registry/update", device_id=device, area_id=ids[1])
    yield ids[0], ids[1]
    ha.ws(type="config/device_registry/update", device_id=device, area_id=before)
    for area_id in ids:
        ha.ws(type="config/area_registry/delete", area_id=area_id)


def test_e05_the_displays_room_and_the_panels_room_are_told_apart(stack, ha, chrome, glass, design, rooms):  # noqa: F811
    page = _editor(chrome, stack, design("Usability rooms", [{"entity": "light.kitchen"}], area_id=rooms[0]))
    try:
        assert page.get_by_label("Room for new devices").input_value() == rooms[0]
    finally:
        page.context.close()
    page = _home(chrome, stack)
    try:
        row = page.locator(".prow2", has_text=_name(ha, glass))
        row.get_by_role("button", name="Change design").click()
        choice = page.get_by_role("option", name="The devices of Usability attic")
        choice.wait_for()
        assert "Usability den" not in choice.inner_text()
        choice.click()
        row.get_by_text("Shows the devices of Usability attic").wait_for()
    finally:
        page.context.close()


def test_e12_a_new_display_offers_my_browser_panel(stack, ha, chrome, glass):  # noqa: F811
    """HA-154: a browser panel already added is one of "Your panels" in Add a display."""
    page = _home(chrome, stack)
    try:
        page.get_by_role("button", name="Add a design").click()
        own = page.get_by_role("radiogroup", name="Your panels")
        own.get_by_role("radio", name=_name(ha, glass)).wait_for()
        _shot(page, "e12-picker")
    finally:
        page.context.close()


def test_e14_a_browser_panel_keeps_its_size_in_a_smaller_window(stack, ha, chrome):  # noqa: F811
    """HA-155: asked on first open, this device's full screen first; then a smaller window scales it, and Home
    Assistant goes on compiling for that size."""
    entry_id, panel_id = add_virtual(ha)
    page = None

    def glass_of() -> tuple[int, int]:
        d = next(p for p in ha.ws(type="lumilang/panels/list")["panels"] if p["panel_id"] == panel_id)["display"]
        return d["w"], d["h"]

    try:
        page = _home(chrome, stack, f"/lumilang?panel={panel_id}", {"width": 1280, "height": 800})
        sheet = page.get_by_role("dialog", name="How big is this panel’s screen?")
        assert sheet.get_by_role("radio").first.is_checked()
        _shot(page, "e14-sheet")
        sheet.get_by_role("button", name="Use").click()
        wait_for(lambda: glass_of() == (1280, 800), "the full screen stored")
        canvas = page.locator("lumilang-panel canvas")
        canvas.wait_for()
        page.set_viewport_size({"width": 800, "height": 700})
        page.get_by_text("Shown at 63 %").wait_for()
        box = canvas.bounding_box()
        assert (round(box["width"]), round(box["height"])) == (800, 500)
        assert canvas.evaluate("c => [c.width, c.height]") == [1280, 800]
        assert glass_of() == (1280, 800)
        _shot(page, "e14-scaled")
        page.reload()
        page.locator("lumilang-panel canvas").wait_for()
        assert not sheet.is_visible()
    finally:
        if page:
            page.context.close()
        ha.rest("DELETE", f"/api/config/config_entries/entry/{entry_id}")
