"""The fake cameras' still scenes, drawn from nothing but Pillow and a seed (no photos, no licences).

    python3 harness/config/custom_components/fake_camera/draw_scenes.py   # rewrites scenes/*.png

Only exact primitives (shapes, blur, resize, seeded bytes), so the same Pillow draws the same pixels;
tests/test_fake_camera.py holds the committed PNGs to that.
"""

from __future__ import annotations

from collections.abc import Callable
from itertools import pairwise
import math
from pathlib import Path
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent / "scenes"
Size = tuple[int, int]


def gradient(size: Size, stops: list[tuple[float, tuple[int, ...]]]) -> Image.Image:
    """Top-to-bottom through (position 0..1, colour) stops."""
    w, h = size
    img = Image.new("RGB", size)
    draw = ImageDraw.Draw(img)
    for y in range(h):
        t = y / (h - 1)
        (t0, c0), (t1, c1) = next((a, b) for a, b in pairwise(stops) if t <= b[0])
        f = (t - t0) / (t1 - t0)
        draw.line([(0, y), (w, y)], fill=tuple(round(a + (b - a) * f) for a, b in zip(c0, c1, strict=True)))
    return img


def glow(img: Image.Image, box: tuple[int, int, int, int], colour: tuple[int, int, int], blur: float) -> Image.Image:
    """Light added over `box`, softened by `blur`."""
    mask = Image.new("L", img.size)
    ImageDraw.Draw(mask).ellipse(box, fill=255)
    light = Image.composite(
        Image.new("RGB", img.size, colour), Image.new("RGB", img.size), mask.filter(ImageFilter.GaussianBlur(blur))
    )
    return ImageChops.screen(img, light)


def shade(img: Image.Image, shape: Callable[[ImageDraw.ImageDraw], None], depth: int, blur: float) -> Image.Image:
    """A soft shadow: whatever `shape` draws, darkened by `depth` of 255."""
    mask = Image.new("L", img.size)
    shape(ImageDraw.Draw(mask))
    mask = mask.filter(ImageFilter.GaussianBlur(blur)).point(lambda v: v * depth // 255)
    return Image.composite(Image.new(img.mode, img.size), img, mask)


def vignette(img: Image.Image, strength: int) -> Image.Image:
    """Darker towards the corners."""
    edge = Image.radial_gradient("L").resize(img.size, Image.Resampling.BILINEAR)
    return Image.composite(Image.new(img.mode, img.size), img, edge.point(lambda v: max(0, v - 90) * strength // 165))


def grain(img: Image.Image, seed: int, amount: float) -> Image.Image:
    rng = random.Random(seed)
    noise = Image.frombytes("L", img.size, rng.randbytes(img.size[0] * img.size[1]))
    return Image.blend(img, noise.convert(img.mode), amount)


def hills(size: Size, base: float, waves: list[tuple[float, float, float]]) -> list[tuple[float, float]]:
    """A ridge polygon: `base` of the height, plus (amplitude, period, phase) sines."""
    w, h = size
    ridge = [(x, h * base - sum(a * math.sin(x / p + ph) for a, p, ph in waves)) for x in range(0, w + 8, 8)]
    return [(0, h), *ridge, (w, h)]


def garden(size: Size = (960, 540)) -> Image.Image:
    """A garden at dusk: a gradient sky, a low sun, three ridges of hills, and a few trees against it."""
    w, h = size
    img = gradient(size, [(0, (24, 26, 64)), (0.35, (92, 64, 118)), (0.62, (236, 138, 92)), (1, (250, 196, 128))])
    rng = random.Random(7)
    draw = ImageDraw.Draw(img)
    for _ in range(40):
        x, y = rng.randrange(w), rng.randrange(int(h * 0.3))
        draw.point((x, y), fill=(220, 220, 240))
    img = glow(img, (560, 250, 720, 410), (255, 170, 90), 50)
    ImageDraw.Draw(img).ellipse((612, 302, 668, 358), fill=(255, 226, 170))
    for base, waves, colour, blur in (
        (0.66, [(26, 90, 0.3), (12, 37, 1.1)], (150, 96, 120), 2),
        (0.74, [(22, 70, 2.0), (9, 29, 0.4)], (88, 62, 96), 1),
        (0.84, [(16, 110, 4.1), (7, 23, 2.2)], (36, 36, 54), 0),
    ):
        layer = Image.new("L", size)
        ImageDraw.Draw(layer).polygon(hills(size, base, waves), fill=255)
        img = Image.composite(Image.new("RGB", size, colour), img, layer.filter(ImageFilter.GaussianBlur(blur)))
    draw = ImageDraw.Draw(img)
    for x, top, width in ((120, 300, 56), (190, 350, 40), (790, 320, 50), (850, 360, 34), (400, 390, 28)):
        foot = h * 0.84 + 12
        draw.rectangle((x - 3, foot - 30, x + 3, foot), fill=(20, 18, 24))
        for i in range(3):
            y0 = top + i * (foot - 30 - top) / 3
            half = width * (0.55 + 0.25 * i)
            draw.polygon(
                [(x, y0), (x - half, y0 + (foot - top) / 2.2), (x + half, y0 + (foot - top) / 2.2)], fill=(20, 22, 30)
            )
    return grain(vignette(img, 110), 11, 0.035)


def front_door(size: Size = (960, 540)) -> Image.Image:
    """A front porch in the evening: a panelled door, a lit wall lamp, a stone path and soft shadows."""
    w, h = size
    img = gradient(size, [(0, (118, 112, 104)), (1, (84, 80, 76))])
    draw = ImageDraw.Draw(img)
    for y in range(0, 430, 22):  # clapboard
        draw.line([(0, y), (w, y)], fill=(70, 66, 62), width=2)
        draw.line([(0, y + 2), (w, y + 2)], fill=(132, 126, 118))
    draw.rectangle((0, 430, w, h), fill=(96, 74, 58))  # porch boards
    for x in range(-200, w + 200, 64):
        draw.line([(x, 430), (x + (x - w / 2) * 0.35, h)], fill=(74, 56, 44), width=2)
    draw.polygon([(420, 540), (540, 540), (515, 470), (445, 470)], fill=(128, 124, 118))  # path
    for sx, sy in ((440, 500), (490, 520), (460, 482), (505, 492)):
        draw.ellipse((sx - 16, sy - 7, sx + 16, sy + 7), outline=(104, 100, 96), width=2)
    img = shade(img, lambda d: d.rectangle((390, 110, 600, 470)), 150, 18)  # the recess around the door
    draw = ImageDraw.Draw(img)
    draw.rectangle((396, 104, 564, 470), fill=(226, 222, 212))  # trim
    draw.rectangle((410, 118, 550, 470), fill=(34, 74, 84))  # door
    for x0, y0, x1, y1 in ((426, 136, 474, 268), (486, 136, 534, 268), (426, 290, 474, 450), (486, 290, 534, 450)):
        draw.rectangle((x0, y0, x1, y1), fill=(28, 62, 72))
        draw.line([(x0, y1), (x1, y1), (x1, y0)], fill=(52, 98, 110), width=2)
    draw.ellipse((524, 294, 536, 306), fill=(214, 176, 92))
    draw.rectangle((396, 462, 564, 472), fill=(150, 146, 140))  # sill
    for cx in (330, 640):  # planters
        draw.rectangle((cx - 36, 400, cx + 36, 468), fill=(60, 52, 48))
        for dx, dy, r in ((-22, 382, 26), (18, 376, 30), (0, 356, 24)):
            draw.ellipse((cx + dx - r, dy - r, cx + dx + r, dy + r), fill=(38, 70, 44))
    img = shade(img, lambda d: d.polygon([(600, 190), (700, 470), (760, 470), (640, 190)]), 90, 24)  # lamp's cast
    img = glow(img, (560, 110, 740, 330), (255, 176, 88), 46)
    draw = ImageDraw.Draw(img)
    draw.rectangle((636, 196, 664, 238), fill=(40, 36, 32))  # lamp
    draw.rectangle((641, 204, 659, 232), fill=(255, 214, 140))
    draw.polygon([(630, 196), (670, 196), (650, 184)], fill=(40, 36, 32))
    return grain(vignette(img, 140), 23, 0.04)


# A 5x7 font for the timestamp, so no font file or FreeType decides its pixels.
GLYPHS = {
    "0": "01110100011001110101110011000101110",
    "1": "00100011000010000100001000010001110",
    "2": "01110100010000100010001000100011111",
    "3": "11111000100010000010000011000101110",
    "4": "00010001100101010010111110001000010",
    "5": "11111100001111000001000011000101110",
    "6": "00110010001000011110100011000101110",
    "7": "11111000010001000100010000100001000",
    "8": "01110100011000101110100011000101110",
    "9": "01110100011000101111000010001001100",
    ":": "00000011000110000000011000110000000",
    "-": "00000000000000011111000000000000000",
    " ": "0" * 35,
    "I": "01110001000010000100001000010001110",
    "R": "11110100011000111110101001001010001",
}


def text(draw: ImageDraw.ImageDraw, xy: tuple[int, int], line: str, scale: int, fill: int) -> None:
    x, y = xy
    for ch in line:
        bits = GLYPHS[ch]
        for i, bit in enumerate(bits):
            if bit == "1":
                px, py = x + (i % 5) * scale, y + (i // 5) * scale
                draw.rectangle((px, py, px + scale - 1, py + scale - 1), fill=fill)
        x += 6 * scale


def nursery(size: Size = (640, 480)) -> Image.Image:
    """A baby monitor's night vision: an empty cot seen from above at an angle, a blanket, a mobile, IR glare."""
    w, h = size
    img = Image.new("L", size, 52)
    draw = ImageDraw.Draw(img)
    for y in range(0, h, 40):  # floorboards
        draw.line([(0, y), (w, y + 60)], fill=46, width=2)
    img = shade(img, lambda d: d.polygon([(150, 150), (540, 130), (600, 420), (120, 450)]), 170, 30)  # under the cot
    draw = ImageDraw.Draw(img)
    far = [(170, 120), (500, 104)]
    near = [(120, 390), (560, 372)]
    draw.polygon([far[0], far[1], near[1], near[0]], fill=112)  # mattress
    blanket = [(250, 220), (520, 206), (548, 370), (230, 382)]
    draw.polygon(blanket, fill=160)
    for i in range(1, 5):  # folds
        y = 230 + i * 30
        draw.arc((230, y - 20, 540, y + 26), 200, 340, fill=118, width=4)
    draw.ellipse((200, 150, 290, 200), fill=176)  # pillow
    img = img.filter(ImageFilter.GaussianBlur(1.2))
    draw = ImageDraw.Draw(img)
    for (x0, y0), (x1, y1), lift in ((far[0], far[1], 70), (near[0], near[1], 80)):
        top = [(x0, y0 - lift), (x1, y1 - lift)]
        draw.line(top, fill=226, width=10)
        for i in range(0, 17):
            t = i / 16
            bx, by = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            draw.line([(bx, by), (bx, by - lift)], fill=214, width=6)
    for (x0, y0), (x1, y1) in ((far[0], near[0]), (far[1], near[1])):
        draw.line([(x0, y0 - 70), (x1, y1 - 80)], fill=226, width=10)
    draw.line([(330, 0), (330, 40)], fill=180, width=3)  # the mobile
    draw.line([(250, 40), (410, 36)], fill=200, width=4)
    for x, drop in ((260, 60), (300, 84), (360, 72), (402, 56)):
        draw.line([(x, 38), (x, 38 + drop)], fill=170, width=1)
        draw.ellipse((x - 11, 38 + drop, x + 11, 60 + drop), fill=236)
    light = Image.radial_gradient("L").resize(size, Image.Resampling.BILINEAR).point(lambda v: max(0, 110 - v))
    img = ImageChops.add(img, light.filter(ImageFilter.GaussianBlur(20)))  # IR glare, overexposed centre
    img = grain(vignette(img, 170), 31, 0.1)
    draw = ImageDraw.Draw(img)
    text(draw, (14, 14), "2026-01-01 03:14:07", 2, 232)
    text(draw, (w - 40, 14), "IR", 2, 232)
    return img


SCENES: dict[str, Callable[[], Image.Image]] = {"garden": garden, "front_door": front_door, "nursery": nursery}


def main() -> None:
    HERE.mkdir(exist_ok=True)
    for name, draw in SCENES.items():
        draw().save(HERE / f"{name}.png", optimize=True)
        print(HERE / f"{name}.png")


if __name__ == "__main__":
    main()
