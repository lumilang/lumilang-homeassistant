"""The studio story (HA-100, the server's SRV-118) on a throwaway stack: a screen kept in the studio reaches a panel.

lumilang-fleet-api (IDP=stub, its own Postgres, STUDIO_URL set), a pinned HA linked to Anna's account, and
scripts/panel_emulator.py as the panel, drawing each change with the engine's render_harness. Steps: the studio is
refused until HA's admin allows it; Anna's screen waits and is on the panel after the admin's yes; a value changes on the panel
when its entity changes; a save in the studio waits the same way without a new send; Ben reaches nothing of Anna's;
withdrawing in HA refuses at once. Writes OUT/results.json and the panel's frames.

    HASS_BIN=... PG_BIN=... NODE_BIN=... FFA_DIR=<server checkout> python tests/store_e2e/studio_story.py \\
        --render-harness <lumilang-engine>/lumilang/render_harness/build/render_harness --out OUT
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT))

from ha import HA, wait_for  # noqa: E402
from hub import PERSONAS, Hub, Persona  # noqa: E402
from stack import LATEST, Stack  # noqa: E402

from tests.e2e.fixtures import Panel  # noqa: E402

STUDIO = (
    "https://lumilang.test/studio"  # the studio's own address; requests go to the hub, the origin header names this
)
PANEL = "studio-hall"
SOURCE = "input_number.living_temperature"  # harness/config/packages/tiles.yaml, 19 at start
SCREEN = {
    "lumilang": 1,
    "id": "hall",
    "root": {
        "type": "col",
        "width": "fill",
        "height": "fill",
        "align": "center",
        "justify": "center",
        "gap": "3mm",
        "children": [
            {"type": "label", "id": "title", "text": "{title}", "style": {"font": "title"}},
            {
                "type": "label",
                "id": "temp",
                "text": "{fixed(temp, 1)} °C",
                "reserve": "88.8 °C",
                "style": {"font": "display"},
            },
            {"type": "label", "id": "where", "text": "Living room, from Home Assistant", "style": {"font": "label"}},
        ],
    },
}


class Studio:
    """One person in the studio: the stub sign-in, then the API with the session cookie and the studio's origin."""

    def __init__(self, hub: Hub, who: Persona) -> None:
        self.hub, self.http = hub, requests.Session()
        self.cookie = ""
        here = self.http.get(f"{hub.url}/studio/login", allow_redirects=False)
        login = here.cookies.get("__Secure-studio_login")
        authorize = here.headers["location"]
        state = re.search(r"state=([^&]+)", authorize).group(1)
        back = self.http.get(
            f"{hub.url}/stub/approve",
            params={"state": requests.utils.unquote(state), "name": who.name, "email": who.email},
            allow_redirects=False,
        ).headers["location"]
        # The stub sends every sign-in back to the account site's /callback; the code and state are the studio's.
        done = self.http.get(
            f"{hub.url}/studio/callback?{urlsplit(back).query}",
            headers={"cookie": f"__Secure-studio_login={login}"},
            allow_redirects=False,
        )
        self.cookie = f"__Secure-studio_session={done.cookies['__Secure-studio_session']}"

    def api(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        headers = {"origin": urlsplit(STUDIO)._replace(path="").geturl(), "cookie": self.cookie}
        r = self.http.request(method, f"{self.hub.url}/studio/api{path}", json=body, headers=headers)
        return r.status_code, r.json() if r.content else None


def link_account(ha: HA, hub: Hub, who: Persona) -> None:
    """HA's account link, as a person does it: the device code shown in HA, approved on the hub's /device."""
    menu = ha.flow("", {"handler": "lumilang"})
    form = ha.flow(f"/{menu['flow_id']}", {"next_step_id": "link"})
    wait = ha.flow(f"/{form['flow_id']}", {"url": hub.url})
    link = wait["description_placeholders"]["link"]
    jar: dict[str, str] = {}  # by hand: the hub's cookies are Secure, which requests keeps off plain http

    def go(method: str, url: str, **kw: Any) -> requests.Response:
        r = requests.request(
            method,
            url,
            headers={**kw.pop("headers", {}), "cookie": "; ".join(f"{k}={v}" for k, v in jar.items())},
            allow_redirects=False,
            **kw,
        )
        jar.update(r.cookies.get_dict())
        return r

    page = go("GET", link)
    while page.is_redirect:
        target = urljoin(page.url, page.headers["location"])
        if "/stub/authorize" in target:
            state = re.search(r"state=([^&]+)", target).group(1)
            target = f"{hub.url}/stub/approve?state={state}&name={who.name}&email={who.email}"
        page = go("GET", target)
    code = re.search(r'name="user_code" value="([^"]+)"', page.text) or re.search(r"user_code=([A-Z0-9-]+)", link)
    ok = go(
        "POST",
        f"{hub.url}/device",
        data={"user_code": code.group(1), "decision": "approve"},
        headers={"origin": hub.url},
    )
    assert ok.status_code == 200, ok.text[:300]
    wait_for(
        lambda: (
            ha.rest("POST", f"/api/config/config_entries/flow/{wait['flow_id']}", {}).get("type") == "create_entry"
            or (ha.ws(type="lumilang/account") or {}).get("name") == who.name
        ),
        "HA finishing the account link",
        30,
    )


def allow(ha: HA, allowed: bool) -> None:
    """The admin's choice, as Displays → Settings makes it (LumiLang studio)."""
    ha.ws(type="lumilang/settings/set", studio={"allowed": allowed, "domains": ["input_number"]})


def waiting(ha: HA) -> list[dict[str, Any]]:
    return ha.ws(type="lumilang/assist/list")["waiting"]


def yes(ha: HA) -> None:
    """The admin's yes to the one design that waits, as the page's dialog gives it."""
    (design,) = waiting(ha)
    ha.ws(type="lumilang/studio/answer", entry_id=design["id"], show=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--render-harness", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--ha", default=LATEST)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []

    def step(name: str, passed: bool, actual: str) -> None:
        results.append({"step": name, "pass": bool(passed), "actual": actual})
        print(f"{'PASS' if passed else 'FAIL'} {name}: {actual}", flush=True)

    hub = Hub(Path(os.environ.get("FFA_DIR", "../private-server")).resolve(), extra_env={"STUDIO_URL": STUDIO}).up()
    stack = Stack(a.ha, "native")
    stack.seed = {
        ".storage/lumilang.settings": json.dumps(
            {"version": 1, "minor_version": 1, "key": "lumilang.settings", "data": {"ask_before_adding": True}}
        )
    }
    emulator = None
    try:
        stack.up()
        ha = HA(stack.url, stack.token)
        frames = a.out / "frames"
        extra = ("--display", "480x480@170", "--render-harness", a.render_harness, "--out", str(frames))
        emulator = Panel(stack, ha, a.out, PANEL, "Hall panel", extra)
        emulator.accept_discovery()
        ha.ws(type="lumilang/settings/set", cloud_url=hub.url)
        anna, ben = PERSONAS["anna"], PERSONAS["ben"]
        link_account(ha, hub, anna)
        studio, other = Studio(hub, anna), Studio(hub, ben)

        def panel_doc() -> dict:
            return emulator.doc

        def panel_state() -> dict:
            return emulator.state

        status, body = studio.api(
            "POST",
            "/drafts",
            {
                "title": "Hall",
                "document": json.dumps(SCREEN),
                "state": {"temp": 0, "title": "Hall"},
                "values": {"temp": SOURCE},
                "board": {"size": "480x480", "dpi": 170},
            },
        )
        secret = body["secret"]
        kept = studio.http.post(
            f"{hub.url}/studio/api/drafts/claim",
            json={},
            headers={"origin": "https://lumilang.test", "cookie": studio.cookie, "x-draft-secret": secret},
        ).json()
        screen_id = kept["id"]

        # 1: not allowed yet
        homes = wait_for(
            lambda: (studio.api("GET", "/panels")[1] or {}).get("homes") or None, "HA's socket at the hub", 30
        )
        step("refused until HA allows the studio", homes[0].get("refused") == "studio-not-allowed", json.dumps(homes))
        home = homes[0]["home"]
        status, body = studio.api("POST", "/panels/show", {"home": home, "panel": PANEL, "screen": screen_id})
        step(
            "show refused with the readable reason",
            status == 403 and body["code"] == "studio-not-allowed",
            f"{status} {body.get('error_description')}",
        )

        # 2: allowed; listed, waiting, and shown after the yes
        allow(ha, True)
        status, body = studio.api("GET", "/panels")
        step("lists the panel", status == 200 and body["homes"][0]["panels"][0]["id"] == PANEL, json.dumps(body))
        started = time.monotonic()
        status, body = studio.api("POST", "/panels/show", {"home": home, "panel": PANEL, "screen": screen_id})
        step(
            "the studio's screen waits for a yes in HA",
            status == 200 and body.get("waiting") is True and len(waiting(ha)) == 1 and panel_doc().get("id") != "hall",
            f"{status} {json.dumps(body)}",
        )
        yes(ha)
        wait_for(lambda: panel_doc().get("id") == "hall", "the panel holding the studio's screen", 20)
        step(
            "the studio's screen is on the panel after the yes",
            panel_doc().get("id") == "hall" and not waiting(ha),
            f"{status} {json.dumps(body)} in {time.monotonic() - started:.1f} s; panel state {panel_state()}",
        )
        step(
            "its value comes from Home Assistant", panel_state().get("temp") == 19, f"temp {panel_state().get('temp')}"
        )
        (a.out / "shown.png").write_bytes((frames / "latest.png").read_bytes())

        # 3: the source changes
        ha.call("input_number.set_value", entity_id=SOURCE, value=23.5)
        got = wait_for(lambda: panel_state().get("temp") == 23.5 or None, "the new value on the panel", 15)
        step("a changed entity reaches the panel", bool(got), f"temp {panel_state().get('temp')}")
        time.sleep(1.5)
        (a.out / "value.png").write_bytes((frames / "latest.png").read_bytes())

        # 4: a save in the studio: not followed after a plain send; followed once the person turns follow on
        def save(document: dict) -> int:
            body = {"document": json.dumps(document), "state": {"temp": 0, "title": "Hall"}, "values": {"temp": SOURCE}}
            board = {"size": "480x480", "dpi": 170}
            return studio.api("POST", f"/screens/{screen_id}/versions", {**body, "board": board})[0]

        draft = {
            **SCREEN,
            "root": {
                **SCREEN["root"],
                "children": [
                    *SCREEN["root"]["children"][:2],
                    {"type": "label", "id": "where", "text": "Living room, a draft", "style": {"font": "label"}},
                ],
            },
        }
        status = save(draft)
        time.sleep(3)
        step(
            "sent once without follow: a later save does not reach the panel",
            status == 201 and "a draft" not in json.dumps(panel_doc()),
            f"save {status}; panel text unchanged",
        )
        sent = {"home": home, "panel": PANEL, "screen": screen_id, "follow": True}
        status, body = studio.api("POST", "/panels/show", sent)
        step("follow turned on with a send", status == 200, f"{status} {json.dumps(body)}")
        changed = {
            **SCREEN,
            "root": {
                **SCREEN["root"],
                "children": [
                    *SCREEN["root"]["children"][:2],
                    {
                        "type": "label",
                        "id": "where",
                        "text": "Living room, saved in the studio",
                        "style": {"font": "label"},
                    },
                ],
            },
        }
        yes(ha)  # the draft the panel did not have yet
        wait_for(lambda: "a draft" in json.dumps(panel_doc()), "the sent version on the panel", 15)
        status = save(changed)
        wait_for(lambda: waiting(ha), "the saved version waiting", 15)
        step(
            "follow on: a save waits for a yes, the panel keeps what it shows",
            status == 201 and "a draft" in json.dumps(panel_doc()),
            f"save {status}",
        )
        yes(ha)
        saved = wait_for(
            lambda: "saved in the studio" in json.dumps(panel_doc()) or None, "the saved version on the panel", 15
        )
        step(
            "follow on: after the yes the save is on the panel, without a new send",
            status == 201 and bool(saved),
            f"save {status}",
        )
        time.sleep(1.5)
        (a.out / "saved.png").write_bytes((frames / "latest.png").read_bytes())

        # 5: another account
        status, body = other.api("GET", "/panels")
        astray = other.api("POST", "/panels/show", {"home": home, "panel": PANEL, "screen": screen_id})
        step(
            "Ben sees no home and reaches neither Anna's home nor screen",
            status == 200 and body["homes"] == [] and astray[0] in (404, 503),
            f"{json.dumps(body)}; show {astray[0]} {astray[1].get('code')}",
        )

        # 6: withdrawn
        allow(ha, False)
        status, body = studio.api("POST", "/panels/show", {"home": home, "panel": PANEL, "screen": screen_id})
        rights = ha.ws(type="lumilang/studio")
        step(
            "withdrawn in HA: refused at once",
            status == 403 and rights["allowed"] is False,
            f"{status} {body.get('code')}; HA's studio status {json.dumps(rights)}",
        )
        studio.api(
            "POST",
            f"/screens/{screen_id}/versions",
            {
                "document": json.dumps(SCREEN),
                "state": {"temp": 0, "title": "Hall"},
                "values": {"temp": SOURCE},
                "board": {"size": "480x480", "dpi": 170},
            },
        )
        time.sleep(3)
        step(
            "withdrawn: a later save no longer reaches the panel",
            "saved in the studio" in json.dumps(panel_doc()),
            "the panel kept the last shown version",
        )
    finally:
        (a.out / "results.json").write_text(json.dumps(results, indent=1))
        if emulator:
            emulator.close()
        (a.out / "ha.log").write_text(stack.log() if stack.workdir else "")
        (a.out / "hub.log").write_text(hub.log())
        stack.down()
        hub.down()
    sys.exit(0 if results and all(r["pass"] for r in results) else 1)


if __name__ == "__main__":
    main()
