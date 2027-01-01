"""@req HA-301: on a phone every button of a bar is on the screen, on every page, in German and English.

With `BAR_SHOTS=<dir>` the editor at 390 px is kept as a picture."""

from __future__ import annotations

from collections.abc import Iterator
import os

from playwright.sync_api import Page
import pytest

from .fixtures import Panel, wait_for
from .test_usability import design, glass  # noqa: F401 - fixtures
from .test_virtual_panel import chrome, open_page  # noqa: F401 - a fixture

WIDTHS = [320, 360, 375, 390, 393, 412]
LONG = "Panel im Wohnzimmer neben der Terrassentür"
BARS = ".top, .mtabs, .savebar"
# Each button, link and field of a bar: its name and where it starts and ends, in the window's pixels.
MEASURE = """(bars) => bars.flatMap((bar) => [...bar.querySelectorAll("button, a, input, select")]
    .filter((e) => e.getClientRects().length)
    .map((e) => { const r = e.getBoundingClientRect();
        return { name: e.getAttribute("aria-label") || e.innerText, left: r.left, right: r.right }; }))"""

# What of the bars and tabs lies under the note; the glass and the lists may, for the seconds it stays.
UNDER_NOTE = """(note) => { const n = note.getBoundingClientRect();
    return [...note.getRootNode().querySelectorAll("button, a, input, select, textarea")]
        .filter((e) => !note.contains(e) && !e.closest(".glass, .pal, .insp") && e.getClientRects().length)
        .filter((e) => { const r = e.getBoundingClientRect();
            return r.left < n.right - 0.5 && n.left < r.right - 0.5
                && r.top < n.bottom - 0.5 && n.top < r.bottom - 0.5; })
        .map((e) => e.getAttribute("aria-label") || e.innerText || e.placeholder); }"""

# Where what can be pressed in the shown list stands.
ROWS = """() => { const all = (root) => [...root.querySelectorAll("*")].flatMap((e) =>
        [e, ...(e.shadowRoot ? all(e.shadowRoot) : [])]);
    return all(document).filter((e) => e.matches("button, a, input, select, textarea")
            && e.closest(".pal, .insp") && e.getClientRects().length)
        .map((e) => Math.round(e.getBoundingClientRect().top)); }"""


@pytest.fixture(scope="module")
def long_name(ha, glass) -> Iterator[str]:  # noqa: F811
    """The panel under a long name; its id."""
    row = next(p for p in ha.ws(type="lumilang/panels/list")["panels"] if p["panel_id"] == glass.id)
    device = next(
        d
        for d in ha.ws(type="config/device_registry/list")
        if d["name_by_user"] == row["name"] or d["name"] == row["name"]
    )
    was = device["name_by_user"]
    ha.ws(type="config/device_registry/update", device_id=device["id"], name_by_user=LONG)
    yield glass.id
    ha.ws(type="config/device_registry/update", device_id=device["id"], name_by_user=was)


def outside(page: Page, where: str) -> list[str]:
    """What of a bar is not wholly on the screen, at each width."""
    out = []
    for width in WIDTHS:
        page.set_viewport_size({"width": width, "height": 844})
        page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
        items = page.locator(BARS).evaluate_all(MEASURE)
        assert items, f"{where}: no bar found"
        out += [
            f"{where} at {width}: {i['name']!r} {i['left']:.0f} to {i['right']:.0f}"
            for i in items
            if i["left"] < -0.5 or i["right"] > width + 0.5
        ]
    return out


@pytest.mark.parametrize(
    ("language", "more", "ask"), [("de", "Weitere Aktionen", "KI fragen"), ("en", "More actions", "Ask AI")]
)
def test_every_button_of_the_editors_bars_is_on_the_screen(stack, ha, chrome, long_name, design, language, more, ask):  # noqa: F811
    design_id = design("Außenbeleuchtung und Garten", [{"entity": "light.kitchen"}, {"entity": "switch.coffee"}])
    ha.ws(type="lumilang/designs/assign", design_id=design_id, panel_ids=[long_name])
    page = open_page(chrome, stack, f"/lumilang/design/{design_id}", language)
    try:
        page.set_viewport_size({"width": 390, "height": 844})
        tile = page.locator(".glass .tile.hit").first
        tile.wait_for(timeout=60_000)
        found = outside(page, "saved")
        # an unsaved change: undo is on, and the save bar names the panel
        tile.click()
        page.keyboard.press("Delete")
        page.locator(".savebar").wait_for()
        found += outside(page, "changed")
        assert not found, "\n".join(found)
        button = page.locator(".top").get_by_role("button", name=ask, exact=True)
        if shots := os.environ.get("BAR_SHOTS"):
            page.set_viewport_size({"width": 390, "height": 844})
            page.screenshot(path=f"{shots}/bar-{language}.png")
        assert button.get_attribute("title") == ask, "an icon alone says what it does"
        page.locator(".top").get_by_role("button", name=more, exact=True).click()
        assert page.get_by_role("menuitem").count() > 3
    finally:
        page.context.close()


@pytest.mark.parametrize("language", ["de", "en"])
def test_every_button_of_the_other_pages_bars_is_on_the_screen(stack, chrome, long_name, language):  # noqa: F811
    found = []
    for path in ("", "/store", "/settings", "/diagnostics", "/ai", f"/panels/{long_name}"):
        page = open_page(chrome, stack, f"/lumilang{path}", language)
        try:
            wait_for(lambda page=page: page.locator(".top").count(), f"the bar of {path or 'the first page'}", 60)
            found += outside(page, path or "/")
        finally:
            page.context.close()
    assert not found, "\n".join(found)


@pytest.mark.parametrize("language", ["de", "en"])
def test_the_note_after_a_change_covers_no_bar_and_moves_nothing(stack, ha, chrome, long_name, design, language):  # noqa: F811
    lamp = {"entity": "light.kitchen"}
    design_id = design("Garten", [lamp] * 4)
    ha.ws(type="lumilang/designs/assign", design_id=design_id, panel_ids=[long_name])
    page = open_page(chrome, stack, f"/lumilang/design/{design_id}", language)
    found = []
    try:
        page.set_viewport_size({"width": 390, "height": 844})
        tiles = page.locator(".glass .tile.hit")
        tiles.first.wait_for(timeout=60_000)
        for tab in (1, 0, 2):  # the screen, the devices, the tile
            page.locator(".mtabs button").nth(1).click()
            tiles.first.click()
            page.keyboard.press("Delete")
            note = page.locator(".toast")
            note.wait_for()
            page.locator(".mtabs button").nth(tab).evaluate("(b) => b.click()")  # a real click waits for the note to go
            if shots := os.environ.get("BAR_SHOTS"):
                page.screenshot(path=f"{shots}/note-{language}-{tab}.png")
            for width, height in [(w, h) for h in (844, 640) for w in WIDTHS]:
                page.set_viewport_size({"width": width, "height": height})
                page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
                found += [f"tab {tab} at {width}x{height}: {name!r}" for name in note.evaluate(UNDER_NOTE)]
            page.set_viewport_size({"width": 390, "height": 844})
            page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
            with_note = page.evaluate(ROWS)
            assert note.count(), "the note went before the rows were measured"
            note.wait_for(state="detached", timeout=30_000)  # by itself: Undo would change the list too
            assert page.evaluate(ROWS) == with_note, f"tab {tab}: rows move when the note goes"
            assert tab == 1 or with_note
        assert not found, "under the note: " + ", ".join(found)
    finally:
        page.context.close()


@pytest.mark.parametrize("language", ["de", "en"])
def test_the_row_under_the_design_fits_with_a_page_tile_picked(stack, ha, chrome, glass, design, language):  # noqa: F811
    """On a laptop "Go to page 2" joins the row, and cut off the checkbox and the first key.  @req HA-240"""
    tiles = [{"entity": "light.kitchen"}, {"tile": "page", "page": 2}]
    did = design("Two pages", tiles, [{"entity": "light.kitchen"}])
    page = open_page(chrome, stack, f"/lumilang/design/{did}", language)
    try:
        page.set_viewport_size({"width": 1366, "height": 650})
        page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
        page.wait_for_timeout(500)
        page.locator(".glass .tile.hit").nth(1).click()
        page.locator(".under > .btn.out").wait_for()
        cut = []
        for width, height in [(1366, 650), (1280, 720), (1024, 600), (701, 600)]:
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(300)
            row = page.locator(".under").evaluate("""(row) => {
                const box = row.getBoundingClientRect();
                const all = [...row.children].filter((e) => e.getClientRects().length);
                const cut = (e) => { const r = e.getBoundingClientRect();
                    return r.left < box.left - 0.5 || r.right > box.right + 0.5 || e.scrollWidth > e.clientWidth + 1; };
                return { out: all.filter(cut).map((e) => e.innerText), high: box.height }; }""")
            # A panel at hand puts its switch there too: a second line, never a third.
            if row["out"] or (width == 1280 and row["high"] > 100):
                cut.append((width, height, row))
        assert not cut
    finally:
        page.context.close()


@pytest.fixture(params=[1, 2], ids=["one_panel", "two_panels"])
def walls(request, stack, ha, glass, tmp_path) -> Iterator[int]:  # noqa: F811 - `glass` loads the integration
    """Panels on the wall, which the editor offers for a preview; a browser panel is none."""
    made = []
    try:
        for n, name in enumerate(["Panel im Wohnzimmer neben der Tür", "Panel in der Küche"][: request.param]):
            (tmp_path / str(n)).mkdir()
            made.append(Panel(stack, ha, tmp_path / str(n), f"e2e-wall{n}", name))
            made[-1].accept_discovery()
        yield request.param
    finally:
        for panel in made:
            panel.close()
            if panel.entry_id:
                ha.rest("DELETE", f"/api/config/config_entries/entry/{panel.entry_id}")


@pytest.mark.parametrize("language", ["de", "en"])
def test_the_row_under_the_design_fits_with_panels_to_preview_on(stack, chrome, walls, design, language):  # noqa: F811
    """A second line, never a third, which a low window takes from the design; also while the preview runs.  @req HA-240"""
    did = design("Two pages", [{"entity": "light.kitchen"}, {"tile": "page", "page": 2}], [{"entity": "light.kitchen"}])
    page = open_page(chrome, stack, f"/lumilang/design/{did}", language)
    found = []
    try:
        for on in (False, True):
            page.set_viewport_size({"width": 1280, "height": 720})
            page.locator(".glass .tile.hit").first.wait_for(timeout=60_000)
            if on:
                page.locator(".live-preview button").click()
                page.locator(".live-preview button[aria-pressed=true]").wait_for()
            else:
                page.locator(".glass .tile.hit").nth(1).click()
            page.locator(".under > .btn.out").wait_for()
            for width, height in [(1280, 720), (1366, 650), (1440, 760)]:
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(300)
                high = page.locator(".under").bounding_box()["height"]
                if shots := os.environ.get("BAR_SHOTS"):
                    page.screenshot(path=f"{shots}/under-{language}-{walls}-{int(on)}-{width}.png")
                if high > 100:
                    found.append((on, width, height, high))
        assert not found
    finally:
        page.context.close()
