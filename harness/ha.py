"""A small synchronous Home Assistant client, and headless onboarding of a fresh instance."""

from __future__ import annotations

from collections.abc import Callable
import contextlib
import json
import secrets
import ssl
import time
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import websocket

UNCHECKED = ssl.create_default_context()  # for https://127.0.0.1: a test home's own certificate names its LAN address
UNCHECKED.check_hostname, UNCHECKED.verify_mode = False, ssl.CERT_NONE


class HAError(RuntimeError):
    pass


class HA:
    def __init__(self, url: str, token: str | None = None) -> None:
        self.url = url.rstrip("/")
        self.token = token

    def _tls(self) -> ssl.SSLContext | None:
        return UNCHECKED if self.url.startswith("https://127.0.0.1:") else None

    def rest(self, method: str, path: str, body: Any = None, form: dict | None = None) -> Any:
        if form is not None:
            data, ctype = urlencode(form).encode(), "application/x-www-form-urlencoded"
        else:
            data, ctype = (None if body is None else json.dumps(body).encode()), "application/json"
        req = Request(self.url + path, data, method=method, headers={"Content-Type": ctype})
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urlopen(req, timeout=60, context=self._tls()) as resp:
                text = resp.read()
        except HTTPError as err:
            raise HAError(f"{method} {path}: {err.code} {err.read()[:500]!r}") from None
        return json.loads(text) if text else None

    def ws(self, **msg: Any) -> Any:
        """One websocket command on its own connection."""
        url, tls = self.url.replace("http", "ws", 1), self._tls()
        conn = websocket.create_connection(f"{url}/api/websocket", timeout=60, sslopt={"context": tls} if tls else None)
        try:
            conn.recv()
            conn.send(json.dumps({"type": "auth", "access_token": self.token}))
            if json.loads(conn.recv())["type"] != "auth_ok":
                raise HAError("websocket auth refused")
            conn.send(json.dumps({"id": 1, **msg}))
            reply = json.loads(conn.recv())
        finally:
            conn.close()
        if not reply["success"]:
            raise HAError(f"{msg['type']}: {reply['error']}")
        return reply["result"]

    def state(self, entity_id: str) -> dict:
        return self.rest("GET", f"/api/states/{entity_id}")

    def call(self, service: str, response: bool = False, **data: Any) -> Any:
        domain, name = service.split(".")
        return self.rest("POST", f"/api/services/{domain}/{name}" + ("?return_response" if response else ""), data)

    def flow(self, path: str, handler_or_input: dict) -> dict:
        """Start a config flow or answer its step; a form's errors are a failure."""
        step = self.rest("POST", f"/api/config/config_entries/flow{path}", handler_or_input)
        if step.get("errors"):
            raise HAError(f"config flow {step.get('handler')}/{step.get('step_id')}: {step['errors']}")
        return step


def wait_for[T](probe: Callable[[], T], what: str, timeout: float = 30) -> T:
    """Poll until `probe` returns something truthy."""
    deadline = time.monotonic() + timeout
    last: Exception | None = None
    while True:
        try:
            if value := probe():
                return value
        except (HAError, OSError) as err:
            last = err
        if time.monotonic() > deadline:
            raise TimeoutError(f"{what}: not within {timeout:.0f} s") from last
        time.sleep(0.2)


def onboard(url: str, broker: str, port: int) -> str:
    """Owner user, every onboarding step, a long-lived token, and MQTT on `broker`; returns the token."""
    ha = HA(url)
    client = url.rstrip("/") + "/"
    user = {"client_id": client, "name": "E2E", "username": "e2e", "password": secrets.token_urlsafe(24)}
    code = ha.rest("POST", "/api/onboarding/users", {**user, "language": "en"})["auth_code"]
    grant = {"grant_type": "authorization_code", "code": code, "client_id": client}
    ha.token = ha.rest("POST", "/auth/token", form=grant)["access_token"]
    ha.rest("POST", "/api/onboarding/core_config", {})
    ha.rest("POST", "/api/onboarding/analytics", {})
    ha.rest("POST", "/api/onboarding/integration", {"client_id": client, "redirect_uri": client})
    ha.token = ha.ws(type="auth/long_lived_access_token", client_name="e2e", lifespan=1)
    with contextlib.suppress(HAError):  # 2026.9+ tries configuration.yaml's http block and reverts it after 5 min
        ha.ws(type="http/config/promote")
    step = ha.flow("", {"handler": "mqtt"})
    while step["type"] != "create_entry":
        if step["type"] == "form":
            answer: dict[str, Any] = {"broker": broker, "port": port}
            if any(f["name"] == "other_settings" for f in step["data_schema"]):  # newer HA only
                answer["other_settings"] = {"set_client_cert": False, "set_ca_cert": "off"}
            step = ha.flow(f"/{step['flow_id']}", answer)
        else:
            raise HAError(f"mqtt config flow: {step}")
    return ha.token
