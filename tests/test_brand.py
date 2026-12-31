"""HA-118: the LumiLang mark is the integration's icon (brand/, HA 2026.3+) and the Displays sidebar entry's."""

from __future__ import annotations

import json
from pathlib import Path
import struct
import zlib

ROOT = Path(__file__).resolve().parent.parent
LUMILANG = ROOT / "custom_components/lumilang"
BRAND = LUMILANG / "brand"


def _png(path: Path) -> tuple[int, int, int, bytes]:
    """Width, height, colour type and the decompressed rows of an 8-bit, non-interlaced PNG."""
    raw = path.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} is not a PNG"
    pos, ihdr, data = 8, b"", b""
    while pos < len(raw):
        size, kind = struct.unpack(">I4s", raw[pos : pos + 8])
        body = raw[pos + 8 : pos + 8 + size]
        if kind == b"IHDR":
            ihdr = body
        elif kind == b"IDAT":
            data += body
        pos += 12 + size
    width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", ihdr)
    assert depth == 8 and interlace == 0, f"{path.name}: 8-bit, not interlaced"
    return width, height, colour, zlib.decompress(data)


def _top_row_alpha(path: Path) -> list[int]:
    """Alpha of each pixel in the top row of an RGBA PNG, unfiltered (the row above the first is zeros)."""
    width, _, colour, rows = _png(path)
    assert colour == 6, f"{path.name} has no alpha channel"
    kind, line, out = rows[0], rows[1 : 1 + 4 * width], bytearray()
    for i, byte in enumerate(line):
        left = out[i - 4] if i >= 4 else 0
        out.append((byte + {0: 0, 1: left, 2: 0, 3: left // 2, 4: left}[kind]) & 0xFF)
    return list(out[3::4])


def test_brand_images_have_home_assistants_names_and_sizes() -> None:
    for prefix in ("", "dark_"):
        for suffix, icon, logo in (("", 256, 128), ("@2x", 512, 256)):
            w, h, _, _ = _png(BRAND / f"{prefix}icon{suffix}.png")
            assert (w, h) == (icon, icon)
            w, h, _, _ = _png(BRAND / f"{prefix}logo{suffix}.png")
            assert min(w, h) == logo and w > h  # landscape, shortest side 128 / 256
    assert sorted(p.name for p in BRAND.iterdir()) == sorted(
        f"{p}{k}{s}.png" for p in ("", "dark_") for k in ("icon", "logo") for s in ("", "@2x")
    )


def test_brand_images_stand_on_a_transparent_ground_cut_to_the_mark() -> None:
    for path in sorted(BRAND.glob("*.png")):
        top = _top_row_alpha(path)
        assert 0 in top, f"{path.name} has a ground; Home Assistant's background must show through"
        assert 255 in top, f"{path.name} has empty space above the mark"


def test_the_sidebar_entry_wears_the_mark_the_card_module_registers() -> None:
    assert 'sidebar_icon="lumilang:logo"' in (LUMILANG / "frontend.py").read_text("utf-8")
    module = (LUMILANG / "frontend/lumilang.js").read_text("utf-8")
    assert "window.customIcons.lumilang = {" in module
    assert 'name === "logo"' in module


def test_the_sidebar_entry_is_called_displays() -> None:  # @req HA-165
    """The entry and its page header say Displays in both languages; a saved design stays a design."""
    assert 'sidebar_title="Displays"' in (LUMILANG / "frontend.py").read_text("utf-8")
    for language in ("en", "de"):
        words = json.loads((LUMILANG.parents[1] / f"frontend/src/i18n/{language}.json").read_text("utf-8"))
        assert words["sidebar"] == "Displays", language
        assert words["home.displays"] == "Designs", language
