"""The frames on the relay socket to the cloud (HA-80), as lumilang-fleet-api's docs/relay-protocol.md has them
(that file is the source of truth). Provisional; nothing outside this module knows a frame's shape or an op's
arguments' names, so a change to the contract is a change here.

A frame is one JSON object of at most MAX_FRAME bytes with a type `t`: `hello` (HA, first), `ready` (hub), `req` and
`res` (either way) and `evt` (hub). HA asks the LINK_* and PAD_* ops; the hub asks CLOUD_OPS for the agent.
"""

from __future__ import annotations

import base64
import json
from typing import Any

MAX_FRAME = 1024 * 1024
PATH = "/v1/relay/ha"
CLAIM_PATH = "/v1/relay/claims/redeem"
VERSION = 1
LINK_CREATE, LINK_REVOKE, LINK_LIST = "link.create", "link.revoke", "link.list"
# A signed-in assistant's grant (the hub's docs/relay-protocol.md, 3a); a hub without them answers op_unknown.
GRANT_CREATE, GRANT_REVOKE, GRANT_LIST, GRANT_MOVE = "grant.create", "grant.revoke", "grant.list", "grant.move"
GRANT_EXTEND = "grant.extend"
# The time a person may choose for a grant, in seconds: 1 hour to 14 days. One that ended can be extended as long after.
LIFETIME_MIN, LIFETIME_MAX, ENDED_KEPT = 3600, 14 * 86400, 14 * 86400
EVENT_GRANT_CLAIMED, EVENT_GRANT_ENDED = "grant.claimed", "grant.ended"
# An assistant of another Home Assistant of the account asked for the grant waiting here; an assistant left this one.
EVENT_GRANT_ELSEWHERE, EVENT_GRANT_MOVED = "grant.elsewhere", "grant.moved"
PAD_VERSIONS, PAD_PULL = "pad.versions", "pad.pull"  # catching up: nothing is snapshotted or deleted
PAD_SUMMARY, PAD_DONE = "pad.summary", "pad.done"  # the claim
BINDINGS_LIST, HISTORY_ADD = "bindings.list", "history.add"
SCREENS_READ = "screens.read"  # the home's screens by name, and one of them (screen_read.py)
HISTORY_REFUSED = "history.refused"  # a try that was not drawn, told by its problems; an older cloud never sends it
CLOUD_OPS = (BINDINGS_LIST, HISTORY_ADD, SCREENS_READ, HISTORY_REFUSED)
# The studio's way to a panel (HA-100; the hub's docs/relay-protocol.md 4a): asked by account, not by a link.
PANELS_LIST, PANEL_SHOW, PANEL_CLEAR = "panels.list", "panel.show", "panel.clear"
# Proposed (R77), not yet in the hub's docs: the consented devices a screen may be bound to while it is designed, the
# same list an assistant link's `bindings.list` answers. `panel.show` may carry a `mapping` HA keeps (studio.py).
DEVICES_LIST = "devices.list"
STUDIO_OPS = (PANELS_LIST, PANEL_SHOW, PANEL_CLEAR, DEVICES_LIST)
SCREEN_GET = "screen.get"  # HA asks: the latest version of one of the account's screens
EVENT_SCREEN_SAVED = "screen.saved"
EVENT_LINK_USED = "link.used"
# Proposed (display-fleet-ha #247), not yet in the hub's docs/relay-protocol.md: HA's installation identity is renewed
# and the hub may forget the old one. A hub without it answers `op_unknown`, which HA reports as "not supported yet".
INSTALLATION_RETIRE = "installation.retire"
# One MCP server address for every installation, and a trial link's own secret under it (HA-80). The secret is in
# the path because nothing else identifies a trial link: it is made without a sign-in.
MCP_PATH = "/mcp"
TRIAL_PATH = "/mcp/l/"
# Which way an assistant came in: the account sign-in (a grant: it lasts until
# revoked), or a trial link that needs no account (a link: it always ends). Home Assistant's own words, never sent.
KIND_ACCOUNT, KIND_TRIAL = "account", "trial"
MAX_DOCUMENTS = 8  # documents in an initial pad
MAX_ORIGIN = 200
CHUNK = 512 * 1024  # bytes of a file one pad.pull call returns


class ProtocolError(Exception):
    """A frame that breaks the contract: the socket is closed."""


def hello(instance: str) -> str:
    return _dump({"t": "hello", "v": VERSION, "instance": instance})


def request(frame_id: str, op: str, args: dict[str, Any]) -> str:
    return _dump({"t": "req", "id": frame_id, "op": op, "args": args})


def answer(frame_id: str, result: Any = None, error: tuple[str, str] | None = None) -> str:
    if error:
        return _dump({"t": "res", "id": frame_id, "ok": False, "error": {"code": error[0], "message": error[1][:500]}})
    return _dump({"t": "res", "id": frame_id, "ok": True, "result": result})


def _dump(frame: dict[str, Any]) -> str:
    text = json.dumps(frame, separators=(",", ":"))
    if len(text.encode()) > MAX_FRAME:
        raise ProtocolError("frame_too_big")
    return text


def parse(text: str) -> dict[str, Any]:
    """A frame, checked to its type; ProtocolError otherwise."""
    if len(text) > MAX_FRAME:
        raise ProtocolError("frame_too_big")
    try:
        frame = json.loads(text)
    except ValueError as err:
        raise ProtocolError("not_json") from err
    kind = frame.get("t") if isinstance(frame, dict) else None
    ok = (
        (kind == "ready")
        or (kind == "evt" and isinstance(frame.get("name"), str))
        or (kind in ("req", "res") and isinstance(frame.get("id"), str))
    )
    if not ok:
        raise ProtocolError("bad_frame")
    if kind == "req" and not isinstance(frame.setdefault("args", {}), dict):
        raise ProtocolError("bad_frame")
    if kind == "evt" and not isinstance(frame.setdefault("args", {}), dict):
        raise ProtocolError("bad_frame")
    if kind == "res" and not isinstance(frame.get("ok"), bool):
        raise ProtocolError("bad_frame")
    return frame


def error_of(frame: dict[str, Any]) -> str:
    err = frame.get("error")
    return str(err.get("code")) if isinstance(err, dict) else "error"


def link_of(args: dict[str, Any]) -> str | None:
    """The link a hub request is for (`link_id`); None when it names none."""
    link = args.get("link_id")
    return link if isinstance(link, str) else None


def mcp_host(lumilang_mcp: str | None, hub: str) -> str:
    """The host the MCP server is on: the LumiLang MCP server option when one names a self-hosted one (its address
    without `/mcp` or `/mcp/anonymous`), else the hub this home talks to."""
    if lumilang_mcp and (mcp := lumilang_mcp.strip().rstrip("/")):
        return mcp.removesuffix("/anonymous").removesuffix("/mcp")
    return hub


def mcp_address(host: str) -> str:
    """The MCP server address a person pastes into their assistant; the same for everyone on the same host."""
    return f"{host.rstrip('/')}{MCP_PATH}"


def trial_url(host: str, secret: str) -> str:
    """A trial link's address: the same MCP server, with the secret that stands in for a sign-in."""
    return f"{host.rstrip('/')}{TRIAL_PATH}{secret}"


def text_of(file: dict[str, Any]) -> bytes:
    """A pulled file's bytes (base64 `content`)."""
    try:
        return base64.b64decode(file.get("content", ""), validate=True)
    except (ValueError, TypeError) as err:
        raise ProtocolError("bad_content") from err


def origin_tag(design_id: str, rev: int) -> str:
    """The pad's `origin`: an opaque string the hub returns untouched, by which a design is found again."""
    return f"{design_id}@{rev}"[:MAX_ORIGIN]


def origin_ref(tag: Any) -> dict[str, Any] | None:
    """The design and revision an origin tag names; None for a tag this client did not write."""
    design, _, rev = tag.rpartition("@") if isinstance(tag, str) else ("", "", "")
    return {"id": design, "rev": int(rev)} if design and rev.isdigit() else None
