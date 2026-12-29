"""The panel firmware feed at lumilang.ai/install/firmware/: what its signed manifest offers, no Home Assistant needed.

The page that flashes a panel from a browser publishes, beside it, a manifest signed with the firmware's release key and
the release image of each chip it names. Home Assistant reads the manifest, and the image of one chip when a person
presses install (firmware.py). It holds no key: the panel checks the manifest's and the image's signatures with the key
in its own image, so a changed byte here is refused there. Home Assistant itself rejects only what is not shaped like
a manifest or an image, since it carries no key to check a signature with. This module has no Home Assistant import, so
the release check (scripts/firmware_feed_check.py) loads the same code.
@req HA-104 @req OTA-24
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any

FEED = "https://lumilang.ai/install/firmware/"
MANIFEST = "firmware.json"
SIGNATURE_LINE = "\nsig "  # where the manifest's JSON ends and its signature starts (lumilang-firmware mksite.py)
MAX_MANIFEST = 64 * 1024  # the live one is about 1 KB
MAX_FILES = 4  # images one chip's offer may name (the live ones name 1 or 2); more is not a real manifest
PLAIN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\.bin")
MAX_IMAGE = 8 * 1024 * 1024  # the live ones are 2.6 to 2.9 MB
IMAGE_MAGIC = 0xE9  # the first byte of an ESP image


class FeedError(Exception):
    """The feed answered something this integration will not store; the message says what, in words for a person."""


@dataclass(frozen=True)
class Offer:
    version: str
    files: tuple[str, ...]  # the image files the panel may fetch for this chip, beside the manifest
    digests: frozenset[str] | None  # the signing keys the release rows name; None: the manifest names none


def file_name(name: object) -> str | None:
    """A plain image file beside the manifest, or None: Home Assistant serves only those, and fetches only those."""
    if isinstance(name, str) and PLAIN_NAME.fullmatch(name) and name != "bundle.json":
        return name
    return None


def manifest_json(raw: bytes) -> dict[str, Any]:
    """The manifest's JSON, after checking that it carries a signature line (not that the signature is good: only a
    panel holds the key); an unsigned one would be refused by every panel."""
    if len(raw) > MAX_MANIFEST:
        raise FeedError("the manifest is larger than any real one")
    text, signed, _ = raw.decode("utf-8", "replace").partition(SIGNATURE_LINE)
    if not signed:
        raise FeedError("the manifest carries no signature")
    try:
        manifest = json.loads(text)
    except ValueError as err:
        raise FeedError("the manifest is not JSON") from err
    if not isinstance(manifest, dict):
        raise FeedError("the manifest is not an object")
    return manifest


def offers(manifest: dict[str, Any]) -> dict[str, Offer]:
    """Each chip's offer: its version, and the files it needs (the manifest's `url`, and the release image rows').

    Only release rows count: a development image is not on the feed and is not offered. A chip whose offer has no
    version or no plain file name is left out, so a panel of that chip gets none."""
    found: dict[str, Offer] = {}
    for chip, offer in {manifest.get("target"): manifest, **(manifest.get("chips") or {})}.items():
        if not isinstance(chip, str) or not isinstance(offer, dict) or not isinstance(offer.get("version"), str):
            continue
        rows = [r for r in offer.get("images") or [] if isinstance(r, dict) and r.get("key") == "release"]
        names = [file_name(offer.get("url")), *(file_name(r.get("url")) for r in rows)]
        names = list(dict.fromkeys(n for n in names if n)) if None not in names else None
        if not names or len(names) > MAX_FILES:
            continue
        found[chip] = Offer(
            offer["version"],
            tuple(names),
            frozenset(r.get("digest") for r in rows if isinstance(r.get("digest"), str))
            if offer.get("images")
            else None,
        )
    return found


def check_image(name: str, data: bytes) -> None:
    if not data or data[0] != IMAGE_MAGIC:
        raise FeedError(f"{name} is not a panel image")
