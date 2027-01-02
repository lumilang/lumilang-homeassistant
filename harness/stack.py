"""The e2e stack: mosquitto and a pinned Home Assistant with lumilang mounted, onboarded headlessly.

Backends: `compose` runs both as containers (CI, laptops); `native` runs `mosquitto` and `$HASS_BIN`
(a venv's `hass` at exactly --ha) for hosts without a container runtime. Both seed HA from
harness/config alone and bind to 127.0.0.1.

    python harness/stack.py serve [--ha VERSION] [--backend auto|compose|native]   # until Ctrl-C
    python harness/stack.py images [--ha VERSION]                                  # local tags to cache
"""

from __future__ import annotations

import argparse
import contextlib
from dataclasses import dataclass, field
import os
from pathlib import Path, PurePosixPath
import shutil
import signal
import subprocess
import sys
import tempfile
from typing import IO

from ha import HA, HAError, onboard, wait_for

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import release_file

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "harness"
MOSQUITTO = "eclipse-mosquitto:2.0.22@sha256:199ea8ef2e35ec2b1b37e59cfd1dbae538ed4dfa4a2251a121a52215a6248a21"
HA_IMAGES = {  # hacs.json's minimum, and the latest release
    "2026.2.0": "sha256:043ab74ba0ad529734d7d77ca3e893f286410864619329d5e8ca0524c3d260c1",
    "2026.9.4": "sha256:3e6710a7ab2a61311d9d899b719f6c3657791c63e8f4942cec4ebc42401d6b76",
    "2026.12.4": "sha256:c3df3045f5b54ba0d889fe0f584284fb0c0feb249e2cfd93c1908e831d6cbfea",
}
# The three the tests name (HA-139): the oldest hacs.json names, the one before the current, the current. A pull request
# runs the first and the last; the nightly run all three. scripts/ha_current.py fails when a newer month is out.
MINIMUM, PREVIOUS = "2026.2.0", "2026.9.4"
LATEST = "2026.12.4"
# What a person who installs Home Assistant today gets: harness/empty_home.py starts it with nothing in it.
NEWEST = LATEST
NEWEST_IMAGE = HA_IMAGES[NEWEST]


def pinned(version: str) -> list[str]:
    digest = NEWEST_IMAGE if version == NEWEST else HA_IMAGES[version]
    return [f"ghcr.io/home-assistant/home-assistant:{version}@{digest}", MOSQUITTO]


def local(ref: str) -> str:
    """The tag compose runs; it carries the digest because `docker load` keeps tags, not digests."""
    name, digest = ref.split("@")
    return f"dfha-e2e/{name.rsplit('/', 1)[-1]}-{digest[7:19]}"


def images(version: str) -> list[str]:
    return [local(ref) for ref in pinned(version)]


def has_docker() -> bool:
    return bool(shutil.which("docker")) and subprocess.run(["docker", "info"], capture_output=True).returncode == 0


@dataclass
class Stack:
    version: str
    backend: str = "auto"
    ha_port: int = 18123
    mqtt_port: int = 18830
    token: str = field(default="", repr=False)
    procs: list[subprocess.Popen] = field(default_factory=list)
    workdir: Path | None = None
    logfile: IO | None = None
    # A release zip, ref or checkout for scripts/install_into_config.sh instead of this checkout (E2E_INSTALL).
    install: str | None = field(default_factory=lambda: os.environ.get("E2E_INSTALL") or None)
    seed: dict[str, str] = field(default_factory=dict)  # native: files written under /config before HA starts
    _env: dict[str, str] = field(default_factory=dict, repr=False)  # native: what its processes start with

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.ha_port}"

    def up(self) -> Stack:
        if self.version not in HA_IMAGES:
            raise SystemExit(f"--ha {self.version}: not pinned; pinned: {', '.join(HA_IMAGES)}")
        self._choose_backend()
        self.workdir = Path(tempfile.mkdtemp(prefix="dfha-e2e-"))
        try:
            broker = self._compose_up() if self.backend == "compose" else self._native_up()
            wait_for(self._ready, "HA answering /api/onboarding", timeout=300)
            self.token = onboard(self.url, *broker)
            ha = HA(self.url, self.token)
            wait_for(lambda: ha.rest("GET", "/api/config")["state"] == "RUNNING", "HA finishing startup", 120)
        except BaseException as err:
            err.add_note(self.log()[-4000:])
            self.down()
            raise
        return self

    def _choose_backend(self) -> None:
        if self.backend == "auto":
            self.backend = "compose" if has_docker() else "native"

    def _ready(self) -> bool:
        if any(p.poll() is not None for p in self.procs):
            raise SystemExit("a stack process exited")
        HA(self.url).rest("GET", "/api/onboarding")
        return True

    def _installed(self) -> Path:
        """The integration's folder HA loads: this checkout's, or the one the install script made from `install`."""
        if not self.install:
            return ROOT / "custom_components" / "lumilang"
        assert self.workdir is not None
        # In the checkout, not under /tmp: a runner's Docker daemon sees the checkout only (compose bind-mounts it).
        config = HERE / ".installed" / self.workdir.name
        if not (config / "custom_components" / "lumilang").is_dir():
            config.mkdir(parents=True, exist_ok=True)
            source = str(release_file.kept(self.install)) if release_file.TAG.fullmatch(self.install) else self.install
            subprocess.run([str(ROOT / "scripts/install_into_config.sh"), source, str(config)], check=True)
        return config / "custom_components" / "lumilang"

    def _command(self, *args: str) -> list[str]:
        """A project of its own per stack, so bringing one up never tears another down."""
        project = f"lumilang-e2e-{self.ha_port}"
        return ["docker", "compose", "-p", project, "-f", str(HERE / "compose.yml"), *args]

    def _variables(self) -> dict[str, str]:
        return {
            **os.environ,
            "LUMILANG_DIR": str(self._installed()),
            "HA_IMAGE": images(self.version)[0],
            "MOSQUITTO_IMAGE": images(self.version)[1],
            "HA_PORT": str(self.ha_port),
            "MQTT_PORT": str(self.mqtt_port),
        }

    def _compose(self, *args: str, check: bool = True, stdin: str | bytes | None = None) -> subprocess.CompletedProcess:
        text = not isinstance(stdin, bytes)
        return subprocess.run(
            self._command(*args), env=self._variables(), check=check, capture_output=True, text=text, input=stdin
        )

    @staticmethod
    def _has(image: str) -> bool:
        return subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0

    def _fetch(self, ref: str) -> None:
        """A build of the pinned image alone, so a shared BuildKit pulls it once and loads it here;
        `docker pull` where buildx is missing or the build leaves no image."""
        built = subprocess.run(
            ["docker", "buildx", "build", "--load", "-q", "-t", local(ref), "-"],
            input=f"FROM {ref}\n",
            text=True,
            capture_output=True,
        )
        if built.returncode == 0 and self._has(local(ref)):
            return
        print(f"buildx could not fetch {ref} ({built.stderr.strip()[-300:] or 'no image'}); pulling", flush=True)
        subprocess.run(["docker", "pull", "-q", ref], check=True)
        subprocess.run(["docker", "tag", ref, local(ref)], check=True)

    def _compose_up(self) -> tuple[str, int]:
        for ref in pinned(self.version):
            if not self._has(local(ref)):
                self._fetch(ref)
        self._compose("down", "--volumes", "--remove-orphans")
        self._compose("up", "--detach")
        return "mosquitto", 1883

    def _native_up(self) -> tuple[str, int]:
        hass = os.environ.get("HASS_BIN", "hass")
        found = subprocess.run([hass, "--version"], capture_output=True, text=True, check=True).stdout.strip()
        if found != self.version:
            raise SystemExit(f"{hass} is HA {found}, not {self.version}; point HASS_BIN at a venv with it")
        assert self.workdir is not None
        config = self.workdir / "config"
        shutil.copytree(HERE / "config", config)
        (config / "custom_components" / "lumilang").symlink_to(self._installed())
        for path, text in self.seed.items():
            self.put(path, text)
        conf = self.workdir / "mosquitto.conf"
        conf.write_text(f"listener {self.mqtt_port} 127.0.0.1\nallow_anonymous true\npersistence false\n")
        self.logfile = (self.workdir / "stack.log").open("w")
        env = {**os.environ, "TZ": "UTC", "HA_HOST": "127.0.0.1", "HA_PORT": str(self.ha_port)}
        env.pop("PYTHONPATH", None)  # a host's PYTHONPATH (a lab's) shadows the venv's compiled packages
        self._env = env
        for cmd in (["mosquitto", "-c", str(conf)], [hass, "-c", str(config)]):
            self.procs.append(subprocess.Popen(cmd, env=env, stdout=self.logfile, stderr=subprocess.STDOUT))
        return "127.0.0.1", self.mqtt_port

    def restart_ha(self) -> None:
        """Restart Home Assistant with its /config kept, as a user's Restart does; back when it runs again."""
        ha = HA(self.url, self.token)
        if self.backend == "compose":  # s6 in the image starts it again after the restart's exit
            with contextlib.suppress(OSError, HAError):  # the answer may be cut off by the restart itself
                ha.call("homeassistant.restart")
            wait_for(lambda: not self._answers(), "HA going down", 60)
        else:
            self._respawn(1)
        wait_for(self._answers, "HA answering again", 300)
        wait_for(lambda: ha.rest("GET", "/api/config")["state"] == "RUNNING", "HA running again", 120)

    def broker(self, up: bool) -> None:
        """Stop or start mosquitto; it keeps nothing (persistence false), as a broker without a disk does."""
        if self.backend == "compose":
            self._compose("start" if up else "stop", "mosquitto")
        elif up:
            self._respawn(0)
        else:
            self._stop(0)

    def _answers(self) -> bool:
        try:
            HA(self.url, self.token).rest("GET", "/api/")
        except (OSError, HAError):  # refused, reset, 502: not answering
            return False
        return True

    def _stop(self, index: int) -> None:
        proc = self.procs[index]
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(60)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    def _respawn(self, index: int) -> None:
        """Native: process `index` (0 mosquitto, 1 hass) stopped if it runs, and started again with its arguments."""
        proc = self.procs[index]
        if proc.poll() is None:
            self._stop(index)
        self.procs[index] = subprocess.Popen(proc.args, env=self._env, stdout=self.logfile, stderr=subprocess.STDOUT)

    def put(self, path: str, text: str) -> None:
        """Write `path` under HA's /config, as a user saving a file there would."""
        if self.backend == "compose":
            folder = str(PurePosixPath("/config", path).parent)
            self._compose(
                "exec", "-T", "homeassistant", "sh", "-c", f"mkdir -p {folder} && cat > /config/{path}", stdin=text
            )
            return
        assert self.workdir is not None
        target = self.workdir / "config" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def read(self, path: str) -> str:
        """What stands under HA's /config at `path`, or "" where there is no such file."""
        if self.backend == "compose":
            got = self._compose("exec", "-T", "homeassistant", "cat", f"/config/{path}", check=False)
            return got.stdout if got.returncode == 0 else ""
        assert self.workdir is not None
        target = self.workdir / "config" / path
        return target.read_text() if target.exists() else ""

    def remove(self, path: str) -> None:
        if self.backend == "compose":
            self._compose("exec", "-T", "homeassistant", "rm", "-f", f"/config/{path}")
        elif self.workdir:
            (self.workdir / "config" / path).unlink(missing_ok=True)

    def log(self) -> str:
        """What HA and mosquitto printed; the containers' logs are gone after down()."""
        if self.backend == "compose":
            out = self._compose("logs", "--no-color", check=False)
            return out.stdout + out.stderr
        return (self.workdir / "stack.log").read_text() if self.workdir else ""

    def down(self) -> None:
        if self.backend == "compose":
            self._compose("down", "--volumes", "--remove-orphans", "--timeout", "10", check=False)
        for p in self.procs:
            p.send_signal(signal.SIGTERM)
        for p in self.procs:
            try:
                p.wait(30)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        self.procs.clear()
        if self.logfile:
            self.logfile.close()
        if self.workdir:
            shutil.rmtree(self.workdir, ignore_errors=True)
            shutil.rmtree(HERE / ".installed" / self.workdir.name, ignore_errors=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("command", choices=("serve", "images"))
    ap.add_argument("--ha", default=os.environ.get("HA_VERSION", LATEST), choices=list(HA_IMAGES))
    ap.add_argument("--backend", default="auto", choices=("auto", "compose", "native"))
    a = ap.parse_args()
    if a.command == "images":
        print(" ".join(images(a.ha)))
        return
    stack = Stack(a.ha, a.backend).up()
    token_file = stack.workdir / "token"  # type: ignore[operator]
    token_file.write_text(stack.token)
    token_file.chmod(0o600)
    print(f"HA {a.ha} ({stack.backend}) at {stack.url}, MQTT 127.0.0.1:{stack.mqtt_port}, token in {token_file}")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        signal.pause()
    except KeyboardInterrupt:
        pass
    finally:
        stack.down()


if __name__ == "__main__":
    main()
