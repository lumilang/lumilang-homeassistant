#!/usr/bin/env python3
"""Make a folder of panel firmware that Home Assistant uses without internet (README, docs/local-setup.md).

    python3 scripts/firmware_folder.py FOLDER

Put `firmware.json` (signed, as lumilang.ai/install/firmware/ publishes it) and the image files it names in FOLDER,
then run this: it writes `bundle.json` beside them, pinning each file's SHA-256. Copy FOLDER to
`config/lumilang_firmware/`. Home Assistant never replaces a folder made this way; delete `bundle.json` there to let it
fetch from the feed again.
@req HA-104
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import sys

PARSER = Path(__file__).resolve().parents[1] / "custom_components" / "lumilang" / "firmware_feed.py"


def load():
    spec = importlib.util.spec_from_file_location("firmware_feed", PARSER)
    module = importlib.util.module_from_spec(spec)
    sys.modules["firmware_feed"] = module
    spec.loader.exec_module(module)
    return module


def pin(folder: Path) -> str:
    feed = load()
    manifest = folder / feed.MANIFEST
    if not manifest.is_file():
        raise SystemExit(f"{manifest} is missing: put the signed firmware.json there first")
    try:
        offers = feed.offers(feed.manifest_json(manifest.read_bytes()))
    except feed.FeedError as err:
        raise SystemExit(f"{manifest}: {err}") from err
    if not offers:
        raise SystemExit(f"{manifest} offers no chip an image can be named for")
    names = [feed.MANIFEST, *sorted({n for offer in offers.values() for n in offer.files if (folder / n).is_file()})]
    for chip, offer in sorted(offers.items()):
        gone = [n for n in offer.files if not (folder / n).is_file()]
        if gone:
            print(f"note: no {', '.join(gone)} for {chip}; a panel of that chip will not be offered an update by hand")
    files = {}
    for name in names:
        data = (folder / name).read_bytes()
        files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    (folder / "bundle.json").write_text(json.dumps({"origin": "folder", "files": files}, indent=2) + "\n")
    return f"{folder / 'bundle.json'}: {len(files)} files pinned"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print(pin(Path(sys.argv[1])))
