"""#55: a clock face, an espresso machine and a gauge go from Home Assistant to a panel as nodes its engine reads.

Home Assistant installs the JavaScript engine for it itself here, as on a user's system. @req HA-101"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from .fixtures import keep, wait_for
from .test_acceptance import _issues, _select

EXAMPLES = Path(__file__).parents[1] / "fixtures" / "write_out"
STATE = {
    "clock-face": {"h12m": 648, "mm_n": 48, "sec_n": 54},
    "espresso": {
        **{"phase": "Brewing", "brewing": 1, "boiler_c": 93, "boiler_txt": "93°", "bar_dbar": 72, "bar_txt": "7.2 bar"},
        **{"pump_mlps": 2, "tank_l": 1.4, "tank_txt": "1.4 L", "shot_ml": 36, "shot_txt": "36 ml"},
    },
    "scale-gauge": {},
}
INSTALL_S = 90  # the first of them waits for pip


def _unread(value) -> list[dict]:
    """The nodes a panel's engine does not draw as they are written."""
    if isinstance(value, list):
        return [node for item in value for node in _unread(item)]
    if not isinstance(value, dict):
        return []
    marked = value.get("type") == "line" and ("ticks" in value or "needle" in value)
    return [value] * (marked or value.get("type") == "scale") + [n for item in value.values() for n in _unread(item)]


@pytest.mark.parametrize("name", STATE)
def test_a_saved_file_is_on_the_panel_written_out(ha, stack, panel, name):
    text = (EXAMPLES / f"{name}.lumi.json").read_text()
    document, file = json.loads(text), f"lumilang/screens/{name}.lumi.json"
    sidecar = file.replace(".json", ".yaml")
    stack.put(sidecar, json.dumps({"state": STATE[name]}))
    stack.put(file, text)
    select = _select(ha, panel)
    try:
        offered = lambda: f"{name}.lumi.json" in ha.state(select)["attributes"]["options"]  # noqa: E731
        wait_for(offered, "the file offered", INSTALL_S)
        ha.call("select.select_option", entity_id=select, option=f"{name}.lumi.json")
        wait_for(lambda: panel.doc.get("id") == document["id"], "the file's document on the panel")
        sent = json.dumps(panel.doc)
        keep(f"{name}.sent.json", sent)
        keep(f"{name}.state.json", json.dumps(panel.state))
        assert "use" not in panel.doc and not _unread(panel.doc)
        for key, value in STATE[name].items():
            assert panel.state[key] == value and key in sent
        for key in list(STATE[name])[:1]:  # an update still reaches what the document reads
            ha.call("lumilang.patch", device_id=panel.device_id, state={key: 90})
            wait_for(lambda key=key: panel.state[key] == 90, "the update on the panel")
    finally:
        stack.remove(file)
        stack.remove(sidecar)


def test_a_file_that_cannot_be_written_out_is_a_repair(ha, stack, panel):
    file = "lumilang/screens/odd.lumi.json"
    before = panel.doc
    stack.put(file, json.dumps({"lumilang": 1, "id": "odd", "use": {"std": "std@99"}, "root": {"type": "std.ticks"}}))
    try:
        found = wait_for(lambda: next((v for i, v in _issues(ha).items() if "odd.lumi" in i), None), "a repair")
        assert "std 99.x is not available" in found["translation_placeholders"]["error"]
        assert panel.doc == before
    finally:
        stack.remove(file)
