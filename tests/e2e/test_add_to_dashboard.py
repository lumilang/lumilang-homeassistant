"""A design goes on a dashboard as a person puts it there (HA-300, HA-305): the Displays page, the design's menu, the
dialog, then the card on the dashboard, looked at and pressed. Everything a person does is a press in the browser; the
API makes the home before it and reads it after."""

from __future__ import annotations

from collections.abc import Iterator
import json
import re
from typing import Any

from playwright.sync_api import Page
import pytest

from .fixtures import wait_for
from .test_usability import PHONE, _home, design, glass  # noqa: F401 - fixtures
from .test_virtual_panel import chrome  # noqa: F401 - a fixture
from .touch import tap

LAMP = "light.kitchen"
BOARD = "e2e-dash"
VIEWS = [
    {
        "title": "Downstairs",
        "cards": [{"type": "markdown", "content": "Bins on Tuesday"}, {"type": "tile", "entity": "switch.coffee"}],
    },
    {
        "title": "Upstairs",
        "path": "up",
        "type": "sections",
        "sections": [{"type": "grid", "cards": [{"type": "tile", "entity": LAMP}]}],
    },
]
FILES = "lumilang/screens"
KEPT = "lamp-by-ai"
DRAWN = {
    "lumilang": 1,
    "id": KEPT,
    "root": {
        "type": "col", "width": "fill", "height": "fill", "padding": "2mm", "gap": "2mm",
        "children": [
            {"type": "label", "text": "Lamp: {lamp}"},
            {"type": "button", "id": "lamp", "text": "Lamp", "height": "9mm", "width": "fill",
             "on": {"tap": f"{LAMP}.toggle"}},
        ],
    },
}  # fmt: skip
# What the engine drew on the page's LumiLang card: each part's place in the window, and what tells an empty picture.
CARD = """async (card) => {
    const tree = await card.drawnTree(30000), view = card._view, c = view.canvas, box = c.getBoundingClientRect();
    const { w, h } = view.glass, k = Math.min(box.width / w, box.height / h);
    const left = box.x + (box.width - w * k) / 2, top = box.y + (box.height - h * k) / 2;
    const px = c.getContext("2d").getImageData(0, 0, c.width, c.height).data, colours = new Set();
    for (let i = 0; i < px.length; i += 4) colours.add((px[i] << 16) | (px[i + 1] << 8) | px[i + 2]);
    const over = (n, x, y, w, h) => n.x < x - 2 || n.y < y - 2 || n.x + n.w > x + w + 2 || n.y + n.h > y + h + 2;
    const around = [], parts = [];
    for (const n of tree) {
        around.length = Math.min(around.length, n.depth);
        const cut = over(n, 0, 0, w, h) || (n.type === "label"
            && around.some((p) => p && over(n, p.x, p.y, p.w, p.h)));
        if (!n.hidden && n.w > 0 && n.h > 0)
            parts.push({ name: n.name, text: n.text, cut,
                at: [left + (n.x + n.w / 2) * k, top + (n.y + n.h / 2) * k] });
        around[n.depth] = n;
    }
    return { parts, colours: colours.size }; }"""


@pytest.fixture
def boards(ha) -> Iterator[None]:
    """A home without a dashboard of its own; those a test makes go with it."""
    listed = lambda: {d["url_path"]: d["id"] for d in ha.ws(type="lovelace/dashboards/list")}  # noqa: E731
    before = listed()
    yield
    for url in listed().keys() - before.keys():
        ha.ws(type="lovelace/dashboards/delete", dashboard_id=listed()[url])


@pytest.fixture
def family(ha, boards) -> str:
    """A dashboard the person made, with two views of cards of its own."""
    ha.ws(type="lovelace/dashboards/create", url_path=BOARD, title="Family", mode="storage", show_in_sidebar=True)
    ha.ws(type="lovelace/config/save", url_path=BOARD, config={"views": VIEWS})
    return BOARD


@pytest.fixture
def kept(stack, ha, glass) -> Iterator[str]:  # noqa: F811 - `glass`: a panel is what loads the integration
    """A design a person kept from their own AI, as claim.py `apply` writes it: they agreed to the button of
    this very lamp."""
    lamp = next(e for e in ha.ws(type="config/entity_registry/list") if e["entity_id"] == LAMP)
    agreed = {"entity_id": LAMP, "registry": lamp["id"]}
    claim = {"source": "entry", "at": "2026-01-01T00:00:00+00:00", "actions": "design", "board": "dlc35010r"}
    claim |= {"controls": {f"{LAMP}.toggle": agreed}, "runs": {}}
    files = lambda: [s["file"] for s in ha.ws(type="lumilang/screens/list")["screens"]]  # noqa: E731
    try:
        stack.put(f"{FILES}/{KEPT}.lumi.yaml", json.dumps({"claim": claim, "bindings": {"lamp": LAMP}}))
        stack.put(f"{FILES}/{KEPT}.lumi.json", json.dumps(DRAWN))
        wait_for(lambda: f"{KEPT}.lumi.json" in files(), "the design in the list")
        yield KEPT
    finally:
        stack.remove(f"{FILES}/{KEPT}.lumi.json")
        stack.remove(f"{FILES}/{KEPT}.lumi.yaml")


def _config(ha, url: str) -> dict[str, Any]:
    return ha.ws(type="lovelace/config", url_path=url, force=True)


def _add(page: Page, name: str, where: str) -> list[str]:
    """From the design's menu to the open dashboard, by its buttons only; the places the dialog offered."""
    page.get_by_role("button", name=f"More actions for {name}").click(timeout=60_000)
    page.get_by_role("menuitem", name="Add to a dashboard…").click()
    dialog = page.get_by_role("dialog")
    places = dialog.get_by_label("Dashboard")
    offered = places.locator("option").all_inner_texts()
    places.select_option(label=where)
    dialog.get_by_role("button", name="Add", exact=True).click()
    dialog.get_by_text("It is on the dashboard").wait_for()
    dialog.get_by_role("link", name="Open dashboard").click()
    return offered


def _drawn(page: Page, *texts: str) -> dict[str, list[float]]:
    """The one LumiLang card on the page: a picture with these texts on it and nothing cut off. Where its named parts
    are."""
    card = page.locator("lumilang-card")
    card.wait_for()
    seen = card.evaluate(CARD)
    said = {p["text"] for p in seen["parts"]}
    assert said >= set(texts), said
    assert not [p for p in seen["parts"] if p["cut"]]
    assert seen["colours"] > 5, "an empty picture"
    return {p["name"]: p["at"] for p in seen["parts"] if p["name"]}


def _switches(page: Page, ha, part: str, *texts: str, on: str = "On") -> None:
    """A finger on the lamp's `part` of the card turns the lamp in Home Assistant on; after a reload the card is still
    there, and says so."""
    page.wait_for_timeout(300)
    tap(page, *_drawn(page, *texts)[part])
    wait_for(lambda: ha.state(LAMP)["state"] == "on", "the lamp the card switches", 10)
    page.reload()
    _drawn(page, on)


@pytest.fixture(autouse=True)
def lamp_off(ha) -> Iterator[None]:
    ha.call("light.turn_off", entity_id=LAMP)
    ha.call("switch.turn_off", entity_id="switch.coffee")
    yield
    ha.call("light.turn_off", entity_id=LAMP)


def test_a_design_goes_on_the_dashboard_a_person_picks(stack, ha, chrome, glass, design, family):  # noqa: F811
    """@req HA-300"""
    made = design("Lamps", [{"entity": LAMP}, {"entity": "switch.coffee"}])
    page = _home(chrome, stack)
    try:
        assert _add(page, "Lamps", "Family – Upstairs") == ["Family – Downstairs", "Family – Upstairs", "New dashboard"]
        page.wait_for_url(f"**/{family}/up")
        _switches(page, ha, "t0.switch", "Kitchen", "Coffee", "Off")
        card = {"type": "custom:lumilang-card", "screen": made}
        want = json.loads(json.dumps(VIEWS))
        want[1]["sections"][0]["cards"].append(card)
        assert _config(ha, family) == {"views": want}  # the cards that were there are as they were
        page.goto(f"{stack.url}/{family}/0")
        page.get_by_text("Bins on Tuesday").wait_for()
        assert page.locator("lumilang-card").count() == 0
    finally:
        page.context.close()


def test_a_design_kept_from_an_ai_goes_on_a_dashboard_on_a_phone(stack, ha, chrome, kept, family):  # noqa: F811
    """@req HA-305"""
    page = _home(chrome, stack, view=PHONE)
    try:
        _add(page, kept, "Family – Downstairs")
        page.wait_for_url(f"**/{family}/0")
        _switches(page, ha, "lamp", "Lamp: off", "Lamp", on="Lamp: on")
        page.get_by_text("Bins on Tuesday").wait_for()
        first, second = _config(ha, family)["views"]
        assert second == VIEWS[1] and first["cards"][:-1] == VIEWS[0]["cards"]
        assert first["cards"][-1]["file"] == f"{kept}.lumi.json"
    finally:
        page.context.close()


def test_a_home_without_a_dashboard_gets_one_in_the_sidebar(stack, ha, chrome, glass, design, boards):  # noqa: F811
    """@req HA-300"""
    design("Evening", [{"entity": LAMP}])
    page = _home(chrome, stack)
    try:
        assert _add(page, "Evening", "New dashboard") == ["New dashboard"]
        page.wait_for_url(re.compile(r"/dashboard-lumilang(-\d+)?/0$"))
        _switches(page, ha, "t0.switch", "Kitchen", "Off")
        page.goto(f"{stack.url}/lumilang")
        entry = page.locator("ha-sidebar").get_by_text("Evening", exact=True)
        entry.wait_for()
        page.locator("#ha-launch-screen").wait_for(state="detached")
        entry.click(force=True)  # the row around the words takes the press
        page.wait_for_url("**/dashboard-lumilang*/**")
        _drawn(page, "Kitchen", "On")
    finally:
        page.context.close()
