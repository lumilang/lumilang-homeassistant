"""A screen of two pages lives on the panel whole: turning a page sends no document, HA only notes it."""

from __future__ import annotations

import json
from pathlib import Path
import random
import time

import pytest

from .fixtures import Panel, keep, wait_for

# Two pages of two and four tiles, as the 3.5" test panel's design has.
SPEC = {
    "title": "Pages",
    "pages": [
        {"title": "Here", "tiles": ["light.kitchen", "switch.coffee"]},
        {"title": "There", "tiles": ["input_boolean.hall", "fan.ceiling", "cover.blind", "sensor.porch_temperature"]},
    ],
}


def _page(ha, panel) -> int:
    return ha.rest("GET", f"/api/diagnostics/config_entry/{panel.entry_id}")["data"]["panel"]["screen"]["page"]


def _since(panel, t0: float) -> list[tuple[float, str, int]]:
    return [h for h in panel.heard if h[0] >= t0]


def _settled(panel, quiet: float = 2.0) -> None:
    """Until HA has sent nothing for `quiet` s: a first show is followed by the panel's theme answer's recompile."""
    wait_for(lambda: time.monotonic() - max((h[0] for h in panel.heard), default=0) > quiet, "HA going quiet")


def _views(panel, mark: int) -> list:
    """The pages drawn since `mark`, a count of the emulator's view lines (its clock is not ours to compare)."""
    return [p for _, p in panel.views()[mark:]]


def _mark(panel) -> int:
    return len(panel.views())


def test_turning_a_page_sends_nothing_back(ha, panel):
    out = ha.call("lumilang.show", True, device_id=panel.device_id, spec=SPEC)
    assert out["service_response"]["reports"][panel.id]["t"] == "built"
    _settled(panel)
    doc = panel.doc
    assert doc["id"] == "ha_pages" and panel.state["page"] == 0
    hall = "t2.on"  # input_boolean.hall, on page 2
    assert hall in panel.state
    numbers: dict[str, object] = {"document_bytes": len(json.dumps(doc, separators=(",", ":")))}

    # The header has no arrows (display-fleet HA-50): a swipe sets the page on the panel, and HA sends nothing back.
    for way, page in (("left", 1), ("right", 0)):
        t0, m = time.monotonic(), _mark(panel)
        panel.command(f"swipe {way}")  # the document's set, and page.show from the key
        wait_for(lambda m=m, page=page: _views(panel, m) == [page], f"the swipe turning to page {page + 1}")
        time.sleep(0.5)
        assert _since(panel, t0) == [] and panel.doc == doc

    # The page service: the same key, no document.
    t0, m = time.monotonic(), _mark(panel)
    ha.call("lumilang.page", device_id=panel.device_id, page=1)
    wait_for(lambda: _views(panel, m) == [1], "the service turning to page 2")
    time.sleep(0.5)
    sent = _since(panel, t0)
    numbers["service"] = {"s": round(sent[0][0] - t0, 3), "dn": sent}
    assert {leaf for _, leaf, _ in sent} <= {"lumilang/patch", "lumilang/state"} and panel.doc == doc

    # A tile on the page not shown is live: its change is patched in while page 1 shows.
    m = _mark(panel)
    ha.call("lumilang.page", device_id=panel.device_id, page=0)
    wait_for(lambda: _views(panel, m) == [0], "page 1")
    before = panel.state[hall]
    ha.call("input_boolean.toggle", entity_id="input_boolean.hall")
    wait_for(lambda: panel.state[hall] != before, "the hall tile on page 2 patched")
    assert panel.doc == doc and _views(panel, m) == [0]
    ha.call("input_boolean.toggle", entity_id="input_boolean.hall")  # as the other tests expect it
    wait_for(lambda: panel.state[hall] == before, "the hall back")
    keep("pages.json", json.dumps(numbers, indent=1))
    print(json.dumps(numbers))


@pytest.fixture(scope="module")
def laggy(stack, ha, tmp_path_factory):
    """A second panel 50-500 ms from the broker each way, order kept: fast page turns over a slow link. It
    turns its pages itself (swipe_set): with no arrows in the header (display-fleet HA-50) a swipe is the turn."""
    p = Panel(
        stack,
        ha,
        tmp_path_factory.mktemp("laggy"),
        "e2e-laggy",
        "Laggy panel",
        ("--latency", "50:500", "--caps", "mdi,swipe_set,tint_state,while"),
    )
    try:
        p.accept_discovery()
        out = ha.call("lumilang.show", True, device_id=p.device_id, spec=SPEC)
        assert out["service_response"]["reports"][p.id]["t"] == "built"
        _settled(p)
        yield p
    finally:
        p.close()
        keep("emulator-laggy.log", Path(p.log.name).read_text())


def _taps(panel, n: int, rng: random.Random) -> None:
    for _ in range(n):
        panel.command("swipe left")  # the page key `set` on the panel, page.show to HA
        time.sleep(rng.uniform(0.05, 0.3))


def _quiet_after(panel, mark: int, taps: int) -> list:
    """The pages drawn since `mark`, once 3 s passed with nothing in flight: every one of them a tap's."""
    time.sleep(3)
    views = _views(panel, mark)
    assert len(views) == taps, views  # one page a tap, none after the last
    return views


def test_rapid_taps_on_a_slow_link_settle_on_the_last_tap(ha, laggy):
    rng = random.Random(1)
    start = laggy.views()[-1][1]
    t0, m = time.monotonic(), _mark(laggy)
    _taps(laggy, 10, rng)
    views = _quiet_after(laggy, m, 10)
    assert views == [(start + k) % 2 for k in range(1, 11)]
    assert _since(laggy, t0) == []  # HA sent the panel nothing for its own taps
    wait_for(lambda: _page(ha, laggy) == views[-1], "HA noting the last tap's page")


def test_slow_taps_then_an_entity_change_keep_the_last_tapped_page(ha, laggy):
    """The reported case: 1-2 taps a second, then stop; a tile on the other page changes. Nothing turns the page."""
    rng = random.Random(3)
    start = laggy.views()[-1][1]
    m = _mark(laggy)
    for _ in range(5):
        laggy.command("swipe left")
        time.sleep(rng.uniform(0.5, 1.0))
    views = _quiet_after(laggy, m, 5)
    assert views[-1] == (start + 5) % 2
    m = _mark(laggy)
    for _ in range(2):
        ha.call("input_boolean.toggle", entity_id="input_boolean.hall")
        time.sleep(1)
    time.sleep(1.5)
    assert _views(laggy, m) == []  # the patches carried the tile, never the page


def test_swipes_and_the_service_between_taps_never_turn_a_page_after_the_last_tap(ha, laggy):
    rng = random.Random(2)
    page = laggy.views()[-1][1]
    for round_ in range(3):
        _taps(laggy, 3, rng)
        page = (page + 3) % 2
        m = _mark(laggy)
        laggy.command("swipe left")
        page = (page + 1) % 2
        wait_for(lambda p=page, k=m: _views(laggy, k) == [p], f"swipe {round_} landing on {page}")
        m = _mark(laggy)
        want = (page + 1) % 2
        ha.call("lumilang.page", device_id=laggy.device_id, page=want)
        page = want
        wait_for(lambda p=page, k=m: _views(laggy, k) == [p], f"the service {round_} landing on {page}")
    m = _mark(laggy)
    _taps(laggy, 5, rng)
    views = _quiet_after(laggy, m, 5)
    assert views[-1] == (page + 5) % 2


@pytest.fixture(scope="module")
def swiper(stack, ha, tmp_path_factory):
    """A panel announcing swipe_set (display-fleet #1447): its swipes turn the page itself."""
    p = Panel(
        stack,
        ha,
        tmp_path_factory.mktemp("swiper"),
        "e2e-swiper",
        "Swiper",
        ("--caps", "mdi,swipe_set,tint_state,while"),
    )
    try:
        p.accept_discovery()
        out = ha.call("lumilang.show", True, device_id=p.device_id, spec=SPEC)
        assert out["service_response"]["reports"][p.id]["t"] == "built"
        _settled(p)
        yield p
    finally:
        p.close()
        keep("emulator-swiper.log", Path(p.log.name).read_text())


def test_a_panel_with_swipe_set_swipes_locally_and_ha_only_notes_it(ha, swiper):
    assert swiper.doc["on"]["swipe"]["left"]["emit"] == "page.show"
    start = swiper.views()[-1][1]
    t0, m = time.monotonic(), _mark(swiper)
    for _ in range(3):
        swiper.command("swipe left")
        time.sleep(0.2)
    swiper.command("swipe right")
    time.sleep(2)
    assert _views(swiper, m) == [(start + 1) % 2, start, (start + 1) % 2, start]
    assert _since(swiper, t0) == []  # a report, never answered
    wait_for(lambda: _page(ha, swiper) == start, "HA noting the swiped page")
