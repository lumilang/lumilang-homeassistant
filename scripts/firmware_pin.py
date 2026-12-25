#!/usr/bin/env python3
"""The panel firmware the integration ships: a store's signed manifest and its release images, pinned by SHA-256.

    python3 scripts/firmware_pin.py update FILES [--site URL]   # copy what the site publishes now to FILES and pin it
    python3 scripts/firmware_pin.py fetch DEST                  # download the pinned files into DEST, each checked

The site drops its files once it publishes newer ones, so a pin names a release of this repository that keeps them for
good: `update` prints the command that publishes FILES as one. With no deps/firmware.json, `fetch` does nothing and the
release ships no firmware.
`fetch` writes DEST/bundle.json beside them, which the integration checks every file against before it offers one
(custom_components/lumilang/firmware.py). The manifest is copied byte for byte: its signature covers it, and its image
urls are relative, so a panel resolves them against Home Assistant's address.
@req OTA-24 @req HA-104
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
PIN = ROOT / "deps" / "firmware.json"
SITE = "https://lumilang.ai/firmware/cvsfl/firmware/"  # the firmware site panels follow
RELEASES = "https://github.com/lumilang/lumilang-homeassistant/releases/download/"
MANIFEST = "firmware.json"
SIGNATURE_LINE = "\nsig "


def download(url: str) -> bytes:
    with urlopen(Request(url, headers={"User-Agent": "lumilang-homeassistant-release"}), timeout=120) as response:
        return response.read()


def named_files(manifest_bytes: bytes) -> list[str]:
    """The manifest and every release image it names, for each chip it offers."""
    manifest = json.loads(manifest_bytes.decode().partition(SIGNATURE_LINE)[0])
    names = [MANIFEST]
    for offer in (manifest, *(manifest.get("chips") or {}).values()):
        for name in (offer.get("url"), *(r.get("url") for r in offer.get("images") or [] if r.get("key") == "release")):
            if not name or "/" in name or ":" in name:
                if name:
                    raise SystemExit(f"{name}: not a file beside the manifest; the integration serves only those")
                continue
            if name not in names:
                names.append(name)
    return names


def update(folder: Path, site: str) -> int:
    site = site.rstrip("/") + "/"
    manifest = download(site + MANIFEST)
    if SIGNATURE_LINE.encode() not in manifest:
        raise SystemExit(f"{site}{MANIFEST} is not signed; a signed panel would refuse it")
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    for name in named_files(manifest):
        data = manifest if name == MANIFEST else download(site + name)
        (folder / name).write_bytes(data)
        files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    version = json.loads(manifest.decode().partition(SIGNATURE_LINE)[0])["version"]
    tag = f"panel-firmware-{hashlib.sha256(manifest).hexdigest()[:12]}"
    PIN.write_text(json.dumps({"origin": f"{RELEASES}{tag}/", "version": version, "files": files}, indent=2) + "\n")
    total = sum(f["size"] for f in files.values())
    print(f"{PIN.name}: {version}, {len(files)} files, {total} B. Publish them before the pin is merged:")
    # A prerelease that is never the latest: HACS offers the newest full release, which stays the integration's.
    print(
        f"gh release create {tag} -R lumilang/lumilang-homeassistant --prerelease --latest=false "
        f"--title 'Panel firmware {version}' --notes 'The files deps/firmware.json pins.' "
        + " ".join(str(folder / name) for name in files)
    )
    return 0


def fetch(dest: Path) -> int:
    if not PIN.is_file():
        print(f"no {PIN.name}: this release ships no panel firmware")
        return 0
    pin = json.loads(PIN.read_text())
    if not pin["origin"].startswith(RELEASES):
        raise SystemExit(f"{pin['origin']} may drop these files; pin a release of this repository (`update`)")
    dest.mkdir(parents=True, exist_ok=True)
    for name, want in pin["files"].items():
        data = download(pin["origin"] + name)
        if hashlib.sha256(data).hexdigest() != want["sha256"] or len(data) != want["size"]:
            raise SystemExit(
                f"{name} at {pin['origin']} is not the pinned file. Pin again with "
                "`python3 scripts/firmware_pin.py update` and commit deps/firmware.json."
            )
        (dest / name).write_bytes(data)
    (dest / "bundle.json").write_text(json.dumps(pin, indent=2) + "\n")
    print(f"{dest}: {pin['version']}, {len(pin['files'])} files checked")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    up = sub.add_parser("update")
    up.add_argument("files", type=Path)
    up.add_argument("--site", default=SITE)
    get = sub.add_parser("fetch")
    get.add_argument("dest", type=Path)
    arguments = parser.parse_args()
    return update(arguments.files, arguments.site) if arguments.command == "update" else fetch(arguments.dest)


if __name__ == "__main__":
    sys.exit(main())
