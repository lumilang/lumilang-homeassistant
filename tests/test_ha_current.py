"""HA-139: the workflows name the Home Assistant versions harness/stack.py pins; the freshness check judges them."""

import importlib.util
from pathlib import Path
import re
import sys
import types

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
sys.modules.setdefault("websocket", types.ModuleType("websocket"))
import stack  # noqa: E402

spec = importlib.util.spec_from_file_location("ha_current", ROOT / "scripts" / "ha_current.py")
ha_current = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ha_current)


def index(*versions):
    return {"releases": {v: [{"yanked": y}] for v, y in versions}}


def test_the_pinned_versions_have_images():
    assert {stack.MINIMUM, stack.PREVIOUS, stack.LATEST} <= set(stack.HA_IMAGES)
    assert stack.NEWEST == stack.LATEST and stack.HA_IMAGES[stack.LATEST] == stack.NEWEST_IMAGE


def test_the_workflows_run_the_pinned_versions():
    e2e = (ROOT / ".github/workflows/e2e.yml").read_text()
    nightly, pull = re.findall(r"'(\[\{\"ha\".*?\}\])'", e2e)
    # Each version runs in two parts (tests/e2e/split.json): the version list is the versions in order, once each.
    assert list(dict.fromkeys(re.findall(r'"ha":"([^"]+)"', nightly))) == [stack.MINIMUM, stack.PREVIOUS, stack.LATEST]
    assert list(dict.fromkeys(re.findall(r'"ha":"([^"]+)"', pull))) == [stack.MINIMUM, stack.LATEST]
    assert re.findall(r'"part":"([^"]+)"', pull) == ["a", "b"] * 2
    assert re.findall(r'"part":"([^"]+)"', nightly) == ["a", "b"] * 3
    soak = (ROOT / ".github/workflows/soak.yml").read_text()
    assert f'ha: ["{stack.MINIMUM}", "{stack.PREVIOUS}", "{stack.LATEST}"]' in soak
    assert f"homeassistant=={stack.LATEST} " in (ROOT / ".github/workflows/store-e2e.yml").read_text()


def test_a_newer_month_fails_and_a_patch_does_not():
    out = index(("2026.12.4", False), ("2027.1.0", False), ("2027.2.0b1", False))
    ok, said = ha_current.verdict(out, "2026.12.4")
    assert not ok and "2027.1.0" in said
    assert ha_current.verdict(index(("2026.12.4", False), ("2026.12.5", False)), "2026.12.4")[0]
    assert ha_current.verdict(index(("2026.12.4", False)), "2026.12.4")[0]


def test_a_yanked_release_does_not_count():
    assert ha_current.verdict(index(("2026.12.4", False), ("2027.1.0", True)), "2026.12.4")[0]
