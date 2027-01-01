"""@req HA-290 The model and output limit behind an AI task or conversation agent, and an answer that never closes."""

import json
from pathlib import Path
from types import SimpleNamespace

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import ai_limits, draft

from .test_draft import home, ws  # noqa: F401 - fixtures: a made-up home with devices shared
from .test_draft_errors import ai_task


def agent(hass, platform, domain, data, model="Made-up model 1"):
    """A made-up config entry of an AI integration with one subentry and its entity."""
    sub = ConfigSubentryData(data=data, subentry_type="conversation", title="One", unique_id=None)
    entry = MockConfigEntry(domain=platform, subentries_data=[sub])
    entry.add_to_hass(hass)
    sub_id = next(iter(entry.subentries))
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, config_subentry_id=sub_id, identifiers={(platform, sub_id)}, model=model
    )
    return (
        er.async_get(hass)
        .async_get_or_create(
            domain, platform, sub_id, config_entry=entry, config_subentry_id=sub_id, device_id=device.id
        )
        .entity_id
    )


@pytest.mark.parametrize(
    ("platform", "domain", "data", "limit", "small"),
    [
        ("anthropic", "ai_task", {"recommended": True}, 3000, True),
        ("anthropic", "ai_task", {"max_tokens": 30000}, 30000, False),
        ("anthropic", "conversation", {"recommended": True}, 3000, True),  # the default warns for both kinds
        ("openai_conversation", "conversation", {"max_tokens": 500}, 500, True),
        ("openai_conversation", "ai_task", {"max_tokens": 14999}, 14999, True),
        ("openai_conversation", "ai_task", {"max_tokens": 15000}, 15000, False),
        ("openai_conversation", "ai_task", {"max_tokens": 16000}, 16000, False),
        ("google_generative_ai_conversation", "ai_task", {}, 19400, False),
        ("google_generative_ai_conversation", "ai_task", {"max_tokens": 3000}, 3000, True),
        ("google_generative_ai_conversation", "conversation", {}, 3000, True),
        ("llama_cpp", "conversation", {"max_tokens": 1000}, 1000, True),
    ],
)
async def test_the_limit_is_the_set_one_or_the_integrations_default(hass, platform, domain, data, limit, small):
    entity = agent(hass, platform, domain, data)
    entry = hass.config_entries.async_entries(platform)[0]
    assert ai_limits.limit_of(hass, entity) == {
        "model": "Made-up model 1",
        "limit": limit,
        "small": small,
        "name": "One",
        "settings": f"/config/integrations/integration/{platform}#config_entry={entry.entry_id}",
    }


@pytest.mark.parametrize("platform", ["cloud", "ollama", "open_router", "somebodys_ai"])
async def test_a_limit_that_cannot_be_read_is_not_guessed(hass, platform):
    entity = agent(hass, platform, "ai_task", {"num_ctx": 4096})
    assert ai_limits.limit_of(hass, entity) == ai_limits.UNKNOWN
    assert ai_limits.limit_of(hass, "ai_task.not_there") == ai_limits.UNKNOWN


async def test_the_editor_reads_the_limit_over_the_websocket(hass, ws):  # noqa: F811
    entity = agent(hass, "anthropic", "ai_task", {}, model=None)
    client = await ws(hass)
    await client.send_json_auto_id({"type": "lumilang/draft/limit", "agent": entity})
    told = (await client.receive_json())["result"]
    assert (told["model"], told["limit"], told["small"], told["name"]) == (None, 3000, True, "One")


@pytest.mark.parametrize(
    ("text", "cut"),
    [
        ('{"title": "Sofa", "root": {"type": "col", "children": [{"type": "lab', True),
        ('```json\n{ "root": {"text": "a } in a \\"string\\" {', True),
        ('{"title": "Sofa", "root": {}}', False),
        ('{"root": {"text": "{level} %"},}', False),  # broken, and closed: not cut off
        ('```json\n{"root": {"type": "col"}\n```', False),  # a brace is missing, the fence is closed: asked again
        ("I cannot draw that.", False),
        ("Use {level in the text.", False),
    ],
)
def test_an_object_that_never_closes_is_unfinished(text, cut):
    assert draft.unfinished(text) is cut


async def test_an_answer_that_stops_in_the_middle_says_so_and_asks_once(home):  # noqa: F811
    asked = []

    async def generate(hass, **_):
        asked.append(1)
        return SimpleNamespace(data='{"title": "Sofa", "root": {"type": "col", "children": [')

    with ai_task(generate), pytest.raises(draft.Failed) as told:
        await draft._ask(home, "ai_task.one", "a card", None)
    assert told.value.key == "ai_unfinished" and len(asked) == 1
    assert json.dumps(told.value.placeholders) == "{}"


def test_the_least_the_steps_name_is_what_the_warning_asks_for():
    page = Path(__file__).parents[1] / "frontend/src/editor/AiLimit.tsx"
    assert f"const LEAST = {ai_limits.NEEDS:_};" in page.read_text(encoding="utf-8")
