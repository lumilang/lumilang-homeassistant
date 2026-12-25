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
PAD_VERSIONS, PAD_PULL = "pad.versions", "pad.pull"  # catching up: nothing is snapshotted or deleted
PAD_SUMMARY, PAD_DONE = "pad.summary", "pad.done"  # the claim
BINDINGS_LIST, HISTORY_ADD = "bindings.list", "history.add"
CLOUD_OPS = (BINDINGS_LIST, HISTORY_ADD)
# The studio's way to a panel (HA-100; the hub's docs/relay-protocol.md 4a): asked by account, not by a link.
PANELS_LIST, PANEL_SHOW, PANEL_CLEAR = "panels.list", "panel.show", "panel.clear"
STUDIO_OPS = (PANELS_LIST, PANEL_SHOW, PANEL_CLEAR)
SCREEN_GET = "screen.get"  # HA asks: the latest version of one of the account's screens
EVENT_SCREEN_SAVED = "screen.saved"
EVENT_LINK_USED = "link.used"
# Proposed (display-fleet-ha #247), not yet in the hub's docs/relay-protocol.md: HA's installation identity is renewed
# and the hub may forget the old one. A hub without it answers `op_unknown`, which HA reports as "not supported yet".
INSTALLATION_RETIRE = "installation.retire"
MCP_PATH = "/mcp/l/"
LUMILANG_AI_MCP = "https://lumilang.ai/mcp"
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


def link_base(cloud: str | None, lumilang_mcp: str | None) -> str | None:
    """Where an assistant's link points: the LumiLang MCP server when one is set (its address without `/mcp` or
    `/mcp/anonymous`), since the link is an MCP address and the MCP may live on another host than the hub; else the
    cloud address."""
    if lumilang_mcp and (mcp := lumilang_mcp.strip().rstrip("/")):
        return mcp.removesuffix("/anonymous").removesuffix("/mcp")
    return cloud


def without_account(lumilang_mcp: str) -> str:
    """The address for this integration's own checks and pictures: it has no sign-in, and lumilang.ai's `/mcp` asks."""
    mcp = lumilang_mcp.strip().rstrip("/")
    return f"{mcp}/anonymous" if mcp == LUMILANG_AI_MCP else mcp


def mcp_url(base: str, secret: str) -> str:
    """The address an assistant is given, on the cloud address."""
    return f"{base.rstrip('/')}{MCP_PATH}{secret}"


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
