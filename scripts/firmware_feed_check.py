#!/usr/bin/env python3
"""Does the firmware feed the integration reads still carry firmware? Exit 1, loudly, when it does not.

    python3 scripts/firmware_feed_check.py [FEED_URL]

Home Assistant offers a panel the firmware of lumilang.ai/install/firmware/ (custom_components/lumilang/firmware.py).
Nothing ships in the release zip, so nothing else would notice that the feed moved, lost its signature, or names a chip
without an image: the update entities would only say "no update" for ever. This reads the live feed with the
integration's own parser (firmware_feed.py) and checks that it is signed, that it offers every chip below, and that each
image it names is there, as large as a panel image, and starts like one.
@req HA-104
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from urllib.request import Request, urlopen

PARSER = Path(__file__).resolve().parents[1] / "custom_components" / "lumilang" / "firmware_feed.py"
CHIPS = ("esp32s3", "esp32p4")  # the chip classes the install page flashes and the panels in homes run
MIN_IMAGE = 1_000_000  # the live images are 2.6 to 2.9 MB


def load():
    spec = importlib.util.spec_from_file_location("firmware_feed", PARSER)
    module = importlib.util.module_from_spec(spec)
    sys.modules["firmware_feed"] = module  # a dataclass looks its module up here
    spec.loader.exec_module(module)
    return module


def ask(url: str, *, method: str = "GET", headers: dict[str, str] | None = None):
    request = Request(
        url, method=method, headers={"User-Agent": "lumilang-homeassistant-feed-check", **(headers or {})}
    )
    return urlopen(request, timeout=60)


def problems(base: str) -> list[str]:
    feed = load()
    base = base.rstrip("/") + "/"
    try:
        with ask(base + feed.MANIFEST) as reply:
            raw = reply.read(feed.MAX_MANIFEST + 1)
        offers = feed.offers(feed.manifest_json(raw))
    except (OSError, feed.FeedError) as err:
        return [f"{base}{feed.MANIFEST}: {err}"]
    found = [f"{base}{feed.MANIFEST} offers no image for {chip}" for chip in CHIPS if chip not in offers]
    for chip, offer in offers.items():
        for name in offer.files:
            try:
                with ask(base + name, headers={"Range": "bytes=0-0"}) as reply:
                    first = reply.read(1)
                    total = int((reply.headers.get("Content-Range") or "/0").rpartition("/")[2] or 0)
                    total = total or int(reply.headers.get("Content-Length") or 0)
            except OSError as err:
                found.append(f"{chip}: {base}{name}: {err}")
                continue
            if total < MIN_IMAGE:
                found.append(f"{chip}: {base}{name} is {total} B, smaller than any panel image")
            try:
                feed.check_image(name, first)
            except feed.FeedError as err:
                found.append(f"{chip}: {err}")
    return found


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else load().FEED
    found = problems(base)
    for line in found:
        print(f"::error::{line}")
    if not found:
        print(f"{base}: carries a signature line, with an image for each of {', '.join(CHIPS)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
