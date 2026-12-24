"""Simulated IP cameras, each MJPEG at <prefix>/stream and JPEG at <prefix>/snapshot.

- "" (/stream): a drawn panorama panned left and right. Drawn once; a frame is a crop + JPEG encode, shared by all
  clients and only made while someone is watching (at most FPS per second), so an idle camera costs no CPU.
- "/bunny": Big Buck Bunny (c) Blender Foundation, CC BY 3.0, peach.blender.org - JPEG frames pre-transcoded into
  BUNNY_DIR by the pod's init container, played in a loop; serving one is a file read, no encode.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import math
import os
from pathlib import Path
import random
import threading
import time

from PIL import Image, ImageDraw, ImageFilter

W, H = int(os.environ.get("WIDTH", 640)), int(os.environ.get("HEIGHT", 360))
PANO_W = W * 5 // 2
FPS = float(os.environ.get("FPS", 10))
SWEEP_S = float(os.environ.get("SWEEP_S", 20))  # one way, left to right
BOUNDARY = "frame"


def draw_panorama() -> Image.Image:
    rnd = random.Random(7)
    img = Image.new("RGB", (PANO_W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):  # sky to horizon
        t = y / H
        d.line([(0, y), (PANO_W, y)], fill=(int(70 + 120 * t), int(130 + 90 * t), int(210 + 30 * t)))
    d.ellipse((PANO_W * 0.7, 40, PANO_W * 0.7 + 60, 100), fill=(255, 236, 160))  # sun
    for _ in range(14):  # clouds
        x, y = rnd.randrange(PANO_W), rnd.randrange(20, 120)
        for _ in range(5):
            dx, dy, r = rnd.randrange(-40, 40), rnd.randrange(-10, 10), rnd.randrange(18, 34)
            d.ellipse((x + dx - r, y + dy - r // 2, x + dx + r, y + dy + r // 2), fill=(245, 248, 252))
    img = img.filter(ImageFilter.GaussianBlur(1.5))
    d = ImageDraw.Draw(img)
    for base, amp, col in ((H * 0.55, 40, (90, 140, 110)), (H * 0.68, 28, (70, 150, 70))):  # hills
        pts = [
            (x, base - amp * (0.5 + 0.5 * math.sin(x / 140 + amp) * math.cos(x / 310))) for x in range(0, PANO_W + 8, 8)
        ]
        d.polygon([(0, H), *pts, (PANO_W, H)], fill=col)
    d.rectangle((0, int(H * 0.8), PANO_W, H), fill=(60, 120, 50))  # lawn
    d.rectangle((0, int(H * 0.86), PANO_W, int(H * 0.9)), fill=(170, 150, 120))  # path
    hx = PANO_W // 3  # house
    d.rectangle((hx, int(H * 0.5), hx + 180, int(H * 0.82)), fill=(210, 190, 160))
    d.polygon([(hx - 15, int(H * 0.5)), (hx + 90, int(H * 0.33)), (hx + 195, int(H * 0.5))], fill=(150, 60, 50))
    d.rectangle((hx + 75, int(H * 0.66), hx + 105, int(H * 0.82)), fill=(90, 60, 40))
    for wx in (hx + 20, hx + 130):
        d.rectangle((wx, int(H * 0.57), wx + 32, int(H * 0.66)), fill=(140, 190, 230), outline=(255, 255, 255), width=3)
    for i in range(18):  # trees
        x = 40 + i * PANO_W // 18 + rnd.randrange(-30, 30)
        if hx - 40 < x < hx + 220:
            continue
        top, r = int(H * 0.8) - rnd.randrange(90, 150), rnd.randrange(26, 42)
        d.rectangle((x - 5, top + r, x + 5, int(H * 0.82)), fill=(100, 70, 40))
        d.ellipse((x - r, top - r, x + r, top + r + 10), fill=(40, 110 + rnd.randrange(40), 50))
    for x in range(0, PANO_W, 24):  # fence
        d.rectangle((x, int(H * 0.76), x + 6, int(H * 0.84)), fill=(235, 230, 220))
    d.rectangle((0, int(H * 0.78), PANO_W, int(H * 0.79)), fill=(235, 230, 220))
    return img


PANO = draw_panorama()
_lock = threading.Lock()
_frame, _frame_at = b"", 0.0


def frame() -> bytes:
    """The current JPEG; re-encoded at most FPS times a second however many clients ask."""
    global _frame, _frame_at
    with _lock:
        now = time.time()
        if now - _frame_at >= 1 / FPS:
            pos = (1 - math.cos(math.pi * now / SWEEP_S)) / 2  # 0..1..0, eased at both ends
            x = round(pos * (PANO_W - W))
            img = PANO.crop((x, 0, x + W, H))
            ImageDraw.Draw(img).text(
                (8, H - 18), time.strftime("%Y-%m-%d %H:%M:%S") + "  SIM CAM", fill=(255, 255, 255)
            )
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=75)
            _frame, _frame_at = buf.getvalue(), now
        return _frame


BUNNY = sorted(Path(os.environ.get("BUNNY_DIR", "/frames")).glob("*.jpg"))
BUNNY_FPS = float(os.environ.get("BUNNY_FPS", 10))


def bunny_frame() -> bytes:
    return BUNNY[int(time.time() * BUNNY_FPS) % len(BUNNY)].read_bytes()


SOURCES = {"": (frame, FPS)}
if BUNNY:
    SOURCES["/bunny"] = (bunny_frame, BUNNY_FPS)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/healthz":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")
            return
        prefix, _, leaf = path.rpartition("/")
        if prefix not in SOURCES or leaf not in ("stream", "snapshot"):
            self.send_error(404)
            return
        get, fps = SOURCES[prefix]
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        if leaf == "snapshot":
            jpg = get()
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(jpg)))
            self.end_headers()
            self.wfile.write(jpg)
            return
        self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}")
        self.end_headers()
        try:
            while True:
                jpg = get()
                self.wfile.write(
                    f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpg)}\r\n\r\n".encode()
                    + jpg
                    + b"\r\n"
                )
                time.sleep(1 / fps)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer(("", int(os.environ.get("PORT", 8080))), Handler).serve_forever()
