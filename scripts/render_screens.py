#!/usr/bin/env python3
"""The pictures of docs/screens, drawn by the engine's render harness.  @req HA-156

    LUMILANG_SCREENS_OUT=SHOTS pytest tests/test_example_screens.py
    python scripts/render_screens.py SHOTS <lumilang-engine checkout>/lumilang/render_harness/build/render_harness OUT

The camera's picture is a made-up porch drawn here: the harness hands it to the screen for its link, as a panel
fetches a camera frame. The pictures in docs/images/screens are OUT's 800x480 ones.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import struct
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFilter

CLOCK = {"g.time.hour": 7, "g.time.minute": 42, "g.time.valid": 1}
LINK = "https://home.invalid/porch.bin"
W, H, S = 480, 240, 3  # the picture, drawn S times as large and scaled down


def porch() -> bytes:
    """A front door with a lamp, a plant and a parcel, as an LVGL RGB565 image."""
    rnd = random.Random(7)
    im = Image.new("RGB", (W * S, H * S))
    d = ImageDraw.Draw(im)

    def box(at: tuple[int, int, int, int], fill: tuple[int, int, int]) -> None:
        d.rectangle([v * S for v in at], fill=fill)

    def dot(at: tuple[float, float, float, float], fill: tuple[int, int, int]) -> None:
        d.ellipse([v * S for v in at], fill=fill)

    for y in range(H):
        t = y / H
        box((0, y, W, y + 1), (int(176 - 50 * t), int(166 - 50 * t), int(150 - 48 * t)))
    for y in range(8, 196, 16):
        box((0, y, W, y + 2), (128, 120, 108))
    box((182, 18, 298, 204), (232, 228, 218))  # the frame and the door
    box((190, 26, 290, 204), (44, 70, 84))
    for x in (202, 246):
        for top, bottom in ((92, 136), (146, 192)):
            box((x, top, x + 32, bottom), (36, 58, 70))
    box((210, 40, 270, 76), (150, 178, 192))
    box((239, 40, 241, 76), (232, 228, 218))
    dot((276, 130, 284, 138), (206, 170, 96))
    box((318, 74, 340, 110), (40, 40, 42))  # the lamp and the bell
    box((322, 79, 336, 104), (255, 214, 140))
    box((146, 108, 164, 132), (60, 60, 62))
    dot((150, 115, 160, 125), (30, 30, 32))
    box((150, 204, 330, 218), (170, 166, 160))  # steps, path, mat
    box((128, 218, 352, 232), (146, 142, 138))
    box((0, 232, W, H), (96, 92, 88))
    box((214, 210, 268, 219), (110, 84, 58))
    box((310, 170, 366, 218), (176, 132, 84))  # a parcel
    box((334, 170, 342, 218), (206, 184, 140))
    box((310, 170, 366, 179), (190, 148, 100))
    box((86, 184, 124, 222), (150, 92, 62))  # a plant
    for _ in range(150):
        x, y, g = rnd.gauss(105, 14), rnd.gauss(160, 17), rnd.randint(80, 140)
        dot((x - 7, y - 5, x + 7, y + 5), (g // 2, g, g // 2))
    small = im.resize((W, H), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(0.6))
    raw = small.tobytes()
    pixels = bytearray()
    for i in range(0, len(raw), 3):
        r, g, b = (max(0, min(255, c + rnd.randint(-4, 4))) for c in raw[i : i + 3])
        pixels += struct.pack("<H", (r >> 3) << 11 | (g >> 2) << 5 | b >> 3)
    return struct.pack("<BBHHHHH", 0x19, 0x12, 0, W, H, W * 2, 0) + bytes(pixels)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("shots", type=Path)
    parser.add_argument("harness", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        doc, state, assets = Path(tmp, "doc.json"), Path(tmp, "state.json"), Path(tmp, "assets")
        assets.mkdir()
        Path(assets, "porch.bin").write_bytes(porch())
        for shot in sorted(args.shots.glob("*.json")):
            screen = json.loads(shot.read_text("utf-8"))
            document = screen["document"]
            if "globals" in document:
                document = {**document, "globals": CLOCK}
            doc.write_text(json.dumps(document), "utf-8")
            state.write_text(json.dumps({**screen["state"], "porch": LINK}), "utf-8")
            size = f"{screen['w']}x{screen['h']}"
            command = [args.harness, "--doc", doc, "--state", state, "--size", size, "--dpi", str(screen["dpi"])]
            command += ["--tick", "3000", "--assets", assets, "--out", args.out / f"{shot.stem}.png"]
            run = subprocess.run(command, capture_output=True, text=True, check=False)
            if run.returncode or '"refused":0' not in run.stderr:
                failed += 1
                print(f"{shot.name}: {run.stderr[-400:]}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
