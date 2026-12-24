"""The local setup end to end, offline: Home Assistant with this checkout, a broker on the home network, and a panel.

    python scripts/local_e2e.py serve --workdir DIR            # HA with the local broker on, one panel login printed
    python scripts/local_e2e.py prove --workdir DIR [--broker local|mosquitto] [--render-harness PATH]
        [--firmware DIR [--websocket] | --linux-panel EXE]

`prove` checks that no internet is reachable, starts HA (`$HASS_BIN`, pip skipped), turns on the chosen broker, makes
an install link, starts the panel that link installed: scripts/panel_emulator.py, or with `--firmware DIR` the
firmware's own esp32c3 image under QEMU (given the link over its serial console, plain MQTT or with `--websocket`
ws://), or with `--linux-panel` the firmware's panel code built for Linux. It then shows: the panel is adopted and
gets a screen, a tap changes an entity, a state change reaches the panel, and these survive a broker restart, a Home
Assistant restart and (firmware panels) the panel's own restart. Each step prints one line with its time; the first
failure stops it with a non-zero exit.
"""

from __future__ import annotations

import argparse
import getpass
import itertools
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from typing import Any

USER = getpass.getuser()  # Mosquitto started by root drops to an account that may not read its files
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
from ha import HA, HAError, wait_for  # noqa: E402

CONFIG = """homeassistant:
  name: Local test home
  latitude: 0
  longitude: 0
  elevation: 0
  unit_system: metric
  time_zone: UTC
  country: DE
  language: en
http:
  server_port: {ha_port}
api:
config:
onboarding:
input_boolean:
  hall_light_power:
    name: Hall light power
template:
  - switch:
      - name: Hall light
        unique_id: hall_light
        default_entity_id: switch.hall_light
        state: "{{{{ is_state('input_boolean.hall_light_power', 'on') }}}}"
        turn_on: {{action: input_boolean.turn_on, target: {{entity_id: input_boolean.hall_light_power}}}}
        turn_off: {{action: input_boolean.turn_off, target: {{entity_id: input_boolean.hall_light_power}}}}
network:
logger:
  default: warning
  logs:
    custom_components.lumilang: {log_level}
"""


def say(*parts: Any) -> None:
    print(time.strftime("%H:%M:%S"), *parts, flush=True)


def since(start: float) -> str:
    return f"({time.monotonic() - start:.1f} s)"


def outbound_blocked() -> str:
    """Why nothing on the internet answers; exits if something does."""
    try:
        socket.getaddrinfo("pypi.org", 443)
    except OSError as err:
        dns = f"DNS refused ({err})"
    else:
        dns = "DNS answered"
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=5).close()
    except OSError as err:
        return f"{dns}; TCP to 1.1.1.1:443 failed ({type(err).__name__}: {err})"
    sys.exit("outbound internet is reachable: block it first (the test is meant to run offline)")


def lan_address() -> str:
    """This machine's address on its network, as the panel dials it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("10.255.255.255", 1))  # no packet leaves: this only picks the interface
            return probe.getsockname()[0]
        except OSError:
            return socket.gethostbyname(socket.gethostname())


class Home:
    """One Home Assistant process on a config folder that survives its restarts."""

    def __init__(self, workdir: Path, ha_port: int) -> None:
        self.dir, self.port = workdir / "config", ha_port
        self.proc: subprocess.Popen | None = None
        self.ha = HA(f"http://127.0.0.1:{ha_port}")
        if not (self.dir / "configuration.yaml").exists():
            (self.dir / "custom_components").mkdir(parents=True)
            level = os.environ.get("LUMILANG_LOG", "info")
            (self.dir / "configuration.yaml").write_text(CONFIG.format(ha_port=ha_port, log_level=level))
            (self.dir / "custom_components" / "lumilang").symlink_to(ROOT / "custom_components" / "lumilang")

    def start(self) -> None:
        log = open(self.dir.parent / "ha.log", "a")  # noqa: SIM115
        hass = os.environ.get("HASS_BIN", "hass")
        self.proc = subprocess.Popen([hass, "-c", str(self.dir), "--skip-pip"], stdout=log, stderr=subprocess.STDOUT)
        wait_for(self._answers, "Home Assistant answering", timeout=240)
        if not self.ha.token:
            self.ha.token = onboard(self.ha)
        wait_for(lambda: self.ha.rest("GET", "/api/config")["state"] == "RUNNING", "Home Assistant started", 180)

    def _answers(self) -> bool:
        if self.proc and self.proc.poll() is not None:
            sys.exit(f"Home Assistant exited: see {self.dir.parent / 'ha.log'}")
        self.ha.rest("GET", "/api/") if self.ha.token else HA(self.ha.url).rest("GET", "/api/onboarding")
        return True

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            self.proc.wait(120)
        self.proc = None


def onboard(ha: HA) -> str:
    """The owner and every onboarding step, then a long-lived token; no MQTT."""
    client = ha.url + "/"
    user = {"client_id": client, "name": "Owner", "username": "owner", "password": secrets.token_urlsafe(24)}
    code = ha.rest("POST", "/api/onboarding/users", {**user, "language": "en"})["auth_code"]
    grant = {"grant_type": "authorization_code", "code": code, "client_id": client}
    ha.token = ha.rest("POST", "/auth/token", form=grant)["access_token"]
    for step in ("core_config", "analytics"):
        ha.rest("POST", f"/api/onboarding/{step}", {})
    ha.rest("POST", "/api/onboarding/integration", {"client_id": client, "redirect_uri": client})
    return ha.ws(type="auth/long_lived_access_token", client_name="local-e2e", lifespan=1)


def flow(ha: HA, *answers: dict[str, Any]) -> dict[str, Any]:
    """Start LumiLang's config flow and answer each step in turn; the last result."""
    step = ha.flow("", {"handler": "lumilang"})
    for answer in answers:
        step = ha.flow(f"/{step['flow_id']}", answer)
    return step


def local_broker(ha: HA, port: int, on: bool = True) -> dict[str, Any]:
    return flow(ha, {"next_step_id": "esp"}, {"next_step_id": "local_broker"}, {"enabled": on, "port": port})


class Mosquitto:
    """A plain local Mosquitto with logins, as Home Assistant's own broker (the add-on's role)."""

    def __init__(self, workdir: Path, port: int) -> None:
        # $MOSQUITTO_DIR: a packaged, confined Mosquitto may read only files directly in /etc/mosquitto
        self.dir, self.port, self.proc = Path(os.environ.get("MOSQUITTO_DIR") or workdir), port, None
        self.conf, self.passwd = self.dir / f"e2e-{port}.conf", self.dir / f"e2e-{port}.passwd"
        self.passwd.write_text("")
        self.passwd.chmod(0o600)
        self.conf.write_text(
            f"listener {port}\nallow_anonymous false\npassword_file {self.passwd}\nuser {USER}\n"
            f"listener {port + 1}\nprotocol websockets\n"  # `--websocket`: the panel dials this one
        )

    def login(self, user: str, password: str) -> None:
        subprocess.run(["mosquitto_passwd", "-b", str(self.passwd), user, password], check=True, capture_output=True)
        if self.proc:
            self.proc.send_signal(signal.SIGHUP)  # reads the password file again

    def start(self) -> None:
        log = open(self.dir / f"e2e-{self.port}.log", "a")  # noqa: SIM115
        self.proc = subprocess.Popen(["mosquitto", "-c", str(self.conf)], stdout=log, stderr=log)
        time.sleep(1)

    def stop(self) -> None:
        if self.proc:
            self.proc.terminate()
            self.proc.wait(30)
            self.proc = None

    def remove(self) -> None:
        self.stop()
        for path in (self.conf, self.passwd, self.dir / f"e2e-{self.port}.log"):
            path.unlink(missing_ok=True)


class Panel:
    """scripts/panel_emulator.py as the panel an install link made: its own id, the link's login and claim."""

    def __init__(self, workdir: Path, link: dict[str, Any], host: str, port: int, harness: str | None) -> None:
        self.ident = secrets.token_hex(16)
        self.out, self.fifo = workdir / "panel", workdir / "panel.fifo"
        self.out.mkdir(exist_ok=True)
        if not self.fifo.exists():
            os.mkfifo(self.fifo)
        self.log = workdir / "panel.log"
        mqtt = link["mqtt"]
        env = {**os.environ, "MQTT_HOST": host, "MQTT_PORT": str(port)}
        env |= {"MQTT_USER": mqtt["id"], "MQTT_PASS": mqtt["pass"]}
        cmd = [sys.executable, str(ROOT / "scripts" / "panel_emulator.py"), self.ident, "--client-id", self.ident]
        cmd += [f"--claim={link['claim']}", "--name", link["name"]]  # `=`: a claim may start with "-"
        cmd += ["--commands", str(self.fifo), "--out", str(self.out)]
        if harness:
            cmd += ["--render-harness", harness]
        self.harness = harness
        self.proc = subprocess.Popen(cmd, env=env, stdout=open(self.log, "w"), stderr=subprocess.STDOUT)  # noqa: SIM115
        # read-write: opening for writing alone blocks for ever when the emulator exits before it reads
        self.writer = os.fdopen(os.open(self.fifo, os.O_RDWR), "w")

    def lines(self, word: str) -> list[str]:
        if self.proc.poll() is not None:
            raise RuntimeError(f"the panel emulator exited ({self.proc.returncode}): {self.log.read_text()[-400:]}")
        return [ln for ln in self.log.read_text().splitlines() if f" {word}" in ln]

    def adopted(self) -> str | None:
        found = self.lines("adopted")
        return found[-1].split(" ", 1)[1] if found else None

    def connects(self) -> int:
        return len(self.lines("connected"))

    def activity(self) -> int:
        return len(self.lines("doc")) + len(self.lines("state"))

    def _doc(self) -> dict[str, Any]:
        return json.loads((self.out / "doc.json").read_text())

    def tile(self) -> str | None:
        rendered = self.lines("rendered")  # also raises once the emulator has exited
        if not (self.out / "doc.json").exists() or (self.harness and not rendered):
            return None
        return tappable(self._doc()["root"], self._doc().get("components") or {})

    def tap(self, node: str) -> None:
        self.writer.write(f"tap {node}\n")
        self.writer.flush()

    def shows(self, node: str, state: str) -> bool:
        view = json.loads((self.out / "state.json").read_text())
        return view.get(f"{node}.on") == (1 if state == "on" else 0)

    def picture(self) -> str:
        shot = self.out / "latest.png"
        return f"picture {shot}" if shot.exists() else "no picture (no --render-harness)"

    def stop(self) -> None:
        self.writer.close()
        self.proc.terminate()


class TreePanel:
    """A panel running the firmware's own code, read through its laid-out tree (`@@W` records)."""

    def _tree(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    def restart(self) -> None:
        """A power cut and boot; its log starts again, so connects() counts from zero."""
        raise NotImplementedError

    def activity(self) -> int:
        return hash(json.dumps([(w["name"], w["text"]) for w in self._tree()]))

    def tile(self) -> str | None:
        return next((w["name"] for w in self._tree() if re.fullmatch(r"t\d+", w["name"] or "")), None)

    def shows(self, node: str, state: str) -> bool:
        tree = self._tree()
        start = next(n for n, w in enumerate(tree) if w["name"] == node)
        inside = itertools.takewhile(lambda w: w["depth"] > tree[start]["depth"], tree[start + 1 :])
        return any(w["text"] == state.capitalize() for w in inside)  # the tile's own "On" or "Off" label


class QemuPanel(TreePanel):
    """The firmware's own image under QEMU (the firmware repository's panel/tools/espsim.py), given the link by its
    serial console as the install page's console route does; the broker is forwarded to the guest's 10.0.2.100."""

    def __init__(
        self, workdir: Path, link: dict[str, Any], host: str, port: int, firmware: str, path: str | None
    ) -> None:
        self.dir, self.log = Path(firmware), Path(firmware) / "panel" / ".sim" / "serial.log"
        self.work = workdir
        self.env = {
            **os.environ,
            "SIM_NET": f"user,restrict=on,guestfwd=tcp:10.0.2.100:{port}-cmd:socat - TCP:{host}:{port}",
        }
        self.espsim("start")
        self.espsim("wait-boot", "--timeout", "180")
        mqtt = link["mqtt"]
        for line in (f"keep set mqtt-link id {mqtt['id']}", f"keep secret mqtt-link pass {mqtt['pass']}"):
            self.espsim("send", line, quiet=True)
        self.espsim("send", f"keep secret mqtt-link claim {link['claim']}", quiet=True)
        uri = f"mqtt://10.0.2.100:{port}" if path is None else f"ws://10.0.2.100:{port}{path}"
        self.espsim("send", f"keep set mqtt-link uri {uri}", quiet=True)  # last: it starts the link
        self.espsim("restart")
        self.espsim("wait-boot", "--timeout", "180")

    def espsim(self, *argv: str, quiet: bool = False) -> str:
        done = subprocess.run(
            [sys.executable, str(self.dir / "panel" / "tools" / "espsim.py"), *argv],
            cwd=self.dir,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=240,
            check=False,
        )
        if done.returncode and not quiet:
            raise RuntimeError(f"espsim {argv[0]} failed: {done.stderr[-300:]}")
        return done.stdout

    def restart(self) -> None:
        shutil.copy(self.log, self.work / "serial.before-restart.log")  # espsim's start empties it
        self.espsim("restart")
        self.espsim("wait-boot", "--timeout", "180")

    def _serial(self) -> list[str]:
        return self.log.read_text(errors="replace").splitlines() if self.log.exists() else []

    def adopted(self) -> str | None:
        found = [ln for ln in self._serial() if "mqtt-link: adopted" in ln]
        return found[-1].strip() if found else None

    def connects(self) -> int:
        return sum('@@MQTT {"up":true' in ln for ln in self._serial())

    def _tree(self) -> list[dict[str, Any]]:
        return json.loads(self.espsim("tree", "--json"))

    def tap(self, node: str) -> None:
        self.espsim("click", node)

    def picture(self) -> str:
        shot = self.work / "qemu.png"
        self.espsim("shot", str(shot))
        return f"picture {shot}"

    def stop(self) -> None:
        self.espsim("stop", quiet=True)


class LinuxPanel(TreePanel):
    """The firmware's panel code built for Linux (lumilang-android's panel-selftest with the env's command-file
    patch), provisioned from its environment as the phone app is; plain MQTT only, its client has no ws:// transport."""

    def __init__(self, workdir: Path, link: dict[str, Any], host: str, port: int, exe: str) -> None:
        self.exe, self.dir = exe, workdir / "linux-panel"
        (self.dir / "data").mkdir(parents=True, exist_ok=True)
        (self.dir / "out").mkdir(exist_ok=True)
        self.log, self.cmd = self.dir / "panel.log", self.dir / "cmd"
        mqtt = link["mqtt"]
        self.provision = {
            "PANEL_PROVISION_URI": f"mqtt://{host}:{port}",
            "PANEL_PROVISION_ID": mqtt["id"],
            "PANEL_PROVISION_PASS": mqtt["pass"],
            "PANEL_PROVISION_CLAIM": link["claim"],
        }
        self.proc: subprocess.Popen | None = None
        self.claim = self.dir / "data" / "keep" / "mqtt-link" / "!claim"
        self._start(self.provision)
        wait_for(self.claim.exists, "the claim in the Linux panel's keep", 30)

    def _start(self, provision: dict[str, str]) -> None:
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env |= {"PANEL_DATA_DIR": str(self.dir / "data"), "PANEL_RUN_S": "864000", "PANEL_CMD_FILE": str(self.cmd)}
        env |= {"PANEL_IDENT_SEED": self.dir.name, "PANEL_W": "480", "PANEL_H": "480", **provision}
        self.cmd.unlink(missing_ok=True)
        out = open(self.log, "a")  # noqa: SIM115
        self.proc = subprocess.Popen([self.exe, str(self.dir / "out")], env=env, stdout=out, stderr=subprocess.STDOUT)

    def restart(self) -> None:
        self.stop()
        self.log.rename(self.log.with_suffix(".log.before-restart"))
        self._start({})  # its keep holds the link: a power cut, not a new install

    def _lines(self) -> list[str]:
        if self.proc and self.proc.poll() is not None:
            raise RuntimeError(f"the Linux panel exited ({self.proc.returncode}): {self.log.read_text()[-400:]}")
        return self.log.read_text(errors="replace").splitlines() if self.log.exists() else []

    def adopted(self) -> str | None:
        # this build logs no ESP_LOGI line, so mqtt-link's "adopted" shows only as the claim it erased
        return "claim erased from its keep" if self.connects() and not self.claim.exists() else None

    def connects(self) -> int:
        return sum('@@MQTT {"up":true' in ln for ln in self._lines())

    def _run(self, *lines: str) -> str:
        """Queue commands on the panel's command file (one a frame) and return the log they wrote."""
        done = self.dir / f"done.{time.monotonic_ns()}"
        wait_for(lambda: not self.cmd.exists(), "the panel taking its previous commands", 10)
        mark = self.log.stat().st_size
        staged = self.dir / "cmd.staged"
        staged.write_text("\n".join([*lines, f"done {done}"]) + "\n")
        staged.rename(self.cmd)
        wait_for(lambda: self._lines() is not None and done.exists(), "the panel running its commands", 10)
        done.unlink()
        return self.log.read_bytes()[mark:].decode(errors="replace")

    def _tree(self) -> list[dict[str, Any]]:
        body = self._run("tree").split("@@TREE_BEGIN", 1)[-1].split("@@TREE_END", 1)[0]
        return [json.loads(line[4:]) for line in body.splitlines() if line.startswith("@@W ")]

    def tap(self, node: str) -> None:
        box = next(w for w in self._tree() if w["name"] == node)
        self._run(f"touch {box['cx']} {box['cy']} 1", "wait 3", f"touch {box['cx']} {box['cy']} 0", "wait 3")

    def picture(self) -> str:
        shot = self.dir / "linux.png"
        self._run(f"shot {shot}")
        return f"picture {shot}"

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(30)
        self.proc = None


def token_of(url: str) -> dict[str, Any]:
    import base64

    raw = url.split("#t=", 1)[1]
    return json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))


def tappable(node: dict[str, Any], components: dict[str, Any]) -> str | None:
    """The first node with a tap, or a component instance (a tile: the emulator taps its root), depth first."""
    if node.get("id") and ((node.get("on") or {}).get("tap") or node.get("type") in components):
        return node["id"]
    return next((found for kid in node.get("children", []) if (found := tappable(kid, components))), None)


def prove(args: argparse.Namespace) -> None:
    work = Path(args.workdir)
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    say("outbound:", "not checked (--online-ok)" if args.online_ok else outbound_blocked())
    host = lan_address()
    home = Home(work, args.ha_port)
    mosquitto = Mosquitto(work, args.mqtt_port) if args.broker == "mosquitto" else None
    panel: Panel | TreePanel | None = None
    try:
        ha_pass = secrets.token_hex(12)
        if mosquitto:
            mosquitto.login("homeassistant", ha_pass)
            mosquitto.start()
        home.start()
        ha = home.ha
        say("home assistant: running, version", ha.rest("GET", "/api/config")["version"])
        if mosquitto:
            step = ha.flow("", {"handler": "mqtt"})
            login = {"broker": host, "port": args.mqtt_port, "username": "homeassistant", "password": ha_pass}
            step = ha.flow(f"/{step['flow_id']}", login)
            picked = flow(ha, {"next_step_id": "esp"}, {"next_step_id": "ha_mqtt"})  # LumiLang set up on it
            say("broker: Home Assistant's MQTT on Mosquitto", host, args.mqtt_port, step["type"], picked["reason"])
        else:
            ready = local_broker(ha, args.mqtt_port)
            say("broker: LumiLang's own,", ready["reason"], ready["description_placeholders"]["uri"])
        hall, entity = hall_with_light(ha), "switch.hall_light"
        made = ha.ws(type="lumilang/install/link", name="Hall panel", area_id=hall)
        link = token_of(made["url"])
        installed = time.monotonic()
        say("install link:", made["broker"], link["mqtt"]["uri"], "login", link["mqtt"]["id"], "(secret not shown)")
        if mosquitto:  # a typed broker: the owner gives the panel a login, as the install page asks
            link["mqtt"]["pass"] = secrets.token_urlsafe(18)
            mosquitto.login(link["mqtt"]["id"], link["mqtt"]["pass"])
        port = int(link["mqtt"]["uri"].rsplit(":", 1)[1])
        address = link["mqtt"]["uri"].split("//")[1].rsplit(":", 1)[0]
        if args.firmware:
            path = None
            if args.websocket:
                port, path = (port + 1, "/mqtt") if mosquitto else (args.ha_port, "/api/lumilang/mqtt")
            panel = QemuPanel(work, link, address, port, args.firmware, path)
            say(
                f"panel: the firmware under QEMU, dialling {'mqtt' if path is None else 'ws'}://, link given by console"
            )
        elif args.linux_panel:
            panel = LinuxPanel(work, link, address, port, args.linux_panel)
            say("panel: the firmware's panel code on Linux, dialling mqtt://, link given by its environment")
        else:
            panel = Panel(work, link, address, port, args.render_harness)
        wait_for(panel.adopted, "the panel adopted", 120)
        entries = [e for e in ha.rest("GET", "/api/config/config_entries/entry") if e["domain"] == "lumilang"]
        say("adopted:", [e["title"] for e in entries], "|", panel.adopted(), since(installed))
        wait_for(panel.tile, "a screen with a tile on the panel", 90)
        node = panel.tile()
        say("screen: drawn, tile", node, "install link to first screen", since(installed))

        def light_is() -> str:
            return ha.state(entity)["state"]

        def settled() -> bool:
            """No new document or state for 2 s: Home Assistant has finished sending the first screen."""
            seen = panel.activity()
            time.sleep(2)
            return seen == panel.activity()

        def tap_changes(before: str) -> None:
            wait_for(settled, "the screen settled", 30)
            for attempt in range(1, 7):  # after a restart Home Assistant's own client may still be reconnecting
                tapped = time.monotonic()
                panel.tap(node)
                try:
                    wait_for(lambda: light_is() != before, f"tap on {node} changing {entity}", 10)
                    break
                except TimeoutError:
                    if attempt == 6:
                        raise
                    say("tap: no change yet, tapping again")
            say("tap:", node, "->", entity, before, "->", light_is(), "tap to Home Assistant state", since(tapped))

        def panel_shows(state: str) -> bool:
            return panel.shows(node, state)

        def ha_reaches_panel() -> None:
            # the panel first draws what the tap did; a toggle sent before that would race it
            wait_for(lambda: panel_shows(light_is()), "the panel drawing the tap's result", 30)
            before = light_is()
            toggled = time.monotonic()
            ha.call("switch.toggle", entity_id=entity)
            try:
                wait_for(lambda: light_is() != before and panel_shows(light_is()), "the panel drawing the toggle", 30)
            except TimeoutError as err:
                raise TimeoutError(f"{err}; {entity} is {light_is()}") from None
            say("state:", entity, before, "->", light_is(), "in Home Assistant; the panel draws it", since(toggled))

        tap_changes(light_is())
        ha_reaches_panel()
        # turning the local broker off closes its TCP port only: the WebSocket on HA's port stays, by design
        if mosquitto or not args.websocket:
            connects, cut = panel.connects(), time.monotonic()
            if mosquitto:
                mosquitto.stop()
                mosquitto.start()
            else:
                local_broker(ha, args.mqtt_port, on=False)
                local_broker(ha, args.mqtt_port)
            wait_for(lambda: panel.connects() > connects, "the panel back after the broker restart", 90)
            say("broker restart: the panel reconnected", since(cut))
            time.sleep(2)
            tap_changes(light_is())
            ha_reaches_panel()
        connects = panel.connects()
        home.stop()
        say("home assistant: stopped")
        home.start()
        say("home assistant: running again")
        if not mosquitto:  # its broker restarted with it: the panel dials again
            back = time.monotonic()
            wait_for(lambda: panel.connects() > connects, "the panel back after the restart", 120)
            say("home assistant restart: the panel reconnected", since(back))
        wait_for(lambda: ha.state(f"{entity}")["state"] in ("on", "off"), "the entity back", 60)
        time.sleep(3)
        tap_changes(light_is())
        ha_reaches_panel()
        if isinstance(panel, TreePanel):
            cut = time.monotonic()
            panel.restart()
            wait_for(panel.connects, "the panel back after its own restart", 120)
            wait_for(panel.tile, "its screen back", 60)
            say("panel restart: the panel reconnected and drew its screen", since(cut))
            tap_changes(light_is())
            ha_reaches_panel()
        say("proof: passed;", panel.picture())
    finally:
        if panel:
            panel.stop()
        home.stop()
        if mosquitto:
            mosquitto.remove()


def hall_with_light(ha: HA) -> str:
    """A Hall area holding the configuration's switch.hall_light; its id."""
    hall = ha.ws(type="config/area_registry/create", name="Hall")["area_id"]
    ha.ws(type="config/entity_registry/update", entity_id="switch.hall_light", area_id=hall)
    return hall


def serve(args: argparse.Namespace) -> None:
    work = Path(args.workdir)
    work.mkdir(parents=True, exist_ok=True)
    home = Home(work, args.ha_port)
    home.start()
    ready = local_broker(home.ha, args.mqtt_port)
    made = home.ha.ws(type="lumilang/install/link", name="Test panel", area_id=hall_with_light(home.ha))
    link = token_of(made["url"])
    out = {
        "tcp": ready["description_placeholders"]["uri"],
        "ws": f"ws://{lan_address()}:{args.ha_port}/api/lumilang/mqtt",
    }
    out |= {"account": link["mqtt"]["id"], "password": link["mqtt"]["pass"], "claim": link["claim"]}
    (work / "login.json").write_text(json.dumps(out, indent=1))
    say("serving; login in", work / "login.json")
    try:
        while home.proc and home.proc.poll() is None:
            time.sleep(5)
    finally:
        home.stop()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=["serve", "prove"])
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--broker", choices=["local", "mosquitto"], default="local")
    ap.add_argument("--ha-port", type=int, default=8123)
    ap.add_argument("--mqtt-port", type=int, default=1883)
    ap.add_argument("--online-ok", action="store_true", help="skip the offline check (to debug the script itself)")
    ap.add_argument("--render-harness", help="the engine's lumilang/render_harness/build/render_harness")
    ap.add_argument("--firmware", help="a firmware checkout whose panel/build holds an esp32c3 QEMU image: the panel")
    ap.add_argument("--linux-panel", help="lumilang-android's panel-selftest, patched with the command file: the panel")
    ap.add_argument("--websocket", action="store_true", help="the firmware dials the broker over ws://")
    args = ap.parse_args()
    if args.websocket and not args.firmware:
        ap.error("--websocket needs --firmware")
    if args.firmware and args.linux_panel:
        ap.error("--firmware and --linux-panel name two panels; give one")
    try:
        (serve if args.command == "serve" else prove)(args)
    except (HAError, TimeoutError) as err:
        sys.exit(f"FAILED: {err}")


if __name__ == "__main__":
    main()
