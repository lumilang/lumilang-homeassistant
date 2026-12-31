"""HA-80: the outbound relay client, the link request with its consent, and the answerers, against a fake cloud.

The fake refuses what the hub refuses: tests/test_relay_contract.py replays the hub's own recorded answers against it.
"""

from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import time
from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.helpers.service import async_set_service_schema
from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang import assist_history, link as links, relay, relay_protocol as proto
from custom_components.lumilang.account import ACCOUNT, SIGNED_IN, SIGNED_OUT, AccountError, same_origin
from custom_components.lumilang.ai import SETTINGS
from custom_components.lumilang.assist_history import HISTORY
from custom_components.lumilang.const import CONF_CLOUD, DOMAIN
from custom_components.lumilang.designs import DESIGNS

CANARY = "sensor.canary_9f3a"
SECRET_VALUE = "CANARY-STATE-VALUE"
SECRET = "s3cret"
T = f"{DOMAIN}/link"


SLUG = re.compile(r"[a-z0-9-]{1,40}")


def retired_states(doc) -> list[str]:
    """The hub's checker rule `while` (lumilangcheck checkRetiredMotion, UI-66): `states` and `animate` are gone, so a
    class or a node's style with `states`, or a node with `animate`, is an error. Where each was found."""
    found = []
    for name, body in (doc.get("classes") or {}).items():
        if isinstance(body, dict) and "states" in body:
            found.append(f"class {name} uses states")

    def visit(node, path):
        if not isinstance(node, dict):
            return
        if "animate" in node:
            found.append(f"{path} uses animate")
        if isinstance(node.get("style"), dict) and "states" in node["style"]:
            found.append(f"{path} style uses states")
        for i, child in enumerate(node.get("children") or []):
            visit(child, f"{path}/{i}")
        visit(node.get("root"), f"{path}/root")

    visit(doc.get("root"), "root")
    for name, comp in (doc.get("components") or {}).items():
        visit(comp.get("root") if isinstance(comp, dict) else None, f"components/{name}")
    return found


def pad_problem(pad) -> str | None:
    """The hub's rule for a `link.create` pad (relay-protocol.md, Initial pad): why it is `pad_invalid`, or None."""
    if not isinstance(pad, dict) or set(pad) - {"documents", "sidecar", "origin"}:
        return "fields"
    docs = pad.get("documents")
    if not isinstance(docs, list) or not 1 <= len(docs) <= 8:
        return "documents"
    for d in docs:
        if not isinstance(d, dict) or set(d) != {"slug", "document"}:
            return "document fields"
        if not isinstance(d["slug"], str) or not SLUG.fullmatch(d["slug"]):
            return "slug"
        if not isinstance(d["document"], dict) or len(json.dumps(d["document"])) > 256 * 1024:
            return "document"
        if retired_states(d["document"]):
            return "retired states"
    if len({d["slug"] for d in docs}) != len(docs):
        return "duplicate slug"
    if "sidecar" in pad and not isinstance(pad["sidecar"], dict):
        return "sidecar"
    if "origin" in pad and not (isinstance(pad["origin"], str) and len(pad["origin"]) <= 200):
        return "origin"
    return None


def iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).isoformat()


class FakeAccount:
    """An account linked to the service at `base`; `serves` is the real origin check."""

    def __init__(self, base: str, entry_id: str = "account-entry") -> None:
        self.base = base
        self.id = f"user of {entry_id}"
        self.client = SimpleNamespace(base=base)  # the service it signed in with, which is also the hub by default
        self.entry = SimpleNamespace(entry_id=entry_id)  # which account: an allowance belongs to one
        self.state = SIGNED_IN
        self.found = None  # what the service says when it is asked: the state `async_update` finds; None: no news

    async def async_update(self) -> None:
        self.state = self.found or self.state

    def serves(self, address: str | None) -> bool:
        return same_origin(self.base, address)

    def status(self) -> dict:
        return {"entry_id": self.entry.entry_id, "name": "Anna", "state": self.state}

    async def async_token(self) -> str:
        if self.state == SIGNED_OUT:
            raise AccountError(SIGNED_OUT)
        return "tok"


def who(client: str, name: str | None, revoked: bool = False) -> dict:
    """What the hub says of an assistant: its own name, and the host of a client id that is a web address."""
    host = client.split("/")[2] if client.startswith("https://") else None
    return {k: v for k, v in (("name", name), ("host", host), ("revoked", revoked)) if v}


class FakeCloud:
    """The hub's side of the socket: answers HA's requests, and asks HA what an assistant asked."""

    def __init__(self) -> None:
        self.ws: web.WebSocketResponse | None = None
        self.seen: list[dict] = []
        self.auth: list[str | None] = []
        self.alive: list[str] = []
        self.connected = asyncio.Event()
        self.waiting: dict[str, asyncio.Future] = {}
        self.n = 0
        self.held: dict[str, dict] = {}  # what `link.list` says about a link beyond its id
        self.revoked: dict[str, float] = {}  # assistants whose connection the person ended, and when
        self.grants: dict[str, dict] = {}  # an account's grants: {home, created, claimed, used, client, name, wanted}
        self.told: list[tuple[int, str, dict]] = []  # events: (which home, name, args); this Home Assistant is home 1
        self.timed = True  # whether this hub knows the time a person chooses
        self.taken = 0.0  # when an assistant last took a grant: one that comes just after is told so
        self.versions: list[dict] = []  # the pad's versions at the cloud: {seq, document}
        self.hellos: list[dict] = []
        self.pad_gone = False
        self.hook = lambda op, args: None  # a test's own answer for an op, or (code, message) to refuse it
        self.redeems: list[tuple[str | None, dict]] = []
        self.redeem_reply = lambda body: web.json_response({"error": {"code": "store-not-found"}}, status=404)
        self.unknown_ops: set[str] = set()  # ops this hub does not have yet: answered op_unknown, as the real one does

    @staticmethod
    def soon(seconds: float) -> str:
        return datetime.fromtimestamp(time.time() + seconds, UTC).isoformat()

    def lapsed(self, link_id: str) -> bool:
        """Whether an end the hub named has passed: it stops listing such a link, as a real hub does."""
        held = self.held.get(link_id, {})
        ends = [datetime.fromisoformat(held[k]).timestamp() for k in ("until", "unused_until") if k in held]
        return any(end <= time.time() for end in ends)

    def reply(self, op: str, args: dict, account: bool = True, home: int = 1):
        """What the hub answers: a result, or (code, message) where it refuses. `account`: who holds the socket;
        `home`: which Home Assistant of the account asks."""
        self.alive = [i for i in self.alive if not self.lapsed(i)]  # a hub forgets its own ends
        now = time.time()

        def waits(g: dict) -> float:
            """The end of a grant's wait: ten minutes, or the chosen time and a day at most."""
            return g["created"] + min(g.get("lifetime") or 600, 86400)

        self.grants = {i: g for i, g in self.grants.items() if g["claimed"] or now < waits(g)}
        allowed = {
            proto.LINK_CREATE: {"pad", "resume"},
            proto.LINK_LIST: set(),
            proto.LINK_REVOKE: {"link_id"},
            proto.GRANT_CREATE: {"grant_id", "lifetime_s", "replace"} if self.timed else {"grant_id"},
            proto.GRANT_LIST: set(),
            proto.GRANT_REVOKE: {"grant_id"},
            proto.GRANT_MOVE: {"grant_id"},
            proto.GRANT_EXTEND: {"grant_id", "lifetime_s"},
        }
        if "lifetime_s" in args and not 3600 <= args["lifetime_s"] <= 14 * 86400:
            return "args_invalid", "lifetime_s"
        if op not in allowed:
            return {}
        if set(args) - allowed[op]:
            return "args_invalid", "args"
        if op.startswith("grant.") and not account:
            return "account_needed", "sign in"
        if op == proto.LINK_CREATE:
            if (why := pad_problem(args["pad"]) if "pad" in args else None) is not None:
                return "pad_invalid", why
            if len(self.alive) >= 2:
                return "link_limit", "two"
            self.n += 1
            link_id = f"link{self.n}"
            self.alive.append(link_id)
            self.held[link_id] = {"used": False, "unused_until": self.soon(600), "until": self.soon(600)}
            ends = {"unused_until": self.soon(600), "until": self.soon(7200)}
            return {"link_id": link_id, "secret": SECRET, "session_ref": f"s{self.n}", **ends}
        if op == proto.LINK_LIST:
            return {"links": [{"link_id": i, **self.held.get(i, {})} for i in self.alive]}
        if op == proto.LINK_REVOKE:
            self.alive = [i for i in self.alive if i != args.get("link_id")]
            return {"revoked": True}
        if op == proto.GRANT_CREATE:
            if not re.fullmatch(r"[0-9a-f]{32}", str(args.get("grant_id"))):
                return "args_invalid", "grant_id"
            for old_id in [i for i, g in self.grants.items() if not g["claimed"]]:
                if not args.get("replace"):
                    return "grant_waiting", "one waits"
                if (old := self.grants.pop(old_id))["home"] != home:
                    self.told.append((old["home"], proto.EVENT_GRANT_ENDED, {"grant_id": old_id}))
            if sum(g["home"] == home for g in self.grants.values()) >= 8:
                return "grant_limit", "eight"
            row = dict.fromkeys(("claimed", "used", "client", "name", "wanted")) | {"home": home, "created": now}
            self.grants[args["grant_id"]] = row
            row["lifetime"] = args.get("lifetime_s")
            return {"grant_id": args["grant_id"], "claim_until": iso(waits(row))}
        if op == proto.GRANT_EXTEND:
            g = self.grants.get(args["grant_id"], {})
            if g.get("home") != home or not g.get("until"):
                return "grant_unknown", "nothing to extend"
            g["until"] = now + args["lifetime_s"]
            return {"grant_id": args["grant_id"], "until": iso(g["until"])}
        if op == proto.GRANT_REVOKE:
            g = self.grants.get(args.get("grant_id"))
            if g and (g["home"] == home or not g["claimed"]):
                del self.grants[args["grant_id"]]
                self.revoked |= {g["client"]: now} if g["claimed"] else {}
                if g["home"] != home:
                    self.told.append((g["home"], proto.EVENT_GRANT_ENDED, {"grant_id": args["grant_id"]}))
            elif g:
                return "grant_taken", "another home has it"
            return {"revoked": True}
        if op == proto.GRANT_MOVE:
            g = self.grants.get(args.get("grant_id"), {})
            if g.get("home") != home or not g["wanted"]:
                return "grant_not_wanted", "nobody asked"
            client, name, _ = g["wanted"]
            for old_id in [i for i, old in self.grants.items() if old["client"] == client]:
                self.told.append((self.grants.pop(old_id)["home"], proto.EVENT_GRANT_MOVED, {"grant_id": old_id}))
            return {"grant_id": args["grant_id"], **self.give(g, client, name, now)}
        rows = []
        for grant_id, g in self.grants.items():
            if g["home"] != home:
                continue
            row = {"grant_id": grant_id, "created_at": iso(g["created"])}
            if g.get("until"):
                row |= {"until": iso(g["until"])} | ({"ended": True} if g["until"] <= now else {})
            if g["claimed"]:
                row |= {"claimed_at": iso(g["claimed"]), "last_used": iso(g["used"])}
                row |= who(g["client"], g["name"])
            else:
                row["claim_until"] = iso(waits(g))
                if g["wanted"]:
                    row["elsewhere"] = who(*g["wanted"])
            rows.append(row)
        away = [
            {"grant_id": i, "claim_until": iso(waits(g))}
            for i, g in self.grants.items()
            if g["home"] != home and not g["claimed"]
        ]
        return {"grants": rows, **({"waiting_elsewhere": away[0]} if away else {})}

    def give(self, g: dict, client: str, name: str | None, now: float) -> dict:
        """An assistant gets a waiting grant, and the chosen time begins; what the hub says of it."""
        g |= {"client": client, "name": name, "claimed": now, "used": now, "wanted": None}
        g |= {"until": now + g["lifetime"]} if g.get("lifetime") else {}
        self.revoked.pop(client, None)
        return {"claimed_at": iso(now), **({"until": iso(g["until"])} if g.get("until") else {}), **who(client, name)}

    def resolve(self, client: str, name: str | None = None) -> str:
        """An assistant of the account comes to the MCP server: its grant, or the refusal's code."""
        self.reply(proto.GRANT_LIST, {})  # ends what waited too long
        now = time.time()
        for grant_id, g in self.grants.items():
            if g["client"] == client:
                g["used"] = now
                for other_id, other in self.grants.items():
                    if not (other["claimed"] or other["wanted"] or other["home"] == g["home"]):
                        other["wanted"] = client, g["name"], False
                        said = who(client, g["name"])
                        self.told.append((other["home"], proto.EVENT_GRANT_ELSEWHERE, {"grant_id": other_id, **said}))
                return grant_id
        for grant_id, g in self.grants.items():
            if not g["claimed"]:
                if g.get("lifetime") and now - self.revoked.get(client, 0) < 86400:
                    if not g["wanted"]:
                        g["wanted"] = client, name, True
                        self.told.append(
                            (g["home"], proto.EVENT_GRANT_ELSEWHERE, {"grant_id": grant_id, **who(*g["wanted"])})
                        )
                    return "relay-grant-none"
                self.taken = now
                args = {"grant_id": grant_id, **self.give(g, client, name, now)}
                self.told.append((g["home"], proto.EVENT_GRANT_CLAIMED, args))
                return grant_id
        return "relay-grant-taken" if now - self.taken < 60 else "relay-grant-none"

    async def arrive(self, client: str = "https://a.example/client", name: str | None = "Assistant A") -> str:
        """`resolve`, with the hub's events to this Home Assistant."""
        self.told.clear()
        found = self.resolve(client, name)
        for name, args in [(name, args) for home, name, args in self.told if home == 1]:
            await self.ws.send_str(json.dumps({"t": "evt", "name": name, "args": args}))
        return found

    async def redeem(self, request: web.Request) -> web.Response:
        """The hub's POST /v1/relay/claims/redeem; a test sets `redeem_reply`."""
        body = await request.json()
        self.redeems.append((request.headers.get("Authorization"), body))
        return self.redeem_reply(body)

    async def handler(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(max_msg_size=proto.MAX_FRAME)
        await ws.prepare(request)
        self.auth.append(request.headers.get("Authorization"))
        self.ws = ws
        hello = json.loads((await ws.receive()).data)
        self.hellos.append(hello)
        await ws.send_str(json.dumps({"t": "ready", "v": 1, "limits": {}}))
        self.connected.set()
        async for msg in ws:
            frame = json.loads(msg.data)
            if frame["t"] == "res":
                self.waiting.pop(frame["id"]).set_result(frame)
                continue
            self.seen.append(frame)
            op, args = frame["op"], frame["args"]
            if op in self.unknown_ops:
                await ws.send_str(proto.answer(frame["id"], error=("op_unknown", "unknown operation")))
                continue
            if isinstance(hooked := self.hook(op, args), tuple):  # (code, message): the hub refuses
                await ws.send_str(proto.answer(frame["id"], error=hooked))
                continue
            if hooked is not None:
                result = hooked
            elif op in (proto.PAD_VERSIONS, proto.PAD_PULL):
                result = ("pad_unknown", "gone") if self.pad_gone else self.pad_answer(op, args)
            else:
                result = self.reply(op, args, account=(self.auth[-1] or "").startswith("Bearer "))
            out = {"error": result} if isinstance(result, tuple) else {"result": result}
            await ws.send_str(proto.answer(frame["id"], **out))
        return ws

    def pad_answer(self, op: str, args: dict) -> dict:
        raw = lambda v: json.dumps(v["document"]).encode()  # noqa: E731
        if op == proto.PAD_VERSIONS:
            return {
                "pads": [
                    {
                        "pad_id": "p1",
                        "versions": [
                            {
                                "seq": v["seq"],
                                "sha256": hashlib.sha256(raw(v)).hexdigest(),
                                "size": len(raw(v)),
                                "at": v.get("at", "t"),
                            }
                            for v in self.versions
                        ],
                    }
                ]
            }
        body = raw(next(v for v in self.versions if v["seq"] == args["seq"]))
        if "path" not in args:
            return {
                "seq": args["seq"],
                "files": [
                    {
                        "path": "main.lumi.json",
                        "role": "document",
                        "size": len(body),
                        "sha256": hashlib.sha256(body).hexdigest(),
                    }
                ],
            }
        chunk = body[args.get("offset", 0) :][:64]  # small chunks: the client must loop
        return {
            "path": args["path"],
            "size": len(body),
            "offset": args.get("offset", 0),
            "sha256": "",
            "content": base64.b64encode(chunk).decode(),
        }

    async def ask(self, op: str, **args):
        self.n += 1
        frame_id = f"c{self.n}"
        self.waiting[frame_id] = asyncio.get_running_loop().create_future()
        await self.ws.send_str(proto.request(frame_id, op, args))
        async with asyncio.timeout(5):
            return await self.waiting[frame_id]


def elsewhere(cloud: FakeCloud, client: str = "https://a.example/client", name: str | None = "Assistant A") -> str:
    """An assistant that already belongs to another Home Assistant of the account; its grant there."""
    grant_id, now = "e" * 32, time.time()
    row = {"home": 2, "created": now, "claimed": now, "used": now, "client": client, "name": name, "wanted": None}
    cloud.grants[grant_id] = row
    return grant_id


@pytest.fixture
async def cloud(hass, socket_enabled):
    fake = FakeCloud()
    app = web.Application()
    app.router.add_get(proto.PATH, fake.handler)
    app.router.add_post(proto.CLAIM_PATH, fake.redeem)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    fake.url = str(server.make_url("")).rstrip("/")
    yield fake
    await server.close()


@pytest.fixture
async def ws(hass, hass_ws_client, cloud):
    assert await async_setup_component(hass, DOMAIN, {})
    hass.data[ACCOUNT] = FakeAccount(cloud.url)
    await hass.data[SETTINGS].async_set(**{CONF_CLOUD: cloud.url})
    hass.states.async_set(
        "light.kitchen", "on", {"friendly_name": "Kitchen", "brightness": 200, "secret_note": SECRET_VALUE}
    )
    hass.states.async_set(
        CANARY, "21.5", {"friendly_name": "Canary Bedroom", "unit_of_measurement": "°C", "device_class": "temperature"}
    )
    hass.states.async_set("lock.front", "locked", {"friendly_name": "Front door"})
    hass.states.async_set("cover.garage", "closed", {"device_class": "garage"})
    hass.states.async_set("cover.blind", "open", {"device_class": "blind"})
    hass.states.async_set("person.anna", "home", {"friendly_name": "Anna"})
    for domain, name in (("light", "turn_on"), ("lock", "unlock")):
        hass.services.async_register(domain, name, lambda call: None)
        async_set_service_schema(hass, domain, name, {"fields": {"brightness": {"selector": {"number": {}}}}})
    yield await hass_ws_client(hass)
    await hass.data[links.ASSISTANTS].relay.async_close()


async def call(client, **msg) -> dict:
    await client.send_json_auto_id(msg)
    return await client.receive_json()


async def ok(client, **msg):
    reply = await call(client, **msg)
    assert reply["success"], reply
    return reply["result"]


def asked(cloud, op: str) -> dict:
    """The arguments of the last request of one op: the resync on connect means an op is no longer `seen[0]`."""
    return next(ask["args"] for ask in reversed(cloud.seen) if ask["op"] == op)


async def until(done) -> None:
    for _ in range(250):
        if done():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("timed out")


async def make(ws, **ask) -> dict:
    """Connect one assistant: the look and then the create, with the same ask. `kind` goes to create alone;
    the default is the trial link, the way that needs no account."""
    how = {"kind": proto.KIND_TRIAL, **{k: ask.pop(k) for k in ("kind", "lifetime_s", "replace") if k in ask}}
    shown = await ok(ws, type=f"{T}/preview", **ask)
    return await ok(ws, type=f"{T}/create", accepted=shown["sha"], **ask, **how)


async def test_the_default_consent_has_values_but_no_name_no_safety_no_secret(ws, hass):
    shown = await ok(ws, type=f"{T}/preview")
    text = json.dumps(shown["catalog"])
    ids = {e["entity_id"] for e in shown["catalog"]["entities"]}
    assert {"light.kitchen", CANARY, "cover.blind"} <= ids
    assert not ids & {"lock.front", "cover.garage", "person.anna"}
    assert shown["catalog"]["safety"] == {"cover.garage": 1, "lock": 1}
    assert not [x for x in ("Kitchen", "Canary Bedroom", "friendly_name", "Front door") if x in text]
    canary = next(e for e in shown["catalog"]["entities"] if e["entity_id"] == CANARY)
    assert canary["state"] == "21.5" and canary["values"]["unit_of_measurement"] == "°C"
    assert next(e for e in shown["catalog"]["entities"] if e["entity_id"] == "light.kitchen")["values"] == {
        "brightness": 200,
        "secret_note": SECRET_VALUE,
    }
    light = next(e for e in shown["catalog"]["entities"] if e["entity_id"] == "light.kitchen")
    assert light["attributes"] == ["brightness", "secret_note"]
    assert next(e for e in shown["catalog"]["entities"] if e["entity_id"] == CANARY)["unit"] == "°C"
    # What a kept screen may do is a name, never a service; a lock's only where locks are shared.
    assert "services" not in shown["catalog"] and "lock" not in shown["catalog"]["controls"]
    assert light["verb"] == "light.kitchen" and shown["catalog"]["controls"]["light"]["toggle"] == ""
    assert shown["pad"] is None


async def test_an_account_linked_to_another_service_never_sends_its_bearer_to_the_cloud_address(ws, hass, cloud):
    """The cloud address is typed in the options; the account's bearer goes only to the service that issued it."""
    hass.data[ACCOUNT] = FakeAccount("https://account.example")
    shown = await ok(ws, type=f"{T}/preview")
    reply = await call(ws, type=f"{T}/create", accepted=shown["sha"])
    assert reply["error"]["code"] == "account_elsewhere" and not cloud.auth and not cloud.seen
    assert (await ok(ws, type=f"{T}/status"))["account_elsewhere"] is True
    hass.data[ACCOUNT] = FakeAccount(cloud.url)
    assert (await ok(ws, type=f"{T}/status"))["account_elsewhere"] is False
    await make(ws)
    assert cloud.auth == ["Bearer tok"]


async def test_names_areas_and_safety_are_opt_in(ws):
    shown = await ok(ws, type=f"{T}/preview", consent={"names": True, "safety": ["lock"], "exclude": [CANARY]})
    entities = {e["entity_id"]: e for e in shown["catalog"]["entities"]}
    assert entities["light.kitchen"]["name"] == "Kitchen" and "lock.front" in entities and CANARY not in entities
    assert entities["lock.front"]["verb"] == "lock.front"  # ticked, so named; its use asks on the panel (HA-103)


async def test_a_cloud_address_that_is_no_address_no_account_and_non_admins(
    hass, ws, hass_ws_client, hass_read_only_access_token, monkeypatch
):
    monkeypatch.setattr(relay, "CONNECT_WAIT", 0.3)  # nobody answers there: the whole wait is spent
    shown = await ok(ws, type=f"{T}/preview")
    await hass.data[SETTINGS].async_set(**{CONF_CLOUD: "not a url"})
    reply = await call(ws, type=f"{T}/create", accepted=shown["sha"])
    assert reply["error"]["code"] == "off"
    assert (await ok(ws, type=f"{T}/status"))["unusable"] is True
    await hass.data[SETTINGS].async_set(**{CONF_CLOUD: "http://127.0.0.1:1"})
    del hass.data[ACCOUNT]  # the account route needs one; the trial route signs in as the installation (test below)
    assert (await call(ws, type=f"{T}/create", accepted=shown["sha"]))["error"]["code"] == "no_account"
    trial = await call(ws, type=f"{T}/create", accepted=shown["sha"], kind=proto.KIND_TRIAL)
    assert trial["error"]["code"] == "offline"
    guest = await hass_ws_client(hass, hass_read_only_access_token)
    for kind in ("status", "preview", "create", "revoke"):
        reply = await call(
            guest,
            type=f"{T}/{kind}",
            **({"accepted": "x"} if kind == "create" else {"link_id": "x"} if kind == "revoke" else {}),
        )
        assert reply["error"]["code"] == "unauthorized"


async def test_create_needs_the_hash_of_what_was_shown(ws, cloud):
    shown = await ok(ws, type=f"{T}/preview")
    reply = await call(ws, type=f"{T}/create", accepted="0" * 64)
    assert reply["error"]["code"] == "consent_stale"
    assert not [ask for ask in cloud.seen if ask["op"] == proto.LINK_CREATE]  # nothing minted by a refused create
    made = await ok(ws, type=f"{T}/create", accepted=shown["sha"], kind=proto.KIND_TRIAL)
    assert made["url"] == f"{cloud.url}/mcp/l/{SECRET}" and cloud.auth == ["Bearer tok"]
    assert asked(cloud, proto.LINK_CREATE) == {}
    status = await ok(ws, type=f"{T}/status")
    assert SECRET not in json.dumps(status) and status["assistants"][0]["id"] == made["link_id"]


async def test_the_design_is_sent_as_the_start_of_the_pad(ws, hass, cloud):
    design = await hass.data[DESIGNS].async_create(
        {"name": "Kitchen", "board": "dlc35010r", "spec": {"pages": [{"tiles": [{"entity": "light.kitchen"}]}]}}
    )
    shown = await ok(ws, type=f"{T}/preview", design_id=design["id"])
    assert shown["pad"]["origin"] == {"id": design["id"], "rev": 1} and shown["pad"]["bytes"] > 100
    await ok(ws, type=f"{T}/create", accepted=shown["sha"], kind="trial", design_id=design["id"])
    sent = asked(cloud, proto.LINK_CREATE)["pad"]
    assert pad_problem(sent) is None and set(sent) == {"documents", "sidecar", "origin"}
    assert sent["documents"][0]["slug"] == "page-1" and sent["documents"][0]["document"]["lumilang"] == 1
    assert sent["origin"] == f"{design['id']}@1" and set(sent["sidecar"]) == {"bindings", "actions"}
    assert "light.kitchen" in json.dumps(sent["sidecar"]["bindings"])  # entity ids are real
    assert shown["pad"]["documents"] == 1 and shown["pad"]["sidecar"] and "light.kitchen" in shown["pad"]["entity_ids"]
    pad = hass.data[links.ASSISTANTS].grants["link1"].origin
    assert pad == {"id": design["id"], "rev": 1}
    bad = await call(ws, type=f"{T}/preview", design_id="nope")
    assert bad["error"]["code"] == "no_design"


@pytest.mark.parametrize("look", ["standard", "material", "glass"])
async def test_the_pad_is_in_while_which_is_all_the_hubs_checker_reads(ws, hass, cloud, look):
    """A catalogue board announces no `while`, so its compile wrote `states`, which the hub refuses as pad_invalid."""
    tiles = [
        {"entity": "light.kitchen"},
        {"entity": "light.l1", "features": ["brightness"]},
        {"entity": "sensor.canary_9f3a"},
    ]
    design = await hass.data[DESIGNS].async_create(
        {"name": "Looks", "board": "dlc35010r", "spec": {"look": look, "pages": [{"tiles": tiles}]}}
    )
    await ok(
        ws,
        type=f"{T}/create",
        accepted=(await ok(ws, type=f"{T}/preview", design_id=design["id"]))["sha"],
        kind="trial",
        design_id=design["id"],
    )
    sent = asked(cloud, proto.LINK_CREATE)["pad"]
    doc = sent["documents"][0]["document"]
    assert pad_problem(sent) is None and retired_states(doc) == []
    assert any("while" in body for body in doc["classes"].values())  # the pressed look is still there, as `while`


def test_the_rule_names_what_the_hub_refuses():
    assert retired_states(
        {"classes": {"tile": {"states": {}}}, "root": {"style": {"states": {}}, "children": [{"animate": 1}]}}
    ) == [
        "class tile uses states",
        "root style uses states",
        "root/0 uses animate",
    ]


SHOT = [{"board": "480x320", "png": "iVBORw0KGgo="}]


async def add(cloud, link, document, **more):
    return (await cloud.ask(proto.HISTORY_ADD, link_id=link, document=document, renderings=SHOT, **more))["result"]


async def test_bindings_answers_with_the_values_of_the_moment(ws, hass, cloud):
    link = (await make(ws))["link_id"]
    first = await cloud.ask(proto.BINDINGS_LIST, link_id=link)
    shown = await ok(ws, type=f"{T}/preview")
    look = first["result"].pop("theme")  # the home's look rides along: colours, no part of the consent
    assert first["ok"] and first["result"] == shown["catalog"]
    assert look["mode"] == "dark" and set(look) == {"seed", "mode", "colors"}  # no mode given: as a wall panel takes it
    hass.states.async_set(CANARY, "99.9", hass.states.get(CANARY).attributes)
    again = (await cloud.ask(proto.BINDINGS_LIST, link_id=link))["result"]
    assert next(e for e in again["entities"] if e["entity_id"] == CANARY)["state"] == "99.9"
    assert "99.9" not in json.dumps(hass.data[HISTORY].entries)  # a value is read for the answer and kept nowhere
    assert (await cloud.ask(proto.BINDINGS_LIST, link_id="other"))["error"]["code"] == "unknown_link"


async def test_the_link_carries_the_home_look_in_the_mode_it_was_made_in_and_keeps_the_look_drawn(ws, hass, cloud):
    """2026-10-11: an assistant draws in Home Assistant's look as the person sees it; HA keeps the look each render was
    drawn in (checked as a panel takes it) and the size it was drawn at, any size."""
    shown = await ok(ws, type=f"{T}/preview")
    link = (await ok(ws, type=f"{T}/create", accepted=shown["sha"], mode="light"))["link_id"]
    look = (await cloud.ask(proto.BINDINGS_LIST, link_id=link))["result"]["theme"]
    assert look["mode"] == "light" and look["colors"]["bg"] == "#fafafa" and look["colors"]["fg"] == "#212121"
    doc = {"lumilang": 1, "id": "d", "root": {"type": "label", "text": "hi"}}
    await add(cloud, link, doc, theme=look, board="1024x600@170")
    entry = hass.data[HISTORY].entries[-1]
    assert entry["theme"] == look and entry["board"] == "1024x600@170"
    await add(cloud, link, doc, theme={"mode": "light", "colors": {"bg": "red"}})
    assert hass.data[HISTORY].entries[-1]["theme"] is None  # refused as a panel would: not kept
    await add(cloud, link, doc)
    assert hass.data[HISTORY].entries[-1]["theme"] is None
    assert (await call(ws, type=f"{T}/create", accepted=shown["sha"], mode="sepia"))["success"] is False


async def test_a_value_moving_does_not_stale_the_consent(ws, hass):
    shown = await ok(ws, type=f"{T}/preview")
    hass.states.async_set(CANARY, "1.0", hass.states.get(CANARY).attributes)
    assert (await ok(ws, type=f"{T}/create", accepted=shown["sha"]))["link_id"]


async def test_an_entity_coming_or_going_does_not_stale_the_consent(ws, hass):
    """The demo's geo_location events replace each other every minute; a real home's integrations do too."""
    shown = await ok(ws, type=f"{T}/preview")
    hass.states.async_set("sensor.arrived_since", "1", {})
    assert (await ok(ws, type=f"{T}/create", accepted=shown["sha"]))["link_id"]


async def test_the_design_compiling_differently_does_not_stale_the_consent_but_an_edit_does(
    ws, hass, cloud, monkeypatch
):
    """A compiled page moves with the clock in its header and live values; the person consented to the design."""
    spec = {"pages": [{"tiles": [{"entity": "light.kitchen"}]}]}
    design = await hass.data[DESIGNS].async_create({"name": "Hall", "board": "dlc35010r", "spec": spec})
    compile_real, minute = links.async_compile, iter(range(100))

    async def ticking(*args, **kwargs):
        screen = await compile_real(*args, **kwargs)
        return {**screen, "document": {**screen["document"], "_clock": f"08:{next(minute):02d}"}}

    monkeypatch.setattr(links, "async_compile", ticking)
    shown = await ok(ws, type=f"{T}/preview", design_id=design["id"])
    again = await ok(ws, type=f"{T}/preview", design_id=design["id"])
    assert again["sha"] == shown["sha"]
    assert (await ok(ws, type=f"{T}/create", accepted=shown["sha"], kind="trial", design_id=design["id"]))["link_id"]
    cloud.seen.clear()
    await hass.data[DESIGNS].async_update(design["id"], {"name": "Hall 2"}, design["rev"])
    edited = await call(ws, type=f"{T}/create", accepted=shown["sha"], kind="trial", design_id=design["id"])
    assert edited["error"]["code"] == "consent_stale" and not cloud.seen


async def test_history_add_checks_keeps_and_answers_with_findings_and_counts(ws, hass, cloud):
    link = (await make(ws))["link_id"]
    doc = {"lumilang": 1, "id": "d", "root": {"type": "label", "text": "light.ghost lock.front file.png " + CANARY}}
    got = await add(cloud, link, doc, base_version="v0")
    assert set(got) == {"entry_id", "findings", "errors", "warnings"} and (got["errors"], got["warnings"]) == (0, 2)
    assert {(f["id"], f["message"]) for f in got["findings"]} == {
        ("unknown_entity", "light.ghost: no such entity"),
        ("unknown_entity", "lock.front: no such entity"),  # shared with nobody: the same answer as a missing one
    }
    assert all(f["path"] == "/root/text" for f in got["findings"]) and "Kitchen" not in json.dumps(got)
    entry = hass.data[HISTORY].entries[-1]
    assert entry["id"] == got["entry_id"] and entry["document"] == doc and entry["renderings"] == SHOT
    assert entry["base_version"] == "v0" and entry["warnings"] == 2


async def test_a_document_that_does_not_parse_is_an_error_count(ws, cloud):
    link = (await make(ws))["link_id"]
    got = await add(cloud, link, {"lumilang": 2})
    assert (got["errors"], got["findings"][0]["id"]) == (1, "document")
    bad = await cloud.ask(proto.HISTORY_ADD, link_id=link, document={}, renderings="x")
    assert bad["error"]["code"] == "bad_args"


async def test_a_ticked_safety_entity_is_flagged(ws, cloud):
    shown = await ok(ws, type=f"{T}/preview", consent={"safety": ["lock"]})
    made = await ok(ws, type=f"{T}/create", accepted=shown["sha"], consent={"safety": ["lock"]})
    doc = {"lumilang": 1, "id": "d", "root": {"type": "label", "text": "lock.front"}}
    assert [f["id"] for f in (await add(cloud, made["link_id"], doc))["findings"]] == ["safety"]


async def test_action_problems_are_findings(ws, cloud):
    made = await make(ws)
    doc = {"lumilang": 1, "id": "d", "root": {"type": "label", "text": "x"}}
    found = (await add(cloud, made["link_id"], doc, actions={"tap": {"call": "light.nothing"}}))["findings"]
    assert [f["id"] for f in found] == ["action"] and "light.nothing" in found[0]["message"]


async def test_the_history_is_capped_and_starts_with_the_uploaded_design(ws, hass, cloud, monkeypatch):
    design = await hass.data[DESIGNS].async_create(
        {"name": "Kitchen", "board": "dlc35010r", "spec": {"pages": [{"tiles": [{"entity": "light.kitchen"}]}]}}
    )
    shown = await ok(ws, type=f"{T}/preview", design_id=design["id"])
    link = (await ok(ws, type=f"{T}/create", accepted=shown["sha"], kind="trial", design_id=design["id"]))["link_id"]
    first = hass.data[HISTORY].entries[0]
    assert first["renderings"] == [] and first["base_version"] is None and first["document"]["lumilang"] == 1
    monkeypatch.setattr(assist_history, "MAX_ENTRIES", 3)
    for n in range(4):
        await add(cloud, link, {"lumilang": 1, "id": "d", "root": {"type": "label", "text": f"x{n}"}})
    assert len(hass.data[HISTORY].entries) == 3 and first not in hass.data[HISTORY].entries
    assert hass.data[HISTORY].dropped == 2


async def test_revoke_tells_the_cloud_and_closes_the_socket(ws, hass, cloud):
    made = await make(ws)
    hass.data.pop(ACCOUNT)  # a linked account would keep the socket for the studio (test_studio.py)
    await ok(ws, type=f"{T}/revoke", link_id=made["link_id"])
    assert cloud.seen[-1]["op"] == proto.LINK_REVOKE and cloud.alive == []
    assert (await ok(ws, type=f"{T}/status"))["assistants"] == []
    await asyncio.sleep(0.1)
    assert hass.data[links.ASSISTANTS].relay.state == "closed"
    assert (await call(ws, type=f"{T}/revoke", link_id="nope"))["error"]["code"] == "unknown_link"


async def test_four_assistants_at_most(ws, cloud):
    for n in range(links.MAX_ASSISTANTS - 2):  # the hub lets one connection wait at a time, and two trial links live
        await make(ws, kind=proto.KIND_ACCOUNT)
        await cloud.arrive(f"https://a.example/{n}")
    for _ in range(2):
        await make(ws)
    shown = await ok(ws, type=f"{T}/preview")
    assert (await call(ws, type=f"{T}/create", accepted=shown["sha"]))["error"]["code"] == "too_many_links"


async def test_a_dropped_socket_is_redialled_and_a_link_the_cloud_lost_is_forgotten(ws, hass, cloud, monkeypatch):
    monkeypatch.setattr(relay, "BACKOFF", (0.05, 0.1))
    first, second = (await make(ws))["link_id"], (await make(ws))["link_id"]
    cloud.alive = [second]  # the cloud restarted and kept only one
    cloud.connected.clear()
    await cloud.ws.close()
    async with asyncio.timeout(5):
        await cloud.connected.wait()
        await until(lambda: first not in hass.data[links.ASSISTANTS].grants)
    assert list(hass.data[links.ASSISTANTS].grants) == [second] and len(cloud.auth) == 2


async def test_a_bad_frame_closes_the_socket(ws, cloud):
    await make(ws)
    await cloud.ws.send_str("not json")
    await until(lambda: cloud.ws.closed)


async def test_an_unreachable_cloud_is_an_error_not_a_hang(ws, hass, monkeypatch):
    monkeypatch.setattr(relay, "CONNECT_WAIT", 0.3)
    await hass.data[SETTINGS].async_set(**{CONF_CLOUD: "http://127.0.0.1:1"})
    hass.data[ACCOUNT] = FakeAccount("http://127.0.0.1:1")
    shown = await ok(ws, type=f"{T}/preview")
    assert (await call(ws, type=f"{T}/create", accepted=shown["sha"]))["error"]["code"] == "offline"


def test_frames_are_checked():
    assert proto.parse(proto.request("1", "x", {}))["args"] == {}
    for bad in ("[]", '{"id": 1}', '{"id": "1"}', '{"id":"1","op":"x","args":[]}', "x" * (proto.MAX_FRAME + 1)):
        with pytest.raises(proto.ProtocolError):
            proto.parse(bad)
    with pytest.raises(proto.ProtocolError):
        proto.answer("1", {"x": "y" * proto.MAX_FRAME})
    assert relay.socket_url("https://c.example/x/") == "wss://c.example/x/v1/relay/ha"
    assert relay.socket_url("ftp://c") is None and relay.socket_url("") is None


async def test_making_a_link_adds_no_empty_version_for_the_start_the_cloud_already_holds(ws, hass, cloud, monkeypatch):
    """The pad's start (the cloud's blank page, here seq 1) exists as the link is made: no assistant drew it, so no
    reconnect or Catch up turns it into a version with no picture (the audit's empty "Version 32")."""
    monkeypatch.setattr(relay, "BACKOFF", (0.05, 0.1))
    blank = {"lumilang": 1, "id": "d", "root": {"type": "column", "children": []}}
    cloud.versions = [{"seq": 1, "document": blank}]
    link = (await make(ws))["link_id"]
    assert hass.data[HISTORY].entries == []
    cloud.connected.clear()
    await cloud.ws.close()
    await asyncio.wait_for(cloud.connected.wait(), 5)
    assert (await ok(ws, type=f"{T}/catch_up", link_id=link))["added"] == 0
    assert hass.data[HISTORY].entries == [] and (await ok(ws, type=f"{T}/status"))["assistants"][0]["missed"] == 0
    # What the assistant saves after it is a version as before.
    cloud.versions.append({"seq": 2, "document": {**blank, "root": {"type": "label", "text": "mine"}}})
    cloud.connected.clear()
    await cloud.ws.close()
    await asyncio.wait_for(cloud.connected.wait(), 5)
    await until(lambda: len(hass.data[HISTORY].entries) == 1)
    assert hass.data[HISTORY].entries[0]["document"]["root"]["text"] == "mine"


async def test_a_reconnect_finds_the_versions_pushes_missed_and_catches_up_unasked(ws, hass, cloud, monkeypatch):
    monkeypatch.setattr(relay, "BACKOFF", (0.05, 0.1))
    link = (await make(ws))["link_id"]
    doc = lambda text: {"lumilang": 1, "id": "d", "root": {"type": "label", "text": text}}  # noqa: E731
    sha = lambda d: hashlib.sha256(json.dumps(d).encode()).hexdigest()  # noqa: E731
    seen = doc("seen")
    await cloud.ask(
        proto.HISTORY_ADD, link_id=link, document=seen, png=["AAAA"], board="480x320", version_sha256=sha(seen)
    )
    # versions 2 and 3 were pushed while HA was offline and dropped; 1 was pushed
    cloud.versions = [
        {"seq": 1, "document": seen},
        {"seq": 2, "document": doc("two" * 40)},
        {"seq": 3, "document": doc("light.ghost")},
    ]
    cloud.connected.clear()
    await cloud.ws.close()
    await asyncio.wait_for(cloud.connected.wait(), 5)
    await until(lambda: len(hass.data[HISTORY].entries) == 3)  # pulled as the socket came up, nobody clicked
    status = (await ok(ws, type=f"{T}/status"))["assistants"][0]
    assert (status["missed"], status["pad_gone"]) == (0, False)
    caught = hass.data[HISTORY].entries[1:]
    assert [e["caught_up"] for e in caught] == [True, True] and [e["renderings"] for e in caught] == [[], []]
    assert caught[1]["warnings"] == 1 and caught[0]["document"]["root"]["text"].startswith("twotwo")
    assert (await ok(ws, type=f"{T}/status"))["assistants"][0]["missed"] == 0
    assert (await ok(ws, type=f"{T}/catch_up", link_id=link))["added"] == 0  # nothing twice


async def test_a_return_to_an_earlier_state_is_a_version_of_its_own(ws, hass, cloud, monkeypatch):
    """The cloud lists the same files again as the newest version. Made while Home Assistant was away, the return is
    caught up; pushed while it listens, it is filed as it comes. Neither is filed twice."""
    monkeypatch.setattr(relay, "BACKOFF", (0.05, 0.1))
    link = (await make(ws))["link_id"]
    doc = lambda text: {"lumilang": 1, "id": "d", "root": {"type": "label", "text": text}}  # noqa: E731
    history = hass.data[HISTORY]
    shown = lambda: [e["document"]["root"]["text"] for e in history.entries]  # noqa: E731

    def saved(*texts: str) -> None:
        cloud.versions = [
            {"seq": n, "document": doc(t), "at": f"2999-01-01T00:00:{n:02}Z"} for n, t in enumerate(texts, 1)
        ]

    async def pushed(text: str, board: str = "480x320") -> None:
        sha = hashlib.sha256(json.dumps(doc(text)).encode()).hexdigest()
        args = {"document": doc(text), "png": ["AAAA"], "board": board, "version_sha256": sha}
        await cloud.ask(proto.HISTORY_ADD, link_id=link, **args)

    async def back(count: int) -> None:
        asked = lambda: sum(f["op"] == proto.PAD_VERSIONS for f in cloud.seen)  # noqa: E731
        before = asked()
        cloud.connected.clear()
        await cloud.ws.close()
        await asyncio.wait_for(cloud.connected.wait(), 5)
        await until(lambda: asked() > before and len(history.entries) >= count)
        await until(lambda: not hass.data[links.ASSISTANTS]._syncing.locked())

    await pushed("one")
    await pushed("one", "800x480")  # the same version on a second board: an entry, no version
    await pushed("two")
    saved("one", "two", "one")
    await back(4)
    assert shown() == ["one", "one", "two", "one"] and history.entries[-1]["caught_up"]
    await back(4)
    assert (await ok(ws, type=f"{T}/catch_up", link_id=link))["added"] == 0 and len(shown()) == 4
    saved("one", "two", "one", "two", "one", "two")
    await back(7)
    assert shown()[4:] == ["two", "one", "two"]
    await pushed("one")
    saved("one", "two", "one", "two", "one", "two", "one")
    await back(8)
    assert shown()[7:] == ["one"] and history.entries[-1]["renderings"] and not history.entries[-1]["caught_up"]
    await history.async_delete(history.entries[-1]["id"])
    await back(7)
    assert len(shown()) == 7, "a deleted return stays deleted"

    # deleted before the next reconnect: it stays deleted too
    await pushed("two")
    await pushed("one")
    saved("one", "two", "one", "two", "one", "two", "one", "two", "one")
    await history.async_delete(history.entries[-1]["id"])
    await back(8)
    assert shown()[7:] == ["two"]

    # a return whose files could not be fetched is asked for again, and what came after it is not filed twice
    pull = links.Assistants._pull_document

    async def torn(self, link_id, pad_id, seq):
        return None if seq == 10 else await pull(self, link_id, pad_id, seq)

    monkeypatch.setattr(links.Assistants, "_pull_document", torn)
    saved("one", "two", "one", "two", "one", "two", "one", "two", "one", "two", "one", "three")
    await back(10)
    assert shown()[8:] == ["one", "three"]
    monkeypatch.setattr(links.Assistants, "_pull_document", pull)
    await back(11)
    assert shown()[8:] == ["two", "one", "three"]
    await back(11)
    assert len(shown()) == 11

    # kept by a release that did not count returns: the old ones are not listed, a new one is
    for grant in hass.data[links.ASSISTANTS].grants.values():
        grant.seen = None
    history._trail = [m for m in history._trail if m[0] in {e["id"] for e in history.entries}]
    gone = history.entries[-2]["id"]
    history._trail = [m for m in history._trail if m[0] != gone]
    await history.async_delete(gone)
    await back(10)
    assert shown()[8:] == ["two", "three"]
    saved("one", "two", "one", "two", "one", "two", "one", "two", "one", "two", "one", "three", "one")
    await back(11)
    assert shown()[8:] == ["two", "three", "one"]

    # both deleted, with a lost version between them: only the lost one is caught up
    for _ in range(2):
        await pushed("four")
        await history.async_delete(history.entries[-1]["id"])
    order = ["one", "two"] * 5 + ["one", "three", "one", "four", "five", "four"]
    saved(*order)
    await back(12)
    assert shown()[8:] == ["two", "three", "one", "five"]


async def test_a_link_outlives_a_restart_and_what_came_while_it_was_down_is_caught_up(
    ws, hass, cloud, hass_storage, monkeypatch
):
    """Home Assistant restarted while the assistant worked: the link is still answered after it, and the versions
    saved meanwhile are pulled as it starts, in the order they were made. The cloud cannot be asked at first (on a
    real start the cloud address is not set up yet): it is asked again until it answers."""
    monkeypatch.setattr(links, "RESTORE_RETRY", (0.05, 0.1))
    monkeypatch.setattr(relay, "BACKOFF", (0.05, 0.1))
    link = (await make(ws, consent={"names": True}))["link_id"]
    await hass.async_block_till_done()
    kept = hass_storage[f"{DOMAIN}.links"]["data"]["links"]
    assert [k["id"] for k in kept] == [link] and kept[0]["consent"]["names"] is True
    old = hass.data[links.ASSISTANTS]
    await old.relay.async_close()
    for cancel in old.grants[link].timers:
        cancel()
    doc = lambda text: {"lumilang": 1, "id": "d", "root": {"type": "label", "text": text}}  # noqa: E731
    cloud.versions = [{"seq": 1, "document": doc("while down")}]
    cloud.connected.clear()
    await hass.data[SETTINGS].async_set(**{CONF_CLOUD: "https://127.0.0.1:1"})  # not reachable yet
    fresh = hass.data[links.ASSISTANTS] = links.Assistants(hass)  # what async_setup makes on the next start
    await fresh.async_load()
    assert list(fresh.grants) == [link] and fresh.grants[link].consent["names"] is True
    await asyncio.sleep(0.2)
    assert not cloud.connected.is_set()
    await hass.data[SETTINGS].async_set(**{CONF_CLOUD: cloud.url})
    await asyncio.wait_for(cloud.connected.wait(), 5)
    await until(lambda: any(e["caught_up"] for e in hass.data[HISTORY].entries))
    assert hass.data[HISTORY].entries[-1]["document"] == doc("while down")
    got = await add(cloud, link, doc("after"))
    assert got["errors"] == 0 and hass.data[HISTORY].entries[-1]["document"] == doc("after")
    await ok(ws, type=f"{T}/revoke", link_id=link)
    await hass.async_block_till_done()
    assert hass_storage[f"{DOMAIN}.links"]["data"]["links"] == []


async def test_a_pad_gone_while_away_keeps_the_history_and_says_so(ws, hass, cloud, monkeypatch):
    monkeypatch.setattr(relay, "BACKOFF", (0.05, 0.1))
    link = (await make(ws))["link_id"]
    doc = {"lumilang": 1, "id": "d", "root": {"type": "label", "text": "x"}}
    await cloud.ask(proto.HISTORY_ADD, link_id=link, document=doc, renderings=SHOT)
    cloud.pad_gone = True
    cloud.connected.clear()
    await cloud.ws.close()
    await asyncio.wait_for(cloud.connected.wait(), 5)
    await until(lambda: hass.data[links.ASSISTANTS].grants[link].pad_gone)
    assert len(hass.data[HISTORY].entries) == 1


INSTALLATION = re.compile(r"Installation [A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}")


async def test_without_an_account_the_socket_signs_in_as_the_installation_kept_in_storage(
    ws, hass, cloud, hass_storage
):
    """INTERIM (SRV-24): no account linked, the link is still made; the installation's id and secret are made once."""
    del hass.data[ACCOUNT]
    made = await make(ws)
    assert made["link_id"] == "link1" and made["url"].endswith(proto.TRIAL_PATH + SECRET)
    first = cloud.auth[-1]
    assert INSTALLATION.fullmatch(first)
    kept = hass_storage[relay.INSTALLATION_STORE]["data"]
    assert first == f"Installation {kept['id']}.{kept['secret']}"
    await hass.data[links.ASSISTANTS].relay.async_close()
    await make(ws)
    assert cloud.auth[-1] == first  # the same identity on every socket
    await ok(ws, type=f"{T}/revoke", link_id=made["link_id"])
    hass.data[ACCOUNT] = FakeAccount(cloud.url)
    await hass.data[links.ASSISTANTS].relay.async_close()
    await make(ws)
    assert cloud.auth[-1] == "Bearer tok"  # with an account, the account's bearer as before


async def test_the_address_points_at_the_lumilang_mcp_server_when_one_is_set(ws, hass):
    from custom_components.lumilang.const import CONF_LUMILANG_MCP

    assert (await make(ws))["url"].startswith(hass.data[SETTINGS].data[CONF_CLOUD] + proto.TRIAL_PATH)
    await hass.data[SETTINGS].async_set(**{CONF_LUMILANG_MCP: "https://mcp.example.test/mcp"})
    assert (await make(ws))["url"] == f"https://mcp.example.test{proto.TRIAL_PATH}{SECRET}"
    assert links.mcp_address(hass) == "https://mcp.example.test/mcp"


def test_the_mcp_host_and_the_addresses_on_it():
    assert proto.mcp_host(None, "https://hub") == "https://hub"
    assert proto.mcp_host("", "https://hub") == "https://hub"
    assert proto.mcp_host("https://m.test/mcp/", "https://hub") == "https://m.test"
    assert proto.mcp_host("https://m.test/mcp/anonymous", "https://hub") == "https://m.test"
    assert proto.mcp_host("https://m.test/x", "https://hub") == "https://m.test/x"
    assert proto.mcp_address("https://m.test/") == "https://m.test/mcp"
    assert proto.trial_url("https://m.test", "s3cret") == "https://m.test/mcp/l/s3cret"


async def test_the_installation_identity_is_never_logged(ws, hass, cloud, caplog):
    del hass.data[ACCOUNT]
    await make(ws)
    secret = cloud.auth[-1].split(" ", 1)[1]
    # the test harness's own mock storage logs what it writes; Home Assistant's real Store does not
    text = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("pytest_homeassistant"))
    assert secret.split(".")[0] not in text and secret.split(".")[1] not in text


async def test_hello_names_the_installation_without_its_id_and_the_hub_says_a_link_was_used(ws, hass, cloud):
    link = (await make(ws))["link_id"]
    hello = cloud.hellos[0]
    assert hello["t"] == "hello" and len(hello["instance"]) == 32 and hello["v"] == 1
    await cloud.ws.send_str(json.dumps({"t": "evt", "name": "link.used", "args": {"link_id": link, "first": True}}))
    await cloud.ws.send_str(json.dumps({"t": "evt", "name": "link.used", "args": {"link_id": link, "first": False}}))
    await until(lambda: hass.data[links.ASSISTANTS].grants[link].others)
    state = hass.data[links.ASSISTANTS].grants[link]
    assert state.first_seen and state.others == 1
    unnamed = await cloud.ask(proto.BINDINGS_LIST)  # the hub always names it: a question from nobody is not answered
    assert unnamed["error"]["code"] == "unknown_link"


async def test_every_page_goes_up_as_a_document_of_its_own(ws, hass, cloud):
    tiles = [{"entity": f"light.l{n}"} for n in range(40)]
    design = await hass.data[DESIGNS].async_create(
        {
            "name": "Many",
            "board": "dlc35010r",
            "spec": {"pages": [{"tiles": tiles[k : k + 20]} for k in range(0, 40, 20)]},
        }
    )
    shown = await ok(ws, type=f"{T}/preview", design_id=design["id"])
    await ok(ws, type=f"{T}/create", accepted=shown["sha"], kind="trial", design_id=design["id"])
    sent = asked(cloud, proto.LINK_CREATE)["pad"]
    assert pad_problem(sent) is None
    assert shown["pad"]["documents"] == len(sent["documents"]) > 1
    assert [d["slug"] for d in sent["documents"]] == [f"page-{n}" for n in range(1, len(sent["documents"]) + 1)]
    ids = json.dumps(sent["sidecar"]["bindings"])
    assert all(f"light.l{n}" in ids for n in range(40))


def test_a_pad_the_hub_would_refuse_is_caught_by_the_fake():
    good = {"documents": [{"slug": "a-1", "document": {}}], "origin": "x@1"}
    assert pad_problem(good) is None
    for bad in (
        {"document": {}, "origin": {"id": "x", "rev": 1}},  # the old shape
        {**good, "origin": {"id": "x", "rev": 1}},
        {**good, "origin": "x" * 201},
        {**good, "documents": []},
        {**good, "documents": [{"slug": "A", "document": {}}]},
        {**good, "sidecar": []},
    ):
        assert pad_problem(bad) is not None


def test_the_specs_example_frames_are_ours_to_read():
    """With RELAY_PROTOCOL_EXAMPLES (a folder of the hub's example frames, one JSON frame per file): each `link.create`
    pad passes the hub's rule and each frame parses; without it there is nothing to load."""
    folder = os.environ.get("RELAY_PROTOCOL_EXAMPLES")
    if not folder or not Path(folder).is_dir():
        pytest.skip("no example frames from the hub's spec")
    frames = [json.loads(p.read_text()) for p in sorted(Path(folder).glob("*.json"))]
    assert frames
    for frame in frames:
        proto.parse(json.dumps(frame))
        if frame.get("op") == proto.LINK_CREATE and "pad" in frame.get("args", {}):
            assert pad_problem(frame["args"]["pad"]) is None


# --- the assistant identity and the transport rule (#247) -------------------------------------------------------------


async def test_reset_identity_revokes_every_link_tells_the_hub_and_signs_in_anew(ws, hass, cloud, hass_storage):
    del hass.data[ACCOUNT]
    first = [(await make(ws))["link_id"], (await make(ws))["link_id"]]
    old = cloud.auth[-1]
    status = await ok(ws, type=f"{T}/status")
    assert status["identity"]["kind"] == "installation" and status["identity"]["used"] is True
    assert status["identity"]["renewed"] is None and "id" not in status["identity"]  # never the id or the secret
    done = await ok(ws, type=f"{T}/reset_identity")
    assert done == {"revoked": 2, "unreached": 0, "hub": "retired"}
    asked = [f["op"] for f in cloud.seen]
    assert asked[-3:] == [proto.LINK_REVOKE, proto.LINK_REVOKE, proto.INSTALLATION_RETIRE]
    assert {f["args"].get("link_id") for f in cloud.seen[-3:-1]} == set(first)
    status = await ok(ws, type=f"{T}/status")
    assert status["assistants"] == [] and status["identity"]["renewed"]["why"] == "reset"
    assert status["identity"]["used"] is False
    await make(ws)
    assert INSTALLATION.fullmatch(cloud.auth[-1]) and cloud.auth[-1] != old  # a new id and a new secret
    assert old.split(".")[0] != cloud.auth[-1].split(".")[0]
    kept = hass_storage[relay.INSTALLATION_STORE]["data"]
    assert cloud.auth[-1] == f"Installation {kept['id']}.{kept['secret']}"


async def test_reset_identity_says_when_the_hub_has_no_retire_yet_or_an_account_is_linked(ws, hass, cloud):
    del hass.data[ACCOUNT]
    await make(ws)
    cloud.unknown_ops.add(proto.INSTALLATION_RETIRE)
    assert (await ok(ws, type=f"{T}/reset_identity"))["hub"] == "unsupported"
    assert (await ok(ws, type=f"{T}/reset_identity"))["hub"] == "unused"  # the hub never saw the new one
    hass.data[ACCOUNT] = FakeAccount(cloud.url)
    await make(ws)
    assert await ok(ws, type=f"{T}/reset_identity") == {"revoked": 1, "unreached": 0, "hub": "account"}


async def test_reset_identity_is_for_admins(ws, hass, hass_ws_client, hass_read_only_access_token):
    guest = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await call(guest, type=f"{T}/reset_identity"))["error"]["code"] == "unauthorized"


def _restored_elsewhere(hass) -> None:
    """A backup restored on another machine: `.storage` as it was, but not `.cache/`, which no backup holds."""
    Path(hass.config.path(*relay.SEAT)).unlink()
    hass.data.pop(relay.INSTALLATION)


async def test_a_backup_restored_elsewhere_renews_the_identity_and_takes_no_links(ws, hass, cloud, hass_storage):
    del hass.data[ACCOUNT]
    made = await make(ws)
    old = cloud.auth[-1]
    await hass.data[links.ASSISTANTS].relay.async_close()
    _restored_elsewhere(hass)
    copy = links.Assistants(hass)
    await copy.async_load()
    await hass.async_block_till_done()
    assert copy.grants == {}  # the other home's link: not used here, and not revoked from here either
    assert all(f["op"] != proto.LINK_REVOKE for f in cloud.seen)
    assert hass_storage[f"{DOMAIN}.links"]["data"]["links"] == []
    assert copy.status()["identity"]["renewed"]["why"] == "restored"
    kept = hass_storage[relay.INSTALLATION_STORE]["data"]
    assert f"Installation {kept['id']}.{kept['secret']}" != old
    assert made["link_id"] in hass.data[links.ASSISTANTS].grants  # (the original's own object, untouched)


async def test_the_same_machine_after_a_restart_keeps_its_identity_and_an_old_one_is_bound_unchanged(
    ws, hass, cloud, hass_storage
):
    del hass.data[ACCOUNT]
    await make(ws)
    kept = dict(hass_storage[relay.INSTALLATION_STORE]["data"])
    hass.data.pop(relay.INSTALLATION)
    assert await relay.installation(hass).async_load() is None  # a restart: seat and instance id as before
    assert relay.installation(hass).data["id"] == kept["id"]
    legacy = {"id": "a" * 22, "secret": "b" * 43}  # one made before the binding existed
    hass_storage[relay.INSTALLATION_STORE] = {"version": 1, "key": relay.INSTALLATION_STORE, "data": legacy}
    hass.data.pop(relay.INSTALLATION)
    assert await relay.installation(hass).async_load() is None
    assert await relay.installation_credential(hass) == f"Installation {'a' * 22}.{'b' * 43}"
    assert relay.installation(hass).data["bound"]


async def test_a_home_that_never_linked_makes_no_identity(hass, hass_storage):
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    assert relay.INSTALLATION_STORE not in hass_storage
    assert not await hass.async_add_executor_job(Path(hass.config.path(*relay.SEAT)).exists)


@pytest.mark.parametrize(
    ("address", "problem"),
    [
        ("https://cloud.example.com", None),
        ("http://127.0.0.1:8080", None),
        ("http://localhost", None),
        ("http://[::1]:80", None),
        ("http://192.168.1.20", None),
        ("http://10.0.0.5", None),
        ("http://169.254.1.1", None),
        ("http://fleet-api.example.svc.cluster.local", None),
        ("http://hub", None),
        ("http://hub.home.arpa", None),
        ("http://hub.example.ts.net", None),
        ("http://100.101.102.103:8080", None),
        ("http://[fd7a:115c:a1e0::1]", None),
        ("http://cloud.ts.net.example.com", "insecure"),
        ("http://cloud.example.com", "insecure"),
        ("http://8.8.8.8", "insecure"),
        ("http://[2001:4860::8888]", "insecure"),
        ("http://localhost.example.com", "insecure"),
        ("ftp://cloud.example.com", "off"),
        ("", "off"),
        (None, "off"),
    ],
)
def test_plain_http_goes_only_to_this_machine_or_the_home_network(address, problem):
    assert relay.address_problem(address) == problem
    assert (relay.socket_url(address) is None) == (problem is not None)


async def test_a_cleartext_cloud_on_the_internet_is_refused_with_a_reason(ws, hass, cloud):
    shown = await ok(ws, type=f"{T}/preview")
    await hass.data[SETTINGS].async_set(**{CONF_CLOUD: "http://cloud.example.com"})
    reply = await call(ws, type=f"{T}/create", accepted=shown["sha"])
    assert reply["error"]["code"] == "insecure" and reply["error"]["translation_key"] == "link_insecure"
    assert "https" in reply["error"]["message"]
    assert (await ok(ws, type=f"{T}/status"))["insecure"] is True
    assert cloud.auth == []  # nothing was dialled
    from custom_components.lumilang.claim import ClaimError, claim_token

    with pytest.raises(ClaimError) as err:
        claim_token("http://cloud.example.com/claim/" + "a" * 43, "http://cloud.example.com")
    assert err.value.code == "insecure"


async def test_the_settings_refuse_a_cleartext_cloud_and_reset_the_identity(
    ws, panel_ws, hass, cloud, mqtt_mock, panel_entry
):
    refused = await panel_ws("settings/set", cloud_url="http://cloud.example.com")
    assert refused["error"]["code"] == "cloud_insecure"
    assert hass.data[SETTINGS].data[CONF_CLOUD] == cloud.url  # unchanged
    assert (await panel_ws("settings/set", cloud_url="https://c.example"))["success"]
    assert hass.data[SETTINGS].data[CONF_CLOUD] == "https://c.example"
    await hass.data[SETTINGS].async_set(**{CONF_CLOUD: cloud.url})

    del hass.data[ACCOUNT]
    await make(ws)
    assert (await panel_ws("settings/get"))["result"]["assistant_links"] == 1
    assert (await panel_ws("settings/reset_identity"))["result"] == {"ended": 1}
    assert hass.data[links.ASSISTANTS].grants == {} and cloud.seen[-1]["op"] == proto.INSTALLATION_RETIRE


async def test_diagnostics_redact_every_secret(ws, hass, cloud, mqtt_mock, entry, hass_storage):
    """Broker credentials, the installation's id and secret, a link's secret, tokens: none in a panel's diagnostics."""
    from custom_components.lumilang import diagnostics

    canaries = {"broker-user-c4n4ry", "broker-pass-c4n4ry", "tok-c4n4ry"}
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            "broker": {
                "host": "mqtt.local",
                "username": "broker-user-c4n4ry",
                "password": "broker-pass-c4n4ry",
                "port": 1883,
                "tls": False,
            },
        },
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    del hass.data[ACCOUNT]
    made = await make(ws)
    kept = hass_storage[relay.INSTALLATION_STORE]["data"]
    canaries |= {kept["id"], kept["secret"], SECRET, made["url"]}  # a link id is no secret: its URL is
    entry.runtime_data._state["cam"] = "https://ha.local/api/lumilang/camera/tok-c4n4ry"  # a camera link
    diag = await diagnostics.async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(diag, default=str)
    assert not [c for c in canaries if c in text], diag
    assert diag["entry"]["broker"]["password"] == "**REDACTED**" and diag["entry"]["broker"]["host"] == "mqtt.local"
    assert diag["assistant"]["state"] == "online" and len(diag["assistant"]["assistants"]) == 1
    assert diag["assistant"]["identity"]["kind"] == "installation"


def test_scrub_redacts_by_key_at_any_depth_and_by_shape():
    from custom_components.lumilang.diagnostics import scrub

    got = scrub(
        {
            "a": [{"Password": "p", "deep": {"refresh_token": "r", "client_secret": "c"}}],
            "header": "Installation abcdefghij.klmnopqrstuv",
            "auth": "Bearer eyJhbGciOi.xyz",
            "mcp": f"https://hub.example{proto.MCP_PATH}s3cret",
            "img": "http://ha.local:8123/api/lumilang/camera/t0k",
            "fine": "Installation guide",
            "n": 3,
        }
    )
    assert got == {
        "a": [{"Password": "**REDACTED**", "deep": {"refresh_token": "**REDACTED**", "client_secret": "**REDACTED**"}}],
        "header": "**REDACTED**",
        "auth": "**REDACTED**",
        "mcp": "**REDACTED**",
        "img": "**REDACTED**",
        "fine": "Installation guide",
        "n": 3,
    }
