"""The stub AI Task entity of the e2e tests: it answers what `answers.json` (in /config) lists, one per request, and
keeps what it was asked in `asked.json` and the pictures it was handed in `pictures.json`. Home Assistant's own ai_task
component calls it, as it calls a provider."""

from __future__ import annotations

import base64
import json
from pathlib import Path

from homeassistant.components import ai_task, conversation


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([StubTask(entry)])


class StubTask(ai_task.AITaskEntity):
    _attr_name = "Stub drawing"
    _attr_supported_features = (
        ai_task.AITaskEntityFeature.GENERATE_DATA | ai_task.AITaskEntityFeature.SUPPORT_ATTACHMENTS
    )

    def __init__(self, entry) -> None:
        self._attr_unique_id = f"{entry.entry_id}_task"

    async def _async_generate_data(
        self, task: ai_task.GenDataTask, chat_log: conversation.ChatLog
    ) -> ai_task.GenDataTaskResult:
        folder = Path(self.hass.config.path("e2e_ai"))
        answers, asked = folder / "answers.json", folder / "asked.json"

        def take() -> str:
            left = json.loads(answers.read_text()) if answers.exists() else []
            seen = json.loads(asked.read_text()) if asked.exists() else []
            asked.write_text(json.dumps([*seen, task.instructions]))
            answers.write_text(json.dumps(left[1:]))
            # As a provider does: it opens the files while the request runs.
            handed = [
                {"mime": a.mime_type, "path": str(a.path), "data": base64.b64encode(a.path.read_bytes()).decode()}
                for a in task.attachments or []
            ]
            (folder / "pictures.json").write_text(json.dumps(handed))
            return json.dumps(left[0]) if left else "{}"

        text = await self.hass.async_add_executor_job(take)
        return ai_task.GenDataTaskResult(conversation_id=chat_log.conversation_id, data=text)
