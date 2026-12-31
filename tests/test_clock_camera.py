"""harness/clock_camera.py, the camera a picture's age is read from."""

import importlib.util
import io
from pathlib import Path
import sys

import pytest

from custom_components.lumilang import camera_feed

spec = importlib.util.spec_from_file_location("clock_camera", Path(__file__).parents[1] / "harness/clock_camera.py")
clock_camera = importlib.util.module_from_spec(spec)
sys.modules["clock_camera"] = clock_camera
spec.loader.exec_module(clock_camera)

NOW = 1_798_722_000.37


@pytest.mark.parametrize("box", [(480, 480), (320, 240), (800, 480), (240, 135)])
@pytest.mark.parametrize("fmt", ["raw", "jpeg"])
def test_a_picture_a_panel_gets_says_when_it_was_filmed(box, fmt):  # @req HA-303
    film = io.BytesIO()
    clock_camera.draw(NOW).save(film, "JPEG", quality=70)
    body, _etag = camera_feed._encode(film.getvalue(), box, "contain", (0.5, 0.5), (fmt,))[fmt]
    assert clock_camera.filmed(clock_camera.opened(body), NOW + 25) == pytest.approx(NOW, abs=0.1)


def test_a_picture_without_the_bar_has_no_age():
    from PIL import Image

    assert clock_camera.filmed(Image.new("RGB", (480, 270), "white"), NOW) is None
