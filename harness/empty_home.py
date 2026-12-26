"""A Home Assistant as its first start leaves it (no user, broker, add-on or custom integration), and panels beside it.

`compose` runs the official image and each panel in a container of its own, so a panel finds Home Assistant by real
multicast from another address; `native` runs `$HASS_BIN` and the panels as processes here, for a host without docker.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time

from ha import HA, wait_for
from stack import HERE, NEWEST, ROOT, Stack, images, pinned

CODE = re.compile(r" code (\d{3}) (\d{3}) ")


class EmptyHome(Stack):
    """Stack without its seeded /config, onboarding and Mosquitto: a person does all of that, or nobody."""

    def __init__(self, backend: str = "auto") -> None:
        # On a page of its own port: a configured stack may run beside it. Native uses the port HA picks unconfigured.
        super().__init__(NEWEST, backend, ha_port=18223, install=None)

    def _compose(self, *args: str, check: bool = True, stdin: str | bytes | None = None) -> subprocess.CompletedProcess:
        text = not isinstance(stdin, bytes)
        return subprocess.run(
            self._command(*args), env=self._variables(), check=check, capture_output=True, text=text, input=stdin
        )

    @staticmethod
    def _command(*args: str) -> list[str]:
        return ["docker", "compose", "-f", str(HERE / "empty_home.yml"), "--profile", "panel", *args]

    def _variables(self) -> dict[str, str]:
        return {**os.environ, "HA_IMAGE": images(self.version)[0], "HA_PORT": str(self.ha_port)}

    def up(self) -> EmptyHome:
        self._choose_backend()
        self.workdir = Path(tempfile.mkdtemp(prefix="lumilang-empty-home-"))
        try:
            if self.backend == "compose":
                if not self._has(images(self.version)[0]):
                    self._fetch(pinned(self.version)[0])
                self._compose("down", "--volumes", "--remove-orphans")
                self._compose("up", "--detach", "homeassistant")
            else:
                self._native_up()
            wait_for(self._ready, "Home Assistant's first page", 300)
        except BaseException as err:
            err.add_note(self.log()[-4000:])
            self.down()
            raise
        return self

    def _native_up(self) -> tuple[str, int]:
        assert self.workdir is not None
        self.ha_port = 8123  # an empty Home Assistant has no configuration that could name another
        (self.workdir / "config").mkdir()
        self.logfile = (self.workdir / "stack.log").open("w")
        self._env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"} | {"TZ": "UTC"}
        command = [os.environ.get("HASS_BIN", "hass"), "-c", str(self.workdir / "config")]
        self.procs.append(subprocess.Popen(command, env=self._env, stdout=self.logfile, stderr=subprocess.STDOUT))
        return "", 0

    def restart_ha(self) -> None:
        if self.backend == "compose":
            super().restart_ha()
            return
        self._respawn(0)
        wait_for(self._answers, "Home Assistant answering again", 120)
        wait_for(lambda: HA(self.url, self.token).rest("GET", "/api/config")["state"] == "RUNNING", "it running", 120)

    def terminal(self, commands: str, download: Path) -> str:
        """Type `commands` as in Home Assistant's own terminal, with `download` as what their `wget -O` line fetches."""
        fetched = re.search(r"^wget -O (\S+) (\S+)$", commands, re.MULTILINE)
        assert fetched, f"the commands download nothing: {commands}"
        script = commands.replace(fetched[0], f"cat > {fetched[1]}")
        if self.backend == "compose":
            done = self._compose("exec", "-T", "homeassistant", "sh", "-ec", script, stdin=download.read_bytes())
            return done.stdout.decode()
        assert self.workdir is not None
        script = script.replace("/config", str(self.workdir / "config"))
        done = subprocess.run(["sh", "-ec", script], input=download.read_bytes(), check=True, capture_output=True)
        return done.stdout.decode()

    def panel(
        self, ident: str, *arguments: str, name: str = "Hall panel", login: dict[str, str] | None = None
    ) -> Panel:
        assert self.workdir is not None
        return Panel(self, ident, [ident, "--name", name, "--display", "480x480@160", *arguments], login or {})


class Panel:
    """scripts/panel_emulator.py on a machine of its own; `power_off` cuts it without a goodbye."""

    started = 0

    def __init__(self, home: EmptyHome, ident: str, arguments: list[str], login: dict[str, str]) -> None:
        Panel.started += 1
        assert home.workdir is not None
        self.home, self.ident, self.container = home, ident, f"lumilang-panel-{Panel.started}"
        self.log = home.workdir / f"panel-{Panel.started}.log"
        if home.backend == "compose":
            variables = [f"--env={key}" for key in login]  # by name: a value would show in the process list
            command = home._command("run", "--rm", "-T", "--no-deps", f"--name={self.container}", *variables, "panel")
        else:
            command = [sys.executable, str(ROOT / "scripts" / "panel_emulator.py")]
        environment = {**home._variables(), **login}
        self.process = subprocess.Popen(
            [*command, *arguments],
            env=environment,
            stdin=subprocess.PIPE,  # the emulator reads taps here and ends at its close
            stdout=self.log.open("w"),
            stderr=subprocess.STDOUT,
            text=True,
        )

    def said(self, word: str) -> list[str]:
        return [line for line in self.log.read_text().splitlines() if f" {word}" in line]

    def code(self) -> str:
        """The code on its glass now."""

        def shown() -> str | None:
            found = CODE.findall(self.log.read_text())
            return "".join(found[-1]) if found else None

        return wait_for(shown, f"a code on {self.ident}'s glass: {self.log.read_text()[-600:]}", 40)

    def document(self) -> dict | None:
        """What it draws now, asked of the panel itself."""
        before = len(self.said("dump"))
        assert self.process.stdin is not None
        self.process.stdin.write("dump\n")
        self.process.stdin.flush()
        time.sleep(0.3)
        answers = self.said("dump")
        return json.loads(answers[-1].split(" dump ", 1)[1]) if len(answers) > before else None

    def power_off(self) -> None:
        if self.process.poll() is not None:
            return
        if self.home.backend == "compose":
            subprocess.run(["docker", "kill", self.container], capture_output=True, check=False)
        self.process.send_signal(signal.SIGKILL)
        self.process.wait(20)
