"""A fake store over a real socket (PLAN §5.2): the routes of PLAN §3.2 answered from lumilang-fleet-api's own example
bodies (tests/fixtures/store_v1, copied from its store/contract/examples), with ratings, uses, items and submissions
kept in memory under §3.3's rules, and every request's method, path, Authorization and body recorded."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
import uuid

import aiohttp
from aiohttp import web
import pytest

EXAMPLES = Path(__file__).parent / "fixtures" / "store_v1"
TOKEN = "access-token-from-the-device-grant"


def example(name: str) -> dict[str, Any]:
    return json.loads((EXAMPLES / f"{name}.json").read_text())


ITEM = "0b6f2a4e-6d0a-4c4e-9f43-2b1d7f0c9a11"
VERSION = "5c1e8b9d-2f4a-4e6b-8a7c-3d9e0f1a2b33"
OLD_VERSION = "4a0d7c8b-1e3f-4d5a-9b6c-2c8d9e0f1a22"
DOCUMENT = {
    "lumilang": 1,
    "id": "weather",
    "root": {
        "type": "col",
        "id": "s",
        "children": [
            {"type": "label", "id": "t", "text": "{outdoor_temp}"},
            {"type": "label", "id": "w", "text": "{weather}"},
        ],
    },
}
SAMPLE = {"outdoor_temp": 12.5, "weather": "sunny"}
SHARED_ITEM = "7d1e2f3a-4b5c-4d6e-8f70-8192a3b4c5d6"
SHARED_VERSION = "8e2f3a4b-5c6d-4e7f-9a81-92a3b4c5d6e7"
SHARE_TOKEN = "Q2xhdWRlU2hhcmVUb2tlbjAx"


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class FakeStore:
    def __init__(self) -> None:
        self.sharing = 400  # shared designs have their pages; 404 while they are closed
        self.requests: list[dict[str, Any]] = []
        self.blobs: dict[str, bytes] = {}
        self.list = copy.deepcopy(example("R1-items-list")["response"])
        self.item = copy.deepcopy(example("R2-item")["response"])
        self.ratings = copy.deepcopy(example("R6-ratings")["response"])
        self.mine: dict[str, dict[str, Any]] = {}  # item -> my rating
        self.used: set[tuple[str, str]] = set()  # (item, kind)
        self.own: set[str] = set()  # items this account owns
        self.items: dict[str, dict[str, Any]] = {}  # published here: id -> {versions: [...]}
        self.submissions: list[dict[str, Any]] = []
        self.gate_fails = False
        self.gate_lines: list[dict[str, Any]] | None = None  # None: the hub's own refusal (W8-gate-failed)
        self.has_ratings = True
        self.bindings: Any = example("bindings")
        self.versions: dict[str, dict[str, Any]] = {}
        self.add_version(VERSION, ITEM, DOCUMENT, SAMPLE, self.bindings, seq=3)
        self.add_version(OLD_VERSION, ITEM, DOCUMENT, SAMPLE, None, seq=2)
        # An unlisted item: no public route serves it, only its link (R5) and the link's blobs.
        self.add_version(SHARED_VERSION, SHARED_ITEM, DOCUMENT, SAMPLE, self.bindings, seq=1)
        self.shared = {SHARE_TOKEN: SHARED_VERSION}
        self.me_items = copy.deepcopy(example("W11-me-items")["response"])
        self.stopped = False  # the author ended the sharing: every link of it answers 410
        self.old = False  # a server from before HA-281: it knows neither `handoff` nor `works_with`
        self.picks: dict[str, Any] | None = None  # None: a server from before picks, which answers 404
        self.counts = True  # False: a server from before showings, which answers 404
        self.showings: list[list[dict[str, str]]] = []  # each report, as it came
        self.photos: dict[str, list[dict[str, Any]]] = {}  # item -> its photos, in order

    def add_version(self, vid: str, item: str, doc: Any, state: Any, bindings: Any, seq: int) -> None:
        files = []
        raw = json.dumps(doc).encode()
        self.blobs[_sha(raw)] = raw
        files.append({"path": "main.lumi.json", "role": "document", "sha256": _sha(raw), "size": len(raw)})
        for path, role, body in (("state/sample.json", "state", state), ("bindings.json", "bindings", bindings)):
            if body is not None:
                b = json.dumps(body).encode()
                self.blobs[_sha(b)] = b
                files.append({"path": path, "role": role, "sha256": _sha(b), "size": len(b)})
        r3 = copy.deepcopy(example("R3-version")["response"])
        r3.update(id=vid, seq=seq, item={**r3["item"], "id": item}, files=files)
        r3["blob"] = {"sha256": _sha(raw), "size": len(raw), "media_type": "application/json"}
        self.versions[vid] = r3

    def _authed(self, request: web.Request) -> bool:
        return request.headers.get("Authorization") == f"Bearer {TOKEN}"

    @staticmethod
    def _err(status: int, code: str, **params: Any) -> web.Response:
        return web.json_response(
            {"error": "x", "error_description": code, "code": code, "params": params}, status=status
        )

    async def handle(self, request: web.Request) -> web.StreamResponse:
        body: Any = await request.read() if request.can_read_body else None
        if body is not None and request.content_type == "application/json":
            body = json.loads(body)
        self.requests.append(
            {
                "method": request.method,
                "path": request.path,
                "query": dict(request.query),
                "auth": request.headers.get("Authorization"),
                "body": body,
            }
        )
        p, m = request.path, request.method
        parts = p.strip("/").split("/")
        if m == "GET" and p == "/store/share/wait":  # asked without its number
            return web.Response(status=self.sharing)
        if m == "GET" and p == "/v1/items":
            return web.json_response(self.list)
        if m == "GET" and p == "/v1/items/picks":
            return web.json_response(self.picks) if self.picks is not None else self._err(404, "store-not-found")
        if m == "GET" and p.startswith("/v1/blobs/"):
            raw = self.blobs.get(parts[-1])
            return web.Response(body=raw) if raw is not None else self._err(404, "store-not-found")
        if m == "GET" and p.startswith("/v1/versions/"):
            v = self.versions.get(parts[2])
            if v is None or v["item"]["id"] == SHARED_ITEM:
                return self._err(404, "store-not-found")
            return web.json_response(v)
        if m == "GET" and len(parts) in (3, 5) and parts[1] == "s":
            if self.stopped:
                return self._err(410, "store-link-stopped")
            vid = self.shared.get(parts[2])
            if vid is None:
                return self._err(404, "store-not-found")
            v = self.versions[vid]
            if len(parts) == 5:
                ok = parts[3] == "blobs" and any(f["sha256"] == parts[4] for f in v["files"])
                return web.Response(body=self.blobs[parts[4]]) if ok else self._err(404, "store-not-found")
            r5 = copy.deepcopy(example("R5-share")["response"])
            r5["id"], r5["title"] = SHARED_ITEM, "Shared weather"
            files = [{**f, "url": f"/v1/s/{parts[2]}/blobs/{f['sha256']}"} for f in v["files"]]
            r5["latest"] = {**r5["latest"], "id": vid, "seq": v["seq"], "label": f"0.{v['seq']}.0", "files": files}
            r5["versions"] = [{**r5["versions"][0], "id": vid, "seq": v["seq"]}]  # as the server: listed with licence
            return web.json_response(r5)
        if m == "GET" and len(parts) == 3 and parts[1] == "items":
            return web.json_response(self.item) if parts[2] == ITEM else self._err(404, "store-not-found")
        if m == "GET" and len(parts) == 4 and parts[3] == "ratings":
            return web.json_response(self.ratings) if self.has_ratings else self._err(404, "store-not-found")
        # --- signed in ---
        if not self._authed(request):
            return self._err(401, "access-token-invalid")
        if m == "PUT" and p == "/v1/me/showings":
            if not self.counts:
                return self._err(404, "store-not-found")
            self.showings.append(body["showing"])
            return web.Response(status=204)
        if len(parts) == 4 and parts[3] == "rating":
            item = parts[2]
            if item in self.own:
                return self._err(403, "store-rating-own-item")
            if m == "DELETE":
                self.mine.pop(item, None)
                return web.Response(status=204)
            if not any(i == item for i, _ in self.used):
                return self._err(403, "store-rating-needs-use")
            row = {
                "id": str(uuid.uuid4()),
                "item_id": item,
                "stars": body["stars"],
                "comment": body.get("comment", ""),
                "version_id": body.get("version_id"),
                "created_at": "2026-10-13T09:30:00.000Z",
                "updated_at": "2026-10-13T09:30:00.000Z",
            }
            self.mine[item] = row
            return web.json_response(row)
        if m == "GET" and p == "/v1/me/ratings":
            item = request.query.get("item_id")
            return web.json_response({"ratings": [r for i, r in self.mine.items() if i == item]})
        if m == "POST" and len(parts) == 4 and parts[3] == "uses":
            first = (parts[2], body["kind"]) not in self.used
            self.used.add((parts[2], body["kind"]))
            return web.json_response({"counted": first})
        if m == "GET" and p == "/v1/me/items":
            return web.json_response(self.me_items)
        if m == "PATCH" and len(parts) == 3 and parts[1] == "items":
            for it in self.me_items["items"]:
                if it["id"] == parts[2]:
                    if "visibility" in body:
                        it.update(visibility=body["visibility"], share_url=None, share_path=None)
                    it.update({k: v for k, v in body.items() if k != "visibility"})
                    return web.json_response({"item": it})
            if parts[2] in self.items:
                self.items[parts[2]]["body"].update(body)
                return web.json_response({"item": {"id": parts[2]}})
            return self._err(404, "store-not-found")
        if m == "GET" and p == "/v1/me/submissions":
            return web.json_response({"submissions": self.submissions})
        if m == "GET" and len(parts) == 4 and parts[1:3] == ["me", "items"]:
            if parts[3] not in self.items:
                return self._err(404, "store-not-found")
            row = self.items[parts[3]]["body"]
            versions = [{"seq": 1, "license": row["license"]}]
            return web.json_response({**row, "id": parts[3], "share_url": None, "versions": versions})
        if m == "DELETE" and len(parts) == 5 and parts[3] == "photos":
            self.photos[parts[2]] = [x for x in self.photos.get(parts[2], []) if x["id"] != parts[4]]
            return web.Response(status=204)
        if m == "GET" and len(parts) == 5 and parts[1:3] == ["me", "items"] and parts[4] == "photos":
            return web.json_response({"photos": self.photos.get(parts[3], [])})
        if len(parts) == 4 and parts[3] == "photos":
            held = self.photos.setdefault(parts[2], [])
            if m == "PUT":
                held[:] = body["photos"]
                return web.json_response({"photos": held})
            held.append({"id": str(uuid.uuid4()), "alt": ""})
            return web.json_response(held[-1], status=201)
        if m == "POST" and self.old and isinstance(body, dict) and (new := {"handoff", "works_with"} & set(body)):
            detail = f"{min(new)}: Unrecognized key"
            return self._err(400, "store-request-invalid", detail=detail)
        if m == "POST" and p == "/v1/items":
            item_id = str(uuid.uuid4())
            self.items[item_id] = {"body": body, "versions": []}
            self.own.add(item_id)
            return web.json_response(self._version(item_id, body), status=201)
        if m == "POST" and len(parts) == 4 and parts[3] == "versions":
            if parts[2] not in self.items:
                return self._err(404, "store-not-found")
            return web.json_response(self._version(parts[2], body), status=201)
        if m == "POST" and len(parts) == 4 and parts[3] == "submissions":
            if self.gate_fails:
                lines = (
                    self.gate_lines if self.gate_lines is not None else example("W8-gate-failed")["checklist"]["lines"]
                )
                failed = "original" if not lines else ", ".join(x["id"] for x in lines if x["status"] != "pass")
                return web.json_response(
                    {"code": "store-gate-failed", "params": {"failed": failed}, "checklist": {"lines": lines}},
                    status=422,
                )
            # The hub's own shapes, loaded from its contract examples: a submission is W9's row (pending, so approvable
            # and with no share link yet) and the answer nests it beside the checklist, as src/store/publish.ts does.
            sub = {
                **example("W9-me-submissions")["response"]["submissions"][0],
                "id": str(uuid.uuid4()),
                "item_id": next(
                    (i for i, it in self.items.items() if any(v["id"] == parts[2] for v in it["versions"])), None
                ),
                "version_id": parts[2],
                "target": body["target"],
                "status": "pending",
                "decided_at": None,
                "share_url": None,
            }
            sub["approve_url"] = f"https://store.example/store/submissions/{sub['id']}"
            self.submissions.append(sub)
            checklist = copy.deepcopy(example("W8-gate-failed")["checklist"])
            checklist.update(target=body["target"], passed=True)
            for line in checklist["lines"]:
                line["status"] = "pass"
            return web.json_response({"submission": sub, "checklist": checklist}, status=201)
        return self._err(404, "store-not-found")

    def _version(self, item_id: str, body: dict[str, Any]) -> dict[str, Any]:
        versions = self.items[item_id]["versions"]
        v = {"id": str(uuid.uuid4()), "seq": len(versions) + 1, "created": True}
        versions.append({**v, "body": body})
        return {"item": {"id": item_id, "visibility": "private"}, "version": v}

    def sent(self) -> list[bytes]:
        """Every byte of every body this store received."""
        bodies = [r["body"] for r in self.requests if r["body"] is not None]
        return [b if isinstance(b, bytes) else json.dumps(b, ensure_ascii=False).encode() for b in bodies]


async def serve(aiohttp_server: Any) -> tuple[FakeStore, str]:
    fake = FakeStore()
    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", fake.handle)
    server = await aiohttp_server(app)
    return fake, f"http://{server.host}:{server.port}"


def account(base: str) -> SimpleNamespace:
    """A linked account as account.Account looks to the store code: its service address and a live token."""

    async def token() -> str:
        return TOKEN

    return SimpleNamespace(state="signed_in", client=SimpleNamespace(base=base), async_token=token)


@pytest.fixture
async def store_env(hass, socket_enabled, aiohttp_server, mqtt_mock, panel_entry, hass_ws_client, monkeypatch):
    """The integration with a panel, the fake store as the typed store address, and a websocket client.
    `env.link()` links an account whose service is the fake store (so signed-in calls reach it too)."""
    from homeassistant.setup import async_setup_component

    from custom_components.lumilang import store, store_client
    from custom_components.lumilang.account import ACCOUNT
    from custom_components.lumilang.ai import SETTINGS
    from custom_components.lumilang.const import CONF_STORE, DOMAIN

    fake, base = await serve(aiohttp_server)
    async with aiohttp.ClientSession() as session:
        monkeypatch.setattr(store, "async_get_clientsession", lambda _hass: session)
        monkeypatch.setattr(store_client, "async_get_clientsession", lambda _hass: session)
        assert await async_setup_component(hass, DOMAIN, {})
        await hass.data[SETTINGS].async_set(**{CONF_STORE: base})
        client = await hass_ws_client(hass)

        async def ws(type_: str, **kw: Any) -> dict[str, Any]:
            await client.send_json_auto_id({"type": f"{DOMAIN}/{type_}", **kw})
            return await client.receive_json()

        def link(at: str | None = None) -> None:
            hass.data[ACCOUNT] = account(at or base)

        yield SimpleNamespace(fake=fake, base=base, ws=ws, link=link, client=client)
        hass.data.pop(ACCOUNT, None)
