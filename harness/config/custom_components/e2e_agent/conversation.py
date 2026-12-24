"""The agent: the user's text is a JSON list of {"tool", "args"}; the reply is the list of their results."""

from __future__ import annotations

import json

from homeassistant.components import conversation
from homeassistant.helpers import intent, llm

API = "lumilang"


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([StubAgent(entry)])


class StubAgent(conversation.ConversationEntity):
    _attr_name = "Stub agent"
    _attr_supported_features = conversation.ConversationEntityFeature.CONTROL

    def __init__(self, entry) -> None:
        self._attr_unique_id = entry.entry_id

    @property
    def supported_languages(self):
        return "*"

    async def _async_handle_message(self, user_input, chat_log):
        # As a provider integration does: HA builds the API instance with this user's context.
        await chat_log.async_provide_llm_data(user_input.as_llm_context("e2e_agent"), API)
        calls = [llm.ToolInput(c["tool"], c.get("args", {})) for c in json.loads(user_input.text)]
        content = conversation.AssistantContent(agent_id=self.entity_id, tool_calls=calls)
        results = [r.tool_result async for r in chat_log.async_add_assistant_content(content)]
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech(json.dumps(results))
        return conversation.ConversationResult(response=response, conversation_id=chat_log.conversation_id)
