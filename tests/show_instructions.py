"""python3 tests/show_instructions.py <ha-page|ha-card> "<wish>" <board>: prints, as JSON, what the integration sends the AI for a wish (a made-up home).
Run it with the Python that has Home Assistant and pytest (LUMILANG_PYTHON in private-mcp's `npm run instructions:show`)."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

surface, wish, board = sys.argv[1:4]
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "shown.json"
    env = {**os.environ, "LUMILANG_SHOW_OUT": str(out), "LUMILANG_SHOW": "\u0001".join((surface, wish, board))}
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_show_instructions.py"], env=env, capture_output=True, text=True)
    if not out.exists():
        sys.exit(run.stdout[-2000:] + run.stderr[-2000:])
    print(out.read_text())
