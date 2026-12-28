"""The builder as a person uses it: a display made through the wizard and the editor in Chrome, saved, then
checked on an emulated panel of each glass. Smoke cases on every run; E2E_BUILDER=full runs the pairwise matrix
of layout, glass, pages, devices, style and language (tests/e2e/builder_pairwise.py, seed 1: 46 cases).

Each case: no console error or failed request; the saved design reopens the same; the editor asks HA for the
document with the features its panel announces (what the glass then draws); HA's compile finds no error; the panel
gets the design; a tap on a toggle tile drives its device; a device's change reaches the panel's state.
"""

from __future__ import annotations

from collections.abc import Iterator
import json
import math
import os
import re
import sys
from typing import Any

from playwright.sync_api import Browser, Page
import pytest

from . import builder_pairwise
from .fixtures import ROOT, Panel, keep, wait_for
from .test_virtual_panel import chrome  # noqa: F401 - a fixture

sys.path.insert(0, str(ROOT / "scripts"))

from panel_emulator import find_node

STATIC = "/lumilang_static/"  # frontend.py STATIC: where the editor, the renderer and their files are served

I18N = ROOT / "frontend" / "src" / "i18n"
CAPS = "mdi,tint_state,theme,state_stamp"
GLASS = {  # the case's board: the display its emulated panel announces, and its id when the catalogue has one
    "esp32_2432s024": ("320x240@167", "esp32_2432s024"),
    "dlc35010r": ("480x320@165", "dlc35010r"),
    "square480": ("480x480@165", None),
    "esp32_8048s070c": ("800x480@133", "esp32_8048s070c"),
    "amoled_143": ("466x466@329:round", "amoled_143"),
}
MIX = {  # entities of the demo integration and of harness/config/packages/tiles.yaml, by friendly name
    "lights": ["Ceiling Lights", "Kitchen Lights", "Bed Light", "Office RGBW Lights"],
    "mixed": ["Kitchen Lights", "Decorative Lights", "Kitchen Window", "Living Room Fan", "Front Door", "Guest mode"],
    "sensors": ["Outside Temperature", "Outside Humidity", "Carbon dioxide", "Movement Backyard"],
    "big": ["Hvac", "Living Room", "Security", "Demo vacuum 0 ground floor"],
    "actions": ["Bright", "Good night", "Guest mode", "Target humidity"],
}
TOGGLE = ("light", "switch", "input_boolean", "fan")
SMOKE = [
    {
        "case": "s1",
        "layout": "grid",
        "board": "dlc35010r",
        "pages": 2,
        "mix": "mixed",
        "theme": "ha",
        "lang": "en",
        "phone": False,
    },
    {
        "case": "s2",
        "layout": "scroll",
        "board": "esp32_2432s024",
        "pages": 1,
        "mix": "lights",
        "theme": "ha_light",
        "lang": "de",
        "phone": True,
    },
    {
        "case": "s3",
        "layout": "sections",
        "board": "amoled_143",
        "pages": 1,
        "mix": "sensors",
        "theme": "panel",
        "lang": "en",
        "phone": False,
    },
]


def cases() -> list[dict[str, Any]]:
    if os.environ.get("E2E_BUILDER") == "full":
        return builder_pairwise.cases(1)
    return SMOKE


@pytest.fixture(scope="module")
def glasses(stack, ha, tmp_path_factory) -> Iterator[dict[str, Panel]]:
    """One emulated panel per glass the cases use, added in HA."""
    out: dict[str, Panel] = {}
    try:
        for board in sorted({c["board"] for c in cases()}):
            display, board_id = GLASS[board]
            extra = ("--display", display, "--caps", CAPS, *(("--board", board_id) if board_id else ()))
            name = f"Builder {board}"
            p = Panel(stack, ha, tmp_path_factory.mktemp(board), f"e2e-builder-{board}", name, extra)
            p.accept_discovery()
            out[board] = p
        yield out
    finally:
        for p in out.values():
            p.close()


class Person:
    """One case's browser tab, in the case's language and width, and what it logged."""

    def __init__(self, chrome: Browser, stack, ha, case: dict[str, Any]) -> None:  # noqa: F811
        self.case = case
        names = {s["attributes"].get("friendly_name") for s in ha.rest("GET", "/api/states")}
        self.devices = MIX[case["mix"]]
        missing = [n for n in self.devices if n not in names]
        assert not missing, f"this HA has no {', '.join(missing)}: the case would make a display without them"
        self.texts = json.loads((I18N / f"{case['lang']}.json").read_text())
        tokens = {
            "access_token": stack.token,
            "token_type": "Bearer",
            "expires_in": 1800,
            "refresh_token": "",
            "expires": 4102444800000,
            "hassUrl": stack.url,
            "clientId": stack.url + "/",
        }
        phone = case["phone"]
        self.context = chrome.new_context(
            viewport={"width": 390, "height": 844} if phone else {"width": 1280, "height": 900},
            has_touch=phone,
            is_mobile=phone,
        )
        self.context.add_init_script(
            f"localStorage.setItem('hassTokens', {json.dumps(json.dumps(tokens))});"
            f"localStorage.setItem('selectedLanguage', {json.dumps(json.dumps(case['lang']))});"
            # an error thrown as a plain object says only "Object": its fields and stack, so the log names its source
            "addEventListener('unhandledrejection',"
            " (e) => console.error('unhandled rejection', JSON.stringify(e.reason), e.reason && e.reason.stack));"
            "addEventListener('error',"
            " (e) => e.error && !(e.error instanceof Error) && console.error('thrown', JSON.stringify(e.error)));"
        )
        self.page: Page = self.context.new_page()
        self.page.set_default_timeout(15_000)
        self.errors: list[str] = []
        self.compiles: list[dict[str, Any]] = []
        self.unknown: list[str] = []  # commands HA answered unknown_command, by name
        self.page.on("console", lambda m: m.type == "error" and self._error(f"console: {m.text} {m.location['url']}"))
        self.page.on("pageerror", lambda e: self._error(f"pageerror: {e} {getattr(e, 'stack', '')}"))
        self.page.on("response", lambda r: r.status >= 400 and self._error(f"http {r.status} {r.url}"))
        self.page.on("websocket", self._socket)
        self.url = stack.url

    def _error(self, text: str) -> None:
        if not text.startswith("console: Failed to load resource"):  # its response is logged with its URL
            self.errors.append(text[:300])

    def _socket(self, sock) -> None:
        asked: dict[int, str] = {}

        def sent(payload: str | bytes) -> None:
            if isinstance(payload, str) and payload.startswith("{"):
                msg = json.loads(payload)
                asked[msg.get("id", 0)] = msg.get("type", "")
                if msg.get("type") == "lumilang/designs/compile":
                    self.compiles.append(msg)

        def received(payload: str | bytes) -> None:  # a command HA does not know, by name
            if isinstance(payload, str) and '"unknown_command"' in payload:
                for msg in (lambda m: m if isinstance(m, list) else [m])(json.loads(payload)):
                    if (msg.get("error") or {}).get("code") == "unknown_command":
                        self.unknown.append(asked.get(msg.get("id"), "?"))

        sock.on("framesent", sent)
        sock.on("framereceived", received)

    def t(self, key: str, **values: str) -> str:
        text = self.texts.get(key, key)
        for k, v in values.items():
            text = text.replace("{" + k + "}", v)
        return text

    def press(self, locator, settle_ms: int = 500) -> None:
        locator.wait_for(state="visible")
        locator.scroll_into_view_if_needed()
        locator.tap() if self.case["phone"] else locator.click()
        self.page.wait_for_timeout(settle_ms)

    def button(self, name: str, exact: bool = True):
        return self.page.get_by_role("button", name=name, exact=exact).locator("visible=true").first

    def tab(self, key: str) -> None:
        """At phone width the editor shows one pane at a time, behind tabs."""
        tab = self.page.get_by_role("tab", name=self.t(key)).first
        if self.case["phone"] and tab.count() and tab.is_visible():
            self.press(tab, 300)

    def groups(self) -> list[list[str]]:
        names = self.devices
        per = math.ceil(len(names) / self.case["pages"])
        return [names[k * per : (k + 1) * per] for k in range(self.case["pages"])]

    def make(self, panel_name: str) -> str:
        """Add a display: the wizard's three steps, the first page's devices, then the others' from the palette."""
        self.page.goto(self.url + "/lumilang")
        self.press(self.button(self.t("home.new")), 1000)
        self.page.locator("input[placeholder] >> visible=true").first.fill(f"B {self.case['case']}")
        # The panel itself where the wizard offers it, else its model (the panel is ticked in the editor).
        radio = [r for r in self.page.get_by_role("radio", name=panel_name, exact=False).all() if r.is_visible()]
        if radio:
            radio[0].check()
        else:
            display, board_id = GLASS[self.case["board"]]
            self.press(self.page.locator(f"[data-board={json.dumps(board_id or 'custom')}]").first, 300)
            if not board_id:
                size, _, dpi = display.partition("@")
                for field, value in zip(("w", "h", "dpi"), (*size.split("x"), dpi.split(":")[0]), strict=False):
                    self.page.locator(f"#df-c-{field}").fill(value)
        self.press(self.button(self.t("setup.next")), 1500)
        if self.case["layout"] != "focus":
            self.press(
                self.page.get_by_role("radio", name=self.t(f"layout.{self.case['layout']}"), exact=True).first, 300
            )
        style = "ha" if self.case["theme"] == "custom" else self.case["theme"]
        self.press(self.page.get_by_role("radio", name=self.t(f"inspector.theme.{style}"), exact=True).first, 300)
        self.press(self.button(self.t("setup.next")), 1500)
        if self.case["theme"] == "custom":  # a colour of one's own
            self.press(self.page.get_by_role("radio", name=self.t("setup.colour.teal"), exact=True).first, 500)
        first, *rest = self.groups()
        search = self.page.locator("input[type=search] >> visible=true").first
        for name in first:
            search.fill(name)
            self.press(self.button(self.t("setup.add_one", name=name)), 300)
        self.press(self.button(self.t("setup.finish")), 1000)
        self.page.wait_for_url(re.compile(r".*/lumilang/design/.+"), timeout=30_000)
        for names in rest:
            self.tab("editor.tab.screen")
            add = self.button(self.t("editor.add_page"), exact=False)
            if add.count():
                self.press(add, 800)
            else:  # the glass turned past the last page is a new one (Page Down, as a swipe does)
                self.page.locator("section.center .tile >> visible=true").first.focus()
                for _ in range(12):
                    if self.page.locator(".pg-at").first.inner_text() == self.t("editor.page_new"):
                        break
                    self.page.keyboard.press("PageDown")
                    self.page.wait_for_timeout(300)
            for name in names:
                self.tab("editor.tab.devices")
                self.page.locator("input[type=search] >> visible=true").first.fill(name)
                self.press(
                    self.page.locator(f"[role=listitem][aria-label^={json.dumps(name + ',')}] >> visible=true").first,
                    600,
                )
        if not radio:
            self.tab("editor.tab.screen")
            if self.case["phone"]:  # at phone width the screen's settings are the third tab while no tile is picked
                self.tab("editor.tab.screen")
                self.page.keyboard.press("Escape")
                self.tab("editor.tab.tile")
            else:
                box = self.page.locator("section.center >> visible=true").first.bounding_box()
                self.page.mouse.click(box["x"] + 8, box["y"] + 8)  # a press beside the glass: the screen's settings
                self.page.wait_for_timeout(500)
            self.press(self.page.locator("label >> visible=true", has_text=panel_name).first, 800)
        bar = self.page.locator(".savebar >> visible=true")
        if bar.count():
            self.press(bar.locator("button.btn:not(.text)").first, 1500)
            wait_for(lambda: not self.page.locator(".savebar >> visible=true").count(), "the save")
        return self.page.url.rstrip("/").split("/")[-1]

    def close(self, name: str) -> None:
        if out := os.environ.get("E2E_ARTIFACTS"):
            self.page.screenshot(path=os.path.join(out, f"builder-{name}.png"))
        self.context.close()


def _design(ha, design_id: str) -> dict[str, Any]:
    d = ha.ws(type="lumilang/designs/get", design_id=design_id)
    return {k: v for k, v in d.get("design", d).items() if k not in ("rev", "updated", "updated_at")}


@pytest.mark.parametrize("case", cases(), ids=lambda c: f"{c['case']}-{c['layout']}-{c['board']}-{c['lang']}")
def test_a_display_made_in_the_builder_works_on_its_panel(stack, ha, chrome, glasses, case):  # noqa: F811
    panel = glasses[case["board"]]
    person = Person(chrome, stack, ha, case)
    try:
        design_id = person.make(f"Builder {case['board']}")
        saved = _design(ha, design_id)
        assert saved["panels"] == [panel.id], "the display goes on the panel picked in the wizard"
        # The glass the editor draws is the panel's: its compile asks with the features the panel announces.
        want = sorted(CAPS.split(","))  # once the panels' list says the panel shows this design
        wait_for(
            lambda: any(sorted(c.get("caps") or []) == want for c in person.compiles), "a compile with the panel's caps"
        )
        # Reopened, it is the same display, with nothing to save.
        person.page.reload()
        person.page.wait_for_timeout(3000)
        assert _design(ha, design_id) == saved
        assert not person.page.locator(".savebar >> visible=true").count()
        compiled = ha.ws(type="lumilang/designs/compile", design_id=design_id, caps=CAPS.split(","))
        assert not [f for f in compiled["findings"] if f.get("severity") == "error"], compiled["findings"]
        wait_for(lambda: panel.doc.get("id") and panel.state, "the display on the panel")
        entities = [t["entity"] for p in saved["pages"] for t in p["tiles"] if t.get("entity")]
        first = [t for t in compiled["layout"][0]["tiles"] if t.get("entity", "").split(".")[0] in TOGGLE]
        if first:
            entity, node = first[0]["entity"], f"t{first[0]['index']}"
            was = ha.state(entity)["state"]
            # A tile with a bar in it takes the tap on its head: a drag of the bar never toggles.
            hit = find_node(panel.doc["root"], node, panel.doc.get("components") or {})
            assert hit, f"{node} is on the panel's first page"
            panel.command(f"tap {node}" if "tap" in hit[0].get("on", {}) else f"tap {node}.head")
            wait_for(lambda: ha.state(entity)["state"] != was, f"a tap on {node} toggling {entity}")
            seen = dict(panel.state)
            ha.call(f"{entity.split('.')[0]}.toggle", entity_id=entity)
            wait_for(lambda: panel.state != seen, f"{entity}'s change in the panel's state")
        assert len(entities) >= len(person.devices), f"the wizard put {person.devices} on the display: {entities}"
        # Ours: an error whose source or stack is the integration's (/lumilang_static/...), or an unknown lumilang/
        # command. Home Assistant's own pages log theirs (no recorder in this HA, view transitions), not this test's.
        ours = [c for c in person.unknown if c.startswith("lumilang/")]
        errors = [e for e in person.errors if STATIC in e]
        assert not ours and not errors, (ours, errors)
    finally:
        keep(f"builder-{case['case']}-console.log", "\n".join(person.errors))
        person.close(case["case"])
