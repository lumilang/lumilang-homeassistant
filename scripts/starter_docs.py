"""Compile each starter screen and a mixed spec for the TOUCH.md panels, for lumilangcheck and a render.

python scripts/starter_docs.py OUT_DIR   (needs Home Assistant installed: the compiler validates with it)
writes OUT_DIR/<screen>-<WxH>.lumi.json
"""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from custom_components.lumilang import display, templates
from custom_components.lumilang.spec import Context, compile_spec

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
specs = {
    "lights": templates.build(
        "lights", {"entities": ["light.bed_light", "light.ceiling_lights", "light.kitchen_lights"]}
    ),
    "climate": templates.build("climate", {"entity": "climate.heatpump"}),
    "media": templates.build("media", {"entity": "media_player.living_room"}),
    "mixed": {
        "title": "Home",
        "tiles": [
            "light.kitchen",
            "switch.coffee",
            "climate.living",
            "cover.blind",
            "media_player.speaker",
            "scene.evening",
            "sensor.outside",
        ],
    },
}
for board in ("esp32_2432s024", "dlc35010r", "esp32_8048s070c", "gc9a01"):
    glass = display.BOARDS[board]
    for name, spec in specs.items():
        path = out / f"{name}-{glass.w}x{glass.h}.lumi.json"
        path.write_text(json.dumps(compile_spec(spec, glass, Context())["document"], indent=1, ensure_ascii=False))
        print(path)
