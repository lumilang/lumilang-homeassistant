"""@req HA-117 What the card editor is told when the AI cannot answer, and the call to Home Assistant's AI Task that
did not survive its oldest version (draft.py `_ask`)."""

from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang import draft

from .test_draft import home, ws  # noqa: F401 - fixtures: a made-up home with devices shared


MADE_UP_KEY = "sk" + "-ant-" + "api03-AbCdEfGh0123456789"  # made up, written in two pieces so no secret scan reads it as a key


def generating(takes_context):
    """A stand-in for ai_task's async_generate_data with or without the `context` argument (2026.9.0 added it)."""
    seen = {}

    if takes_context:

        async def generate(hass, *, task_name, entity_id=None, instructions, context=None):
            seen.update(context=context)
            return SimpleNamespace(data={"cannot": "no"})

    else:

        async def generate(hass, *, task_name, entity_id=None, instructions):
            seen.update(context="not taken")
            return SimpleNamespace(data={"cannot": "no"})

    return generate, seen


@pytest.mark.parametrize("takes_context", [True, False])
async def test_context_goes_to_the_ai_only_where_its_function_takes_it(home, takes_context):
    """HA 2026.2.0 (the declared minimum) has no `context`; passing it raised a TypeError and no card was ever drawn."""
    generate, seen = generating(takes_context)
    with patch("homeassistant.components.ai_task.async_generate_data", generate):
        answer_ = await draft._ask(home, "ai_task.one", "a card", "the-context")
    assert answer_ == {"cannot": "no"}
    assert seen["context"] == ("the-context" if takes_context else "not taken")


async def test_a_provider_error_is_one_sentence_and_the_log_holds_it_without_a_key(home, caplog):
    async def refused(hass, **_):
        raise draft.HomeAssistantError(f"Error code: 529 - {{'type': 'error', 'error': {{'type': 'overloaded_error'}}}} {MADE_UP_KEY}")

    known = {"agents": [{"id": "ai_task.one", "name": "One"}], "preferred": "ai_task.one"}
    said = []
    with patch("homeassistant.components.ai_task.async_generate_data", refused), patch.object(draft, "agents", return_value=known):
        await draft.async_make(home, {"wish": "lamp by the sofa", "width": 400, "language": "en"}, None, said.append)
    assert said[-1] == {"failed": "ai_failed", "with": {}}  # no reason travels to the card editor
    assert "529" in caplog.text and "overloaded_error" in caplog.text  # the technical text is in the log
    assert MADE_UP_KEY not in caplog.text and "sk-ant" not in caplog.text


def test_every_failure_has_a_plain_sentence_in_both_languages():
    import json
    from pathlib import Path

    text = json.loads((Path(draft.__file__).parent / "frontend" / "text.json").read_text("utf-8"))
    for lang in ("en", "de"):
        for key in ("ai_none", "ai_slow", "ai_failed", "ai_poor"):
            sentence = text[lang][key]
            assert "{" not in sentence and sentence.rstrip().endswith((".", "?")), (lang, key, sentence)
        assert "Settings" in text["en"]["ai_failed"] and "Einstellungen" in text["de"]["ai_failed"]  # the next step


async def test_the_real_ai_task_function_is_called_with_arguments_it_takes(home):
    """Not a stand-in: Home Assistant's own async_generate_data. Where it takes no `context` (before 2026.9.0, so the
    declared minimum 2026.2.0 too) a call with one is a TypeError that no card draw survives; with the right arguments it
    gets as far as finding that the AI Task entity is not there, which is a plain refusal."""
    await async_setup_component(home, "ai_task", {})
    with pytest.raises(draft.Failed) as refused:
        await draft._ask(home, "ai_task.nobody", "a card", None)
    assert refused.value.key == "ai_failed" and refused.value.placeholders == {}
