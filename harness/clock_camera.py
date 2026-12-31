"""A camera that shows the time it was filmed at, and a reader that measures how often and how late its pictures arrive.

Every frame carries the clock in tenths of a second, in digits for a person and as a bar of black and white cells for
`read`, so a picture that went through Home Assistant and a panel's link still says how old it is.

    python harness/clock_camera.py serve [--port 8090] [--delay 2.5]         # /snapshot (JPEG) and /stream (MJPEG)
    python harness/clock_camera.py push rtsp://127.0.0.1:8554/clock --gop 5  # H.264, a keyframe every 5 s (ffmpeg)
    python harness/clock_camera.py watch URL [--panel 480x480] [--seconds 180]

`watch` asks a URL for pictures one after the other and prints the interval between new ones and their age. With
`--panel` it asks a panel's camera link as the firmware does (plugins/lumilang-remote: size and format in the query,
If-None-Match, Retry-After, else a wait that doubles from 0.5 s); the link of a design's camera is in the state Home
Assistant sends the panel. Both clocks must agree: run it where the camera runs, or in time with it.
Needs Pillow; `push` needs an ffmpeg with libx264 ($FFMPEG).
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
import contextlib
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
from itertools import pairwise
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request

from PIL import Image, ImageDraw, ImageFont

TICKS = 10  # a second
BITS, CHECK = 24, 8  # the tick modulo 2**24 (19 days), and a check byte
CELLS = 2 + BITS + CHECK  # white, black, then the bits, the highest first
BAR = 0.12  # of the height, at the bottom
RETRY_S, RETRY_MOST_S = 0.5, 60.0  # the firmware's CAMERA_RETRY_MS and CAMERA_NO_ROOM_MS


def _check(value: int) -> int:
    return (value * 0x9E3779B1 >> 12) & 0xFF


def draw(now: float, size: tuple[int, int] = (1280, 720)) -> Image.Image:
    """The frame filmed at `now` (seconds since 1970)."""
    width, height = size
    tick = int(now * TICKS)
    picture = Image.new("RGB", size, (24, 40, 64))
    pen = ImageDraw.Draw(picture)
    words = time.strftime("%H:%M:%S", time.gmtime(tick // TICKS)) + f".{tick % TICKS}"
    pen.text((width / 2, height * 0.42), words, "white", ImageFont.load_default(height * 0.24), anchor="mm")
    x = width * (tick % (4 * TICKS)) / (4 * TICKS)  # something that moves, so the encoder has work
    pen.rectangle((x, height * 0.72, x + width / 40, height * 0.8), fill=(240, 160, 32))
    value = tick % (1 << BITS)
    word = (0b10 << BITS + CHECK) | (value << CHECK) | _check(value)
    for cell in range(CELLS):
        shade = "white" if word >> (CELLS - 1 - cell) & 1 else "black"
        left, right = round(cell * width / CELLS), round((cell + 1) * width / CELLS)
        pen.rectangle((left, height * (1 - BAR), right, height), fill=shade)
    return picture


def filmed(picture: Image.Image, near: float) -> float | None:
    """When a whole picture of the camera was filmed, the time nearest to `near`; None without a readable bar."""
    grey = picture.convert("L")
    y = min(grey.height - 1, int(grey.height * (1 - BAR / 2)))
    word = 0
    for cell in range(CELLS):
        word = word << 1 | (grey.getpixel((int((cell + 0.5) * grey.width / CELLS), y)) > 127)
    value, check = word >> CHECK & (1 << BITS) - 1, word & 0xFF
    if word >> BITS + CHECK != 0b10 or check != _check(value):
        return None
    span = 1 << BITS
    tick = value + round((near * TICKS - value) / span) * span
    return tick / TICKS


def opened(body: bytes) -> Image.Image:
    """A JPEG, or the raw picture a panel gets (an LVGL v9 header and RGB565)."""
    if body[:2] != b"\x19\x12":
        return Image.open(io.BytesIO(body))
    width, height, stride = (int.from_bytes(body[i : i + 2], "little") for i in (4, 6, 8))
    return Image.frombytes("RGB", (width, height), body[12:], "raw", "BGR;16", stride, 1)


@dataclass
class Take:
    """What a watch saw."""

    began: float = field(default_factory=time.time)
    arrived: list[float] = field(default_factory=list)  # new pictures: when the last byte was there
    ages: list[float] = field(default_factory=list)
    fetches: list[float] = field(default_factory=list)  # s each request took
    answers: dict[int, int] = field(default_factory=dict)
    unread: int = 0

    def note(self, body: bytes, last: float | None) -> float | None:
        now = time.time()
        at = filmed(opened(body), now)
        if at is None:
            self.unread += 1
        elif at != last:
            self.arrived.append(now)
            self.ages.append(now - at)
        return at or last

    def summary(self) -> dict[str, object]:
        came = [b - a for a, b in pairwise(self.arrived)]
        gaps = sorted(came)
        # A picture stands until the next one is there: the oldest it gets on the glass.
        stood = [age + gap for age, gap in zip(self.ages, came, strict=False)]
        out: dict[str, object] = {"seconds": round(time.time() - self.began), "pictures": len(self.arrived)}
        if gaps:
            out["interval"] = _spread(gaps)
            out["age"] = _spread(sorted(self.ages))
            out["oldest_shown"] = round(max(stood), 1)
        return out | {"fetch": _spread(sorted(self.fetches)), "answers": self.answers, "unread": self.unread}


def _spread(values: list[float]) -> dict[str, float]:
    if not values:
        return {}
    p90 = values[min(len(values) - 1, int(len(values) * 0.9))]
    return {"median": round(statistics.median(values), 2), "p90": round(p90, 2), "most": round(values[-1], 2)}


def watch(link: Callable[[], str], seconds: float, panel: tuple[int, int] | None, fmt: str = "jpeg") -> Take:
    """Ask `link()` for pictures for `seconds`; with `panel`, as the firmware asks for a box of that size."""
    take, etag, last, wait, ends = Take(), "", None, 0.0, time.monotonic() + seconds
    while time.monotonic() < ends:
        if not (url := link()):  # no picture, a panel is told
            time.sleep(0.5)
            continue
        if panel:
            url += f"{'&' if '?' in url else '?'}w={panel[0]}&h={panel[1]}&fmt={fmt}"
        asked = time.monotonic()
        status, headers, body = 0, {}, b""
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers={"If-None-Match": etag} if etag else {}), timeout=15
            ) as answer:
                status, headers, body = answer.status, answer.headers, answer.read()
        except urllib.error.HTTPError as err:
            status, headers = err.code, err.headers
        except OSError:
            pass
        take.fetches.append(time.monotonic() - asked)
        take.answers[status] = take.answers.get(status, 0) + 1
        if status == 200:
            last = take.note(body, last)
            etag = headers.get("ETag", "") if panel else ""
        retry = headers.get("Retry-After", "")
        if status == 200 or retry.isdigit():
            wait, pause = 0.0, float(retry) if retry.isdigit() else 0.0
        else:
            wait = pause = min(RETRY_MOST_S, wait * 2 or RETRY_S)
        time.sleep(max(pause, 0.05))  # a panel draws the picture before it asks for the next
    return take


def serve(port: int, size: tuple[int, int], fps: float, delay: float) -> None:
    """`/snapshot` and `/stream`; each connection waits `delay` s first, as a camera that has to be dialled does."""

    def jpeg() -> bytes:
        out = io.BytesIO()
        draw(time.time(), size).save(out, "JPEG", quality=80)
        return out.getvalue()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path not in ("/snapshot", "/stream"):
                self.send_error(404)
                return
            time.sleep(delay)
            self.send_response(200)
            if self.path == "/snapshot":
                body = jpeg()
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                while True:
                    body = jpeg()
                    head = f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {len(body)}\r\n\r\n"
                    self.wfile.write(head.encode() + body + b"\r\n")
                    time.sleep(1 / fps)

        def log_message(self, *_args: object) -> None:
            pass

    ThreadingHTTPServer(("", port), Handler).serve_forever()


def push(target: str, size: tuple[int, int], fps: int, gop: float) -> int:
    """H.264 to `target` (rtsp://, or a file) with a keyframe every `gop` s, until stopped."""
    out = ["-f", "rtsp", "-rtsp_transport", "tcp"] if target.startswith("rtsp:") else []
    ffmpeg = subprocess.Popen(
        [
            *(os.environ.get("FFMPEG", "ffmpeg"), "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24"),
            *("-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "ultrafast"),
            *("-tune", "zerolatency", "-pix_fmt", "yuv420p", "-profile:v", "baseline", "-b:v", "2M"),
            *("-g", str(round(gop * fps)), "-keyint_min", str(round(gop * fps)), "-sc_threshold", "0"),
            *(*out, target),
        ],
        stdin=subprocess.PIPE,
    )
    assert ffmpeg.stdin
    due = time.time()
    with contextlib.suppress(BrokenPipeError):
        while ffmpeg.poll() is None:
            ffmpeg.stdin.write(draw(time.time(), size).tobytes())
            due = max(due + 1 / fps, time.time() - 1)
            time.sleep(max(0.0, due - time.time()))
    return ffmpeg.wait()


def _size(text: str) -> tuple[int, int]:
    width, height = text.split("x")
    return int(width), int(height)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("serve", "push"):
        one = sub.add_parser(name)
        one.add_argument("--size", type=_size, default=(1280, 720))
        one.add_argument("--fps", type=int, default=10)
    sub.choices["serve"].add_argument("--port", type=int, default=8090)
    sub.choices["serve"].add_argument("--delay", type=float, default=0.0, help="s before a connection's first byte")
    sub.choices["push"].add_argument("target")
    sub.choices["push"].add_argument("--gop", type=float, default=2.0, help="s between two keyframes")
    one = sub.add_parser("watch")
    one.add_argument("url")
    one.add_argument("--seconds", type=float, default=180)
    one.add_argument("--panel", type=_size, help="ask as a panel does, for a picture of this size")
    one.add_argument("--fmt", choices=("jpeg", "raw"), default="jpeg")
    args = parser.parse_args()
    if args.command == "serve":
        serve(args.port, args.size, args.fps, args.delay)
    elif args.command == "push":
        return push(args.target, args.size, args.fps, args.gop)
    else:
        print(json.dumps(watch(lambda: args.url, args.seconds, args.panel, args.fmt).summary()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
