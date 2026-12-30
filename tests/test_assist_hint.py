"""@req HA-117 HA-185 Settings says how Assist gets LumiLang's tools while no assistant uses an agent that has them
(`ai.assistants_with_api`): Home Assistant's own agent is Assist's until the person makes an assistant."""

from __future__ import annotations

import sys
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import ai


def pipelines(*named: tuple[str, str]):
    module = SimpleNamespace(
        async_get_pipelines=lambda hass: [SimpleNamespace(name=n, conversation_engine=e) for n, e in named]
    )
    return patch.dict(sys.modules, {"homeassistant.components.assist_pipeline.pipeline": module})


@pytest.fixture
def agents(hass):
    """Two agents of one made-up provider: one with LumiLang's tools, one without."""
    entry = MockConfigEntry(
        domain="provider",
        subentries_data=[
            ConfigSubentryData(
                subentry_id="with",
                subentry_type="conversation",
                title="With",
                data={"llm_hass_api": ["assist", "lumilang"]},
                unique_id=None,
            ),
            ConfigSubentryData(
                subentry_id="without",
                subentry_type="conversation",
                title="Without",
                data={"llm_hass_api": ["assist"]},
                unique_id=None,
            ),
        ],
    )  # fmt: skip
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for sub in ("with", "without"):
        registry.async_get_or_create(
            "conversation", "provider", sub, suggested_object_id=sub, config_entry=entry, config_subentry_id=sub
        )
    return entry


def test_no_assistant_with_the_agent_says_none(hass, agents):
    with pipelines(("Home Assistant", "conversation.home_assistant"), ("Plain", "conversation.without")):
        assert ai.assistants_with_api(hass) == []


def test_an_assistant_with_the_agent_is_named(hass, agents):
    with pipelines(("Home Assistant", "conversation.home_assistant"), ("Designer", "conversation.with")):
        assert ai.assistants_with_api(hass) == ["Designer"]


def test_what_home_assistant_does_not_let_it_read_is_none(hass, agents):
    def broken(_hass):
        raise KeyError("no pipelines")

    with patch.dict(
        sys.modules, {"homeassistant.components.assist_pipeline.pipeline": SimpleNamespace(async_get_pipelines=broken)}
    ):
        assert ai.assistants_with_api(hass) is None
