"""The panel wears HA's theme (display-fleet UI-61): switching it, or the dark default, republishes it."""

from __future__ import annotations

from .fixtures import wait_for


def test_switching_the_ha_theme_republishes_it_and_the_panel_answers(ha, panel):
    wait_for(lambda: panel.theme.get("seed") == "#009ac7", "the panel sent HA's default theme")
    try:
        ha.call("frontend.set_theme", name="E2E Violet")
        wait_for(lambda: panel.theme.get("seed") == "#7c4dff", "the panel sent E2E Violet")
        assert panel.theme["mode"] == "dark" and panel.theme["colors"]["muted"] == "#444455"
        ha.call("frontend.set_theme", name_dark="E2E Paper")  # the dark default wins; only the listener sends it
        wait_for(lambda: panel.theme.get("seed") == "#b5651d", "the panel sent E2E Paper")
        assert panel.theme["mode"] == "light"  # its page is light

        def diagnosed() -> dict | None:
            diag = ha.rest("GET", f"/api/diagnostics/config_entry/{panel.entry_id}")["data"]["panel"]
            return diag if diag["data"]["theme"] and diag["theme_sent"] == panel.theme else None

        answer = wait_for(diagnosed, "HA diagnosing the panel's answer")["data"]["theme"]
        assert answer == {"theme": "emulator", "walked": {}, "refused": {}, "rebuilt": False}
    finally:
        ha.call("frontend.set_theme", name="none")
        ha.call("frontend.set_theme", name="none", mode="dark")
