"""The fake cameras' scenes: draw_scenes.py draws the same pixels every run, and the committed PNGs are them."""

from __future__ import annotations

import importlib.util
import io
from pathlib import Path

from PIL import Image
import pytest

HERE = Path(__file__).resolve().parents[1] / "harness/config/custom_components/fake_camera"
_spec = importlib.util.spec_from_file_location("draw_scenes", HERE / "draw_scenes.py")
draw_scenes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(draw_scenes)


def png(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


@pytest.mark.parametrize("name", sorted(draw_scenes.SCENES))
def test_scene_is_deterministic_and_committed(name):
    draw = draw_scenes.SCENES[name]
    first, again = draw(), draw()
    assert png(first) == png(again)
    with Image.open(HERE / "scenes" / f"{name}.png") as committed:
        assert (committed.mode, committed.size) == (first.mode, first.size)
        assert committed.tobytes() == first.tobytes(), f"run draw_scenes.py: scenes/{name}.png is stale"
