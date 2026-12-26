"""A panel with no server, for a test in a browser: it looks for Home Assistant, shows six digits and, once they are
typed there, goes on as scripts/panel_emulator.py with the login it was given.

    python scripts/panel_join.py <own id> [panel_emulator.py's arguments]

Only the way a panel is meant to take: scripts/lan_e2e.py runs the firmware's own pairing, and the hostile ones.
"""

from __future__ import annotations

import itertools
import json
import os
from pathlib import Path
import queue
import secrets
import sys
import time
from typing import Any
from urllib.parse import urlsplit

import paho.mqtt.client as paho
from zeroconf import ServiceBrowser, ServiceStateChange, Zeroconf

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tests")]  # beside this file in a container, in tests/ of a checkout

from cpace_panel import PanelExchange  # noqa: E402
from panel_emulator import parse_display  # noqa: E402

SERVICE = "_lumilang._tcp.local."
TRIES = 3  # exchanges with one code before the glass shows new digits


def stamp(*words: Any) -> None:
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def find() -> tuple[str, int, dict[str, str]]:
    """The first Home Assistant that answers: its address, port and record."""
    rows: queue.Queue[tuple[str, int, dict[str, str]]] = queue.Queue()

    def changed(zeroconf: Zeroconf, service_type: str, name: str, state_change: ServiceStateChange) -> None:
        info = zeroconf.get_service_info(service_type, name, 3000)
        if state_change is ServiceStateChange.Removed or info is None or not info.parsed_addresses() or not info.port:
            return
        txt = {key.decode(): (value or b"").decode() for key, value in info.properties.items()}
        if txt.get("tr") == "ws" and txt.get("pair") == "2":
            rows.put((info.parsed_addresses()[0], info.port, txt))

    asking = Zeroconf()
    browser = ServiceBrowser(asking, SERVICE, handlers=[changed])
    try:
        return rows.get(timeout=30)
    except queue.Empty:
        raise SystemExit("no Home Assistant that pairs by code answered") from None
    finally:
        browser.cancel()
        asking.close()


def pair(ident: str, announce: dict[str, Any], host: str, port: int, txt: dict[str, str]) -> dict[str, Any]:
    """The login Home Assistant seals for this panel once the digits on its glass were typed there."""
    heard: queue.Queue[str] = queue.Queue()
    link = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=ident, transport="websockets")
    link.ws_set_options(path=txt["path"])
    link.username_pw_set("guest", None)

    def say(leaf: str, value: dict[str, Any]) -> paho.MQTTMessageInfo:
        return link.publish(f"disp/{ident}/up/{leaf}", json.dumps(value), qos=1)

    def show() -> tuple[str, str]:
        code, nonce = f"{secrets.randbelow(10**6):06d}", secrets.token_hex(16)
        say("announce", {**announce, "pair": 2, "nonce": nonce, "tls": False})
        stamp("code", code[:3], code[3:], "for", txt.get("name"))
        return code, nonce

    def connected(client: paho.Client, _data: Any, _flags: Any, reason: Any, _more: Any = None) -> None:
        if reason.is_failure:
            stamp("refused", reason)  # its last session may linger: paho dials again
            return
        client.subscribe(f"disp/{ident}/dn/adopt", 1)
        heard.put("")

    link.on_connect = connected
    link.on_message = lambda _client, _data, message: heard.put(message.payload.decode())
    link.connect(host, port, 30)
    link.loop_start()
    exchange, tries = None, 0
    code, nonce = "", ""
    while True:
        text = heard.get(timeout=600)
        if not text:  # signed in as a guest
            (code, nonce), tries = show(), 0
        elif text.startswith("2."):
            exchange = PanelExchange(code, ident, nonce, text)
            tries += 1
            say("adopt", {"y": exchange.share.hex()})
        elif exchange is not None:
            login = exchange.open(text)
            say("adopt", {"ok": exchange.confirm() if login else False}).wait_for_publish(5)
            exchange = None
            if login:
                link.disconnect()
                link.loop_stop()
                return login
            stamp("wrong code", tries)
            if tries >= TRIES:
                (code, nonce), tries = show(), 0


def main() -> None:
    ident, *arguments = sys.argv[1:]
    options = dict(itertools.pairwise(arguments))
    announce = {"v": 1, "id": ident, "name": options.get("--name", "Emulated panel"), "lumilang": 1, "remote": True}
    if "--display" in options:
        announce["display"] = parse_display(options["--display"])
    login = pair(ident, announce, *find())
    where = urlsplit(login["uri"])
    if where.scheme != "ws" or not where.hostname or not where.port:
        raise SystemExit(f"the emulator dials ws:// with a port, not {login['uri']}")
    environment = os.environ | {
        "MQTT_HOST": where.hostname,
        "MQTT_PORT": str(where.port),
        "MQTT_PATH": where.path,
        "MQTT_USER": login["login"],
        "MQTT_PASS": login["password"],
    }
    emulator = str(HERE / "panel_emulator.py")
    os.execve(sys.executable, [sys.executable, emulator, ident, "--client-id", ident, *arguments], environment)


if __name__ == "__main__":
    main()
