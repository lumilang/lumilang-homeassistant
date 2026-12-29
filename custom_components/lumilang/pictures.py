"""No picture of the house reaches an AI (HA-82): not a camera's image, nor an address or a token that leads to one.
The one picture an AI is sent is the render of a screen it drew itself, for one call, on the person's own choice each
time (HA-240, draft_look.py); a drawn screen holds no camera.

A panel gets the picture (camera_feed.py); an AI may know that a camera is there, its name and its state. What goes to
one passes here: `without` for an entity of the house list, `blanked` for everything else.
"""

from __future__ import annotations

from html import unescape
import re
from typing import Any
from urllib.parse import unquote

from .const import CAMERA_PATH, RENDER_PATH
from .relay import is_local_host

DOMAINS = ("camera", "image")  # entities that are a picture: their name and state are all an AI learns
_WORD = re.compile(r"[^\s'\"<>|]+")
# Leads to a picture of the house, or is one. An AI's own render, which its chat shows, is none. Every repeat in these
# patterns is bounded: a text of any length takes a time in proportion to it.
_HOUSE = re.compile(
    rf"(?!{RENDER_PATH}/)/(?:api|local|media)/|\b(?:camera|image|media_player)_proxy"
    r"|[?&#;][\w.-]{0,40}(?:token|sig|auth|key|pass|pwd)[\w.-]{0,40}="
    r"|\b(?:rtsps?|rtmps?|srt|webrtc)://|\bdata:[\w/+.-]{0,80}[;,]|\bbase64,|\beyJ[\w-]{10}"
    r"|^(?:iVBORw0KGgo|/9j/|R0lGOD|UklGR)"  # how a PNG, JPEG, GIF and WebP begin in base64
    r"|(?<![\w.])(?=[a-f]{0,39}\d)[a-f\d]{40}"  # a token; an entity's id may hold one like it
    # A picture's bytes; GQ4A opens a mask (an LVGL A8 image), which is drawn and never a photo.
    r"|(?<![a-z\d+/.])(?!GQ4A)(?=[a-z+/]{0,63}\d)[a-z\d+/]{64}",
    re.IGNORECASE,
)
# What opens a picture by itself, whoever holds it: no log, event or diagnostics file has it either.
_LINK = re.compile(rf"{CAMERA_PATH}/|\b(?:camera|image|media_player)_proxy|\bauthSig=", re.IGNORECASE)
_TOKEN = re.compile(r"(?<![\w.])(?=[a-f]{0,39}\d)[a-f\d]{40}", re.IGNORECASE)
_HOST = re.compile(r"\bhttps?://(?:[^/\s?#@]{0,200}@)?(\[[^\]]{0,60}\]|[^/\s?#:]{0,255})", re.IGNORECASE)
# What an entity reports has no reason to be an address at all, so any is held back: it may be a camera's elsewhere.
_ADDRESS = re.compile(
    r"\w:/|^\W*//?[\w.~-]+/|\.(?:jpe?g|png|gif|webp|bmp|avif|heic|svg|mjpe?g|m3u8|mp4)\b|(?=[a-z+/]{0,31}\d)[a-z\d+/]{32}",
    re.IGNORECASE,
)
_OPAQUE = re.compile(r"(?=[\w-]{0,31}[A-Z])(?=[\w-]{0,31}[a-z])(?=[\w-]{0,31}\d)[\w-]{32}")


def _plain(text: str) -> str:
    return unescape(unquote(unquote(text))).replace("\\", "")


def is_link(value: Any, tokens: bool = True) -> bool:
    """Whether a text holds what opens a picture of the house; not `tokens` where a hash is expected."""
    text = _plain(value) if isinstance(value, str) else ""
    return bool(_LINK.search(text) or (tokens and _TOKEN.search(text)))


def _tells(word: str, reported: bool) -> bool:
    text = _plain(word)
    if _HOUSE.search(text) or any(is_local_host(host) for host in _HOST.findall(text)):
        return True
    return reported and bool(_ADDRESS.search(text) or _OPAQUE.search(text))


def blanked(value: Any, reported: bool = False) -> Any:
    """`value` with every text in it, at any depth, rid of what leads to a picture of the house; `reported`: what an
    entity says, where no address passes."""
    if isinstance(value, str):
        return _WORD.sub(lambda word: "" if _tells(word[0], reported) else word[0], value)
    if isinstance(value, dict):
        return {key: blanked(inner, reported) for key, inner in value.items()}
    if isinstance(value, (list, tuple)):
        return [blanked(inner, reported) for inner in value]
    return value


def _clean(value: Any) -> bool:
    return blanked(value, reported=True) == value


def without(item: dict[str, Any], domain: str) -> dict[str, Any]:
    """An entity as an AI may read it: what would tell of a picture is left out, and a camera has no attributes."""
    is_picture = domain in DOMAINS
    out: dict[str, Any] = {}
    for key, value in item.items():
        if isinstance(value, dict):
            out[key] = {} if is_picture else {k: v for k, v in value.items() if _clean([k, v])}
        elif isinstance(value, list):
            out[key] = [] if is_picture else [v for v in value if _clean(v)]
        elif key == "entity_id" or _clean(value):  # an id is Home Assistant's, whatever it is made of
            out[key] = value
    return out
