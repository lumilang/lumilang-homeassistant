"""The cloud's side of a signed-in account, for the e2e that hands a design to a person's own AI (HA-176).

One small aiohttp server in a thread: the account service (OpenID discovery, the device grant, tokens, who am I) and the
relay socket Home Assistant dials. A test plays the assistant: `arrive` takes the connection that waits, `ask` makes the
requests the real hub would make of Home Assistant for the assistant (`bindings.list`, `screens.read`, `history.add`).
It is no copy of the real hub: it answers the few ops the card's states need, and what it answers is the contract's shape
(relay_protocol.py), nothing more.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import Future
from datetime import UTC, datetime
import json
import secrets
import threading
import time
from typing import Any

from aiohttp import web

ACCOUNT_ID = "e2e-account"


def _iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat()


class Hub:
    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.url = ""
        self.grants: dict[str, dict[str, Any]] = {}
        self.ws: web.WebSocketResponse | None = None
        self.waiting: dict[str, asyncio.Future] = {}
        self.n = 0
        self._runner: web.AppRunner | None = None
        self._ready = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    # -- the server ---------------------------------------------------------------------------------------------

    def start(self) -> Hub:
        self.thread.start()
        assert self._ready.wait(15), "the fake hub did not start"
        return self

    def stop(self) -> None:
        async def close() -> None:
            if self.ws is not None:
                await self.ws.close()
            if self._runner is not None:
                await self._runner.cleanup()

        asyncio.run_coroutine_threadsafe(close(), self.loop).result(10)
        self.loop.call_soon_threadsafe(self.loop.stop)

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        app = web.Application()
        app.router.add_get("/.well-known/openid-configuration", self._discovery)
        app.router.add_post("/oauth/device", self._device)
        app.router.add_post("/oauth/token", self._token)
        app.router.add_post("/oauth/revoke", self._empty)
        app.router.add_get("/v1/me", self._me)
        app.router.add_get("/v1/relay/ha", self._relay)
        self._runner = web.AppRunner(app)
        self.loop.run_until_complete(self._runner.setup())
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        self.loop.run_until_complete(site.start())
        port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
        self.url = f"http://127.0.0.1:{port}"
        self._ready.set()
        self.loop.run_forever()

    async def _discovery(self, _r: web.Request) -> web.Response:
        base = self.url
        return web.json_response(
            {
                "issuer": f"{base}/",
                "device_authorization_endpoint": f"{base}/oauth/device",
                "token_endpoint": f"{base}/oauth/token",
                "revocation_endpoint": f"{base}/oauth/revoke",
            }
        )

    async def _device(self, _r: web.Request) -> web.Response:
        return web.json_response(
            {
                "device_code": secrets.token_hex(8),
                "user_code": "E2E-1234",
                "verification_uri": f"{self.url}/device",
                "verification_uri_complete": f"{self.url}/device?code=E2E-1234",
                "expires_in": 600,
                "interval": 1,
            }
        )

    async def _token(self, _r: web.Request) -> web.Response:  # a person approves at once
        return web.json_response(
            {"access_token": secrets.token_hex(8), "refresh_token": secrets.token_hex(8), "expires_in": 900}
        )

    async def _empty(self, _r: web.Request) -> web.Response:
        return web.json_response({})

    async def _me(self, _r: web.Request) -> web.Response:
        return web.json_response({"id": ACCOUNT_ID, "name": "Ada"})

    async def _relay(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(max_msg_size=1024 * 1024)
        await ws.prepare(request)
        self.ws = ws
        json.loads((await ws.receive()).data)  # hello
        await ws.send_str(json.dumps({"t": "ready", "v": 1, "limits": {}}))
        async for msg in ws:
            frame = json.loads(msg.data)
            if frame["t"] == "res":
                if (future := self.waiting.pop(frame["id"], None)) is not None:
                    future.set_result(frame)
                continue
            await ws.send_str(json.dumps(self._answer(frame)))
        return ws

    def _answer(self, frame: dict[str, Any]) -> dict[str, Any]:
        op, args, now = frame["op"], frame["args"], time.time()
        ok: Callable[[Any], dict[str, Any]] = lambda result: {"t": "res", "id": frame["id"], "ok": True, "result": result}  # noqa: E731
        if op == "grant.create":
            self.grants[args["grant_id"]] = {"created": now, "claimed": None, "used": None, "name": None}
            return ok({"grant_id": args["grant_id"], "claim_until": _iso(now + 600)})
        if op == "grant.revoke":
            self.grants.pop(args.get("grant_id"), None)
            return ok({"revoked": True})
        if op == "grant.list":
            rows = []
            for grant_id, g in self.grants.items():
                row: dict[str, Any] = {"grant_id": grant_id, "created_at": _iso(g["created"])}
                if g["claimed"]:
                    row |= {"claimed_at": _iso(g["claimed"]), "last_used": _iso(g["used"]), "name": g["name"]}
                else:
                    row["claim_until"] = _iso(g["created"] + 600)
                rows.append(row)
            return ok({"grants": rows})
        if op == "link.list":
            return ok({"links": []})
        if op == "pad.versions":
            return ok({"pads": []})
        return {"t": "res", "id": frame["id"], "ok": False, "error": {"code": "op_unknown", "message": op}}

    # -- the assistant's side, from the test's thread ---------------------------------------------------------------

    def _call[T](self, make: Callable[[], Any]) -> T:
        done: Future = asyncio.run_coroutine_threadsafe(make(), self.loop)
        return done.result(20)

    def waiting_grant(self) -> str | None:
        return next((i for i, g in list(self.grants.items()) if not g["claimed"]), None)

    def arrive(self, name: str = "Claude") -> str:
        """The assistant signs in at the MCP server with the same account and takes the connection that waits."""

        async def go() -> str:
            grant_id = self.waiting_grant()
            assert grant_id and self.ws is not None, "no connection waits for an assistant"
            now = time.time()
            self.grants[grant_id] |= {"claimed": now, "used": now, "name": name}
            args = {"grant_id": grant_id, "claimed_at": _iso(now), "name": name}
            await self.ws.send_str(json.dumps({"t": "evt", "name": "grant.claimed", "args": args}))
            return grant_id

        return self._call(go)

    def ask(self, grant_id: str, op: str, **args: Any) -> dict[str, Any]:
        """One request of the assistant, as the hub makes it of Home Assistant: the answer's frame."""

        async def go() -> dict[str, Any]:
            assert self.ws is not None
            self.n += 1
            frame_id = f"h{self.n}"
            self.waiting[frame_id] = asyncio.get_running_loop().create_future()
            self.grants[grant_id]["used"] = time.time()
            await self.ws.send_str(
                json.dumps({"t": "req", "id": frame_id, "op": op, "args": {"link_id": grant_id, **args}})
            )
            async with asyncio.timeout(15):
                return await self.waiting[frame_id]

        return self._call(go)
