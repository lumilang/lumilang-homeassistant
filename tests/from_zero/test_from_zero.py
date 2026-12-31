"""LumiLang from nothing, as a stranger meets it: the README's own commands, Home Assistant's own pages, and a panel.

One story in order, on one Home Assistant that starts empty (conftest.py): each test begins where the last one ended,
abandoned attempts included. A `known_fault` block states what the person should get and does not get yet; the run
names each as KNOWN FAULT, and says so once it is fixed.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

from ha import HA, wait_for
import pytest

ROOT = Path(__file__).resolve().parents[2]
BY_HAND = re.compile(r"### Without the Marketplace\n.*?```sh\n(.*?)```", re.DOTALL)
RELEASE = "https://github.com/lumilang/lumilang-homeassistant/releases/latest/download/lumilang.zip"
BOARD = secrets.token_hex(16)  # the id the board keeps through every attempt, as its flash does
LINKED = secrets.token_hex(16)  # another board, whose first install fails
PANELS = "/lumilang/panels"


def ask(home, **message):
    return HA(home.url, home.token).ws(**message)


@pytest.fixture(scope="module")
def panels(home):
    """Switches a panel on; the same board again means its power was cut first. All are off at the end."""
    on = {}

    def switch_on(ident, *arguments, **more):
        if ident in on:
            on[ident].power_off()
        on[ident] = home.panel(ident, *arguments, **more)
        return on[ident]

    yield switch_on
    for panel in on.values():
        panel.power_off()


@pytest.fixture
def running(person) -> None:
    """LumiLang set up, whatever the test before did to it."""
    if not person.in_sidebar("Displays"):
        person.adds_lumilang()


# --- installing ---------------------------------------------------------------------------------------------------


def test_the_guides_commands_install_it(home, person, tmp_path):
    person.creates_a_home()
    commands = BY_HAND.search((ROOT / "README.md").read_text())
    assert commands and RELEASE in commands[1], "the README's commands no longer download the newest release"
    german = (ROOT / "docs/local-setup.de.md").read_text().replace("\n  ", "\n")
    assert commands[1] in german, "the German guide gives other commands"
    if release := os.environ.get("FROM_ZERO_ZIP"):  # a published release's zip, for scripts/usability.py
        built = Path(release)
    else:
        built = tmp_path / "lumilang.zip"
        subprocess.run([sys.executable, str(ROOT / "scripts/release_zip.py"), str(built)], check=True)
    home.terminal(commands[1], built)
    home.restart_ha()
    person.adds_lumilang()
    assert person.in_sidebar("Displays")


def test_the_first_page_opens(person):
    person.open("/lumilang")
    person.sees("^Panels$")
    assert "Use this browser as a panel" in person.reads()


def test_the_store_offers_something_or_says_how(person):
    person.open("/lumilang")
    person.presses("Community Designs")
    person.sees("Use the LumiLang store|Search")  # #36: one press chooses a store, here; nothing is asked of it before
    assert "No store address is set" not in person.reads(), "the store is one line that names no address"


def test_displays_survives_a_restart_before_the_first_panel(home, person):
    home.restart_ha()
    there = person.in_sidebar("Displays")
    assert there, "Displays is gone, and the panels' broker with it"


# --- a panel that shows a code --------------------------------------------------------------------------------------


def test_an_abandoned_install_dialog_leaves_nothing_behind(home, person, running):
    person.open("/lumilang")
    if "Add a panel" in person.sees("Add a panel|Install a panel"):
        person.presses("Add a panel")
        person.presses("No, install it")
    else:  # before the steps that add one
        person.presses("Install a panel")
    if "Search boards" in person.sees("Open lumilang.ai|Search boards"):  # the dialog before #30
        person.page.locator("[role=radio][data-board]:not([data-board=detect])").first.click()
        person.presses("Next")
        person.page.locator('a.btn[href*="#t="]').wait_for()  # the link is made: board id and broker login exist
    person.page.keyboard.press("Escape")
    left = ask(home, type="lumilang/install/pending")["pending"]
    assert not left, f"{len(left)} reservation left behind by a closed dialog"


def test_a_new_panel_shows_on_the_panels_page(person, panels, running):
    panels(BOARD).code()
    person.open(PANELS)
    person.sees("Hall panel")
    person.sees("It shows a six-digit code")


def test_a_wrong_code_says_so_and_leaves_the_panel_waiting(home, person, panels, running):
    panel = panels(BOARD)
    code = panel.code()
    person.opens_the_found_panel("Hall panel")
    person.types_the_code(f"{(int(code) + 1) % 10**6:06d}")
    person.sees("(does|did) not match")
    person.page.keyboard.press("Escape")  # and the person walks away
    assert lumilang_entries(home) == []


def test_a_second_try_with_the_same_board_adds_it(person, panels, running):
    panel = panels(BOARD)  # its power was cut, and it starts again
    panel.code()
    person.open(PANELS)
    person.sees("Hall panel")
    person.page.get_by_text("Add", exact=True).locator("visible=true").click()
    person.types_the_code(panel.code(), "Code on the panel", "Add")
    wait_for(lambda: panel.said("connected"), "the panel signing in with its own login", 30)
    person.open(PANELS)
    person.sees("Online", 30)
    assert "Hall panel" in person.reads()
    assert wait_for(panel.document, "the panel's first screen", 40)["doc"]


def test_an_added_panel_comes_back_after_a_restart(home, person):
    home.restart_ha()
    person.open(PANELS)
    person.sees("Online", 60)


# --- a panel from an install link -----------------------------------------------------------------------------------


def test_a_panel_that_does_not_prove_its_link_is_shown_with_a_reason(home, person, panels):
    panels(LINKED, "--client-id", LINKED, "--claim", "x" * 43, name="Linked panel", login=link_login(home)[0])
    person.open(PANELS)
    person.sees("Linked panel|" + LINKED, 15)


def test_a_second_link_installs_the_board_whose_first_failed(home, person, panels):
    login, claim = link_login(home)
    panel = panels(LINKED, "--client-id", LINKED, f"--claim={claim}", name="Linked panel", login=login)
    wait_for(lambda: panel.said("connected"), "the board reaching the broker", 20)
    assert "Success" in panel.said("connected")[-1], f"the board is refused: {panel.said('connected')[-1]}"
    person.open(PANELS)
    person.sees("Linked panel", 30)


def test_an_added_board_installed_again_is_let_back_in(home, person, panels):
    login, claim = link_login(home)
    panel = panels(LINKED, "--client-id", LINKED, f"--claim={claim}", name="Another name", login=login)
    wait_for(lambda: panel.said("connected"), "the board reaching the broker", 20)
    assert "Not authorized" in panel.said("connected")[-1], "it is let in without a word"
    person.open("/config/repairs")
    repair = person.page.get_by_text("Linked panel was installed again").locator("visible=true").first
    repair.wait_for(timeout=30_000)
    repair.click(force=True)
    person.sees("Allow this board as Linked panel again?")
    person.presses("Submit")
    wait_for(lambda: "Success" in panel.said("connected")[-1], "the board signing in after the confirmation", 40)
    person.open(PANELS)
    person.sees("Linked panel")
    assert "Another name" not in person.reads()


# --- this browser as a panel ---------------------------------------------------------------------------------------


def test_this_browser_becomes_a_panel_and_every_file_is_there(person):
    person.refused.clear()  # pages left open over a restart asked in vain too
    person.open("/lumilang")
    person.presses("Use this browser as a panel")
    person.sees("Exit panel mode")
    person.presses("Use this browser as a panel")
    person.page.locator("canvas").locator("visible=true").first.wait_for(timeout=40_000)
    assert not person.refused, f"asked for and not there: {person.refused}"


def link_login(home) -> tuple[dict[str, str], str]:
    """A new install link's login and claim, as the install page writes them into a board."""
    url = ask(home, type="lumilang/install/link", name="Linked panel")["url"]
    token = url.split("#t=", 1)[1]
    link = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    host, _, path = link["mqtt"]["uri"].split("://", 1)[1].partition("/")
    address, _, port = host.rpartition(":")
    login = {
        "MQTT_HOST": address,
        "MQTT_PORT": port,
        "MQTT_USER": link["mqtt"]["id"],
        "MQTT_PASS": link["mqtt"]["pass"],
    }
    return login | ({"MQTT_PATH": f"/{path}"} if path else {}), link["claim"]


def lumilang_entries(home) -> list[str]:
    """The panels added, beside the one entry that holds the page and the connection and names no panel (HA-107)."""
    entries = HA(home.url, home.token).rest("GET", "/api/config/config_entries/entry")
    return [entry["title"] for entry in entries if entry["domain"] == "lumilang" and entry["source"] != "import"]
