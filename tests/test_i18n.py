"""display-fleet's translation contract, checked without network: every catalogue (HA's strings, the editor's, the
virtual panel's) against its English source, the glossary, the translator notes and the review sidecars, and the
ratchet on English still hardcoded in code. scripts/i18n.py holds the checks; scripts/translate.py fills languages."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import warnings

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import i18n

PAIRS = [(cat, lang) for cat in i18n.CATALOGUES.values() for lang in cat.languages()]
IDS = [f"{cat.name}.{lang}" for cat, lang in PAIRS]


def test_there_is_a_first_real_language():
    assert all("de" in cat.languages() for cat in i18n.CATALOGUES.values())


def test_english_is_strings_json_resolved():
    """translations/en.json is strings.json with HA's [%key:…%] references resolved (python scripts/i18n.py en)."""
    assert json.loads((i18n.COMPONENT / "translations" / "en.json").read_text("utf-8")) == i18n.resolved_english()


@pytest.mark.parametrize("cat", i18n.CATALOGUES.values(), ids=list(i18n.CATALOGUES))
def test_english_parses_and_every_key_has_a_note(cat):
    """Each source message is ICU; each key has a translator's note, each placeholder a description."""
    ctx = i18n.context(cat)
    for key, text in cat.source().items():
        if text.startswith("[%key:"):
            continue
        args = i18n.icu_args(i18n.icu_parse(text))  # raises on a message ICU would not read
        assert i18n.note_for(ctx, key)["note"], f"{key}: add a note in i18n/context/{cat.name}.json"
        assert args <= set(ctx["placeholders"]), f"{key}: describe {sorted(args - set(ctx['placeholders']))}"


@pytest.mark.parametrize(("cat", "lang"), PAIRS, ids=IDS)
def test_key_parity(cat, lang):
    """Both ways an error: an extra key is dead, and a missing one shows English in a German dialog."""
    src, tr = cat.source(), cat.target(lang)
    assert not set(tr) - set(src), f"keys English does not have: {sorted(set(tr) - set(src))}"
    assert not set(src) - set(tr), f"{cat.name}.{lang} lacks: {sorted(set(src) - set(tr))} (scripts/translate.py)"


@pytest.mark.parametrize(("cat", "lang"), PAIRS, ids=IDS)
def test_each_translation_parses_keeps_placeholders_glossary_and_budget(cat, lang):
    src, ctx, keep = cat.source(), i18n.context(cat), i18n.glossary()["keep"]
    bad = {}
    for key, text in cat.target(lang).items():
        if key in src and (why := i18n.check_entry(src[key], text, keep, i18n.note_for(ctx, key).get("max"))):
            bad[key] = why
    assert not bad, bad


@pytest.mark.parametrize(("cat", "lang"), PAIRS, ids=IDS)
def test_stale_translations_are_reported(cat, lang):
    """A translation made from English that has changed since is listed (a warning, not a failure)."""
    meta = i18n.meta(cat, lang)
    assert set(meta) <= set(cat.source()), "a sidecar entry for a key English no longer has"
    assert all(m["review"] in ("machine", "reviewed") for m in meta.values())
    if stale := i18n.stale(cat, lang):
        warnings.warn(f"{cat.name}.{lang} stale: {stale}", stacklevel=1)


# After a sentence's end "Sie" and "Ihre" are "they" and "their"; anywhere else they address a stranger.
FORMAL = re.compile(r"(?<![.:!?])(?<!^)\s(Sie|Ihnen|Ihre?[mnrs]?)\b", re.MULTILINE)


@pytest.mark.parametrize("cat", i18n.CATALOGUES.values(), ids=list(i18n.CATALOGUES))
def test_german_says_du(cat):
    formal = {key: text for key, text in cat.target("de").items() if FORMAL.search(text)}
    assert not formal, f"i18n/glossary.json's style is du, never Sie: {formal}"


def test_the_formal_address_is_told_from_they():
    assert FORMAL.search("Senden Sie ab") and not FORMAL.search("Ihre Karten. Sie gehen.\n\nSie kommen")


def test_german_names_who_may_use_plain_http():
    """The one German sentence that said the opposite of the rule: http is for this computer and the home network."""
    said = i18n.CATALOGUES["backend"].target("de")["options.step.cloud.data_description.cloud_url"]
    assert "Heimnetz" in said and "nur http oder https" not in said


def test_no_new_hardcoded_strings():
    """The ratchet: English the scan finds in code may only shrink (i18n/hardcoded_baseline.json)."""
    baseline = json.loads((i18n.I18N / "hardcoded_baseline.json").read_text())["files"]
    now = {f: len(found) for f, found in i18n.hardcoded().items()}
    grew = {f: (baseline.get(f, 0), n, i18n.hardcoded()[f]) for f, n in now.items() if n > baseline.get(f, 0)}
    shrank = {f: (n, now.get(f, 0)) for f, n in baseline.items() if now.get(f, 0) < n}
    assert not grew, f"new user-visible English: put it in a catalogue under a key: {grew}"
    assert not shrank, f"fewer now, lower i18n/hardcoded_baseline.json to match: {shrank}"


def test_the_checks_fire(tmp_path):
    keep = ["Home Assistant", "MQTT"]
    assert i18n.check_entry("{n, plural, one {# panel} other {# panels}}", "{n, plural, one {# Panel}}", keep)
    assert i18n.check_entry("Hi {name}", "Hallo {nme}", keep) == ["placeholders ['nme'], English has ['name']"]
    assert i18n.check_entry("Home Assistant's MQTT", "Home-Assistant-MQTT", keep) == []
    assert i18n.check_entry("Home Assistant's MQTT", "HA-MQTT", keep) == ["'Home Assistant' must stay as it is"]
    assert i18n.check_entry("Hi", "Hallo welt", keep, budget=5) == ["10 characters, at most 5"]
    assert i18n.icu_args(i18n.icu_parse("It''s '{'x'}' {a} {n, select, a {{b}} other {#}}")) == {"a", "n", "b"}
    with pytest.raises(i18n.IcuError):
        i18n.icu_parse("{entity, tile}")
    ts = tmp_path / "x.tsx"
    ts.write_text('const a = <p title="Close it">Hello there</p>;\nconst b = `${t("x")} more`; // Not this one\n')
    assert [f.split(" ", 1)[1].split(" ")[0] for f in i18n.hardcoded_ts(ts)] == ["jsx", "attr", "assembled"]
    py = tmp_path / "x.py"
    py.write_text('raise HomeAssistantError(f"no {x}")\nraise HomeAssistantError("no_key_like")\n')
    assert i18n.hardcoded_py(py) == ["x.py:1 HomeAssistantError"]


async def test_smoke_home_assistant_speaks_german(hass):
    """HA loads the German catalogue for the integration: an entity's name, an action's, a repair's title."""
    from homeassistant.helpers.translation import async_get_translations

    from custom_components.lumilang.const import DOMAIN

    de = await async_get_translations(hass, "de", "entity", {DOMAIN})
    en = await async_get_translations(hass, "en", "entity", {DOMAIN})
    key = f"component.{DOMAIN}.entity.select.screen_select.name"
    assert de[key] != en[key] and de[key] == i18n.CATALOGUES["backend"].target("de")["entity.select.screen_select.name"]
    issues = await async_get_translations(hass, "de", "issues", {DOMAIN})
    assert issues[f"component.{DOMAIN}.issues.camera_http.title"].startswith("Kamera")


@pytest.mark.parametrize("lang", ["en", "de", "fr", "de-AT"])
async def test_glass_and_notification_texts_are_the_catalogue_in_the_language_or_english(hass, lang):
    """Every `config_panel` key reaches the code as the file says: the language's text, else English (a language with no
    catalogue, `fr`, or a regional one HA has no file for, `de-AT`, shows English whole). This section is why hassfest
    passes: it is the one free-form category, so the lookup is held to the files here."""
    from custom_components.lumilang import messages
    from custom_components.lumilang.spec import async_texts

    def section(name: str) -> dict[str, str]:
        file = i18n.COMPONENT / "translations" / f"{lang}.json"
        en = json.loads((i18n.COMPONENT / "translations" / "en.json").read_text("utf-8"))["config_panel"][name]
        return en | (json.loads(file.read_text("utf-8"))["config_panel"][name] if file.exists() else {})

    hass.config.language = lang
    assert await async_texts(hass) == section("panel")
    for key, text in section("text").items():
        assert await messages.async_text(hass, key) == text
