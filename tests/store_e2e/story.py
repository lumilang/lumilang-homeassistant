"""The store user story (Anna adopts, rates, remixes and shares a design) on a throwaway stack, end to end.

A fresh lumilang-fleet-api (IDP=stub, its own Postgres: harness/hub.py) and a fresh Home Assistant with this checkout
installed by scripts/install_into_config.sh (harness/stack.py, native). Nothing points at a real hub or a real
identity provider: the personas Anna, Ben and Olive sign in through the hub's stub form. One headless Chromium drives
HA's own pages and the hub's web pages; every step is a row of results.md with a screenshot.

    scripts/store-e2e.sh                 # the whole story; out/store-e2e/<time>/ holds results.md and shots/

Steps follow lumilang-ha's store story of 2026-10-13 (USER-STORY.md of that run): the ids are the same, so a
row can be compared with the live run beside it (RUN2).
"""

from __future__ import annotations

from collections.abc import Callable
import contextlib
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import traceback
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from playwright.sync_api import Browser, BrowserContext, Locator, Page, sync_playwright

# Run as a script, sys.path[0] is this directory: the checkout and its harness go on the path before anything of
# theirs is imported.
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "harness")]

from ha import HA  # noqa: E402
from hub import PERSONAS, Hub, Persona  # noqa: E402
from stack import LATEST, Stack  # noqa: E402

from custom_components.lumilang.values import read  # noqa: E402

DESKTOP = {"width": 1400, "height": 900}
LAMP = "light.living_room_rgbww_lights"  # demo entities (harness/config/configuration.yaml has demo:)
OUTSIDE = "sensor.outside_temperature"
T_C, T_F, HUM = (
    "sensor.e2e_anna_living_temperature",
    "sensor.e2e_anna_living_temperature_f",
    "sensor.e2e_anna_living_humidity",
)
LIVING, CLIMATE, FENCED = "Living room", "Climate corner (e2e)", "Pool pump (e2e)"
FENCED_DOMAIN = "water_heater_pump"  # a domain no HA has: the bindable filter must hide the design needing it
SHARE_TITLE = "Living room climate (e2e)"

# The second live run (2026-10-13 07:08-07:55 UTC, a real hub, HA and sign-in provider), per step id, as its
# README reports it. Two of its PASSes did not hold in its own log: step 20's sheet had no approve link (results2.jsonl:
# FAIL, the run went on from My shares, 20c) and step 7's virtual panel was listed offline (another panel was online).
RUN2: dict[str, str] = {
    "0a": "PASS",
    "0b": "PASS",
    **{str(i): "PASS" for i in range(1, 13)},
    "13": "N/A",
    "14": "N/A",
    **{str(i): "PASS" for i in range(15, 25)},
    "7": "PASS (panel listed offline)",
    "20": "PASS (log: FAIL, no link)",
    "20a": "PASS",
    "20c": "PASS",
    "25a": "PASS",
    "25b": "PASS",
    "25c": "PASS",
    "25d": "PASS",
}


# --- the run's record --------------------------------------------------------------------------------------------


@dataclass
class Run:
    out: Path
    rows: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        (self.out / "shots").mkdir(parents=True, exist_ok=True)
        self._log = (self.out / "run.log").open("a")

    def log(self, line: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        print(f"{stamp} {line}", flush=True)
        self._log.write(f"{stamp} {line}\n")
        self._log.flush()

    def shot(self, page: Page, name: str) -> str:
        page.screenshot(path=str(self.out / "shots" / f"{name}.png"))
        return name

    def step(self, sid: str, title: str, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        self.log(f"--- step {sid}: {title}")
        t0 = time.monotonic()
        try:
            r = fn()
        except Exception as err:  # a step that throws is a FAIL with its reason, and the story goes on
            r = {"pass": False, "actual": f"threw: {str(err).splitlines()[0][:300]}"}
            self._log.write(traceback.format_exc())
        r = {"id": sid, "title": title, "secs": round(time.monotonic() - t0, 1), **r}
        verdict = "PASS" if r["pass"] else "N/A" if r["pass"] is None else "FAIL"
        self.log(f"step {sid} {verdict}: {r['actual']}")
        with (self.out / "results.jsonl").open("a") as f:
            f.write(json.dumps(r) + "\n")
        self.rows.append(r)
        return r

    def table(self, head: str) -> str:
        lines = [head, "", "| # | Step | Result | Live run 2 | Actual | Screenshots |", "|---|---|---|---|---|---|"]
        for r in self.rows:
            v = "PASS" if r["pass"] else "N/A" if r["pass"] is None else "**FAIL**"
            actual = str(r["actual"]).replace("|", "\\|").replace("\n", " ")[:400]
            lines.append(
                f"| {r['id']} | {r['title']} | {v} | {RUN2.get(r['id'], '-')} | {actual} | {r.get('shot', '')} |"
            )
        n = {k: sum(1 for r in self.rows if r["pass"] is k) for k in (True, False, None)}
        lines += ["", f"**{n[True]} pass, {n[False]} fail, {n[None]} N/A** ({len(self.rows)} rows)"]
        return "\n".join(lines) + "\n"


def until(probe: Callable[[], Any], timeout: float = 20, every: float = 0.25) -> Any:
    """`probe()` once it is truthy, else its last value after `timeout` seconds (the step then reports it)."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            value = probe()
        except Exception:  # an element not there yet
            value = None
        if value or time.monotonic() > deadline:
            return value
        time.sleep(every)


def text(loc: Locator) -> str:
    try:
        return re.sub(r"\s+", " ", loc.inner_text(timeout=5000)).strip()
    except Exception:
        return ""


# --- the hub: its write API (as the fixture author, store/DESIGN.md 3.4) and its web pages ------------------------


def hub_call(hub: Hub, who: Persona, method: str, path: str, body: Any = None) -> tuple[int, Any]:
    req = Request(
        hub.url + path,
        None if body is None else json.dumps(body).encode(),
        method=method,
        headers={
            "Authorization": f"Bearer {hub.service_token}",
            "x-fleet-user": who.id,
            "Content-Type": "application/json",
        },
    )
    try:
        with urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"null")
    except HTTPError as err:
        return err.code, json.loads(err.read() or b"null")


def hub_page(ctx: BrowserContext, hub: Hub, who: Persona, url: str) -> Page:
    """`url` on the hub as `who`: the stub form answers any sign-in the page asks for."""
    page = ctx.new_page()
    page.goto(url)
    if page.locator('input[name="email"]').count():
        page.fill('input[name="name"]', who.name)
        page.fill('input[name="email"]', who.email)
        page.locator("form button").first.click()
        page.wait_for_load_state()
    return page


def approve(
    ctx: BrowserContext, hub: Hub, who: Persona, approve_url: str, run: Run, prefix: str
) -> tuple[str, str | None]:
    """The owner approves a pending submission on the store website (CLD-66): the page's text and its share link."""
    page = hub_page(ctx, hub, who, approve_url)
    try:
        run.shot(page, f"{prefix}-a-approve-page")
        page.locator('button[value="approve"]').click()
        page.wait_for_load_state()
        run.shot(page, f"{prefix}-b-approve-result")
        link = page.locator('a[href*="/v1/s/"]').first
        return text(page.locator("body")), link.get_attribute("href") if link.count() else None
    finally:
        page.close()


def label(id_: str, value: Any, font: str = "label", color: str | None = None) -> dict:
    return {"type": "label", "id": id_, "style": {"font": font} | ({"color": color} if color else {}), "text": value}


def reading(key: str, title: str, unit: str) -> dict:
    row = {"type": "row", "width": "hug", "gap": "1mm", "align": "end"}
    row["children"] = [label(f"{key}_v", read(key), "numeral"), label(f"{key}_u", unit, "title", "muted")]
    return {"type": "col", "gap": "1mm", "children": [label(f"{key}_t", title, "label", "muted"), row]}


def port(key: str, domain: str, hint: str, required: bool, dc: str | None = None, unit: str | None = None) -> dict:
    p = {"key": key, "placeholder": f"{{{{{key}}}}}", "direction": "in", "domain": domain, "name_hint": hint}
    p |= {"as": "number" if domain == "sensor" else "string", "required": required}
    return p | ({"device_class": dc} if dc else {}) | ({"unit": unit} if unit else {})


def bundle(doc_id: str, children: list, ports: list | None, state: dict) -> list[dict]:
    root = {"type": "col", "width": "fill", "height": "fill", "padding": "4mm", "gap": "3mm", "children": children}
    files = [{"path": "main.lumi.json", "content": json.dumps({"lumilang": 1, "id": doc_id, "root": root})}]
    if ports:
        files.append({"path": "bindings.json", "content": json.dumps({"format": 1, "ports": ports})})
    return [*files, {"path": "state/default.json", "content": json.dumps(state)}]


def climate_files(v2: bool) -> list[dict]:
    """Ben's design: temperature (required, °C), humidity, lamp; v2 adds an optional outdoor temperature."""
    kids = [
        label("title", "Living room", "title"),
        reading("temperature", "Temperature", "°C"),
        reading("humidity", "Humidity", "%"),
        {
            "type": "row",
            "gap": "2mm",
            "children": [label("lamp_t", "Lamp", "label", "muted"), label("lamp_v", "{lamp}")],
        },
    ]
    ports = [
        port("temperature", "sensor", "Room temperature", True, "temperature", "°C"),
        port("humidity", "sensor", "Room humidity", False, "humidity", "%"),
        port("lamp", "light", "Lamp", False),
    ]
    state: dict[str, Any] = {"temperature": 22.0, "humidity": 45, "lamp": "off"}
    if v2:
        kids.insert(3, reading("outdoor_temp", "Outside", "°C"))
        ports.insert(2, port("outdoor_temp", "sensor", "Outdoor temperature", False, "temperature", "°C"))
        state["outdoor_temp"] = 9.5
    return bundle("climate_corner", kids, ports, state)


def item(title: str, summary: str, files: list[dict], tags: list[str]) -> dict:
    return {
        "kind": "scene",
        "title": title,
        "summary": summary,
        "description": "Store e2e fixture on a throwaway hub.",
        "tags": tags,
        "license": "CC-BY-4.0",
        "label": "1.0.0",
        "changelog": "First version",
        "files": files,
    }


def release(hub: Hub, who: Persona, version_id: str) -> str:
    """A pending unlisted submission for the version; its approve link."""
    s, r = hub_call(hub, who, "POST", f"/v1/versions/{version_id}/submissions", {"target": "unlisted"})
    url = ((r or {}).get("submission") or {}).get("approve_url")
    if s not in (200, 201) or not url:
        raise RuntimeError(f"submission refused: {s} {json.dumps(r)[:400]}")
    return url


def create(hub: Hub, who: Persona, body: dict) -> tuple[str, str]:
    s, r = hub_call(hub, who, "POST", "/v1/items", body)
    if s not in (200, 201):
        raise RuntimeError(f"POST /v1/items as {who.key}: {s} {json.dumps(r)[:400]}")
    return r["item"]["id"] if "item" in r else r["id"], (r.get("version") or r["latest"])["id"]


# --- Home Assistant -------------------------------------------------------------------------------------------------


def options(ha: HA, entry_id: str, step: str, answer: dict) -> dict:
    flow = ha.rest("POST", "/api/config/config_entries/options/flow", {"handler": entry_id})
    flow = ha.rest("POST", f"/api/config/config_entries/options/flow/{flow['flow_id']}", {"next_step_id": step})
    return ha.rest("POST", f"/api/config/config_entries/options/flow/{flow['flow_id']}", answer)


def template_sensor(ha: HA, name: str, state: str, unit: str, dc: str) -> str:
    flow = ha.rest("POST", "/api/config/config_entries/flow", {"handler": "template", "show_advanced_options": True})
    flow = ha.rest("POST", f"/api/config/config_entries/flow/{flow['flow_id']}", {"next_step_id": "sensor"})
    answer = {
        "name": name,
        "state": state,
        "unit_of_measurement": unit,
        "device_class": dc,
        "state_class": "measurement",
    }
    return ha.rest("POST", f"/api/config/config_entries/flow/{flow['flow_id']}", answer)["result"]["entry_id"]


def assistant_version() -> dict:
    """What an assistant drew for Anna (Connect your own AI keeps it in .storage): a title, the outside temperature
    and the lamp, as the cloud would have sent it."""
    doc = {
        "lumilang": 1,
        "id": "ai_climate",
        "root": {
            "type": "col",
            "width": "fill",
            "height": "fill",
            "padding": "4mm",
            "gap": "3mm",
            "children": [
                label("title", "Climate", "title"),
                label("out", read(OUTSIDE), "numeral"),
                label("lamp", read(LAMP)),
            ],
        },
    }
    entry = {
        "id": "e2e0" + "0" * 28,
        "time": "2026-10-01T09:00:00+00:00",
        "link": "e2e0link",
        "version": hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest(),
        "base_version": None,
        "board": None,
        "state": None,
        "touch_errors": None,
        "pad_version": None,
        "caught_up": False,
        "theme": None,
        "edited": False,
        "source": None,
        "document": doc,
        "renderings": [],
        "findings": [],
        "errors": 0,
        "warnings": 0,
    }
    data = {"entries": [entry], "dropped": 0, "gone": []}
    return {"version": 1, "minor_version": 1, "key": "lumilang.assist_history", "data": data}


class HAPage:
    """HA's Displays app in one tab, signed in with the stack's token; its lumilang websocket answers logged."""

    def __init__(self, ctx: BrowserContext, stack: Stack, run: Run) -> None:
        self.stack, self.run = stack, run
        self.page = ctx.new_page()
        self.page.on("websocket", self._ws)
        self.page.on("pageerror", lambda e: run.log(f"pageerror: {str(e)[:200]}"))
        self._sent: dict[int, str] = {}

    def _ws(self, ws) -> None:
        if "/api/websocket" not in ws.url:
            return

        def sent(payload: str | bytes) -> None:
            with contextlib.suppress(ValueError, TypeError, AttributeError):
                m = json.loads(payload)
                if re.match(r"lumilang/(store|assist|account)", str(m.get("type"))):
                    self._sent[m["id"]] = m["type"].removeprefix("lumilang/")

        def got(payload: str | bytes) -> None:
            with contextlib.suppress(ValueError, TypeError, AttributeError):
                m = json.loads(payload)
                if m.get("type") == "result" and m.get("id") in self._sent:
                    ok = (
                        "ok"
                        if m["success"]
                        else f"error {m['error'].get('code')} {m['error'].get('message', '')[:120]}"
                    )
                    self.run.log(f"ws {self._sent.pop(m['id'])} -> {ok}")

        ws.on("framesent", sent)
        ws.on("framereceived", got)

    def open(self, path: str, ready: str = "lumilang-displays") -> Page:
        self.page.goto(self.stack.url + path)
        self.page.locator(ready).first.wait_for(timeout=60000)
        self.page.wait_for_timeout(1500)
        return self.page


def login_init(stack: Stack) -> str:
    tokens = {
        "access_token": stack.token,
        "token_type": "Bearer",
        "expires_in": 1800,
        "refresh_token": "",
        "expires": 4102444800000,
        "hassUrl": stack.url,
        "clientId": stack.url + "/",
    }
    return f"localStorage.setItem('hassTokens', {json.dumps(json.dumps(tokens))})"


# --- the story ------------------------------------------------------------------------------------------------------


class Story:
    def __init__(self, run: Run, hub: Hub, stack: Stack, browser: Browser) -> None:
        self.run, self.hub, self.stack, self.browser = run, hub, stack, browser
        self.ha = HA(stack.url, stack.token)
        self.ctx = browser.new_context(viewport=DESKTOP, color_scheme="light")
        self.ctx.add_init_script(login_init(stack))
        self.hubs = {k: browser.new_context(viewport=DESKTOP, color_scheme="light") for k in PERSONAS}
        self.app = HAPage(self.ctx, stack, run)
        self.vp = ""
        self.ids: dict[str, str] = {}
        self.ben_link: str | None = None
        self.anna_link: str | None = None
        self.panel: Page | None = None

    @property
    def A(self) -> Locator:
        return self.app.page.locator("lumilang-displays")

    def dlg(self) -> Locator:
        return self.A.locator("[role=dialog]").last

    def use_on_a_display(self) -> None:
        """A design opened by share link shows its item sheet first; "Use on a display…" leads on to the adopt sheet."""
        button = self.dlg().get_by_role("button", name="Use on a display…")
        until(lambda: button.count(), 20)
        button.click()

    # -- setup ------------------------------------------------------------------------------------------------------

    def _entities(self) -> set[str]:
        return {s["entity_id"] for s in self.ha.rest("GET", "/api/states")}

    def setup_home(self) -> None:
        """Anna's home: three template sensors, a new virtual panel open in its own 480x480 tab, and the store and
        cloud addresses set to the test hub (the only hub this HA may know)."""
        for name, st, unit, dc in (
            ("E2E Anna living temperature", "21.5", "°C", "temperature"),
            ("E2E Anna living temperature F", "70.7", "°F", "temperature"),
            ("E2E Anna living humidity", "48", "%", "humidity"),
        ):
            template_sensor(self.ha, name, st, unit, dc)
        self.ha.ws(
            type="config/entity_registry/update",
            entity_id=T_F,
            options_domain="sensor",
            options={"unit_of_measurement": "°F"},
        )
        menu = self.ha.flow("", {"handler": "lumilang"})
        done = self.ha.flow(f"/{menu['flow_id']}", {"next_step_id": "virtual"})
        self.vp = done["description_placeholders"]["link"].split("panel=")[1]
        self.ha.ws(type="lumilang/virtual/size", panel_id=self.vp, size=None)  # no size sheet over its tab (HA-155)
        entry = done["result"]["entry_id"]
        for step, key in (("store", "store_url"), ("cloud", "cloud_url")):
            options(self.ha, entry, step, {key: self.hub.url})
        needed = {T_C, T_F, HUM, LAMP, OUTSIDE}
        entities = until(lambda: (e := self._entities()) >= needed and e, 30) or self._entities()
        if missing := needed - entities:
            raise SystemExit(f"Home Assistant lacks {', '.join(sorted(missing))}: did demo load (ha.log)?")
        assert FENCED_DOMAIN not in {e.split(".")[0] for e in entities}
        self.panel = self.ctx.new_page()
        self.panel.set_viewport_size({"width": 480, "height": 480})
        self.panel.goto(f"{self.stack.url}/lumilang?panel={self.vp}")
        status = until(lambda: self._panel_status() == "online" and "online", 30) or self._panel_status()
        self.run.log(f"virtual panel status in HA after its tab opened: {status}")
        self.run.log(f"home: virtual panel {self.vp}, store and cloud address {self.hub.url}")

    def setup_fixtures(self) -> None:
        """The listed collection (Olive, the dev store's official account) and Ben's design, released unlisted by
        their owners on the store website, as CLD-66 says; Ben's share link is what reaches Anna."""
        olive, ben = PERSONAS["olive"], PERSONAS["ben"]
        living = bundle(
            "living_room",
            [label("title", "Living room", "title"), label("t", "21 °C", "numeral"), label("h", "Humidity 50 %")],
            None,
            {},
        )
        fenced = bundle(
            "pool_pump",
            [label("title", "Pool pump", "title"), label("p", "{pump}", "numeral")],
            [port("pump", FENCED_DOMAIN, "Pool pump", True)],
            {"pump": "off"},
        )
        for title, files, tags in ((LIVING, living, ["living", "room"]), (FENCED, fenced, ["living", "pool"])):
            _item, version = create(self.hub, olive, item(title, f"{title}: store e2e fixture.", files, tags))
            body, _ = approve(
                self.hubs["olive"],
                self.hub,
                olive,
                release(self.hub, olive, version),
                self.run,
                f"00-olive-{_item[:4]}",
            )
            self.run.log(f"olive released {title}: {body[:120]}")
        summary = "Room temperature, humidity and the lamp at a glance (store e2e fixture)."
        self.ids["climate"], self.ids["climate_v1"] = create(
            self.hub, ben, item(CLIMATE, summary, climate_files(False), ["climate"])
        )
        body, self.ben_link = approve(
            self.hubs["ben"], self.hub, ben, release(self.hub, ben, self.ids["climate_v1"]), self.run, "00-ben-v1"
        )
        self.run.log(f"ben released {CLIMATE} v1: {body[:160]}; share link {'yes' if self.ben_link else 'none'}")

    # -- 0 -----------------------------------------------------------------------------------------------------------

    def s0a(self) -> dict:
        ben = PERSONAS["ben"]
        page = hub_page(self.hubs["ben"], self.hub, ben, self.hub.url + "/login")
        try:
            shot = self.run.shot(page, "00-ben-signed-in")
            body = text(page.locator("body"))
        finally:
            page.close()
        users = self.hub.psql("select count(*) from users").strip()
        return {
            "pass": "Hello Ben E2E" in body and users == "3",
            "actual": f"page: {body[:80]}; hub users: {users} (the seeded personas, no new account)",
            "shot": shot,
        }

    def s0b(self) -> dict:
        anna = PERSONAS["anna"]
        menu = self.ha.flow("", {"handler": "lumilang"})
        form = self.ha.flow(f"/{menu['flow_id']}", {"next_step_id": "link"})
        wait = self.ha.flow(f"/{form['flow_id']}", {"url": self.hub.url})
        link = wait["description_placeholders"]["link"]
        if not link.startswith(self.hub.url + "/"):
            return {"pass": False, "actual": f"the device link is not on the test hub: {link.split('?')[0]}"}
        origins: list[str] = []
        page = self.hubs["anna"].new_page()
        page.on(
            "request",
            lambda r: (
                origins.append(f"{r.url.split('?')[0].removeprefix(self.hub.url)} origin={r.headers.get('origin')}")
                if r.method == "POST"
                else None
            ),
        )
        page.goto(link)
        if page.locator('input[name="email"]').count():
            page.fill('input[name="name"]', anna.name)
            page.fill('input[name="email"]', anna.email)
            self.run.shot(page, "00-anna-stub-signin")
            page.locator("form button").first.click()
            page.wait_for_load_state()
        self.run.shot(page, "00-anna-device-code")
        if not page.locator('button[value="approve"]').count():
            page.locator("form button").first.click()
            page.wait_for_load_state()
        self.run.shot(page, "00-anna-device-ask")
        page.locator('button[value="approve"]').click()
        page.wait_for_load_state()
        shot = self.run.shot(page, "00-anna-device-linked")
        body = text(page.locator("body"))
        page.close()

        def finished() -> dict | None:
            step = self.ha.rest("POST", f"/api/config/config_entries/flow/{wait['flow_id']}", {})
            return step if step.get("type") in ("create_entry", "abort") else None

        step = until(finished, 30, 1) or {}
        account = self.ha.ws(type="lumilang/account") or {}
        ok = step.get("type") == "create_entry" and account.get("name") == anna.name and "refused" not in body.lower()
        return {
            "pass": ok,
            "actual": (
                f"page: {body[:120]}; "
                f"flow {step.get('type')}; "
                f"account {account.get('state')} {account.get('name')!r}; "
                f"POSTs: {'; '.join(origins)}"
            ),
            "shot": f"00-anna-stub-signin, 00-anna-device-code, 00-anna-device-ask, {shot}",
        }

    # -- 1-12 --------------------------------------------------------------------------------------------------------

    def store_steps(self) -> None:
        r, page = self.run, self.app.open("/lumilang/store")
        A = self.A
        cards = A.locator(".store-card")
        until(lambda: cards.count() > 0, 30)

        def titles() -> list[str]:
            return cards.locator("h4").all_inner_texts()

        def s1() -> dict:
            shot = r.shot(page, "01-store")
            ctl = text(A.locator(".store-controls"))
            want = ["Top rated", "Most installed", "Newest", "Only what I can bind", "Open a share link"]
            shares = text(A.locator(".my-shares"))
            ok = cards.count() > 0 and all(w in ctl for w in want) and re.search("my shares", shares, re.I)
            return {
                "pass": bool(ok),
                "actual": (
                    f"{cards.count()} cards ({' | '.join(titles())}); controls: {ctl[:160]}; My shares: {shares[:80]}"
                ),
                "shot": shot,
            }

        def s2() -> dict:
            A.get_by_role("searchbox", name="Search designs").fill("living")
            until(lambda: titles() and all(re.search("living", t, re.I) or t == FENCED for t in titles()), 10)
            page.wait_for_timeout(1000)
            t = titles()
            return {
                "pass": LIVING in t and CLIMATE not in t,
                "actual": f"titles: {' | '.join(t)} (Climate corner is unlisted: only its link finds it)",
                "shot": r.shot(page, "02-search"),
            }

        def s3() -> dict:
            A.get_by_role("button", name="Newest").click()
            page.wait_for_timeout(800)
            A.get_by_role("button", name="Top rated").click()
            pressed = until(
                lambda: A.get_by_role("button", name="Top rated").get_attribute("aria-pressed") == "true", 10
            )
            return {
                "pass": bool(pressed),
                "actual": f"Top rated pressed={bool(pressed)}; titles: {' | '.join(titles())}",
                "shot": r.shot(page, "03-sort-rating"),
            }

        def s4() -> dict:
            A.get_by_role("searchbox", name="Search designs").fill("")
            before = until(lambda: (t := titles()) and FENCED in t and t, 10) or titles()
            A.get_by_label("Only what I can bind").check()
            after = until(lambda: (t := titles()) and FENCED not in t and t, 10) or titles()
            shot = r.shot(page, "04-bindable")
            A.get_by_label("Only what I can bind").uncheck()
            page.wait_for_timeout(1000)
            ok = FENCED in before and FENCED not in after and LIVING in after
            return {
                "pass": ok,
                "actual": f"before: {' | '.join(before)}; after: {' | '.join(after)} ({FENCED} needs {FENCED_DOMAIN})",
                "shot": shot,
            }

        card = cards.filter(has=page.locator("h4", has_text=re.compile(f"^{LIVING}$"))).first

        def s5() -> dict:
            card.get_by_role("button", name="Details", exact=True).click()
            d = until(lambda: (t := text(self.dlg())) and "Use on a display" in t and t, 15) or text(self.dlg())
            ok = all(w.lower() in d.lower() for w in ("Versions", "Your rating", "Use on a display"))
            return {"pass": ok, "actual": d[:400], "shot": r.shot(page, "05-item-sheet")}

        def s6() -> dict:
            self.dlg().get_by_role("radio", name="4 of 5 stars").click()
            self.dlg().get_by_role("button", name="Save rating").click()
            note = until(lambda: text(self.dlg().locator(".rate [role=status]")), 10) or ""
            shot = r.shot(page, "06-rate-before-install")
            self.dlg().get_by_role("button", name="Close").last.click()
            stored = self.hub.psql("select count(*) from store.ratings").strip()
            return {
                "pass": "once you have installed or reused" in note and stored == "0",
                "actual": f"note: {note}; hub ratings: {stored}",
                "shot": shot,
            }

        r.step("1", "Open the store page", s1)
        r.step("2", "Search 'living'", s2)
        r.step("3", "Sort by Top rated", s3)
        r.step("4", "Only what I can bind", s4)
        r.step("5", "Open a listed design's sheet", s5)
        r.step("6", "Rate before installing", s6)
        self.adopt_steps(page)

    def adopt_steps(self, page: Page) -> None:
        r, A, dlg = self.run, self.A, self.dlg

        def sel(hint: str) -> Locator:
            return dlg().get_by_role("combobox", name=hint, exact=True)

        def findings() -> str:
            return text(dlg().locator(".adopt-findings"))

        def install() -> Locator:
            return dlg().get_by_role("button", name="Install", exact=True)

        def s7() -> dict:
            if not self.ben_link:
                return {"pass": False, "actual": "no share link from Ben's approval (setup)"}
            A.get_by_role("button", name="Open a share link…").click()
            dlg().get_by_label("Share link").fill(self.ben_link)
            r.shot(page, "07a-open-share-link")
            dlg().get_by_role("button", name="Open", exact=True).click()
            self.use_on_a_display()
            until(lambda: dlg().locator(".port-row").count() >= 3, 20)
            s = dlg().locator("select").first
            until(lambda: s.locator("option").count() > 1, 10)
            default = s.evaluate("el => ({v: el.value, t: el.options[el.selectedIndex]?.text})")
            opts = s.locator("option").all_inner_texts()
            status = self._panel_status()
            shot = r.shot(page, "07-adopt-sheet")
            s.select_option(self.vp)
            page.wait_for_timeout(1500)
            rows = [text(dlg().locator(".port-row").nth(i)) for i in range(dlg().locator(".port-row").count())]
            temp = next((x for x in rows if "temperature" in x.lower()), "")
            online = default["v"] != "" and "offline" not in (default["t"] or "")
            ok = CLIMATE in text(dlg()) and online and len(rows) == 3 and "Required" in temp
            return {
                "pass": ok,
                "actual": (
                    f"HA status of the virtual panel: {status}; "
                    f"default panel: {default['t']!r} ({'the virtual panel' if default['v'] == self.vp else 'none'}); "
                    f"options: {' / '.join(opts)}; "
                    f"rows: {' || '.join(x[:110] for x in rows)}"
                ),
                "shot": f"07a-open-share-link, {shot}",
            }

        def s8() -> dict:
            sel("Room temperature").select_option(T_F)
            f = until(lambda: (x := findings()) and "°F" in x and x, 10) or findings()
            return {
                "pass": "°F" in f and "°C" in f and install().is_enabled(),
                "actual": f"findings: {f or '(none)'}; install enabled={install().is_enabled()}",
                "shot": r.shot(page, "08-unit-mismatch"),
            }

        def s9() -> dict:
            sel("Room temperature").select_option(T_C)
            sel("Room humidity").select_option("")
            until(lambda: "°F" not in findings(), 10)
            humidity = dlg().locator('[data-port="humidity"]')
            hum = until(lambda: (x := text(humidity)) and "stays empty" in x.lower() and x, 10) or ""
            return {
                "pass": "°F" not in findings() and "stays empty" in hum.lower(),
                "actual": f"findings: {findings() or '(none)'}; humidity row: {hum[:160]}",
                "shot": r.shot(page, "09-celsius-humidity-empty"),
            }

        def s10() -> dict:
            sel("Room temperature").select_option("")
            disabled = until(lambda: not install().is_enabled(), 10)
            return {
                "pass": bool(disabled),
                "actual": f"install enabled={install().is_enabled()}; findings: {findings() or '(none)'}",
                "shot": r.shot(page, "10-required-missing"),
            }

        def s11() -> dict:
            sel("Room temperature").select_option(T_C)
            sel("Room humidity").select_option(HUM)
            sel("Lamp").select_option(LAMP)
            img = until(lambda: dlg().locator(".adopt-preview").locator("img, canvas").count(), 20) or 0
            page.wait_for_timeout(2500)
            return {
                "pass": img > 0 and install().is_enabled(),
                "actual": (
                    f"preview images={img}; "
                    f"install enabled={install().is_enabled()}; "
                    f"findings: {findings() or '(none)'}"
                ),
                "shot": r.shot(page, "11-mapped-preview"),
            }

        def s12() -> dict:
            chosen = dlg().locator("select").first.input_value()
            if chosen != self.vp:
                return {
                    "pass": False,
                    "actual": f"SAFETY STOP: selected panel {chosen} is not the virtual panel {self.vp}",
                }
            install().click()
            note = (
                until(lambda: (x := text(dlg().locator(".adopt-form [role=status]"))) and "Shown on" in x and x, 20)
                or ""
            )
            shot = r.shot(page, "12-installed")
            pin = self._pin()
            uses = self.hub.psql("select kind from store.uses").split()
            assert self.panel is not None
            self.panel.wait_for_timeout(3000)
            self.panel.screenshot(path=str(r.out / "shots" / "12b-virtual-panel.png"))
            ok = (
                "Shown on Virtual panel" in note
                and pin.get("seq") == 1
                and len(pin.get("bindings") or {}) == 3
                and "install" in uses
            )
            dlg().get_by_role("button", name="Close").last.click()
            return {
                "pass": ok,
                "actual": (
                    f"note: {note}; "
                    f"pin seq {pin.get('seq')} label {pin.get('label')}, bindings {sorted(pin.get('bindings') or {})}; "
                    f"hub uses: {uses}"
                ),
                "shot": f"{shot}, 12b-virtual-panel",
            }

        r.step("7", "Open Ben's share link: adopt sheet, default panel online", s7)
        r.step("8", "Map temperature to the °F sensor", s8)
        r.step("9", "°C sensor, humidity empty", s9)
        r.step("10", "Clear the required port", s10)
        r.step("11", "Map all ports, preview", s11)
        r.step("12", "Install v1 on the virtual panel", s12)
        why = "a design opened from a share link has no Store card or item sheet (as in live run 2)"
        r.step(
            "13", "Card after install", lambda: {"pass": None, "actual": f"N/A: {why}; On your displays lists it (25a)"}
        )
        r.step(
            "14",
            "Rate 4 stars with a comment",
            lambda: {"pass": None, "actual": f"N/A: {why}, so it cannot be rated in HA"},
        )

    def _panel_status(self) -> str:
        rows = self.ha.ws(type="lumilang/panels/list")["panels"]
        me = next((p for p in rows if p.get("panel_id") == self.vp), {})
        why = [a.get("key") for a in me.get("attention") or []]
        return f"{me.get('status')}{' ' + ','.join(why) if why else ''}"

    def _pin(self) -> dict:
        """The installed store design's sidecar pin and bindings, as lumilang/store/installed reports them."""
        rows = self.ha.ws(type="lumilang/store/installed")["installed"]
        mine = next((p for p in rows if p.get("item") == self.ids.get("climate")), {})
        return {**mine, "bindings": mine.get("mapping")} if mine else {}

    # -- 23-24 (run before 15-22: HA looks for updates at most every 10 min, HA-30, and an adopt sheet opened in 22
    #    would be that look; Ben's v2 is out before Anna's next look, as "a week later" is) -------------------------

    def update_steps(self) -> None:
        r, ben = self.run, PERSONAS["ben"]
        s, v2 = hub_call(
            self.hub,
            ben,
            "POST",
            f"/v1/items/{self.ids['climate']}/versions",
            {"label": "2.0.0", "changelog": "Adds an optional outdoor temperature", "files": climate_files(True)},
        )
        if s not in (200, 201):
            r.log(f"ben v2 refused: {s} {json.dumps(v2)[:300]}")
        else:
            vid = (v2.get("version") or v2)["id"]
            body, _ = approve(self.hubs["ben"], self.hub, ben, release(self.hub, ben, vid), r, "23-ben-v2")
            r.log(f"ben released v2: {body[:120]}")
        before = self._pin()
        page = self.app.open("/lumilang")
        A, dlg = self.A, self.dlg

        def s23() -> dict:
            region = A.get_by_role("region", name="Store updates")
            t = until(lambda: (x := text(region)) and "Update available" in x and x, 20) or text(region)
            with contextlib.suppress(Exception):
                region.scroll_into_view_if_needed(timeout=3000)
            shot = r.shot(page, "23a-home-update")
            ok = re.search(r"2\.0\.0 is ready for", t) and "Update available: 2.0.0" in t and before.get("seq") == 1
            return {
                "pass": bool(ok),
                "actual": f"Home: {t or '(no update row)'}; pin before Apply: seq {before.get('seq')}",
                "shot": shot,
            }

        def s24() -> dict:
            A.get_by_role("region", name="Store updates").get_by_role(
                "button", name=re.compile("Update available")
            ).first.click()
            until(lambda: dlg().locator(".port-row").count() > 0, 20)
            s = dlg().locator("select").first
            default = s.evaluate("el => ({v: el.value, t: el.options[el.selectedIndex]?.text})")
            asked = (
                dlg()
                .locator(".port-row")
                .evaluate_all("rs => rs.filter(r => !r.closest('details')).map(r => r.getAttribute('data-port'))")
            )
            dlg().locator("details.adopt-earlier > summary").click()
            page.wait_for_timeout(500)
            kept = (
                dlg()
                .locator("details.adopt-earlier .port-row")
                .evaluate_all("rs => rs.map(r => `${r.getAttribute('data-port')}=${r.querySelector('select').value}`)")
            )
            shot = r.shot(page, "24a-update-sheet")
            with contextlib.suppress(Exception):
                dlg().get_by_role("combobox", name="Outdoor temperature", exact=True).select_option(
                    OUTSIDE, timeout=5000
                )
            page.wait_for_timeout(1500)
            if s.input_value() != self.vp:
                return {
                    "pass": False,
                    "actual": (
                        f"SAFETY STOP: selected {s.input_value()}; default {default['t']!r}; asked {asked}; kept {kept}"
                    ),
                }
            dlg().get_by_role("button", name="Apply update").click()
            note = (
                until(lambda: (x := text(dlg().locator(".adopt-form [role=status]"))) and "Shown on" in x and x, 20)
                or ""
            )
            r.shot(page, "24b-update-applied")
            assert self.panel is not None
            self.panel.wait_for_timeout(3000)
            self.panel.screenshot(path=str(r.out / "shots" / "24c-virtual-panel-v2.png"))
            pin = self._pin()
            with contextlib.suppress(Exception):
                dlg().get_by_role("button", name="Close").last.click(timeout=3000)
            want = [f"temperature={T_C}", f"humidity={HUM}", f"lamp={LAMP}"]
            ok = default["v"] == self.vp and asked == ["outdoor_temp"] and all(w in kept for w in want)
            ok = ok and "Shown on Virtual panel" in note and pin.get("seq") == 2
            return {
                "pass": ok,
                "actual": (
                    f"default panel {default['t']!r}; "
                    f"asked: {','.join(a or '' for a in asked)}; "
                    f"earlier choices: {', '.join(kept)}; "
                    f"after Apply: {note}; "
                    f"pin seq {pin.get('seq')}"
                ),
                "shot": f"{shot}, 24b-update-applied, 24c-virtual-panel-v2",
            }

        r.step("23", "Ben's v2 shows on Home with its chip; nothing applied by itself", s23)
        r.step("24", "Update sheet: mapping and panel kept, only the new port asked, Apply installs v2", s24)

    # -- 15-22 -------------------------------------------------------------------------------------------------------

    def ai_steps(self) -> None:
        r = self.run
        page = self.app.open("/lumilang/ai")
        A, dlg = self.A, self.dlg
        until(lambda: A.get_by_role("button", name="Edit", exact=True).count(), 20)
        removed = {"taps": 0}

        def s15() -> dict:
            A.get_by_role("button", name="Edit", exact=True).first.click()
            tabs = until(lambda: "|".join(dlg().get_by_role("tab").all_inner_texts()), 15) or ""
            return {
                "pass": all(x in tabs for x in ("Document", "Sample values", "Ports")),
                "actual": f"tabs: {tabs}",
                "shot": r.shot(page, "15-doc-editor"),
            }

        def s16() -> dict:
            ta = dlg().get_by_role("textbox", name="Document")  # CodeMirror: its text is the view's, not the element's
            view = "(e.cmTile.view || e.cmTile.root.view)"
            doc = json.loads(ta.evaluate(f"e => {view}.state.doc.toString()"))
            done = False

            def walk(n: Any) -> None:
                nonlocal done
                if isinstance(n, dict):
                    if "on" in n:  # an output no port can express (PLAN 5.5): taken out, as in the live runs
                        del n["on"]
                        removed["taps"] += 1
                    if not done and n.get("type") == "label" and isinstance(n.get("text"), str):
                        n["text"], done = "Living room climate", True
                    for v in list(n.values()):
                        walk(v)
                elif isinstance(n, list):
                    for v in n:
                        walk(v)

            walk(doc["root"])
            doc["root"].setdefault("children", []).append(label("e2e_temp", read(T_C), "title"))
            change = "{changes: {from: 0, to: v.state.doc.length, insert: t}}"
            replace = f"(e, t) => {{ const v = {view}; v.dispatch({change}) }}"
            ta.evaluate(replace, json.dumps(doc, indent=2))
            dlg().get_by_role("button", name="Check").click()
            chk = until(lambda: text(dlg().locator(".doc-check")), 10) or ""
            shot = r.shot(page, "16-edited-checked")
            dlg().get_by_role("tab", name="Ports").click()
            ports = until(lambda: (x := text(dlg().locator("[role=tabpanel]"))) and T_C in x and x, 10) or ""
            return {
                "pass": T_C in ports,
                "actual": (
                    f"title changed={done}; "
                    f"tap actions removed={removed['taps']}; "
                    f"check: {chk or '(none)'}; "
                    f"ports: {ports[:200]}"
                ),
                "shot": shot,
            }

        def s17() -> dict:
            dlg().get_by_role("button", name="Save as new version").click()
            row = (
                until(
                    lambda: (
                        (x := text(A.locator(".cai-vname").first.locator(".."))) and "Edited from version" in x and x
                    ),
                    15,
                )
                or ""
            )
            old = self.ha.ws(type="lumilang/assist/list")["entries"]
            ok = "Edited from version 1" in row and len(old) == 2 and not old[1]["edited"]
            return {
                "pass": ok,
                "actual": f"newest row: {row}; versions: {len(old)}, the first unchanged={not old[1]['edited']}",
                "shot": r.shot(page, "17-saved-new-version"),
            }

        def open_share() -> None:
            A.get_by_role("button", name="Share…").first.click()
            dlg().get_by_label("Title", exact=True).wait_for(timeout=15000)
            dlg().get_by_label("Title", exact=True).fill(SHARE_TITLE)

        def s18() -> dict:
            open_share()
            dlg().locator("details.publish-out summary").click()
            page.wait_for_timeout(800)
            dlg().locator("fieldset.publish-target").scroll_into_view_if_needed()
            shot = r.shot(page, "18-publish-sheet")
            size = (
                "els => els.map(e => { const r = e.getBoundingClientRect(); "
                "return `${Math.round(r.width)}x${Math.round(r.height)}`; })"
            )
            radios = dlg().locator('input[name="df-pub-target"]').evaluate_all(size)
            labels = dlg().locator("fieldset.publish-target label").all_inner_texts()
            out = dlg().locator("details.publish-out pre").inner_text()
            (r.out / "publish-preview.json").write_text(out)
            leaky = bool(re.search(r"e2e_anna|E2E Anna|sensor\.[a-z]|light\.[a-z]", out))
            alerts = text(dlg().locator("[role=alert]"))
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(1000)
            dlg().locator("fieldset.publish-target").scroll_into_view_if_needed()
            r.shot(page, "18b-publish-sheet-390")
            narrow = dlg().locator('input[name="df-pub-target"]').evaluate_all(size)
            page.set_viewport_size(DESKTOP)
            sized = all(x in ("16x16", "18x18", "20x20") for x in radios + narrow)
            keys = [p.get("key") for p in json.loads(out).get("bindings.json", {}).get("ports", [])]
            ok = (
                not leaky
                and not alerts
                and sized
                and [x.strip() for x in labels] == ["Private draft", "Unlisted link", "Public"]
            )
            return {
                "pass": ok,
                "actual": (
                    f"leak alerts: {alerts or 'none'}; "
                    f"entity id/name in output: {leaky}; "
                    f"ports {keys}; "
                    f"radios desktop {radios}, 390 px {narrow}; "
                    f"labels {'|'.join(labels)}"
                ),
                "shot": f"{shot}, 18b-publish-sheet-390",
            }

        def s19() -> dict:
            dlg().get_by_label("Private draft").check()
            dlg().get_by_role("button", name="Share", exact=True).click()
            d = until(lambda: (x := text(dlg())) and "private draft (v1)" in x and x, 20) or text(dlg())
            shot = r.shot(page, "19-published-private")
            dlg().get_by_role("button", name="Close").last.click()
            mine = self.hub.psql(f"select visibility from store.items where owner_id = '{PERSONAS['anna'].id}'").split()
            return {
                "pass": "private draft (v1)" in d and mine == ["private"],
                "actual": f"{d[:160]}; hub: Anna's items {mine}",
                "shot": shot,
            }

        def s20a() -> dict:
            open_share()
            dlg().get_by_label("Public").check()
            # A public listing needs a summary before Share is offered; the gate's other checks are what refuse it here.
            dlg().get_by_label("Summary").fill("A climate screen for the living room.")
            dlg().get_by_role("button", name="Share", exact=True).click()
            lines = until(lambda: dlg().locator(".gate-lines li").all_inner_texts(), 20) or []
            d = text(dlg())
            shot = r.shot(page, "20a-public-refused")
            dlg().get_by_role("button", name="Close").last.click()
            flat = [re.sub(r"\s+", " ", x) for x in lines]
            return {
                "pass": bool(lines) and "did not let it become" in d and "manifest" not in " ".join(flat),
                "actual": f"{d[:140]}; lines: {' || '.join(flat)}",
                "shot": shot,
            }

        state: dict[str, str | None] = {"approve": None}

        def s20() -> dict:
            open_share()
            dlg().get_by_label("Unlisted link").check()
            dlg().get_by_role("button", name="Share", exact=True).click()
            until(lambda: dlg().locator("a.btn").count(), 20)
            d = text(dlg())
            links = dlg().locator("a").evaluate_all("as => as.map(a => [a.textContent.trim(), a.getAttribute('href')])")
            r.log(f"links in the sheet: {links}")
            state["approve"] = next((h for t, h in links if "Approve" in t), None)
            shot = r.shot(page, "20-published-unlisted")
            dlg().get_by_role("button", name="Close").last.click()
            ok = bool(state["approve"]) and "Approve" in d and (state["approve"] or "").startswith(self.hub.url + "/")
            where = (state["approve"] or "none").split("/store/")[0]
            return {"pass": ok, "actual": f"{d[:200]}; approve link on {where}", "shot": shot}

        def s20c() -> dict:
            self.app.open("/lumilang/store")
            row = A.locator('section[aria-label="My shares"] .share-row').filter(has_text="Living room climate").first
            link = row.get_by_role("link", name="Approve on the store website")
            href = until(lambda: link.get_attribute("href", timeout=2000), 20)
            with contextlib.suppress(Exception):
                row.scroll_into_view_if_needed(timeout=3000)
            shot = r.shot(page, "20c-my-shares-pending")
            state["approve"] = state["approve"] or href
            ok = bool(href) and href.startswith(self.hub.url + "/store/submissions/")
            return {
                "pass": ok,
                "actual": f"row: {text(row)[:200]}; approve link {'on the test hub' if ok else href}",
                "shot": shot,
            }

        def s21() -> dict:
            if not state["approve"]:
                return {"pass": False, "actual": "no approve link from step 20 or 20c"}
            after, _ = approve(self.hubs["anna"], self.hub, PERSONAS["anna"], state["approve"], r, "21")
            self.app.open("/lumilang/store")
            mine = A.locator('section[aria-label="My shares"]')
            row = mine.locator(".share-row").filter(has_text="Living room climate").first
            self.anna_link = until(lambda: row.get_by_label("Share link").input_value(), 20)
            with contextlib.suppress(Exception):
                row.scroll_into_view_if_needed(timeout=3000)
            copy = row.get_by_role("button", name="Copy link").count()
            shot = r.shot(page, "21c-my-shares")
            ok = bool(self.anna_link) and copy == 1 and not re.search("refused|not open", after, re.I)
            return {
                "pass": ok,
                "actual": (
                    f"after approve: {after[:160]}; "
                    f"My shares row: {text(row)[:160]}; "
                    f"link {'…/v1/s/<token>' if self.anna_link else 'none'}"
                ),
                "shot": f"21-a-approve-page, 21-b-approve-result, {shot}",
            }

        def s22() -> dict:
            if not self.anna_link:
                return {"pass": False, "actual": "no link from step 21"}
            A.get_by_role("button", name="Open a share link…").click()
            dlg().get_by_label("Share link").fill(self.anna_link)
            dlg().get_by_role("button", name="Open", exact=True).click()
            self.use_on_a_display()
            rows = until(lambda: dlg().locator(".port-row").count(), 20) or 0
            d = text(dlg())
            shot = r.shot(page, "22-adopt-from-share")
            dlg().get_by_role("button", name="Close").last.click()
            return {
                "pass": f"Use “{SHARE_TITLE}” on a display" in d and rows > 0,
                "actual": f"{d[:200]}; port rows {rows} (not installed)",
                "shot": shot,
            }

        r.step("15", "Edit (advanced) on the assistant's version", s15)
        r.step("16", "Change the title, bind the living-room temperature, Check", s16)
        r.step("17", "Save as new version", s17)
        r.step("18", "Share… sheet: neutral ports, no leak, radios sized and labelled (desktop and 390 px)", s18)
        r.step("19", "Publish as private draft", s19)
        r.step("20a", "Ask for Public: the gate's refusal lists its checks", s20a)
        r.step("20", "Unlisted link: submission and approve link", s20)
        r.step("20c", "The pending approval and its link in My shares", s20c)
        r.step("21", "Approve on the store website; My shares shows the share link", s21)
        r.step("22", "Open that share link in HA: adopt sheet", s22)

    # -- 25 ----------------------------------------------------------------------------------------------------------

    def cleanup_steps(self) -> None:
        r = self.run
        page = self.app.open("/lumilang/store")
        A, dlg = self.A, self.dlg
        assert self.panel is not None
        region = A.get_by_role("region", name="On your displays")
        row = region.locator("li").filter(has_text="climate-corner-e2e.lumi.json")

        def s25a() -> dict:
            until(lambda: row.count(), 20)
            row.scroll_into_view_if_needed()
            before = text(row)
            row.get_by_role("button", name="Re-map entities…").click()
            hum = dlg().get_by_role("combobox", name="Room humidity", exact=True)
            had = until(lambda: hum.input_value(), 20)
            hum.select_option("")
            page.wait_for_timeout(1500)
            r.shot(page, "25a-remap-sheet")
            dlg().get_by_role("button", name="Save mapping").click()
            note = (
                until(
                    lambda: (x := text(dlg().locator(".adopt-form [role=status]"))) and "Mapping saved" in x and x, 20
                )
                or ""
            )
            r.shot(page, "25b-remapped")
            dlg().get_by_role("button", name="Close").last.click()
            self.panel.wait_for_timeout(2000)
            self.panel.screenshot(path=str(r.out / "shots" / "25c-virtual-panel-remapped.png"))
            mapped = self._pin().get("bindings") or {}
            ok = had == HUM and "Mapping saved" in note and "humidity" not in {k for k, v in mapped.items() if v}
            return {
                "pass": ok,
                "actual": f"row: {before}; humidity was {had}, now {mapped.get('humidity')!r}; {note}",
                "shot": "25a-remap-sheet, 25b-remapped, 25c-virtual-panel-remapped",
            }

        def s25b() -> dict:
            row.get_by_role("button", name="Remove…").click()
            page.wait_for_timeout(800)
            r.shot(page, "25d-remove-confirm")
            confirm = page.get_by_role("dialog").last.get_by_role("button", name=re.compile("^Remove"))
            confirm.last.click()
            left = until(lambda: row.count() == 0, 20)
            r.shot(page, "25e-removed")
            self.panel.wait_for_timeout(2000)
            self.panel.screenshot(path=str(r.out / "shots" / "25f-virtual-panel-room.png"))
            return {
                "pass": bool(left) and not self._pin(),
                "actual": f"rows left for the file: {row.count()}; pin {'gone' if not self._pin() else 'still there'}",
                "shot": "25d-remove-confirm, 25e-removed, 25f-virtual-panel-room",
            }

        def s25c() -> dict:
            mine = A.locator('section[aria-label="My shares"]')
            share = mine.locator(".share-row").filter(has_text="Living room climate").first
            share.scroll_into_view_if_needed()
            share.get_by_role("button", name="Make private").click()
            page.wait_for_timeout(800)
            confirm = page.get_by_role("dialog").last.get_by_role("button", name="Make private")
            if confirm.count():
                confirm.click()
            gone = until(lambda: "Private" in text(share) and not share.get_by_label("Share link").count(), 20)
            shot = r.shot(page, "25g-unlisted")
            vis = self.hub.psql(f"select visibility from store.items where owner_id = '{PERSONAS['anna'].id}'").split()
            return {
                "pass": bool(gone) and vis == ["private"],
                "actual": f"row: {text(share)}; hub: {vis}",
                "shot": shot,
            }

        def s25d() -> dict:
            self.app.open("/lumilang/panels")
            A.get_by_role("button", name="Unlink").first.click()
            page.wait_for_timeout(800)
            r.shot(page, "25h-unlink-confirm")
            page.get_by_role("dialog").last.get_by_role("button", name="Unlink").click()
            gone = until(lambda: self.ha.ws(type="lumilang/account") is None, 20)
            shot = r.shot(page, "25i-unlinked")
            grants = self.hub.psql(f"select count(*) from grants where user_id = '{PERSONAS['anna'].id}'").strip()
            return {
                "pass": bool(gone) and "Anna E2E" not in text(A) and grants == "0",  # a revoke deletes the grant
                "actual": f"HA account: {'none' if gone else 'still linked'}; Anna's grants on the hub: {grants}",
                "shot": f"25h-unlink-confirm, {shot}",
            }

        r.step("25a", "Re-map from On your displays", s25a)
        r.step("25b", "Remove the installed design", s25b)
        r.step("25c", "Make the share private from My shares", s25c)
        r.step("25d", "Unlink the account in the UI", s25d)

    def isolation(self) -> dict:
        """Nothing in this run reached another hub: HA's log names none, and its addresses are the test hub's."""
        log = self.stack.log()
        other = sorted(set(re.findall(r"https?://[a-z0-9.-]*ts\.net[^\s'\"]*", log)))
        settings = (
            json.loads((self.stack.workdir / "config/.storage/lumilang.settings").read_text()).get("data", {})
            if self.stack.workdir and (self.stack.workdir / "config/.storage/lumilang.settings").exists()
            else {}
        )
        urls = {k: v for k, v in settings.items() if isinstance(v, str) and v.startswith("http")}
        ok = not other and all(v == self.hub.url for v in urls.values())
        return {
            "pass": ok,
            "actual": f"addresses in HA's settings: {urls}; other hubs named in HA's log: {other or 'none'}",
        }

    def play(self) -> None:
        r = self.run
        self.setup_home()
        r.step("0a", "Ben signs in at the hub (stub sign-in)", self.s0a)
        self.setup_fixtures()
        r.step("0b", "Anna links HA through the device grant (stub sign-in, real browser)", self.s0b)
        self.store_steps()
        self.update_steps()
        self.ai_steps()
        self.cleanup_steps()
        r.step("iso", "The stack talked only to the test hub", self.isolation)


def main() -> int:
    out = Path(os.environ.get("E2E_OUT") or ROOT / "out" / "store-e2e" / time.strftime("%Y%m%d-%H%M%S"))
    run = Run(out)
    ffa = Path(os.environ.get("FFA_DIR", ROOT.parent / "private-server")).resolve()
    install = os.environ.get("E2E_INSTALL", str(ROOT))
    hub = stack = None
    try:
        hub = Hub(ffa, port=int(os.environ.get("E2E_HUB_PORT", 18080))).up()
        run.log(f"hub {hub.url} from {ffa} (IDP=stub), Postgres {hub.database_url}")
        stack = Stack(os.environ.get("HA_VERSION", LATEST), "native", install=install)
        stack.seed = {".storage/lumilang.assist_history": json.dumps(assistant_version())}
        stack.up()
        run.log(f"HA {stack.version} at {stack.url}, lumilang installed from {install}")
        with sync_playwright() as pw:
            exe = os.environ.get("E2E_CHROME")
            browser = pw.chromium.launch(**({"executable_path": exe} if exe else {}))
            try:
                Story(run, hub, stack, browser).play()
            finally:
                browser.close()
    except SystemExit as err:  # a hub or stack that would not start carries its reason as a note, which it never prints
        run.log("\n".join([str(err), *getattr(err, "__notes__", [])]))
        raise
    finally:
        if stack:
            with contextlib.suppress(OSError):  # a stack that would not start has taken its log down with it
                (out / "ha.log").write_text(stack.log())
            stack.down()
        if hub:
            hub.down(keep=out)
        head = (
            f"# Store e2e on the stub stack, {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}\n\n"
            f"HA {os.environ.get('HA_VERSION', LATEST)}, lumilang from `{install}`, the server from `{ffa}`; "
            "the live column is run 2 of 2026-10-13 (a real hub, HA and sign-in provider)."
        )
        (out / "results.md").write_text(run.table(head))
        run.log(f"results: {out / 'results.md'}")
    # A run that proves nothing is not a pass: no row may fail, and at least one must have passed (13 and 14 are
    # N/A by design, so a story that answered only N/A has shown nothing).
    return 0 if any(r["pass"] is True for r in run.rows) and all(r["pass"] is not False for r in run.rows) else 1


if __name__ == "__main__":
    sys.exit(main())
