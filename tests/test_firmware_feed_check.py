"""The check a release and a daily run make of the firmware feed (scripts/firmware_feed_check.py): it goes red when the
feed is gone, unsigned or short of an image, which is how a release that offers no panel an update was missed before.
@req HA-104
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "firmware_feed_check.py"
MANIFEST = (
    b'{"version":"1","url":"s3.bin","target":"esp32s3","images":[{"key":"release","digest":"a","url":"s3.bin"}],'
    b'"chips":{"esp32p4":{"version":"1","url":"p4.bin"}}}\nsig 00\n'
)


class Reply:
    def __init__(self, body: bytes, total: int | None = None):
        self.body, self.total = body, len(body) if total is None else total
        self.headers = {"Content-Range": f"bytes 0-0/{self.total}"}

    def read(self, n: int = -1) -> bytes:
        return self.body[:n] if n >= 0 else self.body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


@pytest.fixture
def check(monkeypatch):
    spec = importlib.util.spec_from_file_location("firmware_feed_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    site = {
        "firmware.json": Reply(MANIFEST),
        "s3.bin": Reply(b"\xe9" * 5, 2_600_000),
        "p4.bin": Reply(b"\xe9", 2_800_000),
    }

    def ask(url, **_):
        name = url.rpartition("/")[2]
        if name not in site:
            raise OSError(f"{url} answered 404")
        return site[name]

    monkeypatch.setattr(module, "ask", ask)
    module.site = site
    return module


def test_a_feed_with_a_signed_manifest_and_every_image_passes(check):
    assert check.problems("https://feed.invalid/") == []


def test_a_missing_manifest_fails(check):
    del check.site["firmware.json"]
    assert "404" in check.problems("https://feed.invalid/")[0]


def test_an_unsigned_manifest_fails(check):
    check.site["firmware.json"] = Reply(MANIFEST.partition(b"\nsig ")[0])
    assert "no signature" in check.problems("https://feed.invalid/")[0]


def test_a_chip_without_an_offer_fails(check):
    check.site["firmware.json"] = Reply(MANIFEST.replace(b'"esp32p4"', b'"esp32c3"'))
    assert any("no image for esp32p4" in p for p in check.problems("https://feed.invalid/"))


@pytest.mark.parametrize(
    ("image", "words"),
    [(Reply(b"\xe9", 1000), "smaller than any panel image"), (Reply(b"MZ", 2_800_000), "not a panel image")],
    ids=["too small", "not an image"],
)
def test_an_image_that_is_no_panel_image_fails(check, image, words):
    check.site["p4.bin"] = image
    assert any(words in p for p in check.problems("https://feed.invalid/"))


def test_a_missing_image_fails(check):
    del check.site["s3.bin"]
    assert any("s3.bin" in p and "404" in p for p in check.problems("https://feed.invalid/"))


def test_a_folder_a_person_made_is_pinned_and_read_as_theirs(tmp_path):
    from custom_components.lumilang import firmware

    spec = importlib.util.spec_from_file_location("firmware_folder", SCRIPT.with_name("firmware_folder.py"))
    folder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(folder)
    (tmp_path / "firmware.json").write_bytes(MANIFEST)
    (tmp_path / "s3.bin").write_bytes(b"\xe9" * 10)
    assert "2 files pinned" in folder.pin(tmp_path)
    bundle = firmware.read_bundle(tmp_path)
    assert bundle.problem is None and bundle.origin == "folder" and set(bundle.versions) == {"esp32s3", "esp32p4"}
    assert set(bundle.files) == {"firmware.json", "s3.bin"}
    (tmp_path / "firmware.json").unlink()
    with pytest.raises(SystemExit, match="is missing"):
        folder.pin(tmp_path)
