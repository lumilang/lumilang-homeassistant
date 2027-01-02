"""A browser panel (a scripted websocket client) on the relay: added from the menu, it shows its room."""

from __future__ import annotations

from collections.abc import Iterator
import json
import re
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import pytest
import websocket

from .fixtures import wait_for
from .test_acceptance import ROOM

ANNOUNCE = {
    "v": 1,
    "name": "Kitchen panel",
    "model": "virtual",
    "lumilang": 1,
    "remote": True,
    "virtual": True,
    "plugins": [],
    "caps": ["mdi", "tint_state", "while"],  # as the browser's renderer announces
    "display": {"w": 800, "h": 480, "dpi": 133, "shape": "rect", "touch": True, "color": "rgb565"},
}


class BrowserPanel:
    """What panel.js does over the relay: connect, announce, keep the `dn/` it is sent, report what it built."""

    def __init__(self, url: str, token: str, panel_id: str) -> None:
        self.id = panel_id
        self.sock = websocket.create_connection(url.replace("http", "ws", 1) + "/api/websocket", timeout=30)
        self.sock.recv()
        self.sock.send(json.dumps({"type": "auth", "access_token": token}))
        assert json.loads(self.sock.recv())["type"] == "auth_ok"
        self.dn: dict[str, str] = {}
        self.results: dict[int, dict] = {}
        self.ids = iter(range(1, 1_000_000))
        self.lock = threading.Condition()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.command(type="lumilang/virtual/connect", panel_id=panel_id)
        self.publish("up/announce", json.dumps({**ANNOUNCE, "id": panel_id}), retain=True)
        self.publish("up/status", "online", retain=True)

    def _read(self) -> None:
        while True:
            try:
                msg = json.loads(self.sock.recv())
            except (websocket.WebSocketException, OSError, ValueError):
                return
            with self.lock:
                if msg["type"] == "result":
                    self.results[msg["id"]] = msg
                elif "leaf" in msg.get("event", {}):
                    self.dn[msg["event"]["leaf"]] = msg["event"]["payload"]
                    if msg["event"]["leaf"] == "dn/lumilang/doc" and msg["event"]["payload"]:
                        doc = json.loads(msg["event"]["payload"])
                        report = {"t": "built", "id": doc.get("id")}
                        self.sock.send(json.dumps(self._publish("up/lumilang/report", json.dumps(report), True)))
                self.lock.notify_all()

    def _publish(self, leaf: str, payload: str, retain: bool) -> dict[str, Any]:
        return {
            "id": next(self.ids),
            "type": "lumilang/virtual/publish",
            "panel_id": self.id,
            "leaf": leaf,
            "payload": payload,
            "retain": retain,
        }

    def command(self, **msg: Any) -> None:
        with self.lock:
            msg.setdefault("id", next(self.ids))
            self.sock.send(json.dumps(msg))
            assert self.lock.wait_for(lambda: msg["id"] in self.results, 30), f"no result for {msg['type']}"
            result = self.results.pop(msg["id"])
        assert result["success"], result

    def publish(self, leaf: str, payload: str, retain: bool = False) -> None:
        with self.lock:
            msg = self._publish(leaf, payload, retain)
        self.command(**msg)

    def doc(self) -> dict:
        with self.lock:
            return json.loads(self.dn.get("dn/lumilang/doc") or "{}")

    def close(self) -> None:
        self.sock.close()


@pytest.fixture
def kitchen(ha) -> Iterator[str]:
    existing = {a["name"]: a["area_id"] for a in ha.ws(type="config/area_registry/list")}
    area = existing.get("Kitchen") or ha.ws(type="config/area_registry/create", name="Kitchen")["area_id"]
    for entity in ROOM:
        ha.ws(type="config/entity_registry/update", entity_id=entity, area_id=area)
    try:
        yield area
    finally:
        for entity in ROOM:
            ha.ws(type="config/entity_registry/update", entity_id=entity, area_id=None)
        if "Kitchen" not in existing:
            ha.ws(type="config/area_registry/delete", area_id=area)


def add_virtual(ha) -> tuple[str, str]:
    """ "Add a panel" -> Virtual panel, nothing typed: its entry and the id its link carries."""
    menu = ha.flow("", {"handler": "lumilang"})
    if menu["type"] == "form":  # panels wait on the broker: the list's last choice leads to the menu
        menu = ha.flow(f"/{menu['flow_id']}", {"panel_id": "other"})
    assert menu["type"] == "menu" and menu["menu_options"] == ["virtual", "esp", "fleet", "link"]
    done = ha.flow(f"/{menu['flow_id']}", {"next_step_id": "virtual"})
    assert done["type"] == "create_entry"
    link = urlsplit(done["description_placeholders"]["link"])
    panel_id = link.query.removeprefix("panel=")
    assert re.fullmatch(r"v\d{8}", panel_id) and link.path == "/lumilang" and not link.fragment  # no secret
    return done["result"]["entry_id"], panel_id


def test_add_a_virtual_panel_nothing_typed(stack, ha):
    # No `panel` fixture: the menu's entry is what loads lumilang and its relay on a fresh HA.
    entry_id, panel_id = add_virtual(ha)
    browser = BrowserPanel(stack.url, stack.token, panel_id)
    try:
        wait_for(lambda: browser.doc().get("id", "").startswith("ha_"), "the room screen on the browser panel")
    finally:
        browser.close()
        ha.rest("DELETE", f"/api/config/config_entries/entry/{entry_id}")


def test_step2_a_browser_panel_shows_its_room(stack, ha, kitchen):
    entry_id, panel_id = add_virtual(ha)
    browser = BrowserPanel(stack.url, stack.token, panel_id)
    try:
        device_id = next(d["id"] for d in ha.ws(type="config/device_registry/list") if entry_id in d["config_entries"])
        ha.ws(type="config/device_registry/update", device_id=device_id, area_id=kitchen)
        wait_for(lambda: browser.doc().get("id") == "ha_kitchen", "the room's document on the browser panel")
        screen = ha.rest("GET", f"/api/diagnostics/config_entry/{entry_id}")["data"]["panel"]["screen"]
        assert screen["spec"] == {"area": "this"}
        assert [screen["tiles"][f"t{i}"] for i in range(len(ROOM))] == ROOM

        online = next(
            e["entity_id"]
            for e in ha.ws(type="config/entity_registry/list")
            if e["device_id"] == device_id and e["entity_id"].startswith("binary_sensor.")
        )
        wait_for(lambda: ha.state(online)["state"] == "on", "online")
        browser.close()
        closed = time.monotonic()
        wait_for(lambda: ha.state(online)["state"] == "off", "offline once the tab closes", timeout=5)
        print(f"tab closed to offline: {time.monotonic() - closed:.2f} s")
        assert time.monotonic() - closed < 1.5  # 1 s, plus wait_for's 0.2 s poll and a REST round trip
    finally:
        browser.close()
        ha.rest("DELETE", f"/api/config/config_entries/entry/{entry_id}")
