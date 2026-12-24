"""Soak: a multi-page screen with live states survives HA, broker and panel restarts and a 30 s network drop, each
$E2E_SOAK times in a row (unset: skipped; CI's soak workflow sets 10). After each, with no user action, the glass
catches up with HA, a swipe turns the page, a tap drives the device and a change in HA reaches the glass in 2 s."""

from __future__ import annotations

from collections.abc import Callable, Iterator
import contextlib
import os
import socket
import threading
import time

import pytest

from .fixtures import HAError, Panel, keep, wait_for

ROUNDS = int(os.environ.get("E2E_SOAK", "0"))
pytestmark = pytest.mark.skipif(not ROUNDS, reason="the soak runs only with E2E_SOAK=<rounds>")

SOAK = "soak-panel"
LIGHT = "light.kitchen"  # tile t0: its `t0.on` is what the glass shows
# Enough tiles, sheets among them, for more pages than one document holds: HA sends each page as it is turned to.
TILES = (
    LIGHT,
    "climate.living",
    "lock.door",
    "fan.ceiling",
    "cover.blind",
    "media_player.speaker",
    "switch.coffee",
    "input_boolean.hall",
    "climate.hvac",  # the demo's, from here on
    "light.bed_light",
    "climate.ecobee",
    "lock.front_door",
    "scene.evening",
    "light.ceiling_lights",
)
CATCH_UP_S = 60  # the longest a panel may take to show HA's state again after an event, reconnects included
LIVE_S = 2.0  # a tap reaching HA, and a change in HA reaching the glass, once it caught up


class Network:
    """The panel's network to the broker: a TCP relay that a drop cuts, like Wi-Fi going away and coming back."""

    def __init__(self, target_port: int) -> None:
        self.target = target_port
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        self.up = True
        self.open: list[socket.socket] = []
        self.lock = threading.Lock()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            client, _ = self.server.accept()
            if not self.up:
                client.close()  # no route: refused at once, the panel tries again
                continue
            try:
                broker = socket.create_connection(("127.0.0.1", self.target))
            except OSError:
                client.close()  # the broker itself is down
                continue
            with self.lock:
                self.open += [client, broker]
            for a, b in ((client, broker), (broker, client)):
                threading.Thread(target=self._pipe, args=(a, b), daemon=True).start()

    @staticmethod
    def _pipe(src: socket.socket, dst: socket.socket) -> None:
        try:
            while data := src.recv(65536):
                dst.sendall(data)
        except OSError:
            pass
        for end in (src, dst):
            with contextlib.suppress(OSError):
                end.close()

    def drop(self) -> None:
        self.up = False
        with self.lock:
            for end in self.open:
                with contextlib.suppress(OSError):
                    end.shutdown(socket.SHUT_RDWR)
            self.open.clear()

    def restore(self) -> None:
        self.up = True


@pytest.fixture(scope="module")
def soak(stack, ha, tmp_path_factory) -> Iterator[tuple[Panel, Network]]:
    network = Network(stack.mqtt_port)
    tmp = tmp_path_factory.mktemp("soak")
    panel = Panel(stack, ha, tmp, SOAK, "Soak panel", port=network.port)
    try:
        panel.accept_discovery()
        spec = {"title": "Soak", "tiles": [t for t in TILES if _exists(ha, t)]}
        ha.call("lumilang.show", True, device_id=panel.device_id, spec=spec)
        yield panel, network
    finally:
        panel.close()
        keep(f"soak-emulator-{stack.version}.log", (tmp / "emulator.log").read_text())


def _exists(ha, entity_id: str) -> bool:
    try:
        ha.state(entity_id)
    except (OSError, HAError):  # a fixture entity this HA version lacks
        return False
    return True


def _lit(ha) -> int:
    return int(ha.state(LIGHT)["state"] == "on")


def _glass(panel: Panel) -> int | None:
    return panel.view()["view"].get("t0.on")


def _toggle(ha) -> int:
    """Turn the light over in HA; its new state, once HA has it."""
    before = _lit(ha)
    ha.call("light.toggle", entity_id=LIGHT)
    wait_for(lambda: _lit(ha) != before, f"{LIGHT} turning in HA")
    return 1 - before


def _home_page(panel: Panel, first_doc: str) -> None:
    """A swipe turns the page and one back returns: paging works after the event."""
    before = panel.view()
    panel.command("swipe left")
    turned = wait_for(lambda: (v := panel.view()) != before and v, "a swipe turning the page", LIVE_S + 3)
    assert turned["doc"] != before["doc"] or turned["view"].get("page") != before["view"].get("page"), turned
    panel.command("swipe right")
    wait_for(lambda: panel.view()["doc"] == first_doc, "a swipe back to the first page", LIVE_S + 3)


def _after(event: str, panel: Panel, ha, first_doc: str, changed_while_away: int | None) -> float:
    """The checks after one event; how long the glass took to show HA's state again."""
    start = time.monotonic()
    want = _lit(ha) if changed_while_away is None else changed_while_away
    wait_for(lambda: _glass(panel) == want, f"after {event}: the glass showing {LIGHT} as HA has it", CATCH_UP_S)
    caught_up = time.monotonic() - start
    _home_page(panel, first_doc)
    before = _lit(ha)
    panel.command("tap t0")
    wait_for(lambda: _lit(ha) != before, f"after {event}: a tap turning {LIGHT}", LIVE_S)
    now = _lit(ha)
    wait_for(lambda: _glass(panel) == now, f"after {event}: the tap's answer on the glass", LIVE_S)
    _toggle(ha)
    wait_for(lambda: _glass(panel) == 1 - now, f"after {event}: HA's change on the glass", LIVE_S)
    return caught_up


def _ha_restart(stack, ha, panel, network) -> int | None:
    stack.restart_ha()
    return None


def _broker_restart(stack, ha, panel, network) -> int | None:
    stack.broker(up=False)
    changed = _toggle(ha)
    time.sleep(5)
    stack.broker(up=True)
    return changed


def _panel_restart(stack, ha, panel, network) -> int | None:
    panel.power_cycle(off_for=0)
    return _toggle(ha)


def _network_drop(stack, ha, panel, network) -> int | None:
    network.drop()
    time.sleep(1)
    changed = _toggle(ha)
    time.sleep(29)
    network.restore()
    return changed


EVENTS: dict[str, Callable] = {
    "home assistant restart": _ha_restart,
    "broker restart": _broker_restart,
    "panel restart": _panel_restart,
    "network drop of 30 s": _network_drop,
}


@pytest.mark.parametrize("event", EVENTS)
def test_the_panel_keeps_working(stack, ha, soak, event):
    panel, network = soak
    first_doc = wait_for(lambda: panel.view()["doc"], "the soak screen on the panel", 30)
    took = []
    for round_no in range(ROUNDS):
        changed = EVENTS[event](stack, ha, panel, network)
        try:
            took.append(_after(event, panel, ha, first_doc, changed))
        except TimeoutError as err:
            raise AssertionError(f"round {round_no + 1} of {ROUNDS}: {err}") from err
    print(f"{event}: {ROUNDS} rounds; glass caught up in {min(took):.1f} to {max(took):.1f} s")
