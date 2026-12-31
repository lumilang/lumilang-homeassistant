"""What of a provider's refusal leaves Home Assistant: its kind, or a plain phrase of ours, and never a word of
the provider's, in the editor's field, Ask AI (`draft/ask`) and the drawn screens (`draft/make`).  @req HA-185"""

import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import intent
import pytest

from custom_components.lumilang import draft, draft_refused as refused

from .test_draft_errors import ai_task, home, ws  # noqa: F401 - fixtures

PRIVATE = {  # made up, each in a shape a provider or a server uses; keys in pieces, so that no secret scan reads one
    "key": "sk" + "-ant-" + "api03-AbCdEfGh1234567890",
    "masked key": "sk-abc1****wxyz",
    "google key": "AI" + "zaSyA1b2C3d4E5f6G7h8",
    "bearer": "Bearer abcdefghij.klmnop",
    "password": "password=hunter2",
    "url": "https://console.example.com/settings/billing?org=77",
    "host": "ollama.home.example:11434",
    "local host": "localhost:11434",
    "ip": "192.168.1.20:11434",
    "ipv6": "[fe80::1ff:fe23:4567:890a]:11434",
    "mail": "jane.doe@example.com",
    "organisation": "org-AbCd12Ef34Gh",
    "project": "proj_9Zy8Xw7V",
    "request": "req_011CSHoEeqs5C35K2UUqR7Fy",
    "uuid": "0f8fad5b-d9cb-469f-a165-70867728950e",
    "account name": "organization 'Doe Family Ltd'",
    "path": "/config/media/kitchen.jpg",
    "path with a space": "/config/My Pictures/kitchen.jpg",
    "name without quotes": "organization Doe Family Ltd",
    "user name": "User janedoe",
    "name in curly quotes": "account “Doe Family”",
    "name in escaped quotes": 'organization \\"Doe Family\\"',
    "short host": "ollama:11434",
    "request without a digit": "request_id: abcdefghij",
    "account number": "account 708677289",
    "shortened key": "AbCdEfGh...wxyz",
}
KINDS = {  # a refusal of each kind, and one whose kind is not known
    "credit": "Your credit balance is too low to access the API.",
    "key": "Incorrect API key provided.",
    "busy": "Rate limit reached on requests per min.",
    "limited": "Rate limited or insufficient funds.",
    "away": "Cannot connect to host.",
    None: "The message was blocked by a safety rule.",
}
SHAPES = [
    "{said} See {it} for more.",
    "Anthropic API error: Error code: 400 - {{'type': 'error', 'error': {{'type': 'x', 'message': '{said} ({it})'}}, "
    "'request_id': '{it}'}}",
    '{{"error": {{"message": "{said} {it}", "param": "{it}"}}}}',
    "{it}: {said}",
]


def ours(told: dict) -> bool:
    """Only what is written in the integration itself: nothing of the provider's text can be in it."""
    kinds = [{"why": kind} for kind in (*refused.KINDS, "limited")]
    return told in [{}, *kinds, *({"reason": phrase} for phrase in refused.SAYS)]


@pytest.mark.parametrize("kind", KINDS, ids=str)
def test_no_refusal_tells_a_word_of_the_providers(kind):
    for name, it in PRIVATE.items():
        for shape in SHAPES:
            told = refused.refusal(shape.format(said=KINDS[kind], it=it))
            assert ours(told), (name, shape, told)
            assert told == ({"why": kind} if kind else {"reason": "blocked by its safety rules"}), (name, shape, told)


def test_an_unknown_refusal_tells_nothing():
    assert refused.refusal("Not allowed: " + ", ".join(PRIVATE.values())) == {}


@pytest.mark.parametrize(
    ("text", "told"),
    [
        ("Anthropic-API-Fehler: Your credit balance is too low", {"why": "credit"}),
        ("Authentifizierungsfehler mit Anthropic-API: invalid x-api-key. Reauthentifizierung.", {"why": "key"}),
        ("You exceeded your current quota, please check billing details. 429 RESOURCE_EXHAUSTED", {"why": "limited"}),
        ("Error code: 529 - {'type': 'error', 'error': {'type': 'overloaded_error'}}", {"why": "busy"}),
        ("Anthropic API error: Connection error.", {"why": "away"}),
        ("Sorry, I had a problem talking to the Ollama server: 10.0.0.4", {"why": "away"}),
        ("Error code: 400 - {'type': 'error'}", {}),
        ("", {}),
        ("word " * 100, {}),
        ("The model `my-own-model` does not exist", {"reason": "model not found"}),
        ("Error code: 403 - permission_error", {"reason": "this account may not do that"}),
        ("prompt is too long: 210000 tokens > 200000 maximum", {"reason": "the request is too long"}),
        ("llava does not support image input", {"reason": "it cannot read pictures"}),
        ("{'type': 'api_error', 'message': 'Internal server error'}", {"reason": "a fault at the provider"}),
    ],
)  # fmt: skip
def test_the_kind_is_told_where_the_words_say_it(text, told):
    assert refused.refusal(text) == told


async def _ask(hass, ws, raised=None, answer=None):  # noqa: F811
    async def converse(hass, text, conversation_id, context, language, agent_id):
        if isinstance(raised, ValueError):
            raise raised
        response = intent.IntentResponse(language="en")
        if raised:  # as Home Assistant's own agent manager does
            response.async_set_error(intent.IntentResponseErrorCode.UNKNOWN, str(raised))
        else:
            response.async_set_speech(answer)
        return SimpleNamespace(as_dict=lambda: {"response": response.as_dict(), "conversation_id": "c1"})

    # The unit environment lacks what the real component needs; the browser suite asks through the real one.
    with patch.dict(sys.modules, {"homeassistant.components.conversation": SimpleNamespace(async_converse=converse)}):
        await ws.send_json_auto_id({"type": "lumilang/draft/ask", "text": "a lamp", "agent_id": "conversation.one"})
        return await ws.receive_json()


async def test_the_answer_to_the_editor_carries_no_private_value(home, ws, caplog):  # noqa: F811
    client = await ws(home)
    for kind, said in KINDS.items():
        for error in (HomeAssistantError, ValueError):
            got = await _ask(home, client, error(f"{said} " + " ".join(PRIVATE.values())))
            assert got["success"]
            assert set(got["result"]["response"]) == {"response_type", "data"}
            data = got["result"]["response"]["data"]
            assert data.pop("code") == "unknown" and ours(data) and data.get("why") == kind, data
    assert "sk-ant" not in caplog.text and "credit balance is too low" in caplog.text  # its start is in the log
    got = await _ask(home, client, HomeAssistantError("Claude reached the output token limit."))
    assert got["result"]["response"]["data"] == {"code": "unknown", "why": "cut"}
    got = await _ask(home, client, answer='{"pages": []}')
    assert got["result"]["response"]["speech"]["plain"]["speech"] == '{"pages": []}'


async def test_a_drawn_screens_failure_carries_no_private_value(home):  # noqa: F811
    known = {"agents": [{"id": "ai_task.one", "name": "One"}], "preferred": "ai_task.one"}
    for kind, said in KINDS.items():

        async def generate(hass, said=said, **_):
            raise HomeAssistantError(f"{said} " + " ".join(PRIVATE.values()))

        with ai_task(generate), patch.object(draft, "agents", return_value=known), pytest.raises(draft.Failed) as told:
            await draft.async_make(home, {"wish": "a lamp", "width": 400, "language": "en"}, None, lambda _e: None)
        assert told.value.placeholders.get("why") == kind and ours(told.value.placeholders)


def test_home_assistants_words_for_the_limit_in_its_languages():
    for said in (
        "Claude reached the output token limit before completing the response.",
        "Claude hat das Limit für die Anzahl der Ausgabe-Token erreicht, bevor die Antwort fertig war.",
        "Claude heeft de limiet voor uitvoertokens bereikt voordat het antwoord klaar was.",
        "OpenAI response incomplete: max output tokens reached",
    ):
        assert draft.CUT_OFF_WORDS.search(said)
    for other in (
        "rate limit: 50,000 input tokens per minute",
        "the input token limit was exceeded",
        "Token-Limit pro Minute erreicht",
        "OpenAI response incomplete: content filter triggered",
    ):
        assert not draft.CUT_OFF_WORDS.search(other)


@pytest.mark.parametrize("piece", ["A", "a@", "a.", "1:", "{", '"message": "', "*", "/a"])
def test_a_very_long_error_is_read_only_at_its_start(piece):
    """A provider may repeat a whole picture in its error: the patterns must not hold up Home Assistant over it."""
    run, since = piece * 200_000, time.perf_counter()
    assert refused.refusal(f"The picture was refused: {run}") == {}
    assert refused.refusal(f"Error code: 429 {run}") == {"why": "busy"}
    assert not draft.cut_off(HomeAssistantError(run))
    assert time.perf_counter() - since < 1
