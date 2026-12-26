"""HA-108: a real 0.3.0 installation with panels on its LAN port, updated to this code.

The released 0.3.0 runs first and writes its own storage: a panel installed from a link while the port was on, and an
app-like client beside it. Then the integration folder is replaced with this checkout, as a person's update does, and
Home Assistant restarts. Both must come back without a hand on them, nothing new may sign in on the port, and once a
panel signs in over the WebSocket the port closes for good.
"""

from __future__ import annotations

import base64
from collections.abc import Iterator
import contextlib
from functools import partial
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys

import paho.mqtt.client as paho
import pytest

from .fixtures import DISPLAY, ROOT, keep

sys.path.insert(0, str(ROOT / "harness"))

from ha import HA, wait_for
from stack import Stack

RELEASED = "v0.3.0"  # the version a person updates from; its own code writes the storage this test starts with


def free_ports(count: int) -> list[int]:
    """Ports nothing listens on, all different: each is held until the last is taken."""
    with contextlib.ExitStack() as held:
        probes = [held.enter_context(socket.socket()) for _ in range(count)]
        for probe in probes:
            probe.bind(("127.0.0.1", 0))
        return [probe.getsockname()[1] for probe in probes]


def released_stack() -> Stack:
    """Home Assistant with the released 0.3.0 installed, on ports of its own beside the session's stack."""
    ha_port, mqtt_port = free_ports(2)
    return Stack(
        os.environ["HA_VERSION"],
        os.environ.get("E2E_BACKEND", "auto"),
        ha_port=ha_port,
        mqtt_port=mqtt_port,
        install=RELEASED,
    ).up()


@pytest.fixture
def released() -> Iterator[Stack]:
    """Home Assistant with the released 0.3.0 installed, on ports of its own beside the session's stack."""
    stack = released_stack()
    try:
        yield stack
    finally:
        keep(f"upgrade-{stack.version}.log", stack.log())
        stack.down()


@pytest.fixture
def released_without_the_port() -> Iterator[Stack]:
    """The same release on an installation that never switched its port on: panels are on Home Assistant's broker."""
    stack = released_stack()
    try:
        yield stack
    finally:
        keep(f"upgrade-no-port-{stack.version}.log", stack.log())
        stack.down()


def link_for(ha: HA, name: str) -> tuple[str, dict[str, str], str]:
    """An install link as the page writes it into a board: the id it reserves, the login and the claim."""
    made = ha.ws(type="lumilang/install/link", name=name)
    token = made["url"].split("#t=", 1)[1]
    link = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    host, _, path = link["mqtt"]["uri"].split("://", 1)[1].partition("/")
    address, _, port = host.rpartition(":")
    login = {
        "MQTT_HOST": address,
        "MQTT_PORT": port,
        "MQTT_USER": link["mqtt"]["id"] or "",  # a broker that takes anyone sends no login, and the panel sends none
        "MQTT_PASS": link["mqtt"]["pass"] or "",
    }
    return link["id"], (login | ({"MQTT_PATH": f"/{path}"} if path else {})), link["claim"]


def emulator(tmp: Path, panel_id: str, login: dict[str, str], claim: str) -> subprocess.Popen:
    """The panel emulator as a board installed from a link: it reads its commands from a pipe, never from stdin."""
    log = (tmp / f"{panel_id}.log").open("w")
    commands = tmp / f"{panel_id}.commands"
    os.mkfifo(commands)
    command = [
        sys.executable,
        str(ROOT / "scripts/panel_emulator.py"),
        panel_id,
        "--name",
        panel_id,
        "--display",
        DISPLAY,
        f"--claim={claim}",  # one word: a claim may begin with a dash
        "--client-id",
        panel_id,  # the broker inside Home Assistant wants the panel's own id, as the firmware signs in
        "--commands",
        str(commands),
    ]
    return subprocess.Popen(command, env={**os.environ, **login}, stdout=log, stderr=subprocess.STDOUT)


def signs_in(host: str, port: int, account: str, secret: str, client_id: str) -> str:
    """Dial the old port as a panel does, at the home-network address it answers on: "in", "refused" or "nowhere"."""
    client = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=client_id)
    client.username_pw_set(account, secret)
    answers: list[str] = []
    client.on_connect = lambda _c, _u, _f, reason, _p=None: answers.append("refused" if reason.is_failure else "in")
    try:
        client.connect(host, port, keepalive=10)
    except OSError:
        return "nowhere"
    client.loop_start()
    try:
        wait_for(lambda: answers[0] if answers else None, f"the old port answering {client_id}", 15)
    finally:
        client.loop_stop()
        client.disconnect()
    return answers[0]


def emptied(folder: Path) -> bool:
    """Everything in `folder` deleted; an OSError where Home Assistant wrote a __pycache__ file meanwhile."""
    for path in folder.iterdir():
        shutil.rmtree(path) if path.is_dir() else path.unlink()
    return True


def update_to_this_checkout(stack: Stack) -> None:
    """What a person's update does: the installed folder becomes this code, and Home Assistant restarts."""
    installed = stack._installed()  # the folder the stack mounted or linked for Home Assistant
    wait_for(partial(emptied, installed), "the installed folder emptied", 10)
    for name in os.listdir(ROOT / "custom_components" / "lumilang"):
        source = ROOT / "custom_components" / "lumilang" / name
        target = installed / name
        shutil.copytree(source, target) if source.is_dir() else shutil.copy2(source, target)
    stack.restart_ha()


def is_added(ha: HA, panel_id: str) -> bool:
    """Home Assistant has the panel: the claim of its install link matched."""
    return any(row["panel_id"] == panel_id for row in ha.ws(type="lumilang/panels/list")["panels"])


def is_back(ha: HA, panel_id: str) -> bool:
    """The panel is connected again: Home Assistant lists it as online after the update."""
    rows = ha.ws(type="lumilang/panels/list")["panels"]
    return any(row["panel_id"] == panel_id and row["status"] == "online" for row in rows)


def stored(stack: Stack, key: str) -> dict:
    return json.loads(stack.read(f".storage/{key}") or "{}").get("data", {})


def test_a_claim_that_begins_with_a_dash_reaches_the_panel(tmp_path):
    """0.3.0 makes a claim of random base64url text, so one in 64 begins with a dash."""
    with socket.create_server(("127.0.0.1", 0)) as broker:
        broker.settimeout(15)
        login = {"MQTT_HOST": "127.0.0.1", "MQTT_PORT": str(broker.getsockname()[1])}
        panel = emulator(tmp_path, "dfp_dash", login, "-" + "x" * 42)
        try:
            broker.accept()[0].close()  # the panel dials its broker, so it took its arguments
        finally:
            panel.kill()
            panel.wait()


def test_an_installation_updated_from_0_3_0_keeps_the_panels_on_its_old_port(released, tmp_path):
    ha = HA(released.url, released.token)
    (port,) = free_ports(1)
    flow = ha.flow("", {"handler": "lumilang"})
    ha.flow(f"/{flow['flow_id']}", {"next_step_id": "esp"})
    ha.flow(f"/{flow['flow_id']}", {"next_step_id": "local_broker"})
    ready = ha.flow(f"/{flow['flow_id']}", {"enabled": True, "port": port})
    assert ready["reason"] == "local_broker_ready", ready

    panel_id, panel_login, panel_claim = link_for(ha, "Hall panel")
    assert panel_login["MQTT_PORT"] == str(port), panel_login  # 0.3.0 wrote the port into the link
    panel = emulator(tmp_path, panel_id, panel_login, panel_claim)
    app_id, app_login, app_claim = link_for(ha, "Phone")  # the Android app signs in the same way, over plain MQTT
    app = emulator(tmp_path, app_id, app_login, app_claim)
    try:
        for signed_in in (panel_id, app_id):  # an install link reserves the id, so the claim adds it: no dialog
            wait_for(partial(is_added, ha, signed_in), f"{signed_in} added from its claim", 60)
        update_to_this_checkout(released)

        for signed_in in (panel_id, app_id):
            wait_for(partial(is_back, ha, signed_in), f"{signed_in} back over the old port", 120)
        kept = stored(released, "lumilang.local_broker")
        assert kept["tcp"] and kept["port"] == port and sorted(kept["moving"]) == sorted([panel_id, app_id])

        fresh = ha.ws(type="lumilang/install/link", name="newcomer")
        token = json.loads(base64.urlsafe_b64decode(fresh["url"].split("#t=", 1)[1] + "=="))["mqtt"]
        assert token["uri"].startswith("ws://")  # nothing new is sent to the port
        at = panel_login["MQTT_HOST"]  # the home-network address the old port answers on, as its panels dial it
        assert signs_in(at, port, token["id"], token["pass"], "newcomer") == "refused"  # nothing new signs in there
    finally:
        for proc in (panel, app):
            proc.kill()
            proc.wait()


def test_an_installation_updated_with_the_port_off_opens_none(released_without_the_port, tmp_path):
    """Nobody switched the port on, so there is nothing to keep: the panel on Home Assistant's own broker goes on."""
    stack = released_without_the_port
    ha = HA(stack.url, stack.token)
    flow = ha.flow("", {"handler": "lumilang"})  # the person adds a panel on Home Assistant's own broker
    ha.flow(f"/{flow['flow_id']}", {"next_step_id": "esp"})
    ha.flow(f"/{flow['flow_id']}", {"next_step_id": "ha_mqtt"})
    panel_id, login, claim = link_for(ha, "Hall panel")
    assert "MQTT_PATH" not in login, login  # Home Assistant's own broker, as 0.3.0 wrote it, and not the built-in one
    login = login | {
        "MQTT_HOST": "127.0.0.1",
        "MQTT_PORT": str(stack.mqtt_port),
    }  # that broker, as this test reaches it
    panel = emulator(tmp_path, panel_id, login, claim)
    try:
        wait_for(partial(is_added, ha, panel_id), f"{panel_id} added from its claim", 60)
        update_to_this_checkout(stack)
        wait_for(partial(is_back, ha, panel_id), f"{panel_id} back on the configured broker", 120)
        assert stored(stack, "lumilang.local_broker") == {}  # no setting was ever written, so none is read
        assert "the old port" not in stack.log()  # and no port was ever opened here
    finally:
        panel.kill()
        panel.wait()
