"""The local setup end to end, offline: Home Assistant with this checkout, its own panel server, and a panel.

    python scripts/local_e2e.py serve --workdir DIR            # HA, one panel login printed
    python scripts/local_e2e.py prove --workdir DIR [--render-harness PATH] [--firmware DIR | --linux-panel EXE]

`prove` checks that no internet is reachable, starts HA (`$HASS_BIN`, pip skipped), makes an install link and starts
the panel that link installed: scripts/panel_emulator.py, or with `--firmware DIR` the firmware's own esp32c3 image
under QEMU, or with `--linux-panel` the firmware's panel code built for Linux (its plugin/host/live_panel.py). It then
shows: the panel is adopted and gets a screen, a tap changes an entity, a state change reaches the panel, and these
survive a Home Assistant restart and (firmware panels) the panel's own restart. Each step prints one line with its
time; the first failure stops it with a non-zero exit. scripts/lan_e2e.py proves the pairing with a code.
"""

from __future__ import annotations

import argparse
import contextlib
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
import threading
import time
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
from ha import HA, HAError, wait_for  # noqa: E402

PATH = "/api/lumilang/mqtt"  # wslink.PATH: the one way in for a panel
CONFIG = """homeassistant:
  name: {name}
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
zeroconf:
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

    def __init__(self, workdir: Path, ha_port: int, name: str = "Local test home") -> None:
        self.dir, self.port = workdir / "config", ha_port
        self.proc: subprocess.Popen | None = None
        self.ha = HA(f"http://127.0.0.1:{ha_port}")
        if not (self.dir / "configuration.yaml").exists():
            (self.dir / "custom_components").mkdir(parents=True)
            level = os.environ.get("LUMILANG_LOG", "info")
            (self.dir / "configuration.yaml").write_text(CONFIG.format(ha_port=ha_port, log_level=level, name=name))
            (self.dir / "custom_components" / "lumilang").symlink_to(ROOT / "custom_components" / "lumilang")

    def start(self) -> None:
        log = open(self.dir.parent / "ha.log", "a")  # noqa: SIM115
        hass = os.environ.get("HASS_BIN", "hass")
        self.proc = subprocess.Popen([hass, "-c", str(self.dir), "--skip-pip"], stdout=log, stderr=subprocess.STDOUT)
        wait_for(self._answers, "Home Assistant answering", timeout=240)
        if not self.ha.token:
            self.ha.token = onboard(self.ha)
        wait_for(lambda: self.ha.rest("GET", "/api/config")["state"] == "RUNNING", "Home Assistant started", 180)
        self.ha.flow("", {"handler": "lumilang"})  # opening Add integration is what loads LumiLang the first time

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
        env["MQTT_PATH"] = PATH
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

    def __init__(self, workdir: Path, link: dict[str, Any], host: str, port: int, firmware: str) -> None:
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
        uri = f"ws://10.0.2.100:{port}{PATH}"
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


class LivePanel(TreePanel):
    """The firmware's panel code as a Linux process (its plugin/host/live_panel.py): its own browse, pairing, TLS,
    MQTT client and screens; `kept` is what it would hold in flash. `authorities` is the PEM file of the public
    authorities it knows, in place of this machine's."""

    PHASES = (
        "looking",
        "no_network",
        "nothing",
        "outdated",
        "connecting",
        "unreachable",
        "code",
        "wrong_code",
        "new_code",
        "lost",
        "joined",
        "expired",
        "refused",
        "typing",
        "mistyped",
    )

    def __init__(self, workdir: Path, exe: str, seed: int, authorities: Path | None = None) -> None:
        self.exe, self.dir, self.log = exe, workdir / f"live-{seed}", []
        self.keep = self.dir / "keep" / "mqtt-link"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("MQTT_")}
        self.env |= {"CAP_KEEP_DIR": str(self.dir / "keep"), "PANEL_SEED": str(seed)}
        self.env |= {"PANEL_AUTHORITIES": str(authorities)} if authorities else {}
        self._start()

    def _start(self) -> None:
        self.log = []
        command = [self.exe, "480", "480"]
        self.proc = subprocess.Popen(
            command, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        )
        threading.Thread(target=self._read, args=(self.proc, self.log), daemon=True).start()
        wait_for(lambda: "@@LIVE" in self.log, "the panel's boot", 30)

    def _read(self, proc: subprocess.Popen, log: list[str]) -> None:
        with (self.dir / "panel.log").open("a") as out:
            for line in proc.stdout or ():
                log.append(line.rstrip("\n"))
                print(time.strftime("%H:%M:%S"), line, end="", file=out, flush=True)

    def stop(self) -> None:
        self.proc.kill()
        self.proc.wait(30)

    def restart(self) -> None:
        self.stop()
        self._start()

    def ask(self, command: str) -> list[str]:
        """One line typed at the panel; what it printed until it was done."""
        if self.proc.poll() is not None or self.proc.stdin is None:
            raise RuntimeError(f"the panel exited ({self.proc.returncode}): {self.log[-5:]}")
        mark = len(self.log)
        print(command, file=self.proc.stdin, flush=True)
        wait_for(lambda: "@@DONE" in self.log[mark:], f"the panel doing {command.split()[0]}", 20)
        return self.log[mark:]

    def _tree(self) -> list[dict[str, Any]]:
        """The nodes on the glass. The panel's log shares its stdout and can cut a line in two: then asked again."""

        def read() -> list[dict[str, Any]]:
            return [json.loads(line.partition("@@W ")[2]) for line in self.ask("tree") if "@@W " in line]

        for _ in range(4):
            with contextlib.suppress(json.JSONDecodeError):
                return read()
        return read()

    def says(self, words: str) -> bool:
        return any(words in (node["text"] or "") for node in self._tree() if not node["hidden"])

    def pairing(self, step: str = "") -> dict[str, Any]:
        """The pairing's state, after the step (`address`, `skip`, ...) a button of its screen would take."""
        line = next(line for line in self.ask(f"pair {step}".strip()) if line.startswith("@@PAIR"))
        state = json.loads(line.removeprefix("@@PAIR"))
        return {**state, "phase": self.PHASES[state["phase"]]}

    def code(self) -> str | None:
        return self.pairing()["code"] or None

    def kept(self, key: str) -> str | None:
        file = self.keep / key
        return file.read_text() if file.exists() else None

    def adopted(self) -> str | None:
        return "claim erased from its keep" if self.connects() and self.kept("!claim") is None else None

    def connects(self) -> int:
        return sum('@@MQTT {"up":true' in line for line in list(self.log))

    def tap(self, node: str) -> None:
        box = next(one for one in self._tree() if one["name"] == node)
        self.ask(f"tap {box['cx']} {box['cy']}")

    def picture(self) -> str:
        shot = self.dir / "live.png"
        self.ask(f"shot {shot}")
        return f"picture {shot}"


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
    panel: Panel | TreePanel | None = None
    try:
        home.start()
        ha = home.ha
        say("home assistant: running, version", ha.rest("GET", "/api/config")["version"])
        hall, entity = hall_with_light(ha), "switch.hall_light"
        made = ha.ws(type="lumilang/install/link", name="Hall panel", area_id=hall)
        link = token_of(made["url"])
        installed = time.monotonic()
        say("install link:", link["mqtt"]["uri"], "login", link["mqtt"]["id"], "(secret not shown)")
        where = urlsplit(link["mqtt"]["uri"])
        address, port = where.hostname or host, where.port or args.ha_port
        if args.firmware:
            panel = QemuPanel(work, link, address, port, args.firmware)
            say("panel: the firmware under QEMU, link given by console")
        elif args.linux_panel:
            panel = LivePanel(work, args.linux_panel, 1)
            mqtt = link["mqtt"]
            panel.ask(f"server ws://{mqtt['id']}:{mqtt['pass']}@{address}:{port}{PATH}#{link['claim']}")
            panel.restart()
            say("panel: the firmware's panel code on Linux, link given as its server line")
        else:
            panel = Panel(work, link, address, port, args.render_harness)
            say("panel: the emulator")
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
        connects = panel.connects()
        home.stop()
        say("home assistant: stopped")
        home.start()
        say("home assistant: running again")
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
    made = home.ha.ws(type="lumilang/install/link", name="Test panel", area_id=hall_with_light(home.ha))
    link = token_of(made["url"])
    out = {"ws": link["mqtt"]["uri"]}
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
    ap.add_argument("--ha-port", type=int, default=8123)
    ap.add_argument("--online-ok", action="store_true", help="skip the offline check (to debug the script itself)")
    ap.add_argument("--render-harness", help="the engine's lumilang/render_harness/build/render_harness")
    ap.add_argument("--firmware", help="a firmware checkout whose panel/build holds an esp32c3 QEMU image: the panel")
    ap.add_argument("--linux-panel", help="the firmware's live panel (its plugin/host/live_panel.py): the panel")
    args = ap.parse_args()
    if args.firmware and args.linux_panel:
        ap.error("--firmware and --linux-panel name two panels; give one")
    try:
        (serve if args.command == "serve" else prove)(args)
    except (HAError, TimeoutError) as err:
        sys.exit(f"FAILED: {err}")


if __name__ == "__main__":
    main()
