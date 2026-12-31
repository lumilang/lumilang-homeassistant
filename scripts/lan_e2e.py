"""The firmware's own panel code pairs with real Home Assistants on this machine's network, and stays paired.

    python scripts/lan_e2e.py --workdir DIR --panel EXE [--ha-port 8123] [STORY ...]

EXE is the firmware's panel for Linux (`python3 plugin/host/live_panel.py --out EXE` in a firmware checkout): its own
mDNS browse, code exchange, mbedTLS and screens. $HASS_BIN is the Home Assistant to run. The stories, all by default:

plain      over HTTP: the card, the six digits, a wrong code, the right one, restarts of either side, a new address.
https      Home Assistant serves its own self-signed certificate: pinned; a changed one is refused and said.
both       two Home Assistants, one behind an HTTPS proxy: the choice, the other one drops the panel, a renewed public
           certificate is taken, one no authority vouches for is refused, and nothing falls back to HTTP.
mosquitto  the person's own server with a login and an ACL: the card by itself, added only by a person, and a hostile
           neighbour there that cannot make Home Assistant lose its connection.
hostile    guests at Home Assistant's own port: no code, a crowd, a stolen id, guessing, a login under another id.
relayed    a stranger announces itself and relays to Home Assistant: it reads neither the code nor the login's secret.

Each check prints one line; one that fails makes the exit code 1.  @req SEC-36 @req SEC-37 @req SEC-40 @req PROV-2
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Callable
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import traceback
from typing import Any

import paho.mqtt.client as paho

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "tests")]
from cpace_panel import PanelExchange  # noqa: E402
from local_e2e import PATH, HAError, Home, LivePanel, lan_address, say, since, wait_for  # noqa: E402

HOST_NAME = "home.lumilang.test"  # behind the proxy: a name only this machine's /etc/hosts knows
FAILED: list[str] = []


def check(what: str, probe: Callable[[], Any], timeout: float = 30) -> Any:
    """`probe` within `timeout` seconds, or as it is now with 0; said, and counted when it does not hold."""
    start = time.monotonic()
    try:
        value = wait_for(probe, what, timeout) if timeout else probe()
    except (HAError, TimeoutError, StopIteration):
        value = None
    if not value:
        FAILED.append(what)
    say("ok    " if value else "FAILED", what, since(start))
    return value


class House(Home):
    """A Home Assistant with the cards and panels of the integration; `certificate` makes it serve HTTPS itself."""

    def __init__(self, workdir: Path, port: int, name: str, certificate: Path | None = None, url: str = "") -> None:
        super().__init__(workdir / name.lower(), port, name)
        self.config = self.dir / "configuration.yaml"
        if certificate:
            files = f"  ssl_certificate: {certificate}.pem\n  ssl_key: {certificate}.key\n"
            self.change(f"  server_port: {port}\n", f"  server_port: {port}\n{files}")
            self.ha.url = self.ha.url.replace("http:", "https:")
        if url:
            self.change(f"  name: {name}\n", f"  name: {name}\n  internal_url: {url}\n")

    def change(self, old: str, new: str) -> None:
        self.config.write_text(self.config.read_text().replace(old, new))

    def move(self, port: int) -> None:
        """Another address. A lab machine cannot change its IP, so the port changes: the same stale endpoint."""
        self.stop()
        self.change(f"server_port: {self.port}", f"server_port: {port}")
        for kept in self.dir.glob(".storage/http"):  # Home Assistant 2026.9 reads the file's settings only once
            kept.write_text(re.sub(r'"server_port": \d+', f'"server_port": {port}', kept.read_text()))
        self.ha.url = self.ha.url.replace(str(self.port), str(port))
        self.port = port
        self.start()

    def cards(self) -> dict[str, dict[str, Any]]:
        """What the Integrations page lists as discovered, by panel id."""
        flows = self.ha.ws(type="config_entries/flow/progress")
        return {f["context"].get("unique_id"): f for f in flows if f["handler"] == "lumilang"}

    def card(self, step: str = "") -> dict[str, Any] | None:
        return next((card for card in self.cards().values() if step in ("", card["step_id"])), None)

    def answer(self, card: dict[str, Any], **values: str) -> dict[str, Any]:
        return self.ha.rest("POST", f"/api/config/config_entries/flow/{card['flow_id']}", values)

    def fields(self, card: dict[str, Any]) -> dict[str, dict[str, Any]]:
        form = self.ha.rest("GET", f"/api/config/config_entries/flow/{card['flow_id']}")
        return {field["name"]: field for field in form["data_schema"]}

    def panels(self) -> dict[str, str]:
        """The panels added here: their id, and their entry's."""
        entries = {
            e["entry_id"] for e in self.ha.rest("GET", "/api/config/config_entries/entry") if e["domain"] == "lumilang"
        }
        return {
            ident: entry
            for device in self.ha.ws(type="config/device_registry/list")
            for entry in entries.intersection(device["config_entries"])
            for _domain, ident in device["identifiers"]
            if re.fullmatch(r"[0-9a-f]{32}", ident)
        }

    def asks(self, ident: str) -> dict[str, Any] | None:
        """The Panels page's row of an added panel that shows a code."""
        found = self.ha.ws(type="lumilang/panels/list")["found"]
        return next((row for row in found if row["panel_id"] == ident and row.get("again") and row["code"]), None)

    def remove(self, entry: str) -> None:
        self.ha.rest("DELETE", f"/api/config/config_entries/entry/{entry}")


def certificate(folder: Path, name: str, hosts: list[str], signer: Path | None = None) -> Path:
    """`folder/name`.pem and .key for `hosts`: self-signed, or signed by the authority `signer`."""
    folder.mkdir(parents=True, exist_ok=True)
    base = folder / name
    names = ",".join(f"{'IP' if re.fullmatch(r'[0-9.]+', host) else 'DNS'}:{host}" for host in hosts)

    def openssl(*argv: str) -> None:
        subprocess.run(["openssl", *argv], check=True, capture_output=True)

    openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", f"{base}.key")
    subject = ["-key", f"{base}.key", "-subj", f"/CN={hosts[0]}"]
    if signer is None:
        more = ["-addext", f"subjectAltName={names}", "-addext", "keyUsage=critical,digitalSignature,keyCertSign"]
        openssl("req", "-x509", "-new", *subject, "-days", "30", *more, "-out", f"{base}.pem")
        return base
    extensions = base.with_suffix(".ext")
    extensions.write_text(
        f"subjectAltName={names}\nbasicConstraints=CA:FALSE\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n"
    )
    openssl("req", "-new", *subject, "-out", f"{base}.csr")
    signing = ["-CA", f"{signer}.pem", "-CAkey", f"{signer}.key", "-CAcreateserial", "-extfile", str(extensions)]
    openssl("x509", "-req", "-in", f"{base}.csr", *signing, "-days", "30", "-out", f"{base}.pem")
    return base


def pin(base: Path) -> str:
    return "pin:" + hashlib.sha256(ssl.PEM_cert_to_DER_cert(Path(f"{base}.pem").read_text())).hexdigest()


class Front:
    """A port that passes every byte on to `to`, over TLS with a certificate as a proxy in the home does, or in the
    clear as a stranger's relay; `seen` is what passed."""

    def __init__(self, port: int, to: int, base: Path | None = None) -> None:
        self.port, self.to, self.seen, self.loop = port, to, bytearray(), asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.server: asyncio.Server | None = None
        self.links: set[asyncio.StreamWriter] = set()
        self.serve(base)

    def _run(self, work: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(work, self.loop).result(10)

    def serve(self, base: Path | None) -> None:
        """Serve with this certificate from now on; every link open so far ends."""
        self.stop()
        context = None
        if base:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(f"{base}.pem", f"{base}.key")
        self.server = self._run(asyncio.start_server(self._link, "0.0.0.0", self.port, ssl=context))

    def stop(self) -> None:
        async def close() -> None:
            if self.server:
                self.server.close()
            for writer in self.links:
                writer.transport.abort()
            self.links.clear()

        self._run(close())

    async def _pipe(self, source: asyncio.StreamReader, sink: asyncio.StreamWriter) -> None:
        with contextlib.suppress(OSError):
            while data := await source.read(65536):
                self.seen += data
                sink.write(data)
                await sink.drain()
        sink.close()

    async def _link(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.links.add(writer)
        try:
            to_reader, to_writer = await asyncio.open_connection("127.0.0.1", self.to)
        except OSError:
            writer.close()
            return
        await asyncio.gather(self._pipe(reader, to_writer), self._pipe(to_reader, writer))


def wrong(code: str) -> str:
    return f"{(int(code) + 1) % 10**6:06d}"


def pair(home: House, panel: LivePanel, **more: str) -> bool:
    """The card, the code on the glass, one wrong try and the right one."""
    card = check("Home Assistant shows the panel as new", home.card)
    code = check("the panel shows six digits", panel.code)
    if not card or not code:
        return False
    refused = home.answer(card, code=wrong(code))
    check(
        "a wrong code is said and adds nothing",
        lambda: refused.get("errors") == {"code": "code_wrong"} and not home.panels(),
        0,
    )
    check("the panel says so too", lambda: panel.pairing()["phase"] == "wrong_code", 10)
    home.answer(card, code=panel.code() or "", **more)
    check("the right code adds the panel", home.panels, 5)
    return bool(check("the panel connects with a login of its own", panel.connects, 40))


def back(panel: LivePanel, what: str, change: Callable[[], None], timeout: float = 120) -> None:
    before = panel.connects()
    change()
    check(what, lambda: panel.connects() > before, timeout)


def pair_again(home: House, panel: LivePanel) -> None:
    """What Forget server in the panel's settings does: it erases the login and restarts."""
    panel.ask("forget")
    panel.restart()
    code = check("forgetting the server brings a code again", panel.code, 60)
    card = check("Home Assistant offers to pair it again", home.card)
    if code and card:
        check("its entry stays", lambda: home.answer(card, code=code).get("reason") == "join_renewed", 0)
        check("and it connects", panel.connects, 60)


def pair_again_on_the_page(home: House, panel: LivePanel) -> None:
    """The same, with the code typed under Displays → Panels."""
    before = home.panels()
    panel.ask("forget")
    panel.restart()
    code = check("forgetting the server brings a code again", panel.code, 60)
    row = check("its row on the Panels page asks for the code", lambda: next(filter(None, map(home.asks, before)), None))
    if code and row:
        home.ha.ws(type="lumilang/panels/add", panel_id=row["panel_id"], code=code)
        check("the code there keeps its entry", lambda: home.panels() == before, 0)
        check("and it connects", panel.connects, 60)


def plain(work: Path, args: argparse.Namespace) -> None:
    with running(House(work, args.ha_port, "Alpha")) as home, live(work, args, 11) as panel:
        pair(home, panel)
        check("over HTTP, as only that is served", lambda: (panel.kept("uri") or "").startswith("ws://"), 0)
        panel.tap("pair_go")
        check("a tap on Done closes the pairing screen", lambda: not panel.says("The panel is paired"), 1)
        back(panel, "it is back after Home Assistant's restart", lambda: (home.stop(), home.start()))
        panel.restart()
        check("it is back after its own restart", panel.connects, 60)
        back(panel, "it finds the same Home Assistant at another address", lambda: home.move(args.ha_port + 1), 240)
        pair_again_on_the_page(home, panel)
        login, secret = panel.kept("id"), panel.kept("!pass")
        panel.stop()
        ident, entry = next(iter(home.panels().items()))
        home.remove(entry)
        guest = Guest(home.port, ident=ident, user=login, password=secret)
        check("removing it ends its login at once", lambda: guest.refused, 0)


def https(work: Path, args: argparse.Namespace) -> None:
    hosts = ["homeassistant.local", lan_address()]
    first, second = certificate(work / "tls", "first", hosts), certificate(work / "tls", "second", hosts)
    served = work / "tls" / "served"

    def serve(base: Path) -> None:
        for end in (".pem", ".key"):
            shutil.copy(f"{base}{end}", f"{served}{end}")

    serve(first)
    with running(House(work, args.ha_port, "Alpha", certificate=served)) as home, live(work, args, 12) as panel:
        pair(home, panel)
        check("over HTTPS", lambda: (panel.kept("uri") or "").startswith("wss://"), 0)
        check("with that certificate pinned", lambda: panel.kept("cn") == pin(first), 0)
        back(panel, "it is back after Home Assistant's restart", lambda: (home.stop(), home.start()))
        home.stop()
        serve(second)
        connects = panel.connects()
        home.start()
        check("a changed certificate is said on the panel", lambda: panel.says("The certificate has changed"), 120)
        time.sleep(40)  # its search for a silent server falls in here
        check("and never connected to", lambda: panel.connects() == connects, 0)
        pair_again(home, panel)
        check("with the new certificate pinned", lambda: panel.kept("cn") == pin(second), 0)


def both(work: Path, args: argparse.Namespace) -> None:
    authority = certificate(work / "tls", "authority", ["LumiLang test authority"])
    first, renewed = (certificate(work / "tls", name, [HOST_NAME], authority) for name in ("first", "renewed"))
    foreign = certificate(work / "tls", "foreign", [HOST_NAME])
    proxy = args.ha_port + 2
    front = Front(proxy, args.ha_port, first)
    alpha = House(work, args.ha_port, "Alpha", url=f"https://{HOST_NAME}:{proxy}")
    beta = House(work, args.ha_port + 1, "Beta")
    with (
        hosts_line(),
        public(authority),
        running(alpha),
        running(beta),
        live(work, args, 13, Path(f"{authority}.pem")) as panel,
    ):
        card, other = check("Alpha shows the panel", alpha.card), check("so does Beta", beta.card)
        check(
            "Alpha offers both, HTTPS chosen first", lambda: alpha.fields(card)["connection"]["default"] == "https", 0
        )
        check("Beta has nothing to choose", lambda: "connection" not in beta.fields(other), 0)
        pair(alpha, panel, connection="https")
        check("over HTTPS by the proxy's name", lambda: (panel.kept("uri") or "").startswith(f"wss://{HOST_NAME}:"), 0)
        check("whose certificate is checked, not pinned", lambda: panel.kept("cn") == f"name:{HOST_NAME}", 0)
        check("Beta stops showing it", lambda: not beta.cards(), 60)
        check("and added nothing", lambda: not beta.panels(), 0)
        back(panel, "a renewed certificate changes nothing", lambda: front.serve(renewed))
        connects = panel.connects()
        front.serve(foreign)
        check("one no authority vouches for is said", lambda: panel.says("The certificate is not valid"), 120)
        time.sleep(40)
        check("nothing went back to HTTP", lambda: panel.connects() == connects, 0)
        back(panel, "it is back once the certificate is right", lambda: front.serve(renewed), 180)
    front.stop()


def mosquitto(work: Path, args: argparse.Namespace) -> None:
    port, home = args.ha_port + 3, House(work, args.ha_port, "Alpha")
    with own_server(work, port) as log, running(home), live(work, args, 14) as panel:
        step = home.ha.flow("", {"handler": "mqtt"})
        login = {"broker": lan_address(), "port": port, "username": "homeassistant", "password": "homeassistant-pw"}
        if "other_settings" in {field["name"] for field in step["data_schema"]}:  # Home Assistant 2026.9
            login["other_settings"] = {"set_client_cert": False, "set_ca_cert": "off"}
        home.ha.flow(f"/{step['flow_id']}", login)
        panel.ask(f"server mqtt://kitchen:kitchen-pw@{lan_address()}:{port}")
        panel.restart()
        check("the panel is on the person's own server", panel.connects, 60)
        # Another panel on this network that waits for its code has a card here too.
        card = check("Home Assistant shows it by itself", lambda: home.card("confirm"))
        check("and adds it only when a person says so", lambda: not home.panels(), 0)
        home.answer(card, name="Kitchen")
        ident = next(iter(check("Add adds it", home.panels, 10) or {}), "")
        check("its screen comes over that server", lambda: f"disp/{ident}/dn/lumilang/doc" in log(), 30)
        connections = log().count("u'homeassistant'")
        storm(port, ident)
        cards = {key: value for key, value in home.cards().items() if value["step_id"] == "confirm"}
        for hostile in cards.values():
            home.answer(hostile)
        time.sleep(5)
        check(
            "Home Assistant kept its connection through the storm",
            lambda: log().count("u'homeassistant'") == connections,
            0,
        )
        home.remove(home.panels()[ident])
        check("removed, the panel is offered again", lambda: ident in home.cards(), 60)
        reset(panel)
        check("reset, it shows a code", panel.code, 60)
        check("and its card asks for that code", lambda: "code" in home.fields(home.cards()[ident]), 10)
        home.answer(home.cards()[ident], code=panel.code() or "")
        check("which adds it", lambda: ident in home.panels(), 5)
        check("and it connects to Home Assistant itself", lambda: panel.connects() and panel.kept("!pass"), 40)
        home.remove(home.panels()[ident])
        panel.ask(f"server mqtt://kitchen:kitchen-pw@{lan_address()}:{port}")
        panel.restart()
        check("back on the person's own server", lambda: home.card("confirm"), 60)
        reset(panel)
        check("reset there, it shows a code again", panel.code, 60)
        check("on a card that asks for it", lambda: home.card("join"), 10)
        panel.ask(f"server mqtt://kitchen:kitchen-pw@{lan_address()}:{port}")
        panel.restart()  # back before Home Assistant has given its code up
        check("back without pairing, it is offered there once more", lambda: home.card("confirm"), 60)
        card = home.card("confirm")
        reset(panel, start=False)
        home.answer(card, name="Kitchen")
        check("added once it has left that server", lambda: ident in home.panels(), 5)
        panel.restart()
        check("it still shows a code", panel.code, 60)
        check("and pairs under its entry", lambda: home.cards()[ident]["step_id"] == "join_again", 10)
        home.answer(home.cards()[ident], code=panel.code() or "")
        check("and connects", lambda: panel.connects() and panel.kept("!pass"), 60)


def reset(panel: LivePanel, start: bool = True) -> None:
    """A factory reset: the panel keeps nothing of its server."""
    panel.stop()
    shutil.rmtree(panel.keep)
    if start:
        panel.restart()


def storm(port: int, victim: str) -> None:
    """A neighbour with a login of its own there: at the victim's topics, and with names no topic can carry."""
    names = ["a\x85b", "a\x00b", "a\x7fb", "\ufffe", "../x", "+", "#", "a/b", "x" * 5000, "\ud800", {"a": 1}, None, 7]
    guest = Guest(port, user="mallory", password="mallory-pw", path=None)
    guest.link.subscribe("#")
    guest.link.publish(f"disp/{victim}/dn/ctrl", "REBOOT", 1)
    guest.link.publish(f"disp/{victim}/up/announce", "", 1, retain=True)
    for name in names:
        output = {"name": name, "kind": "switch"}
        guest.say("announce", {"v": 1, "id": guest.id, "name": name, "model": name, "outputs": [output]})
        for leaf in ("health", "lumilang/emit", "lumilang/report", "ctrl"):
            guest.say(leaf, {"doc": name, "v": name, "t": name, "value": name})
    time.sleep(5)
    check(
        "its login reads only its own topics", lambda: all(t.startswith(f"disp/{guest.id}/") for t, _ in guest.got), 0
    )


@contextlib.contextmanager
def own_server(work: Path, port: int):
    """A real Mosquitto with a password file and an ACL that gives a login its own panel; yields its log's reader."""
    # a packaged Mosquitto is confined to files directly in /etc/mosquitto
    folder = Path("/etc/mosquitto") if Path("/etc/mosquitto").is_dir() else work
    conf, words, rules, log = (folder / f"lan-e2e.{end}" for end in ("conf", "passwd", "acl", "log"))
    log = work / "mosquitto.log"
    words.write_text("")
    for user in ("homeassistant", "kitchen", "mallory"):
        subprocess.run(["mosquitto_passwd", "-b", str(words), user, f"{user}-pw"], check=True, capture_output=True)
    rules.write_text("user homeassistant\ntopic readwrite #\n\npattern readwrite disp/%c/#\n")
    for file in (words, rules):
        file.chmod(0o600)
    logins = f"allow_anonymous false\npassword_file {words}\nacl_file {rules}\n"
    conf.write_text(f"listener {port} 0.0.0.0\n{logins}user root\nlog_type all\nlog_dest stdout\n")
    with log.open("w") as out:
        proc = subprocess.Popen(["mosquitto", "-c", str(conf)], stdout=out, stderr=subprocess.STDOUT)
    try:
        time.sleep(1)
        yield lambda: log.read_text(errors="replace")
    finally:
        proc.terminate()
        proc.wait(30)
        for file in (conf, words, rules):
            file.unlink()


class Guest:
    """A client that is no panel: at Home Assistant's port as `guest`, or with a login; it answers a code exchange."""

    def __init__(
        self,
        port: int,
        host: str = "127.0.0.1",
        ident: str | None = None,
        user: str | None = "guest",
        password: str | None = None,
        path: str | None = PATH,
    ) -> None:
        self.id, self.nonce, self.got = ident or secrets.token_hex(16), secrets.token_hex(16), []
        self.exchanges, self.exchange, self.refused = 0, None, False
        transport = "websockets" if path else "tcp"
        self.link = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=self.id, transport=transport)
        if path:
            self.link.ws_set_options(path=path)
        self.link.username_pw_set(user, password)
        self.link.reconnect_delay_set(60, 60)
        answered = threading.Event()

        def connected(_link: Any, _data: Any, _flags: Any, reason: Any, _more: Any = None) -> None:
            self.refused = reason.is_failure
            answered.set()

        self.link.on_connect, self.link.on_message = connected, self._message
        self.link.connect(host, port)
        self.link.loop_start()
        answered.wait(5)
        self.link.subscribe(f"disp/{self.id}/dn/adopt", 1)
        time.sleep(0.2)

    def say(self, leaf: str, value: dict[str, Any]) -> None:
        self.link.publish(f"disp/{self.id}/up/{leaf}", json.dumps(value), 1)

    def offer(self, **more: Any) -> Guest:
        self.say(
            "announce", {"v": 1, "id": self.id, "name": "Kitchen", "pair": 2, "nonce": self.nonce, "tls": False, **more}
        )
        return self

    def _message(self, _link: Any, _data: Any, message: Any) -> None:
        self.got.append((message.topic, message.payload))
        text = message.payload.decode()
        if message.topic.endswith("/dn/adopt") and text.startswith("2."):
            self.exchanges += 1
            self.exchange = PanelExchange("123456", self.id, self.nonce, text)
            self.say("adopt", {"y": self.exchange.share.hex()})
        elif message.topic.endswith("/dn/adopt") and self.exchange:
            self.say("adopt", {"ok": self.exchange.confirm()} if self.exchange.open(text) else {"ok": False})

    def close(self) -> None:
        self.link.disconnect()
        self.link.loop_stop()


def hostile(work: Path, args: argparse.Namespace) -> None:
    with running(House(work, args.ha_port, "Alpha")) as home:
        silent = [Guest(home.port).offer(pair=1), Guest(home.port).offer(pair=None)]
        time.sleep(3)
        for card in home.cards().values():
            home.answer(card, code="000000")
        check("one that shows no code is not added", lambda: not home.panels(), 0)
        for guest in silent:
            guest.close()
        crowd = [Guest(home.port).offer() for _ in range(12)]
        ours = {guest.id for guest in crowd}
        time.sleep(3)
        check("twelve from one address get at most two cards", lambda: len(ours & home.cards().keys()) <= 2, 0)
        with live(work, args, 15) as panel:
            ident = next(
                iter(check("the real panel still gets its card", lambda: home.cards().keys() - ours, 40) or [""])
            )
            thief = Guest(home.port, ident=ident).offer()
            spy = Guest(home.port)
            spy.link.subscribe([("#", 1), (f"disp/{ident}/#", 1), ("disp/+/dn/adopt", 1)])
            spy.link.publish(f"disp/{ident}/up/adopt", '{"ok":false}', 1)
            time.sleep(2)
            home.answer(home.cards()[ident], code=panel.code() or "")
            check("the panel is added beside them", lambda: ident in home.panels(), 5)
            check("and connects", panel.connects, 40)
            check(
                "a thief of its id and a spy heard nothing",
                lambda: not [t for t, _ in spy.got + thief.got if ident in t],
                0,
            )
            guessed = Guest(home.port, host=lan_address()).offer()
            card = check("one more offers itself", lambda: home.cards().get(guessed.id), 10)
            answers = [home.answer(card, code=f"{guess:06d}") for guess in range(9)]
            last = home.answer(card, code="000009") if answers[-1]["type"] == "form" else answers[-1]
            check("guessing ends after nine exchanges", lambda: last["type"] == "abort" and guessed.exchanges <= 9, 0)
            check("and added nothing", lambda: list(home.panels()) == [ident], 0)
            login, secret = panel.kept("id"), panel.kept("!pass")
            other = Guest(home.port, ident=secrets.token_hex(16), user=login, password=secret)
            check("a panel's login opens nothing under another id", lambda: other.refused, 0)


def relayed(work: Path, args: argparse.Namespace) -> None:
    from zeroconf import ServiceInfo, Zeroconf

    with running(House(work, args.ha_port, "Alpha")) as home:
        front, zeroconf = Front(args.ha_port + 4, home.port), Zeroconf()
        service, name = "_lumilang._tcp.local.", "Stranger"
        text = {"v": "1", "id": secrets.token_hex(8), "name": name, "tr": "ws", "path": PATH, "pair": "2"}
        address = [socket.inet_aton(lan_address())]
        zeroconf.register_service(
            ServiceInfo(service, f"{name}.{service}", port=front.port, properties=text, addresses=address)
        )
        try:
            with live(work, args, 16) as panel:
                pair(home, panel)
                wait_for(lambda: panel.kept("!pass"), "the login kept", 10)
                seen = unmasked(front.seen)
                check("the stranger's relay was dialed", lambda: b"Sec-WebSocket-Protocol: mqtt" in seen, 0)
                check(
                    "the panel keeps Home Assistant's own address",
                    lambda: f":{home.port}/" in (panel.kept("uri") or ""),
                    0,
                )
                secret, key = (panel.kept("!pass") or "?").encode(), (panel.kept("!pair") or "?").encode()
                check(
                    "neither the login nor the pairing key passed it", lambda: secret not in seen and key not in seen, 0
                )
        finally:
            zeroconf.close()
            front.stop()


def unmasked(seen: bytes) -> bytes:
    """What passed, once as it is and once for each place the live panel's fixed WebSocket mask can start at."""
    mask = b"\x5a\xa5\x3c\xc3"
    return bytes(seen) + b"".join(bytes(b ^ mask[(at + turn) % 4] for at, b in enumerate(seen)) for turn in range(4))


@contextlib.contextmanager
def running(home: House):
    try:
        home.start()
        yield home
    finally:
        home.stop()


@contextlib.contextmanager
def live(work: Path, args: argparse.Namespace, seed: int, authorities: Path | None = None):
    panel = LivePanel(work, args.panel, seed, authorities)
    try:
        yield panel
    finally:
        panel.stop()


@contextlib.contextmanager
def hosts_line():
    """HOST_NAME leads to this machine while the story runs."""
    file = Path("/etc/hosts")
    before = file.read_text()
    file.write_text(f"{before.rstrip()}\n{lan_address()} {HOST_NAME}\n")
    try:
        yield
    finally:
        file.write_text(before)


PUBLIC = """import certifi, shutil
shutil.copy(certifi.where(), {file!r})
with open({file!r}, "a") as known, open({more!r}) as added:
    known.write(added.read())
certifi.where = lambda: {file!r}
"""


@contextlib.contextmanager
def public(authority: Path):
    """A Home Assistant started now counts `authority` among the public ones, as certifi would carry a real one."""
    folder = authority.parent / "public"
    folder.mkdir()
    text = PUBLIC.format(file=str(folder / "authorities.pem"), more=f"{authority}.pem")
    (folder / "sitecustomize.py").write_text(text)
    before = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = str(folder)
    try:
        yield
    finally:
        os.environ.pop("PYTHONPATH")
        if before is not None:
            os.environ["PYTHONPATH"] = before


STORIES = {story.__name__: story for story in (plain, https, both, mosquitto, hostile, relayed)}


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("stories", nargs="*", choices=[[], *STORIES], metavar="STORY")
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--panel", required=True, help="the firmware's live panel for Linux")
    ap.add_argument("--ha-port", type=int, default=8123, help="this port and the four after it are used")
    args = ap.parse_args()
    for name in args.stories or STORIES:
        work = Path(args.workdir).resolve() / name
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        say("---", name)
        try:
            STORIES[name](work, args)
        except Exception:  # what a failed check left out breaks the next step: the other stories still run
            traceback.print_exc()
            FAILED.append(f"{name} ended early")
    if FAILED:
        sys.exit(f"{len(FAILED)} failed: " + "; ".join(FAILED))
    say("proof: passed")


if __name__ == "__main__":
    main()
