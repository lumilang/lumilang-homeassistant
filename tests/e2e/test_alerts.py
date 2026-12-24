"""Brief C3: an alert over a running screen, its reply event, and the screen unchanged after it."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

from .fixtures import DISPLAY, wait_for


def _frame(tmp: Path, name: str, doc: dict, state: dict) -> bytes | None:
    """doc + state through display-fleet's render_harness ($E2E_RENDER_HARNESS), as the glass would show it."""
    if not (harness := os.environ.get("E2E_RENDER_HARNESS")):
        return None
    (tmp / f"{name}.json").write_text(json.dumps(doc))
    (tmp / f"{name}-state.json").write_text(json.dumps(state))
    size, dpi = DISPLAY.split("@")
    args = ["--doc", tmp / f"{name}.json", "--state", tmp / f"{name}-state.json", "--size", size, "--dpi", dpi]
    subprocess.run([harness, *map(str, args), "--out", str(tmp / f"{name}.png")], check=True, capture_output=True)
    return (tmp / f"{name}.png").read_bytes()


def test_alert_over_a_running_screen_and_its_reply(ha, panel, tmp_path):
    assert panel.show("under", "input_boolean.hall", "light.kitchen")["t"] == "built"
    doc, state = dict(panel.doc), dict(panel.state)
    counter = ha.ws(type="input_number/create", name="e2e alert replies", min=0, max=100, initial=0)
    runs = "input_number." + counter["id"]
    automation = {
        "alias": "e2e alert reply",
        "triggers": [{"trigger": "event", "event_type": "lumilang_emit", "event_data": {"verb": "alert.open"}}],
        "actions": [{"action": "input_number.increment", "target": {"entity_id": runs}}],
    }
    ha.rest("POST", "/api/config/automation/config/e2e_alert_reply", automation)
    try:
        wait_for(lambda: ha.state("automation.e2e_alert_reply")["state"] == "on", "the automation loading")
        ha.call("lumilang.alert", device_id=panel.device_id, title="Door", buttons=["Open", "Ignore"])
        wait_for(lambda: panel.state.get("df_alert") == 1 and panel.doc.get("layers"), "the alert sent")
        wait_for(lambda: panel.report_at > panel.doc_at, "the emulator taking it")
        assert panel.doc["root"] == doc["root"]
        up = _frame(tmp_path, "up", panel.doc, panel.state)
        panel.command("tap df_alert_0")
        wait_for(lambda: float(ha.state(runs)["state"]) == 1, "the reply running the automation")
        wait_for(lambda: panel.state.get("df_alert") == 0, "the alert dismissed")
        assert {k: v for k, v in panel.state.items() if k != "df_alert"} == state
        if up is not None:  # the frame comparison needs the harness; the checks above do not
            before = _frame(tmp_path, "before", doc, state)
            assert before != up and _frame(tmp_path, "after", panel.doc, panel.state) == before
    finally:
        ha.rest("DELETE", "/api/config/automation/config/e2e_alert_reply")
        ha.ws(type="input_number/delete", input_number_id=runs.split(".", 1)[1])


def test_alert_on_a_panel_ha_shows_nothing_on(ha, panel, tmp_path):
    ha.call("lumilang.clear", device_id=panel.device_id)
    wait_for(lambda: not panel.doc, "the placeholder")
    ha.call("lumilang.alert", device_id=panel.device_id, title="Door", buttons=["Open"])
    wait_for(lambda: panel.state.get("df_alert") == 1 and panel.doc.get("layers"), "the alert sent")
    wait_for(lambda: panel.report_at > panel.doc_at, "the emulator taking it")
    assert panel.doc["id"] == "df_alert"
    _frame(tmp_path, "bare", panel.doc, panel.state)  # the harness refuses what the panel would
    panel.command("tap df_alert_0")
    wait_for(lambda: not panel.doc and not panel.state, "the placeholder back")


def test_an_alert_survives_a_rebuild_and_its_button_still_emits(ha, panel):
    """#32: the screen under an alert rebuilds (another screen shown); the alert is still up and its button answers."""
    assert panel.show("under", "input_boolean.hall")["t"] == "built"
    counter = ha.ws(type="input_number/create", name="e2e alert ended", min=0, max=100, initial=0)
    runs = "input_number." + counter["id"]
    automation = {
        "alias": "e2e alert ended",
        "triggers": [
            {
                "trigger": "event",
                "event_type": "lumilang_alert_ended",
                "event_data": {"reason": "ok", "action": "open"},
            }
        ],
        "actions": [{"action": "input_number.increment", "target": {"entity_id": runs}}],
    }
    ha.rest("POST", "/api/config/automation/config/e2e_alert_ended", automation)
    try:
        wait_for(lambda: ha.state("automation.e2e_alert_ended")["state"] == "on", "the automation loading")
        ha.call("lumilang.alert", device_id=panel.device_id, title="Door", buttons=["Open"], timeout=120)
        wait_for(lambda: panel.state.get("df_alert") == 1 and panel.doc.get("layers"), "the alert sent")
        assert panel.show("rebuilt", "light.kitchen")["t"] == "built"
        up = lambda: any(la["id"] == "df_alert" for la in panel.doc.get("layers") or [])  # noqa: E731
        wait_for(up, "the alert on the rebuild")
        assert panel.state.get("df_alert") == 1
        wait_for(lambda: panel.report_at > panel.doc_at, "the emulator taking it")
        panel.command("tap df_alert_0")
        wait_for(lambda: float(ha.state(runs)["state"]) == 1, "the ended event running the automation")
        wait_for(lambda: panel.state.get("df_alert") == 0, "the alert dismissed")
    finally:
        ha.rest("DELETE", "/api/config/automation/config/e2e_alert_ended")
        ha.ws(type="input_number/delete", input_number_id=runs.split(".", 1)[1])
