"""The stack for $HA_VERSION, and scripts/panel_emulator.py as the panel HA discovers on it."""

from __future__ import annotations

from collections.abc import Iterator
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from typing import Any

import paho.mqtt.client as paho
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))

from ha import HA, HAError, wait_for  # noqa: E402,F401  (HAError for the soak)
from lines import whole_lines  # noqa: E402
from stack import Stack  # noqa: E402

PANEL = "e2e-panel"
DISPLAY = "800x480@133"


def accept_discovery(ha: HA, panel_id: str, room: bool = False) -> tuple[str, str, str | None]:
    """Accept HA's discovery of `panel_id`, with the room its form suggests or none: entry, device, suggestion."""

    def discovered() -> dict | None:
        flows = ha.ws(type="config_entries/flow/progress")
        return next(
            (f for f in flows if f["handler"] == "lumilang" and f["context"].get("unique_id") == panel_id), None
        )

    flow = wait_for(discovered, f"HA discovering {panel_id}'s announce")
    form = ha.rest("GET", f"/api/config/config_entries/flow/{flow['flow_id']}")
    fields = {f["name"]: f.get("description", {}).get("suggested_value") for f in form.get("data_schema") or []}
    answer = {"area": fields["area"]} if room and fields.get("area") else {}
    entry_id = ha.flow(f"/{flow['flow_id']}", answer)["result"]["entry_id"]
    device_id = next(d["id"] for d in ha.ws(type="config/device_registry/list") if entry_id in d["config_entries"])
    return entry_id, device_id, fields.get("area")


class Panel:
    """The emulator, plus a listener keeping the state HA sent it (patches merged as the panel does)."""

    def __init__(
        self,
        stack: Stack,
        ha: HA,
        tmp: Path,
        panel_id: str = PANEL,
        name: str = "E2E panel",
        extra: tuple = (),
        port: int | None = None,  # the broker as the emulator reaches it (a test's network in between)
    ) -> None:
        self.ha = ha
        self.id = panel_id
        self.fifo = tmp / "commands"
        os.mkfifo(self.fifo)
        self.state: dict[str, Any] = {}
        self.doc: dict[str, Any] = {}
        self.doc_at = 0.0  # time.monotonic() when the last document arrived
        self.theme: dict[str, Any] = {}  # the retained dn/lumilang/theme, and the panel's answer
        self.answer: dict[str, Any] = {}
        self.report_at = 0.0  # ... and when the emulator last reported taking one
        self.heard: list[tuple[float, str, int]] = []  # every dn/ message: when, its leaf, its bytes
        self.entry_id = self.device_id = ""
        self.mqtt = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=f"e2e-listener-{panel_id}")
        self.mqtt.on_connect = lambda c, *_: c.subscribe(
            [(f"disp/{panel_id}/dn/lumilang/#", 1), (f"disp/{panel_id}/up/lumilang/+", 1)]
        )
        self.mqtt.on_message = self._message
        self.mqtt.connect("127.0.0.1", stack.mqtt_port)
        self.mqtt.loop_start()
        self.log = (tmp / "emulator.log").open("w")
        cmd = [sys.executable, str(ROOT / "scripts/panel_emulator.py"), panel_id, "--name", name]
        self._cmd = [*cmd, "--display", DISPLAY, "--brightness", "--commands", str(self.fifo), *extra]
        self._env = {**os.environ, "MQTT_HOST": "127.0.0.1", "MQTT_PORT": str(port or stack.mqtt_port)}
        self.proc = self._spawn()

    def _spawn(self) -> subprocess.Popen:
        return subprocess.Popen(self._cmd, env=self._env, stdout=self.log, stderr=subprocess.STDOUT)

    def power_cycle(self, off_for: float = 0.0) -> None:
        """Cut the emulator's power (no goodbye, its will says offline) and start it again `off_for` s later."""
        self.proc.kill()
        self.proc.wait()
        time.sleep(off_for)
        self.proc = self._spawn()

    def view(self) -> dict[str, Any]:
        """What the emulator draws from now: {"doc": its document's id, "view": its state with its own keys}."""
        self.log.flush()
        seen = sum(" dump " in ln for ln in whole_lines(Path(self.log.name)))
        self.command("dump")

        def dumped() -> dict | None:
            self.log.flush()
            lines = [ln for ln in whole_lines(Path(self.log.name)) if " dump " in ln]
            return json.loads(lines[-1].split(" dump ", 1)[1]) if len(lines) > seen else None

        return wait_for(dumped, "the emulator's dump", 10)

    def _message(self, _c, _u, msg) -> None:
        body = json.loads(msg.payload) if msg.payload else {}
        if "/dn/" in msg.topic:
            self.heard.append((time.monotonic(), msg.topic.split("/dn/", 1)[1], len(msg.payload)))
        if msg.topic.endswith("/up/lumilang/theme"):
            self.answer = body
        elif msg.topic.endswith("/dn/lumilang/theme"):
            self.theme = body
        elif msg.topic.endswith("/report"):
            self.report_at = time.monotonic()
        elif msg.topic.endswith("/doc"):
            self.doc, self.doc_at = body, time.monotonic()
        elif msg.topic.endswith("/state"):
            self.state = body
        elif msg.topic.endswith("/patch"):
            self.state = {k: v for k, v in {**self.state, **body}.items() if v is not None}

    def views(self) -> list[tuple[float, Any]]:
        """Each page the emulator drew, in order: (time.monotonic(), page), from its log."""
        self.log.flush()
        lines = whole_lines(Path(self.log.name))
        return [(v["t"], v["page"]) for ln in lines if " view " in ln for v in [json.loads(ln.split(" view ", 1)[1])]]

    def accept_discovery(self, room: bool = False) -> str | None:
        """Accept HA's discovery of this panel: with the room its form suggests, or none; returns the suggestion."""
        self.entry_id, self.device_id, suggested = accept_discovery(self.ha, self.id, room)
        return suggested

    def command(self, line: str) -> None:
        with self.fifo.open("w") as f:
            f.write(line + "\n")

    def publish(self, leaf: str, payload: str) -> None:
        """Say something as the panel, on its own topics."""
        self.mqtt.publish(f"disp/{self.id}/{leaf}", payload, qos=1).wait_for_publish()

    def show(self, title: str, *tiles: str, page: int = 0) -> dict:
        """Put a screen of `tiles` on the panel; returns its render report, so the emulator holds it."""
        spec = {"title": title, "tiles": list(tiles)}
        out = self.ha.call("lumilang.show", True, device_id=self.device_id, spec=spec, page=page)
        return out["service_response"]["reports"][self.id]

    def close(self) -> None:
        self.proc.send_signal(signal.SIGINT)
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.mqtt.loop_stop()
        self.mqtt.disconnect()
        self.log.close()


def keep(name: str, text: str) -> None:
    """Save a log where CI uploads it from."""
    if out := os.environ.get("E2E_ARTIFACTS"):
        Path(out).mkdir(parents=True, exist_ok=True)
        (Path(out) / name).write_text(text)


@pytest.fixture(scope="session")
def stack() -> Iterator[Stack]:
    s = Stack(os.environ["HA_VERSION"], os.environ.get("E2E_BACKEND", "auto")).up()
    try:
        # The tests meet each panel's confirm card; adding panels automatically is the shipped default (HA-91).
        settings = {
            "version": 1,
            "minor_version": 1,
            "key": "lumilang.settings",
            "data": {"ask_before_adding": True},
        }
        s.put(".storage/lumilang.settings", json.dumps(settings))
        yield s
    finally:
        keep(f"ha-{s.version}.log", s.log())
        s.down()


@pytest.fixture(scope="session")
def ha(stack: Stack) -> HA:
    return HA(stack.url, stack.token)


@pytest.fixture(scope="session")
def panel(stack: Stack, ha: HA, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Panel]:
    tmp = tmp_path_factory.mktemp("panel")
    p = Panel(stack, ha, tmp)
    try:
        p.accept_discovery()
        yield p
    finally:
        p.close()
        keep(f"emulator-{stack.version}.log", (tmp / "emulator.log").read_text())
