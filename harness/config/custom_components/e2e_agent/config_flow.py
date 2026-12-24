"""One entry, no questions."""

from homeassistant.config_entries import ConfigFlow


class StubFlow(ConfigFlow, domain="e2e_agent"):
    async def async_step_user(self, user_input=None):
        return self.async_create_entry(title="Stub agent", data={})
