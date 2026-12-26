"""A stand-in for a panel running lumilang-remote, for trying the integration without glass.

Announces itself (retained, with an up/status last will), sends a live health every
minute, keeps the document and state the integration publishes, merges patches the way
the panel does, reports each document it takes, answers a theme (UI-61: refusals only, it
walks nothing), and optionally renders doc + state to a PNG with display-fleet's
render_harness after every change; a document the harness refuses is reported `refused`
with its reason. A line on stdin or the --commands FIFO taps a node,
in the root or a layer: tap <node-id>  (a `checked` node sends !checked as value; a component instance's id taps
its root, `t3.up` a node inside it), or emits directly:  emit <verb> [value].  `env <json>` and `power <json>` send
what its sensors read and its battery, as the whole retained up/env or up/power (`env {"lux":12.50,"presence":true}`).

    MQTT_HOST=... MQTT_USER=... MQTT_PASS=... python scripts/panel_emulator.py ha-demo \
        [--display 800x480@133[:round]] [--board dlc35010r] [--render-harness PATH] [--out DIR] [--commands FIFO] \
        [--client-id ID --claim CLAIM]   # as a panel flashed from an install link
    python scripts/panel_emulator.py <own id> --join   # as a panel with no server: find one on the LAN, join by code

`--join` (SEC-36) browses `_lumilang._tcp`, signs in to the first server found as `guest`, logs `code NNN NNN` as
the glass shows it, proves the code to each challenge, checks the MAC on the login, and runs with that login; when its
server stops answering it browses for the same server id and dials the endpoint that proves its pairing key.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
import hashlib
import hmac
import json
import math
import operator as op
import os
from pathlib import Path
import queue
import random
import re
import secrets
import subprocess
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import paho.mqtt.client as paho


def client(client_id: str, path: str | None) -> paho.Client:
    """An MQTT client over TCP, or over the WebSocket at `path` on Home Assistant's own port."""
    made = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=client_id, transport="websockets" if path else "tcp")
    if path:
        made.ws_set_options(path=path)
    return made


def find_node(node: Any, node_id: str, comps: dict, prefix: str = "") -> tuple[dict, str] | None:
    """The node with this (scoped) id and the scope its names take: instance ids prefix a component's."""
    if not isinstance(node, dict):
        return None
    nid = node.get("id")
    comp = comps.get(node.get("type"))
    if comp and isinstance(nid, str):
        scope = f"{prefix}{nid}."
        if f"{prefix}{nid}" == node_id:
            return comp["root"], scope
        if (hit := find_node(comp["root"], node_id, comps, scope)) is not None:
            return hit
    elif isinstance(nid, str) and f"{prefix}{nid}" == node_id:
        return node, prefix
    for child in node.get("children", []):
        if (hit := find_node(child, node_id, comps, prefix)) is not None:
            return hit
    return None


_TOKEN = re.compile(r"\s*(\d+(?:\.\d+)?|[A-Za-z_][\w.]*|>=|<=|==|!=|[-+*/%()?:<>,])")
_FUNCS = {
    "min": min,
    "max": max,
    "abs": abs,
    "round": round,
    "floor": math.floor,
    "clamp": lambda v, lo, hi: max(lo, min(hi, v)),
}
_BINARY = [("==", "!="), ("<", ">", "<=", ">="), ("+", "-"), ("*", "/", "%")]
_OPS = {"==": op.eq, "!=": op.ne, "<": op.lt, ">": op.gt, "<=": op.le, ">=": op.ge}
_OPS |= {"+": op.add, "-": op.sub, "*": op.mul, "/": op.truediv, "%": op.mod}


def evaluate(text: str, names: dict[str, Any]) -> float:
    """A value-string expression over state, as the panel reads it at a tap: arithmetic, `? :`, functions."""
    toks = _TOKEN.findall(text)
    pos = 0

    def peek() -> str | None:
        return toks[pos] if pos < len(toks) else None

    def take() -> str:
        nonlocal pos
        pos += 1
        return toks[pos - 1]

    def ternary() -> float:
        cond = binary(0)
        if peek() != "?":
            return cond
        take()
        yes = ternary()
        take()  # ':'
        no = ternary()
        return yes if cond else no

    def binary(level: int) -> float:
        if level == len(_BINARY):
            return unary()
        left = binary(level + 1)
        while peek() in _BINARY[level]:
            sym, right = take(), binary(level + 1)
            left = float(_OPS[sym](left, right))
        return left

    def unary() -> float:
        tok = take()
        if tok == "-":
            return -unary()
        if tok == "(":
            v = ternary()
            take()
            return v
        if tok in _FUNCS and peek() == "(":
            take()
            args = [ternary()]
            while take() == ",":
                args.append(ternary())
            return float(_FUNCS[tok](*args))
        if re.match(r"\d", tok):
            return float(tok)
        return float(names[tok])

    value = ternary()
    if pos != len(toks):
        raise ValueError(text)
    return value


def number(value: Any, names: dict[str, Any]) -> float:
    """A value as the panel reads it at a tap: a number, or a value string that is one expression (`"{1 - on}"`)."""
    if isinstance(value, str) and (inner := re.fullmatch(r"\{(.*)\}", value, re.S)):
        return evaluate(inner[1], names)
    return float(value)


def checked(node: dict, state: dict, scope: str) -> bool:
    c = node.get("checked")
    if isinstance(c, dict) and "$" in c:
        return bool(state.get(scope + c["$"]))
    if isinstance(c, str):
        names = {k.removeprefix(scope): x for k, x in state.items() if isinstance(x, int | float)}
        try:
            return bool(number(c, names))
        except (KeyError, ValueError, IndexError, TypeError, ZeroDivisionError):
            return False
    return bool(c)


TOKENS = {
    *("bg", "surface-1", "surface-2", "surface-3", "outline", "muted", "fg"),
    *("accent", "on-accent", "accent-container", "on-accent-container"),
    *("ok", "warn", "danger", "heat", "cool", "water", "grass", "light", "shade"),
}
HEX = re.compile(r"#[0-9a-fA-F]{6}")


def theme_answer(msg: dict) -> dict:
    """The panel's up/lumilang/theme for a dn/lumilang/theme, with its refusal words (panel/main/plug_view.c)."""
    refused: dict[str, str] = {}
    for key, value in msg.items():
        if key == "seed" and not (isinstance(value, str) and HEX.fullmatch(value)):
            refused[key] = "not #rrggbb"
        elif key == "mode" and value not in ("dark", "light", "night"):
            refused[key] = "not dark, light or night"
        elif key == "colors" and isinstance(value, dict):
            for token, colour in value.items():
                if token not in TOKENS:
                    refused[token] = "not a token"
                elif not (isinstance(colour, str) and HEX.fullmatch(colour)):
                    refused[token] = "not #rrggbb"
        elif key not in ("seed", "mode"):
            refused[key] = "not seed, mode or colors"
    answer = {"theme": "emulator", "walked": {}, "refused": refused}
    if msg.get("colors") and msg.get("mode") == "night":
        answer["ignored"] = "night"
    return {**answer, "rebuilt": False}


def parse_display(text: str) -> dict:
    """800x480@133[:round] as DEV-18's announce display object."""
    size, _, rest = text.partition("@")
    dpi, _, shape = rest.partition(":")
    w, h = (int(x) for x in size.split("x"))
    return {"w": w, "h": h, "dpi": int(dpi or 165), "shape": shape or "rect", "touch": True, "color": "rgb565"}


class DelayLine:
    """--latency: each job run MIN..MAX ms after it came, never before the one ahead of it (a broker keeps order)."""

    def __init__(self, ms: tuple[float, float]) -> None:
        self.ms, self.due, self.cv, self.jobs = ms, 0.0, threading.Condition(), []
        threading.Thread(target=self._run, daemon=True).start()

    def put(self, job: Callable[[], None]) -> None:
        with self.cv:
            self.due = max(self.due, time.monotonic() + random.uniform(*self.ms) / 1000)
            self.jobs.append((self.due, job))
            self.cv.notify()

    def _run(self) -> None:
        while True:
            with self.cv:
                while not self.jobs:
                    self.cv.wait()
                due, job = self.jobs[0]
                if (wait := due - time.monotonic()) > 0:
                    self.cv.wait(wait)
                    continue
                self.jobs.pop(0)
            job()


class Panel:
    def __init__(self, a: argparse.Namespace) -> None:
        self.a = a
        self.id = a.panel
        self.doc: dict | None = None
        self.state: dict = {}  # the server's, as HA sent it
        # Keys a tap wrote, read before the server's: each with the server's value when written. As lumilang_local.inc,
        # a key gives way once the server sends a value for it that differs from that one.
        self.local: dict[str, tuple[Any, Any]] = {}
        self.shown: Any = None
        lag = tuple(float(x) for x in a.latency.split(":")) if a.latency else None
        self.inbox, self.outbox = (DelayLine(lag), DelayLine(lag)) if lag else (None, None)
        self.renders = 0
        self.lock = threading.Lock()
        c = client(a.client_id or f"emu-{self.id}", os.environ.get("MQTT_PATH"))
        c.username_pw_set(os.environ.get("MQTT_USER"), os.environ.get("MQTT_PASS"))
        c.will_set(self.t("up/status"), "offline", qos=1, retain=True)
        c.on_connect = self.on_connect
        c.on_message = self.on_message
        self.c = c

    def t(self, leaf: str) -> str:
        return f"disp/{self.id}/{leaf}"

    def log(self, *msg: Any) -> None:
        print(time.strftime("%H:%M:%S"), *msg, flush=True)

    def on_connect(self, c, _u, _f, reason, _p=None) -> None:
        self.log("connected", reason)
        c.subscribe(self.t("dn/#"), 1)
        announce = {
            "v": 1,
            "id": self.id,
            "name": self.a.name,
            "model": self.a.model,
            "manufacturer": "LumiLang",
            "fw": "emu-0.1",
            "lumilang": 1,
            "remote": True,
            "features": ["swipe", "checked"],
            "brightness": self.a.brightness,
        }
        if self.a.caps:
            announce["caps"] = self.a.caps.split(",")
        if self.a.display:
            announce["display"] = parse_display(self.a.display)
        if self.a.board:
            announce["board"] = self.a.board
        if self.a.claim:  # as mqtt-link does with an install link: named by its own id, signed in with the link's
            announce |= {"account": os.environ.get("MQTT_USER"), "ident": self.id}
        c.publish(self.t("up/announce"), json.dumps(announce), qos=1, retain=True)
        if self.a.claim:
            c.publish(self.t("up/announce"), json.dumps({**announce, "claim": self.a.claim}), qos=1)
        c.publish(self.t("up/status"), "online", qos=1, retain=True)
        if self.a.brightness:
            c.publish(self.t("up/brightness"), "80", qos=1, retain=True)

    def view(self) -> dict:
        """The state the panel draws from: its own keys over the server's."""
        return {**self.state, **{k: v for k, (v, _) in self.local.items()}}

    def settle(self) -> None:
        """A server state arrived: a local key the server changed gives way; the page drawn, logged when it moves."""
        for k, (_v, seen) in list(self.local.items()):
            if self.state.get(k) != seen:
                del self.local[k]
        self.page_moved()

    def page_moved(self) -> None:
        page = self.view().get("page")
        shown = math.floor(page) if isinstance(page, int | float) else None
        if shown != self.shown:
            self.shown = shown
            self.log("view", json.dumps({"page": shown, "t": round(time.monotonic(), 3)}))

    def on_message(self, _c, _u, msg) -> None:
        if self.inbox:
            self.inbox.put(lambda: self.take(msg))
        else:
            self.take(msg)

    def take(self, msg: Any) -> None:
        leaf = msg.topic.split("/", 2)[2]
        text = msg.payload.decode("utf8", "replace")
        with self.lock:
            if leaf == "dn/claim":
                self.log("adopted", text)
                self.a.claim = None  # spent, as the panel erases it
            elif leaf == "dn/lumilang/doc":
                doc = json.loads(text) if text else None
                if doc != self.doc:  # another document starts without the old one's local keys
                    self.local.clear()
                self.doc = doc
                self.log("doc", self.doc and self.doc.get("id"), f"{len(text)} B", "retained" if msg.retain else "")
                if self.doc:
                    # With a render harness, its verdict is the report: a document it refuses is refused.
                    why = self.render()
                    report = {"t": "built", "id": self.doc["id"], "nodes": self.count(self.doc["root"])}
                    if why:
                        report = {"t": "refused", "what": "document", "id": self.doc["id"], "why": why}
                    self.c.publish(self.t("up/lumilang/report"), json.dumps(report), retain=True)
                    return
            elif leaf == "dn/lumilang/state":
                self.state = json.loads(text) if text else {}
                self.log("state", text)
                self.settle()
            elif leaf == "dn/lumilang/patch":
                patch = json.loads(text)
                for k, v in patch.items():
                    if v is None:
                        self.state.pop(k, None)
                    else:
                        self.state[k] = v
                self.log("patch", text)
                self.settle()
            elif leaf == "dn/lumilang/theme":
                self.log("theme", text)
                try:
                    msg = json.loads(text) if text else {}
                except ValueError:
                    report = {"t": "refused", "what": "theme", "why": "not JSON"}
                    self.c.publish(self.t("up/lumilang/report"), json.dumps(report), retain=True)
                    return
                self.c.publish(self.t("up/lumilang/theme"), json.dumps(theme_answer(msg)), retain=True)
                return
            elif leaf == "dn/brightness":
                self.log("brightness", text)
                self.c.publish(self.t("up/brightness"), text, qos=1, retain=True)
                return
            else:
                return
            self.render()

    def count(self, node: dict) -> int:
        return 1 + sum(self.count(k) for k in node.get("children", []))

    def render(self) -> str | None:
        """Keep doc + state in --out and render them to a PNG; why the harness refused it, if it did."""
        folder = getattr(self.a, "out", None) or (self.a.render_harness and "emulator-frames")
        if not folder or not self.doc:
            return None
        out = Path(folder)
        out.mkdir(parents=True, exist_ok=True)
        for name, body in (("doc.json", self.doc), ("state.json", self.view())):
            (out / f"{name}.tmp").write_text(json.dumps(body))
            (out / f"{name}.tmp").replace(out / name)  # a reader never sees half a file
        if not self.a.render_harness:
            return None
        self.renders += 1
        png = out / f"frame-{self.renders:03d}.png"
        glass = parse_display(self.a.display or "480x320@165")
        run = subprocess.run(
            [
                self.a.render_harness,
                "--doc",
                str(out / "doc.json"),
                "--state",
                str(out / "state.json"),
                "--size",
                f"{glass['w']}x{glass['h']}",
                "--dpi",
                str(glass["dpi"]),
                "--shape",
                glass["shape"],
                "--out",
                str(png),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        (out / "latest.png").write_bytes(png.read_bytes()) if png.exists() else None
        warnings = [ln for ln in run.stderr.splitlines() if ln.startswith("W ")]
        self.log("rendered", png, f"({len(warnings)} warnings, first: {warnings[0]})" if warnings else "")
        if run.returncode:
            why = (run.stderr.strip().splitlines() or [f"exit {run.returncode}"])[-1]
            self.log("refused", why)
            return why
        return None

    def command(self, line: str) -> None:
        parts = line.split()
        if not parts:
            return
        if parts[0] in ("env", "power") and len(parts) > 1:  # sent as written: a test keeps the firmware's 21.50
            payload = line.split(None, 1)[1].strip()
            try:
                json.loads(payload)
            except ValueError as error:
                self.log(parts[0], "is not JSON:", error)
                return
            self.c.publish(self.t(f"up/{parts[0]}"), payload, qos=1, retain=True)
            self.log(parts[0], payload)
            return
        with self.lock:
            if parts[0] == "tap" and len(parts) == 2 and self.doc:
                roots = [self.doc["root"], *(x.get("root") for x in self.doc.get("layers") or [])]
                comps = self.doc.get("components") or {}
                hit = next((h for r in roots if (h := find_node(r, parts[1], comps)) is not None), None)
                node, scope = hit or ({}, "")
                tap = node.get("on", {}).get("tap")
                verb = tap if isinstance(tap, str) else (tap or {}).get("emit")
                wrote = self.set_locally(tap.get("set") if isinstance(tap, dict) else None, scope)
                if not verb:
                    self.log("no tap on", parts[1])
                    return
                emit: dict[str, Any] = {"doc": self.doc["id"], "v": scope + verb}
                if wrote:  # as the panel does: the emit reports what its `set` wrote, `from` the key
                    key, value = wrote[-1]
                    emit.update({"from": key, "value": value})
                elif "checked" in node:
                    emit.update({"from": "", "value": 0 if checked(node, self.view(), scope) else 1})
                else:
                    emit["from"] = parts[1]  # as the panel names a plain tap: its node
            elif parts[0] == "swipe" and len(parts) == 2 and self.doc:
                # An edge swipe (in from the right edge is `left`): its `set` done here, as display-fleet #1447 on.
                act = (self.doc.get("on") or {}).get("swipe", {}).get(parts[1]) or {}
                wrote = self.set_locally(act.get("set"), "")
                if not act.get("emit"):
                    self.log("no swipe", parts[1])
                    return
                emit = {"doc": self.doc["id"], "v": act["emit"], "from": f"swipe.{parts[1]}"}
                if wrote:
                    emit.update({"from": wrote[-1][0], "value": wrote[-1][1]})
            elif parts[0] == "dump":  # what it draws from now: the document's id and its state, for a test to read
                self.log("dump", json.dumps({"doc": (self.doc or {}).get("id"), "view": self.view()}))
                return
            elif parts[0] == "emit" and len(parts) >= 2:
                emit = {"doc": (self.doc or {}).get("id", ""), "v": parts[1]}
                if len(parts) > 2:
                    emit.update({"from": "", "value": float(parts[2])})
            else:
                self.log("? tap <node-id> | swipe left|right | emit <verb> [value] | env|power <json> | dump")
                return
        send = lambda: self.c.publish(self.t("up/lumilang/emit"), json.dumps(emit), qos=0)  # noqa: E731
        self.outbox.put(send) if self.outbox else send()
        self.log("emit", json.dumps(emit))

    def set_locally(self, keys: Any, scope: str) -> list[tuple[str, float]]:
        """A tap's `set`, written to the panel's own state (no round trip); [] if it can't be read here."""
        if not isinstance(keys, dict):
            return []
        wrote = []
        for key, v in keys.items():
            names = {k.removeprefix(scope): x for k, x in self.view().items() if isinstance(x, int | float)}
            try:
                value = number(v, names)
            except (KeyError, ValueError, IndexError, TypeError, ZeroDivisionError):
                return wrote
            value = int(value) if value == int(value) else value
            seen = self.local[scope + key][1] if scope + key in self.local else self.state.get(scope + key)
            self.local[scope + key] = (value, seen)
            wrote.append((scope + key, value))
        self.log("set", json.dumps(dict(wrote)))
        self.page_moved()
        return wrote

    def run(self) -> None:
        self.c.reconnect_delay_set(1, 4)  # a panel tries again every few seconds, never minutes
        self.c.connect(os.environ["MQTT_HOST"], int(os.environ.get("MQTT_PORT", "1883")), 30)
        self.c.loop_start()
        threading.Thread(target=self.health, daemon=True).start()
        if getattr(self.a, "server", None):
            threading.Thread(target=self.find_again, daemon=True).start()
        try:
            while True:
                if self.a.commands:
                    with open(self.a.commands) as fifo:
                        for line in fifo:
                            self.command(line)
                else:
                    line = input()
                    self.command(line)
        except (EOFError, KeyboardInterrupt):
            pass
        finally:
            self.c.publish(self.t("up/status"), "offline", qos=1, retain=True).wait_for_publish(5)
            self.c.loop_stop()

    def find_again(self) -> None:
        """Its server's address stopped answering: browse for the same server id and dial where it is now."""
        lost: float | None = None
        while True:
            time.sleep(1)
            if self.c.is_connected():
                lost = None
                continue
            lost = lost or time.monotonic()
            if time.monotonic() - lost < 5:
                continue
            try:
                rows = browse(10, self.a.server)
            except SystemExit:
                continue
            for host, port, txt in rows:
                if txt.get("path") != os.environ.get("MQTT_PATH"):
                    continue  # paho fixes a client's transport when it is made
                if not proven(self.id, host, port, self.a.server, self.a.key, txt.get("path")):
                    self.log("refused", f"{host}:{port}", "does not hold the pairing key")
                    continue
                self.log("rediscovered", f"{host}:{port}", f"after {time.monotonic() - lost:.1f} s")
                self.c.connect_async(host, port, 30)
                lost = None
                break

    def health(self) -> None:
        start = time.monotonic()
        while True:
            up = int((time.monotonic() - start) * 1000)
            self.c.publish(self.t("up/health"), json.dumps({"version": "emu-0.1", "up_ms": up}), retain=True)
            time.sleep(60)


SERVICE = "_lumilang._tcp.local."


def browse(within: float = 10.0, server: str | None = None) -> list[tuple[str, int, dict[str, str]]]:
    """`_lumilang._tcp` records with v=1 as (address, port, TXT): the first one, or for `server` every record naming
    that id within a second of the first, since a stranger may answer with the same id."""
    from zeroconf import ServiceBrowser, ServiceStateChange, Zeroconf

    found: list[tuple[str, int, dict[str, str]]] = []
    zc = Zeroconf()

    def changed(zeroconf: Zeroconf, service_type: str, name: str, state_change: ServiceStateChange) -> None:
        info = zeroconf.get_service_info(service_type, name, 3000)
        if state_change is ServiceStateChange.Removed or info is None:
            return
        txt = {k.decode(): (v or b"").decode() for k, v in info.properties.items()}
        stamp("server row", json.dumps(txt))
        wanted = server is None or txt.get("id") == server
        if wanted and txt.get("v") == "1" and txt.get("tr") in ("mqtt", "ws") and info.parsed_addresses():
            found.append((info.parsed_addresses()[0], info.port, txt))

    browser = ServiceBrowser(zc, SERVICE, handlers=[changed])
    deadline = time.monotonic() + within
    while not found and time.monotonic() < deadline:
        time.sleep(0.1)
    if found and server:
        time.sleep(1.0)
    browser.cancel()
    zc.close()
    if not found:
        raise SystemExit("No server found. Type its address.")
    return list({(host, port): (host, port, txt) for host, port, txt in found}.values())


def mac(key: str, message: str) -> str:
    return hmac.new(key.encode(), message.encode(), hashlib.sha256).hexdigest()


def proven(panel: str, host: str, port: int, server: str, key: str, path: str | None = None) -> bool:
    """As a guest under its own id: does the server at host:port hold its pairing key? (SEC-36)"""
    nonce, answers = secrets.token_hex(16), queue.Queue()
    c = client(panel, path)
    c.username_pw_set("guest", None)

    def connected(client: Any, _u: Any, _f: Any, reason: Any, _p: Any = None) -> None:
        if reason.is_failure:
            answers.put("")
            return
        client.subscribe(f"disp/{panel}/dn/verify", 1)
        client.publish(f"disp/{panel}/up/verify", json.dumps({"nonce": nonce}), qos=1)

    c.on_connect = connected
    c.on_message = lambda _c, _u, msg: answers.put(msg.payload.decode())
    try:
        c.connect(host, port, 30)
    except OSError:
        return False
    c.loop_start()
    try:
        answer = answers.get(timeout=5)
    except queue.Empty:
        answer = ""
    c.disconnect()
    c.loop_stop()
    return hmac.compare_digest(answer, mac(key, f"verify.{nonce}.{server}.{host}:{port}"))


def stamp(*msg: Any) -> None:
    print(time.strftime("%H:%M:%S"), *msg, flush=True)


def dial(uri: str, user: str, password: str) -> None:
    """Point Panel at the broker a login names: `mqtt://host:port`, or `ws://host:port/path`."""
    where = urlsplit(uri)
    if where.scheme not in ("mqtt", "ws") or not where.hostname or not where.port:
        raise SystemExit(f"this emulator dials mqtt:// or ws:// with a port, not {uri}")
    os.environ |= {"MQTT_HOST": where.hostname, "MQTT_PORT": str(where.port), "MQTT_USER": user, "MQTT_PASS": password}
    if where.scheme == "ws":
        os.environ["MQTT_PATH"] = where.path


def join(a: argparse.Namespace) -> None:
    """As a panel with no server: a guest window per code, three wrong codes draw a new one; then its own login."""
    host, port, txt = browse()[0]
    stamp("server found", txt["name"], f"{host}:{port}")
    login: dict[str, Any] = {}
    wrong = 0
    code = nonce = ""
    done = threading.Event()
    c = client(a.panel, txt.get("path"))
    c.username_pw_set("guest", None)

    def fresh() -> None:
        nonlocal code, nonce
        code, nonce = f"{secrets.randbelow(10**6):06d}", secrets.token_hex(8)
        stamp("code", f"{code[:3]} {code[3:]}", "for", txt["name"])  # what the glass shows
        announce = {"v": 1, "id": a.panel, "name": a.name, "model": a.model, "lumilang": 1, "remote": True}
        if a.display:
            announce["display"] = parse_display(a.display)
        c.publish(f"disp/{a.panel}/up/announce", json.dumps({**announce, "adopt": nonce}), qos=1)

    def connected(client: Any, _u: Any, _f: Any, reason: Any, _p: Any = None) -> None:
        stamp("guest", reason)
        client.subscribe(f"disp/{a.panel}/dn/adopt", 1)
        fresh()

    def message(client: Any, _u: Any, msg: Any) -> None:
        nonlocal wrong
        text, up = msg.payload.decode(), f"disp/{a.panel}/up/adopt"
        if text.startswith("c."):  # a challenge: prove the code on the glass, never send it
            client.publish(up, json.dumps({"proof": mac(code, f"proof.{nonce}.{text[2:]}")}), qos=1)
            return
        if text == "wrong":
            wrong += 1
            stamp("wrong code", wrong)
            if wrong % 3 == 0:
                fresh()
            return
        signature, _dot, body = text.partition(".")
        ok = hmac.compare_digest(signature, mac(code, f"{nonce}.{body}"))
        client.publish(up, json.dumps({"ok": ok}), qos=1)
        if ok:
            login.update(json.loads(body))  # read only once the MAC holds
            stamp("login arrived for", login["login"], "from server", login["server"])
            done.set()

    c.on_connect, c.on_message = connected, message
    c.connect(host, port, 30)
    c.loop_start()
    if not done.wait(600):
        raise SystemExit("the window ended without a code")
    time.sleep(0.5)  # the ok leaves before the guest goes
    c.disconnect()
    c.loop_stop()
    dial(login["uri"], login["login"], login["password"])
    a.client_id = a.client_id or a.panel
    a.server, a.key = login["server"], login["key"]  # where it is now is found again by this id and key


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("panel")
    ap.add_argument("--name", default="Emulated panel")
    ap.add_argument("--brightness", action="store_true", help="announce and report a backlight level")
    ap.add_argument("--display", default="480x320@165", help="the glass to announce, WxH@dpi[:round]; '' for none")
    ap.add_argument("--model", default="lumilang-remote emulator", help="the announce's model (a chip target)")
    ap.add_argument("--board", help="the announce's board id; a panel on its fallback board omits it")
    ap.add_argument("--render-harness", help="display-fleet's lumilang/render_harness/build/render_harness")
    ap.add_argument("--out", help="keep doc.json and state.json here; the PNGs too (default emulator-frames)")
    ap.add_argument("--commands", help="a FIFO to read tap/emit lines from instead of stdin")
    ap.add_argument("--caps", help="comma-separated caps to announce")
    ap.add_argument("--client-id", help="the MQTT client id; the local broker wants the panel's own id")
    ap.add_argument("--claim", help="an install link's claim: announce it, not retained, until Home Assistant adopts")
    ap.add_argument("--latency", help="MIN:MAX ms each way through the broker, order kept (a slow Wi-Fi link)")
    ap.add_argument("--join", action="store_true", help="no server yet: find one on the LAN and join by code")
    args = ap.parse_args()
    if args.join:
        join(args)
    Panel(args).run()


if __name__ == "__main__":
    main()
