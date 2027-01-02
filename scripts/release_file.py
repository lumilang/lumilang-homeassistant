#!/usr/bin/env python3
"""A released lumilang.zip for a test, kept after its first download. @req HA-313

    python3 scripts/release_file.py v0.4.11        prints the path of the kept file

GitHub counts each download of a release's file, and that count says how many homes take a release. So a test never
downloads the same release twice: the file stays in $LUMILANG_RELEASES (~/.cache/lumilang-releases), one folder a
version. Each use compares it with the digest GitHub's API names for the file; asking the API counts as no download.
`downloads.tsv` beside the folders has a line for each download made here. People install with install_into_config.sh.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.request

REPO = "lumilang/lumilang-homeassistant"
FILE = "lumilang.zip"
TAG = re.compile(r"v\d+\.\d+\.\d+")


def read(url: str, **headers: str) -> bytes:
    """Three tries: a shared runner's network drops a request now and then. A refusal is an answer."""
    for wait in (2, 6, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as answer:
                return answer.read()
        except urllib.error.HTTPError as err:
            if err.code < 500 or wait is None:
                raise
        except OSError:
            if wait is None:
                raise
        time.sleep(wait)
    raise AssertionError("unreachable")


def named(tag: str) -> str | None:
    """The file's SHA-256 as GitHub's API names it, or None when the API does not answer (its hourly limit)."""
    login = {"Authorization": f"Bearer {token}"} if (token := os.environ.get("GITHUB_TOKEN")) else {}
    try:
        release = json.loads(read(f"https://api.github.com/repos/{REPO}/releases/tags/{tag}", **login))
    except urllib.error.HTTPError as err:
        if err.code == 404:
            raise SystemExit(f"{tag} is no release of {REPO}") from err
        return None
    except OSError:
        return None
    digests = [asset.get("digest") or "" for asset in release["assets"] if asset["name"] == FILE]
    if not digests:
        raise SystemExit(f"{tag} has no {FILE}")
    return digests[0].removeprefix("sha256:") or None


def kept(tag: str) -> Path:
    """The release's file, from the folder or downloaded into it."""
    if not TAG.fullmatch(tag):
        raise SystemExit(f"{tag} is no version tag")
    home = Path(os.environ.get("LUMILANG_RELEASES") or Path.home() / ".cache" / "lumilang-releases")
    path, sum_file = home / tag / FILE, home / tag / f"{FILE}.sha256"
    digest = named(tag)
    if digest is None and sum_file.is_file():
        digest = sum_file.read_text().strip()
    if digest and path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)  # first: without a folder to keep it in, nothing is downloaded
    url = f"https://github.com/{REPO}/releases/download/{tag}/{FILE}"
    if digest is None:
        digest = read(f"{url}.sha256").decode().split()[0]
    body = read(url)
    with (home / "downloads.tsv").open("a") as log:
        log.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\t{tag}\n")
    if (found := hashlib.sha256(body).hexdigest()) != digest:
        raise SystemExit(f"{tag}: the file's sha256 {found} is not the published {digest}")
    for target, content in (
        (path, body),
        (sum_file, f"{digest}\n".encode()),
    ):  # whole or not there: tests share the folder
        part = target.with_name(f".{target.name}.{os.getpid()}")
        part.write_bytes(content)
        part.replace(target)
    return path


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print(kept(sys.argv[1]))
