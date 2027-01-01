"""A person updates from 0.4.11, then changes and makes designs (HA-311).

The released version runs first and writes its own storage. At every step each design holds its devices, a dashboard
card draws it, and a panel shows it, takes a tap, and keeps its design; a browser panel keeps its design too."""

from __future__ import annotations

from collections.abc import Iterator
from functools import partial
import json
import os
from typing import Any

import pytest
import websocket

from .fixtures import HA, Panel, Stack, keep, wait_for
from .test_upgrade_old_port import free_ports, update_to_this_checkout

RELEASED = os.environ.get("E2E_RELEASED", "v0.4.11")  # the last release that stores a design as its tiles alone
HALL = {"Hall": ["light.kitchen", "switch.coffee"], "Heat": ["climate.living", "sensor.porch_temperature"]}
OTHER = {"Other": ["light.kitchen", "climate.living"]}


@pytest.fixture
def stack() -> Iterator[Stack]:
    ha_port, mqtt_port = free_ports(2)
    backend = os.environ.get("E2E_BACKEND", "auto")
    made = Stack(os.environ["HA_VERSION"], backend, ha_port=ha_port, mqtt_port=mqtt_port, install=RELEASED).up()
    try:
        yield made
    finally:
        keep(f"upgrade-designs-{made.version}.log", made.log())
        made.down()


def carded(stack: Stack, design_id: str) -> dict[str, Any]:
    """The document a dashboard card draws of a design."""
    conn = websocket.create_connection(stack.url.replace("http", "ws", 1) + "/api/websocket", timeout=30)
    try:
        conn.recv()
        conn.send(json.dumps({"type": "auth", "access_token": stack.token}))
        conn.recv()
        glass = {"w": 498, "h": 375}
        ask = {"id": 1, "type": "lumilang/card/open", "session": "upgrade-designs", "glass": glass, "screen": design_id}
        conn.send(json.dumps({**ask, "caps": ["mdi", "while"]}))
        while True:
            said = json.loads(conn.recv())
            assert said.get("success", True), said
            event = said.get("event") or {}
            assert not (event.get("error") or event.get("gone") or event.get("deleted")), event
            if event.get("leaf") == "dn/lumilang/doc":
                return json.loads(event["payload"]) if isinstance(event["payload"], str) else event["payload"]
    finally:
        conn.close()


def design(ha: HA, design_id: str) -> dict[str, Any]:
    return ha.ws(type="lumilang/designs/get", design_id=design_id)


def devices(made: dict[str, Any]) -> dict[str, list[str]]:
    """What a design holds: its pages' titles and their devices, in order."""
    return {page["title"]: [tile["entity"] for tile in page["tiles"]] for page in made["pages"]}


def alive(stack: Stack, panel: Panel, browser: str, shown: str, designs: dict[str, dict[str, list[str]]]) -> None:
    """Every design whole, drawn on a board and a card; the panel and the browser panel show `shown`; a tap switches."""
    ha = panel.ha
    for design_id, holds in designs.items():
        assert devices(design(ha, design_id)) == holds
        drawn = ha.ws(type="lumilang/designs/compile", design_id=design_id, caps=["mdi", "while"])
        assert drawn["screen"]["document"], drawn
        assert not [f for f in drawn["findings"] if f["severity"] == "error"], drawn["findings"]
        assert len(json.dumps(carded(stack, design_id))) > 1000  # a card that draws it, and no word of a fault

    def rows() -> dict[str, dict[str, Any]]:
        return {row["panel_id"]: row for row in ha.ws(type="lumilang/panels/list")["panels"]}

    wait_for(lambda: rows()[panel.id]["status"] == "online", "the panel online", 120)
    now = rows()
    assert (now[panel.id]["design_id"], now[browser]["design_id"]) == (shown, shown)
    before = ha.state("light.kitchen")["state"]

    def switched() -> bool:
        panel.command("tap t0")  # until the screen of this step is the one it holds
        return ha.state("light.kitchen")["state"] != before

    wait_for(switched, "the lamp switched from the panel", 60)


def test_an_update_keeps_every_design_card_and_panel_and_all_can_be_changed(stack, tmp_path):  # @req HA-311
    ha = HA(stack.url, stack.token)
    panel = Panel(stack, ha, tmp_path)
    try:
        panel.accept_discovery()
        menu = ha.flow("", {"handler": "lumilang"})
        ha.flow(f"/{menu['flow_id']}", {"next_step_id": "virtual"})
        browser = next(r["panel_id"] for r in ha.ws(type="lumilang/panels/list")["panels"] if r["virtual"])

        def pages(holds: dict[str, list[str]]) -> list[dict[str, Any]]:
            return [{"title": title, "tiles": [{"entity": e} for e in ids]} for title, ids in holds.items()]

        def make(name: str, holds: dict[str, list[str]]) -> str:
            return ha.ws(type="lumilang/designs/create", name=name, board="esp32_8048s070c", pages=pages(holds))["id"]

        designs = {(hall := make("Hall", HALL)): HALL, make("Other", OTHER): OTHER}
        ha.ws(type="lumilang/designs/assign", design_id=hall, panel_ids=[panel.id, browser])
        check = partial(alive, stack, panel, browser, hall, designs)
        check()

        update_to_this_checkout(stack)
        check()
        designs[hall] = {**HALL, "Hall": [*HALL["Hall"], "sensor.porch_temperature"]}
        ha.ws(type="lumilang/designs/update", design_id=hall, design={"pages": pages(designs[hall])})
        designs[make("Fresh", OTHER)] = OTHER
        check()
        stack.restart_ha()
        check()
    finally:
        panel.close()
        keep(f"upgrade-designs-emulator-{stack.version}.log", (tmp_path / "emulator.log").read_text())
