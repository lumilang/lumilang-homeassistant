"""Journey 3 against a real HA and broker: a new panel waits under Displays → Panels with a repair, and Add adds it."""

from __future__ import annotations

from .fixtures import Panel, wait_for

NEW = "e2e-found"


def _found(ha) -> dict:
    return {r["panel_id"]: r for r in ha.ws(type="lumilang/panels/list")["found"]}


def _waiting(ha) -> int:
    """How many panels the panels_waiting repair counts; 0 without one."""
    issues = ha.ws(type="repairs/list_issues")["issues"]
    issue = next((i for i in issues if i["domain"] == "lumilang" and i["issue_id"] == "panels_waiting"), None)
    return int(issue["translation_placeholders"]["count"]) if issue else 0


def test_a_new_panel_waits_with_a_repair_and_add_adds_it(stack, ha, tmp_path):
    panel = Panel(stack, ha, tmp_path, panel_id=NEW, name="")
    try:
        # Its status can be heard before its announce: the row reads connecting then, never blocked.
        states = []

        def listed():
            r = _found(ha).get(NEW)
            states.append(r and r["state"])
            return r and r["heard"] and r["state"] != "connecting" and r

        row = wait_for(listed, f"{NEW} listed as heard, with its announce")
        assert row["state"] == "waiting" and row["reason"] is None, row
        assert "blocked" not in states, states
        before = wait_for(lambda: _waiting(ha), "the panels_waiting repair")

        added = ha.ws(type="lumilang/panels/add", panel_id=NEW, name="Hall display")
        entries = ha.rest("GET", "/api/config/config_entries/entry")
        entry = next(e for e in entries if e["entry_id"] == added["entry_id"])
        assert entry["title"] == "Hall display"
        wait_for(lambda: NEW not in _found(ha), f"{NEW} gone from found")
        listed = wait_for(
            lambda: next((p for p in ha.ws(type="lumilang/panels/list")["panels"] if p["panel_id"] == NEW), None),
            f"{NEW} among the added panels",
        )
        assert listed["name"] == "Hall display"
        wait_for(lambda: _waiting(ha) == before - 1, "the repair counting one panel less")
    finally:
        for leaf in ("up/announce", "up/status", "up/health"):  # no discovered card for it in later tests
            panel.mqtt.publish(f"disp/{NEW}/{leaf}", "", qos=1, retain=True).wait_for_publish()
        panel.close()
        for e in ha.rest("GET", "/api/config/config_entries/entry"):
            if e["domain"] == "lumilang" and e.get("unique_id") == NEW:
                ha.rest("DELETE", f"/api/config/config_entries/entry/{e['entry_id']}")
