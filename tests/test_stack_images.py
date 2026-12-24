"""The e2e stack fetches a pinned image by building it alone, so a node's shared BuildKit serves it (stack.py)."""

import os
from pathlib import Path
import sys
import types

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "harness"))
# ha.py's client; harness/requirements.txt, not the unit tests'
sys.modules.setdefault("websocket", types.ModuleType("websocket"))
import stack  # noqa: E402


def fake_docker(tmp_path, monkeypatch, build_status):
    """A docker that finds an image only once it was built or tagged, and logs every call with its stdin."""
    log, have = tmp_path / "log", tmp_path / "have"
    script = f"""#!/bin/sh
echo "docker $*" >> {log}
case "$1 $2" in
  "image inspect") grep -qx "$3" {have} 2>/dev/null; exit $? ;;
  "buildx build") cat >> {log}; [ {build_status} = 0 ] && echo "$6" >> {have}; exit {build_status} ;;
  "tag "*) echo "$3" >> {have} ;;
esac
exit 0
"""
    (tmp_path / "docker").write_text(script)
    (tmp_path / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    return log


def test_a_missing_image_is_built_from_its_pin_and_loaded(tmp_path, monkeypatch):
    log = fake_docker(tmp_path, monkeypatch, 0)
    stack.Stack(stack.LATEST)._compose_up()
    text = log.read_text()
    for ref, local in zip(stack.pinned(stack.LATEST), stack.images(stack.LATEST), strict=True):
        assert f"docker buildx build --load -q -t {local} -\nFROM {ref}\n" in text
    assert "pull" not in text
    assert text.rstrip().endswith("up --detach")


def test_a_failed_build_falls_back_to_pull(tmp_path, monkeypatch):
    log = fake_docker(tmp_path, monkeypatch, 1)
    stack.Stack(stack.LATEST)._compose_up()
    text = log.read_text()
    for ref, local in zip(stack.pinned(stack.LATEST), stack.images(stack.LATEST), strict=True):
        assert f"docker pull -q {ref}" in text and f"docker tag {ref} {local}" in text
