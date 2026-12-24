"""A first-time user's Add a display in HA's own frontend, in English and German: the user's own panel is offered
first, preselected while it shows no display, and Finish puts the new display on it."""

from __future__ import annotations

import pytest

from .fixtures import wait_for
from .test_virtual_panel import chrome, open_page  # noqa: F401 - chrome is a fixture

WORDS = {
    "en": {"add": "Add a display", "yours": "Your panels", "next": "Next", "finish": "Finish"},
    "de": {"add": "Display hinzufügen", "yours": "Deine Panels", "next": "Weiter", "finish": "Fertig"},
}


def _design(ha, name: str) -> dict | None:
    return next((d for d in ha.ws(type="lumilang/designs/list")["designs"] if d["name"] == name), None)


@pytest.mark.parametrize("lang", list(WORDS))
def test_a_new_display_goes_on_the_users_own_panel(stack, ha, panel, chrome, lang):  # noqa: F811
    words, made = WORDS[lang], f"E2E {lang}"
    name = next(p["name"] for p in ha.ws(type="lumilang/panels/list")["panels"] if p["panel_id"] == panel.id)
    ha.ws(type="lumilang/designs/unassign", panel_ids=[panel.id])  # showing no display, it is the one preselected
    page = open_page(chrome, stack, "/lumilang", language=lang)
    try:
        page.get_by_role("button", name=words["add"]).first.click()
        own = page.get_by_role("radiogroup", name=words["yours"])
        own.get_by_role("radio").first.wait_for()
        assert own.get_by_text(name).is_visible() and own.get_by_role("radio").first.is_checked()
        page.locator("input[placeholder] >> visible=true").first.fill(made)
        sent = panel.doc_at
        page.get_by_role("button", name=words["next"], exact=True).click()
        page.get_by_role("button", name=words["next"], exact=True).click()
        page.get_by_role("button", name=words["finish"], exact=True).click()
        wait_for(lambda: (d := _design(ha, made)) and panel.id in d["panels"], "the new display on the panel")
        wait_for(lambda: panel.doc_at > sent, "the panel given its new screen")
    finally:
        page.close()
        ha.ws(type="lumilang/designs/unassign", panel_ids=[panel.id])
        if d := _design(ha, made):
            ha.ws(type="lumilang/designs/delete", design_id=d["id"])
