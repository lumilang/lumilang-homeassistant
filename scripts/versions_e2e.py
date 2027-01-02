"""A panel and a Home Assistant of different versions: they pair, show a screen and stay together over an update.

    python scripts/versions_e2e.py --workdir DIR --panel NAME=EXE --plugin NAME=FOLDER
        [--before-panel NAME=EXE] [--before-plugin NAME=FOLDER] [--ha-port 8123]

EXE is the firmware's panel for Linux (`python3 plugin/host/live_panel.py --out EXE` in a firmware checkout) and FOLDER
a checkout of this repository, or anything that holds its custom_components/lumilang. $HASS_BIN is the Home Assistant.

From nothing, always: the panel shows six digits, is added by them, shows its first screen, a tap switches the light, a
value changed in Home Assistant is drawn, and all of that again after a restart of each side. The picture is judged, not
only the panel's word: the tile's own box changes when the light does, and changes back.

With a `--before-...`, then: a pair of the earlier version goes on after that side alone was updated, with the login it
had and no code asked for.

Each check prints one line with the contract it is about. One that fails names that contract and both versions, and the
exit code is 1. What the Linux panel cannot show: the chip's own TLS and flash layout, its memory, Wi-Fi, an update
written to flash.  @req HA-313
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
import hashlib
from pathlib import Path
import shutil
import sys
import time
from typing import Any

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lan_e2e import House, LivePanel
from local_e2e import HAError, hall_with_light, say, since, wait_for

LIGHT = "switch.hall_light"


class Broken(Exception):
    """A check that did not hold: nothing after it means anything."""


class Case:
    """One panel and one Home Assistant, and what is asked of them."""

    def __init__(self, work: Path, port: int, panel: tuple[str, Path], plugin: tuple[str, Path]) -> None:
        self.work, self.panel_is, self.plugin_is = work, panel, plugin
        self.home = House(work, port, "Alpha")
        self.use_plugin(plugin)
        self.panel: LivePanel | None = None
        self.tile = self.room = ""

    def use_plugin(self, plugin: tuple[str, Path]) -> None:
        """Home Assistant loads this copy of the integration from its next start on, as after an update by HACS."""
        self.plugin_is = plugin
        link = self.home.dir / "custom_components" / "lumilang"
        link.unlink(missing_ok=True)
        link.symlink_to((plugin[1] / "custom_components" / "lumilang").resolve())

    def check(self, contract: str, what: str, probe: Callable[[], Any], timeout: float = 30) -> Any:
        def seen() -> Any:
            try:
                return probe()
            except ValueError:  # the panel's log cut a line of its answer in two: asked again
                return None

        start = time.monotonic()
        value, why = None, ""
        try:
            value = wait_for(seen, what, timeout)
        except (HAError, TimeoutError, StopIteration, RuntimeError) as err:
            why = f" ({err})"
        if value:
            say("ok    ", f"[{contract}]", what, since(start))
            return value
        say("FAILED", f"[{contract}]", what, since(start))
        raise Broken(f"contract {contract}: panel {self.panel_is[0]} with integration {self.plugin_is[0]}: {what}{why}")

    def start(self) -> None:
        self.home.start()
        self.room = hall_with_light(self.home.ha)
        self.panel = LivePanel(self.work, str(self.panel_is[1]), 21)

    def stop(self) -> None:
        if self.panel:
            self.panel.stop()
        self.home.stop()

    def pair(self) -> None:
        card = self.check("pairing", "Home Assistant shows the panel as new", self.home.card, 60)
        code = self.check("pairing", "the panel shows six digits", self.panel.code, 60)
        self.home.answer(card, code=code, area=self.room)
        self.check("pairing", "the digits add the panel", self.home.panels, 15)
        self.check("home-panel", "the panel signs in with a login of its own", self.panel.connects, 60)

    def light(self) -> str:
        return self.home.ha.state(LIGHT)["state"]

    def look(self) -> str:
        """The tile's box as it is on the screen: a fingerprint of its pixels."""
        box = next(one for one in self.panel._tree() if one["name"] == self.tile)
        shot = self.panel.dir / "look.png"
        self.panel.ask(f"shot {shot}")
        with Image.open(shot) as picture:
            part = picture.convert("RGB").crop(edges(box, picture.size))
            if len(part.getcolors(1 << 20) or ()) < 2:
                raise RuntimeError("the tile's box is one flat colour: nothing is drawn there")
            return hashlib.sha256(part.tobytes()).hexdigest()

    def settled(self) -> str:
        """The tile's look once it holds still for a second."""
        last = self.look()
        for _ in range(20):
            time.sleep(1)
            if (now := self.look()) == last:
                return now
            last = now
        raise RuntimeError("the tile never holds still")

    def toggled(self, how: Callable[[], None], what: str, contract: str) -> str:
        """`how` switches the light; the tile then looks otherwise. The new look."""
        before, was = self.light(), self.settled()
        how()
        self.check(contract, f"{what}: the light is switched", lambda: self.light() != before)
        self.check("home-panel", f"{what}: the panel's text says so", lambda: self.panel.shows(self.tile, self.light()))
        self.check("document", f"{what}: the picture shows it", lambda: self.look() != was)
        return self.settled()

    def works(self, when: str) -> None:
        """A screen, a tap and a value, both ways."""
        self.tile = self.check("home-panel", f"{when}: a screen with a tile arrives", self.panel.tile, 90)
        self.check("document", f"{when}: the tile is drawn", self.settled, 45)
        state = lambda: self.panel.shows(self.tile, self.light())  # noqa: E731
        self.check("home-panel", f"{when}: the screen came with the light's state", state, 10)
        first = self.settled()
        self.toggled(lambda: self.panel.tap(self.tile), f"{when}, a tap", "home-panel")
        switch = lambda: self.home.ha.call("switch.toggle", entity_id=LIGHT)  # noqa: E731
        again = self.toggled(switch, f"{when}, a value from Home Assistant", "home-panel")
        self.check("document", f"{when}: switched back, the tile looks as it did", lambda: again == first, 1)

    def restarts(self) -> None:
        connects = self.panel.connects()
        self.home.stop()
        self.home.start()
        back = lambda: self.panel.connects() > connects  # noqa: E731
        self.check("home-panel", "the panel is back after Home Assistant's restart", back, 120)
        self.works("after Home Assistant's restart")
        self.panel.restart()
        self.check("home-panel", "the panel is back after its own restart", self.panel.connects, 60)
        self.works("after the panel's restart")

    def update(self, panel: tuple[str, Path] | None = None, plugin: tuple[str, Path] | None = None) -> None:
        """One side alone gets its new version, as in a home."""
        ids, login = self.home.panels(), self.panel.kept("!pass")
        if plugin:
            connects = self.panel.connects()
            self.home.stop()
            self.use_plugin(plugin)
            self.home.start()
            back = lambda: self.panel.connects() > connects  # noqa: E731
            self.check("home-panel", "the panel is back after the integration's update", back, 120)
        if panel:
            self.panel_is = panel
            self.panel.exe = str(panel[1])
            self.panel.restart()
            self.check("home-panel", "the panel is back after its own update", self.panel.connects, 60)
        self.check("pairing", "it kept its login and its place, no code is asked for", lambda: (
            self.home.panels() == ids and self.panel.kept("!pass") == login and not self.panel.code()
        ))  # fmt: skip
        self.works("after the update")


def edges(box: dict[str, Any], size: tuple[int, int]) -> tuple[int, int, int, int]:
    """The node's box on the picture, a little inside its edge: what moves behind it does not count."""
    left, top = max(0, box["x"] + 2), max(0, box["y"] + 2)
    return left, top, min(size[0], box["x"] + box["w"] - 2), min(size[1], box["y"] + box["h"] - 2)


def named(text: str) -> tuple[str, Path]:
    name, _, path = text.partition("=")
    if not path or not Path(path).exists():
        raise argparse.ArgumentTypeError(f"{text}: NAME=PATH, and PATH must exist")
    return name, Path(path).resolve()


def run(title: str, case: Case, story: Callable[[Case], None]) -> str:
    """The story told; what broke it, or nothing."""
    start = time.monotonic()
    say(f"== {title}: panel {case.panel_is[0]}, integration {case.plugin_is[0]}")
    try:
        case.start()
        story(case)
    except Exception as err:  # what one version sends can surprise the scripts too: still a pair that fails
        log = case.work / "live-21" / "panel.log"
        if log.exists():
            say("the panel's last lines:\n" + "\n".join(log.read_text(errors="replace").splitlines()[-15:]))
        both = f"panel {case.panel_is[0]} with integration {case.plugin_is[0]}"
        return str(err) if isinstance(err, Broken) else f"{both}: {err}"
    finally:
        case.stop()
        say(f"== {title}: {since(start)}")
    return ""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--workdir", type=Path, required=True)
    ap.add_argument("--ha-port", type=int, default=8123)
    ap.add_argument("--panel", type=named, required=True)
    ap.add_argument("--plugin", type=named, required=True)
    ap.add_argument("--before-panel", type=named)
    ap.add_argument("--before-plugin", type=named)
    args = ap.parse_args()
    shutil.rmtree(args.workdir, ignore_errors=True)

    def anew(case: Case) -> None:
        case.pair()
        case.works("first")
        case.restarts()

    def updated(case: Case) -> None:
        case.pair()
        case.works("before the update")
        case.update(args.before_panel and args.panel, args.before_plugin and args.plugin)

    broken = [run("from nothing", Case(args.workdir / "new", args.ha_port, args.panel, args.plugin), anew)]
    if args.before_panel or args.before_plugin:
        before = args.before_panel or args.panel, args.before_plugin or args.plugin
        broken.append(run("over an update", Case(args.workdir / "update", args.ha_port, *before), updated))
    if any(broken):
        sys.exit("\n".join(f"BROKEN {line}" for line in broken if line))
    say(f"panel {args.panel[0]} and integration {args.plugin[0]} work together")


if __name__ == "__main__":
    main()
