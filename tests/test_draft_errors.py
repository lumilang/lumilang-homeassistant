"""@req HA-117 HA-185 What the card editor is told when the AI cannot answer, and the call to Home Assistant's AI Task
that did not survive its oldest version (draft.py `_ask`)."""

import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from custom_components.lumilang import draft

from .test_draft import home, ws  # noqa: F401 - fixtures: a made-up home with devices shared


def ai_task(generate):
    """Home Assistant's `ai_task` as draft.py imports it, with `generate` as its function. The unit environment cannot
    import the real component; the real function is called by the browser suite on every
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
    assert told.value.key == "ai_failed"
    assert told.value.placeholders == {"why": "busy"}  # the kind alone travels, never the provider's text
    assert "529" in caplog.text and "overloaded_error" in caplog.text  # the technical text is in the log
    assert MADE_UP_KEY not in caplog.text and "sk-ant" not in caplog.text


def test_every_failure_has_a_plain_sentence_in_both_languages():
    text = json.loads((Path(draft.__file__).parent / "frontend" / "text.json").read_text("utf-8"))
    for lang in ("en", "de"):
        for key in ("ai_none", "ai_slow", "ai_failed", "ai_poor", "ai_nothing"):
            sentence = text[lang][key]
            assert "{" not in sentence and sentence.rstrip().endswith((".", "?")), (lang, key, sentence)
        assert "Settings" in text["en"]["ai_failed"] and "Einstellungen" in text["de"]["ai_failed"]  # the next step


@pytest.mark.parametrize(
    "text",
    [
        '{"api_key": "abcdefgh1234"}',
        "Authorization: Basic dXNlcjpwYXNzd29yZA==",
        "header bearer abcdefghij",
        '{"access_token":"abcdefgh1234"}',
        "key 0123456789abcdef0123456789abcdef",
        "password=hunter2hunter2",
    ],
)
def test_every_secret_shape_is_taken_out_of_the_log(text):
    out = draft._without_secrets(text)
    assert "abcdefgh" not in out and "dXNlcjpw" not in out and "0123456789abcdef" not in out and "hunter2" not in out


async def test_any_other_exception_of_the_provider_is_the_same_sentence_and_logs_no_secret(home, caplog):  # noqa: F811
    async def generate(hass, **_):
        raise ValueError('{"api_key": "abcdefgh1234"}')

    with ai_task(generate), caplog.at_level("WARNING"), pytest.raises(draft.Failed) as raised:
        await draft._ask(home, "ai_task.claude", "make", None)
    assert raised.value.key == "ai_failed" and "abcdefgh1234" not in caplog.text


@pytest.mark.parametrize(
    ("error", "cut"),
    [
        (draft.HomeAssistantError(translation_domain="anthropic", translation_key="response_max_tokens"), True),
        (draft.HomeAssistantError("Claude reached the output token limit before completing the response."), True),
        (
            draft.HomeAssistantError(
                "Claude hat das Limit für die Anzahl der Ausgabe-Token erreicht, bevor die Antwort fertig war."
            ),
            True,
        ),
        (draft.HomeAssistantError("OpenAI response incomplete: max output tokens reached"), True),  # and HA Cloud
        (draft.HomeAssistantError("OpenAI response incomplete: content filter triggered"), False),
        (draft.HomeAssistantError("Anthropic API error: Error code: 529 - overloaded"), False),
        (draft.HomeAssistantError("rate limit: 50,000 input tokens per minute"), False),
        (draft.HomeAssistantError("the input token limit was exceeded"), False),
    ],
)
async def test_an_answer_cut_off_at_the_token_limit_says_so_and_asks_once(home, error, cut):  # noqa: F811
    asked = []

    async def generate(hass, **_):
        asked.append(1)
        raise error

    with ai_task(generate), pytest.raises(draft.Failed) as told:
        await draft._ask(home, "ai_task.one", "a card", None)
    assert told.value.key == ("ai_cut_off" if cut else "ai_failed") and len(asked) == 1


def test_the_cut_off_sentences_name_the_ai_task_and_a_value_in_both_languages():
    texts = json.loads((Path(draft.__file__).parent / "frontend" / "text.json").read_text("utf-8"))
    for key in ("ai_cut_off", "ai_unfinished"):  # the setting's name differs by provider: the linked steps name it
        assert "AI task" in texts["en"][key] and "30,000" in texts["en"][key]
        assert "KI-Task" in texts["de"][key] and "30.000" in texts["de"][key]


@pytest.mark.parametrize(
    ("answer", "key"), [("", "ai_nothing"), ("I cannot draw.", "ai_nothing"), ('{"a": 1}', "ai_poor")]
)
async def test_an_answer_without_a_design_is_told_from_one_with_faults(home, answer, key):  # noqa: F811  @req HA-185
    asked = []

    async def generate(hass, **_):
        asked.append(1)
        return SimpleNamespace(data=answer)

    known = {"agents": [{"id": "ai_task.one", "name": "One"}], "preferred": "ai_task.one"}
    with ai_task(generate), patch.object(draft, "agents", return_value=known), pytest.raises(draft.Failed) as told:
        await draft.async_make(home, {"wish": "a lamp", "width": 400, "language": "en"}, None, lambda _e: None)
    assert told.value.key == key and len(asked) == 2
