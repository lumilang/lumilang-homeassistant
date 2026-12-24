"""A panel with no server finds Home Assistant on the LAN and joins with its code, end to end and offline (SEC-36).

    python scripts/lan_e2e.py --workdir DIR [--online-ok] [--ha-port 8123] [--mqtt-port 1883]

Starts Home Assistant with this checkout and its local broker over TCP, then twice (a new panel, then the same machine
reset to a new id): scripts/panel_emulator.py --join browses `_lumilang._tcp` over real multicast, signs in as a guest
and shows a code; the card "New LumiLang panel found" appears; a wrong code is refused; the right one adds the panel,
whose login arrives under the MAC; its screen arrives and a tap switches the hall light. Then Home Assistant restarts
where the panel's stored address no longer answers, and the panel finds it again by its server id, with no user
step. Last, a stranger announces the same server id and relays to Home Assistant; the panel's check refuses it and
accepts the real record. Each step prints its time since the panel started. The panel is the emulator, not the
firmware: it speaks the wire format, it draws nothing.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))
from ha import HA, HAError, wait_for
from local_e2e import ROOT, Home, local_broker, outbound_blocked, say, tappable
import panel_emulator

# default_config carries zeroconf; the hall light in the form Home Assistant 2026.9 still reads
EXTRA = """zeroconf:
template:
  - switch:
      - name: Hall light
        unique_id: lan_hall_light
        state: "{{ is_state('input_boolean.hall_light_power', 'on') }}"
        turn_on: {action: input_boolean.turn_on, target: {entity_id: input_boolean.hall_light_power}}
        turn_off: {action: input_boolean.turn_off, target: {entity_id: input_boolean.hall_light_power}}
"""


class JoiningPanel:
    """scripts/panel_emulator.py --join: a panel with no server, under its own new id."""

    def __init__(self, workdir: Path, name: str) -> None:
        self.ident = secrets.token_hex(16)
        self.dir = workdir / f"panel-{self.ident[:6]}"
        self.dir.mkdir()
        self.log, self.fifo = self.dir / "panel.log", self.dir / "commands"
        os.mkfifo(self.fifo)
        env = {k: v for k, v in os.environ.items() if not k.startswith("MQTT_")}
        cmd = [sys.executable, str(ROOT / "scripts" / "panel_emulator.py"), self.ident, "--join", "--name", name]
        cmd += ["--commands", str(self.fifo), "--out", str(self.dir), "--display", "480x480@160"]
        self.proc = subprocess.Popen(cmd, env=env, stdout=open(self.log, "w"), stderr=subprocess.STDOUT)  # noqa: SIM115
        self.writer = os.fdopen(os.open(self.fifo, os.O_RDWR), "w")

    def lines(self, word: str) -> list[str]:
        if self.proc.poll() is not None:
            raise RuntimeError(f"the panel exited ({self.proc.returncode}): {self.log.read_text()[-400:]}")
        return [line.split(" ", 1)[1] for line in self.log.read_text().splitlines() if f" {word}" in line]

    def code(self) -> str | None:
        found = [match for line in self.lines("code") if (match := re.match(r"code (\d{3}) (\d{3})", line))]
        return "".join(found[-1].groups()) if found else None

    def tile(self) -> str | None:
        if not (self.dir / "doc.json").exists():
            return None
        doc = json.loads((self.dir / "doc.json").read_text())
        return tappable(doc["root"], doc.get("components") or {})

    def tap(self, node: str) -> None:
        self.writer.write(f"tap {node}\n")
        self.writer.flush()

    def stop(self) -> None:
        self.writer.close()
        self.proc.terminate()
        self.proc.wait(10)


def card(ha: HA, panel_id: str) -> dict[str, Any] | None:
    flows = ha.ws(type="config_entries/flow/progress")  # what the Integrations page lists as discovered
    return next((f for f in flows if f["handler"] == "lumilang" and f["context"].get("unique_id") == panel_id), None)


def tap_switches(ha: HA, panel: JoiningPanel, node: str, entity: str) -> str:
    before = ha.state(entity)["state"]
    panel.tap(node)
    wait_for(lambda: ha.state(entity)["state"] != before, f"the tap switching {entity}", 15)
    return f"{node} -> {entity} {before} -> {ha.state(entity)['state']}"


def join_once(ha: HA, work: Path, area: str, entity: str, label: str, keep: bool = False) -> JoiningPanel:
    start = time.monotonic()

    def mark(*parts: Any) -> None:
        say(f"[{label} +{time.monotonic() - start:5.1f} s]", *parts)

    panel = JoiningPanel(work, "Hall panel")
    try:
        wait_for(lambda: panel.lines("server found"), "the panel finding the server", 15)
        mark("panel: found", panel.lines("server found")[-1], "| rows:", len(panel.lines("server row")))
        wait_for(panel.code, "the code on the panel", 15)
        mark("panel: shows code", panel.code())
        wait_for(lambda: card(ha, panel.ident), "the discovery card", 30)
        flow = card(ha, panel.ident)
        mark("home assistant: card", flow["step_id"], json.dumps(flow["context"].get("title_placeholders")))
        code = panel.code()
        wrong = f"{(int(code) + 1) % 10**6:06d}"
        refused = ha.rest("POST", f"/api/config/config_entries/flow/{flow['flow_id']}", {"code": wrong})
        mark("home assistant: wrong code ->", refused.get("errors"))
        done = ha.rest("POST", f"/api/config/config_entries/flow/{flow['flow_id']}", {"code": code, "area": area})
        if done.get("type") != "create_entry":
            raise HAError(f"the right code did not add the panel: {done}")
        mark("home assistant: added", done["title"])
        wait_for(lambda: panel.lines("login arrived"), "the login on the panel", 10)
        mark("panel:", panel.lines("login arrived")[-1])
        wait_for(lambda: panel.lines("connected"), "the panel signing in with its own login", 30)
        mark("panel: signed in with its own login")
        wait_for(panel.tile, "the first screen on the panel", 60)
        node = panel.tile()
        mark("panel: first screen arrived, tile", node)
        mark("tap:", tap_switches(ha, panel, node, entity))
    except BaseException:
        panel.stop()
        raise
    if not keep:
        panel.stop()
    return panel


def moved(home: Home, panel: JoiningPanel, entity: str, port: int) -> None:
    """Home Assistant restarts where the panel's stored address no longer answers; the panel finds it by its id.

    A lab pod cannot change its IP address, so the broker's port changes instead: the same stale endpoint."""
    settings = home.dir / ".storage" / "lumilang.local_broker"
    home.stop()
    stored = json.loads(settings.read_text())
    stored["data"]["port"] = port
    settings.write_text(json.dumps(stored))
    connects, start = len(panel.lines("connected")), time.monotonic()
    home.start()
    say(f"[moved +{time.monotonic() - start:5.1f} s] home assistant: running again, its broker now on port {port}")
    wait_for(lambda: panel.lines("rediscovered"), "the panel finding the server again", 90)
    say(f"[moved +{time.monotonic() - start:5.1f} s] panel:", panel.lines("rediscovered")[-1])
    wait_for(lambda: len(panel.lines("connected")) > connects, "the panel signed in again", 30)
    say(f"[moved +{time.monotonic() - start:5.1f} s] panel: signed in again with its own login, no user step")
    node = panel.tile()
    wait_for(lambda: home.ha.state(entity)["state"] in ("on", "off"), "the entity back", 60)
    say(f"[moved +{time.monotonic() - start:5.1f} s] tap:", tap_switches(home.ha, panel, node, entity))


def relay(target: tuple[str, int]) -> int:
    """A stranger's TCP relay to `target`, as an attacker on the LAN would run one; its port."""
    listener = socket.create_server(("", 0))

    def pipe(source: socket.socket, sink: socket.socket) -> None:
        with source, sink, contextlib.suppress(OSError):
            while data := source.recv(4096):
                sink.sendall(data)

    def serve() -> None:
        while True:
            panel, _address = listener.accept()
            server = socket.create_connection(target)
            threading.Thread(target=pipe, args=(panel, server), daemon=True).start()
            threading.Thread(target=pipe, args=(server, panel), daemon=True).start()

    threading.Thread(target=serve, daemon=True).start()
    return listener.getsockname()[1]


def fake_server(home: Home, panel: JoiningPanel) -> None:
    """A fake answer with the server's id, relaying to it, is refused by the panel's check; the real one passes."""
    from zeroconf import ServiceInfo, Zeroconf

    server_id = json.loads((home.dir / ".storage" / "lumilang.lan").read_text())["data"]["id"]
    rows = json.loads((home.dir / ".storage" / "lumilang.wslink").read_text())["data"].values()
    key = next(row[3] for row in rows if len(row) > 3 and row[2] == panel.ident)  # read, never printed
    (host, port, txt), *_ = panel_emulator.browse(10, server_id)
    fake_port = relay((host, port))
    zc = Zeroconf()
    name = f"Fake {server_id}.{panel_emulator.SERVICE}"
    fake = ServiceInfo(panel_emulator.SERVICE, name, port=fake_port, properties=txt, addresses=[socket.inet_aton(host)])
    zc.register_service(fake)
    try:
        start = time.monotonic()
        found: dict[int, str] = {}
        for _ in range(5):  # a responder answers one query a second at most: gather until both are seen
            found |= {p: h for h, p, _t in panel_emulator.browse(10, server_id)}
            if {port, fake_port} <= found.keys():
                break
        rows = [f"{h}:{p}" for p, h in found.items()]
        say(f"[fake +{time.monotonic() - start:5.1f} s] rows for the server id:", rows)
        if fake_port not in found:
            raise RuntimeError("the fake record was not seen")
        verdicts = {p: panel_emulator.proven(panel.ident, h, p, server_id, key) for p, h in found.items()}
        say(
            f"[fake +{time.monotonic() - start:5.1f} s] panel check:",
            {
                f"{'relay' if p == fake_port else 'real'} :{p}": "accepted" if ok else "refused"
                for p, ok in verdicts.items()
            },
        )
        if verdicts != {port: True, fake_port: False}:
            raise RuntimeError(f"the panel's check did not tell the relay from the server: {verdicts}")
    finally:
        zc.unregister_service(fake)
        zc.close()


def announced() -> tuple[str, int, dict[str, str]]:
    """The record as a panel that starts now sees it (a fresh cache), once it names the TCP broker."""
    for _ in range(15):
        with contextlib.suppress(SystemExit):
            return panel_emulator.browse(1)[0]
    raise RuntimeError("Home Assistant never announced its TCP broker")


def hall(ha: HA, entity: str) -> str:
    """A Hall area holding `entity`; its id."""
    area = ha.ws(type="config/area_registry/create", name="Hall")["area_id"]
    ha.ws(type="config/entity_registry/update", entity_id=entity, area_id=area)
    return area


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--ha-port", type=int, default=8123)
    ap.add_argument("--mqtt-port", type=int, default=1883)
    ap.add_argument("--online-ok", action="store_true", help="skip the offline check (to debug the script itself)")
    args = ap.parse_args()
    work = Path(args.workdir)
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    say("outbound:", "not checked (--online-ok)" if args.online_ok else outbound_blocked())
    home = Home(work, args.ha_port)
    with (home.dir / "configuration.yaml").open("a") as config:
        config.write(EXTRA)
    try:
        home.start()
        ha = home.ha
        say("home assistant: running, version", ha.rest("GET", "/api/config")["version"])
        ready = local_broker(ha, args.mqtt_port)
        say("broker: LumiLang's own,", ready["reason"], ready["description_placeholders"]["uri"])
        start = time.monotonic()
        host, port, _txt = announced()
        say(f"[announce +{time.monotonic() - start:5.1f} s] the record names the TCP broker at {host}:{port}")
        entity = "switch.hall_light"
        area = hall(ha, entity)
        join_once(ha, work, area, entity, "new panel")
        panel = join_once(ha, work, area, entity, "reset panel", keep=True)
        try:
            moved(home, panel, entity, args.mqtt_port + 1)
        finally:
            panel.stop()
        fake_server(home, panel)
        entries = [e["title"] for e in ha.rest("GET", "/api/config/config_entries/entry") if e["domain"] == "lumilang"]
        say("proof: passed; entries", entries)
    except (HAError, TimeoutError, RuntimeError) as err:
        sys.exit(f"FAILED: {err}")
    finally:
        home.stop()


if __name__ == "__main__":
    main()
