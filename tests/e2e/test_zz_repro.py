"""Reproduction (not committed): what each surface shows when a camera stops giving new pictures."""

import time

from .fixtures import wait_for
from .test_camera_tile import CORNER, colours, keep, shows_the_scene
from .test_virtual_panel import ChromePanel, chrome, open_page  # noqa: F401
from .touch import tap

CAM = "camera.fake_nursery"
SPEC = {"title": "Nursery", "tiles": [{"entity": CAM, "size": "2x2"}]}
WAIT = 75


def sample(canvas, where, label, seconds=WAIT):
    seen = []
    start = time.monotonic()
    for at in (20, 45, seconds):
        time.sleep(max(0, at - (time.monotonic() - start)))
        seen.append(colours(canvas, where))
    print(f"SEEN {label}: colours at 20/45/{seconds}s = {seen}")


def reset(ha):
    ha.call("fake_camera.set", entity_id=CAM, scenario="still", scene="nursery")


def fail(ha):
    ha.call("fake_camera.set", entity_id=CAM, scenario="flaky", every=1)


def run(stack, ha, chrome, lang):
    ha.ws(type="config/core/update", language=lang)
    for case in ("tile", "full", "alert", "frozen_tile", "frozen_full", "stop"):
        reset(ha)
        p = ChromePanel(stack, ha, chrome)
        try:
            canvas = p.page.locator("lumilang-panel canvas").first
            wait_for(lambda: p.page.locator("lumilang-panel canvas").count(), "glass", 60)
            where = CORNER
            if case == "alert":
                ha.call("lumilang.show", device_id=p.device_id, spec={"title": "L", "tiles": ["light.kitchen"]})
                time.sleep(3)
                ha.call("lumilang.alert", device_id=p.device_id, title="Door", camera=CAM, timeout=600)
                where = (0.2, 0.2, 0.6, 0.6)
                time.sleep(6)
            else:
                ha.call("lumilang.show", device_id=p.device_id, spec=SPEC)
                shows_the_scene(canvas, case, CORNER)
                if case.endswith("full"):
                    box = canvas.bounding_box()
                    tap(p.page, box["x"] + box["width"] * 0.15, box["y"] + box["height"] * 0.2)
                    time.sleep(3)
                    where = (0.0, 0.0, 1.0, 1.0)
            keep(p.page, f"{lang}-{case}-before.png")
            print(f"SEEN {lang} {case} before: {colours(canvas, where)}")
            if case in ("tile", "full", "alert"):
                fail(ha)
            if case == "stop":
                stack.stop_ha() if hasattr(stack, "stop_ha") else stack.procs[0].terminate()
            sample(canvas, where, f"{lang} {case}", 100 if case.startswith("frozen") else WAIT)
            keep(p.page, f"{lang}-{case}-after.png")
            print(f"SEEN {lang} {case} state: " + str({k: (v[-24:] if isinstance(v, str) else v) for k, v in p.state.items()}))
        finally:
            if case != "stop":
                p.close()


def test_repro_en(stack, ha, chrome):  # noqa: F811
    run(stack, ha, chrome, "en")
