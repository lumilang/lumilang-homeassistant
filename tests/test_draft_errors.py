"""@req HA-117 What the card editor is told when the AI cannot answer, and the call to Home Assistant's AI Task that
did not survive its oldest version (draft.py `_ask`)."""

import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from custom_components.lumilang import draft

from .test_draft import home, ws  # noqa: F401 - fixtures: a made-up home with devices shared


def ai_task(generate):
    """Home Assistant's `ai_task` as draft.py imports it, with `generate` as its function. The unit environment cannot
    import the real component (its `conversation` needs hassil); the real function is called by tests/ai_e2e on every
    version it covers, in a real Home Assistant each."""
    return patch.dict(sys.modules, {"homeassistant.components.ai_task": SimpleNamespace(async_generate_data=generate)})


MADE_UP_KEY = (
    "sk" + "-ant-" + "api03-AbCdEfGh0123456789"
)  # made up, written in two pieces so no secret scan reads it as a key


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
async def test_context_goes_to_the_ai_only_where_its_function_takes_it(home, takes_context):  # noqa: F811
    """HA 2026.2.0 (the declared minimum) has no `context`; passing it raised a TypeError and no card was ever drawn."""
    generate, seen = generating(takes_context)
    with ai_task(generate):
        answer_ = await draft._ask(home, "ai_task.one", "a card", "the-context")
    assert answer_ == {"cannot": "no"}
    assert seen["context"] == ("the-context" if takes_context else "not taken")


async def test_a_provider_error_is_one_sentence_and_the_log_holds_it_without_a_key(home, caplog):  # noqa: F811
    async def refused(hass, **_):
        raise draft.HomeAssistantError(
            f"Error code: 529 - {{'type': 'error', 'error': {{'type': 'overloaded_error'}}}} {MADE_UP_KEY}"
        )

    known = {"agents": [{"id": "ai_task.one", "name": "One"}], "preferred": "ai_task.one"}
    with ai_task(refused), patch.object(draft, "agents", return_value=known), pytest.raises(draft.Failed) as told:
        await draft.async_make(
            home, {"wish": "lamp by the sofa", "width": 400, "language": "en"}, None, lambda _e: None
        )
    assert (told.value.key, told.value.placeholders) == ("ai_failed", {})  # no reason travels to the card editor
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
