# Design screens with your own AI

[Back to the README](../README.md)

Any Assist conversation agent you already have (Anthropic, OpenAI, Google Gemini, OpenRouter, Ollama, …, each with
your own key) can design screens. Home Assistant's built-in agent cannot: it has no model.

1. Add the agent's integration with your key (*Settings → Devices & services*), if you have none yet.
2. In the agent's options, under *Control Home Assistant*, turn on **LumiLang** (next to *Assist*, if you want
   it to control your home as well).
3. Pick that agent in an assistant (*Settings → Voice assistants*) and open Assist.
4. Optional, for pictures: set a **LumiLang MCP server** under any panel's *Configure → Design with Assist*, such as
   `https://lumilang.ai/mcp/anonymous` (the integration has no MCP sign-in, `/mcp` asks for one); it is one setting for every panel. That page and the panel's diagnostics name the agents that have LumiLang on.

Then ask, e.g. "make the kitchen panel a screen with the four lights" or "show my energy flow on the living room
panel". Your key stays in that integration; LumiLang stores none.

The agent gets seven tools: `list_panels` (id, room, glass), `list_entities` (only what is exposed under *Settings →
Voice assistants → Expose*), `get_screen`, `guide` (the LumiLang guide, from the LumiLang MCP server), `render_document`,
`apply_screen` and `revert_screen`. It designs a spec (the panel's own tiles) or, for a free design, a LumiLang document.
`render_document` checks the design for the panel's glass and draws it with live values; each picture is a link
(`/api/lumilang/ai_render/…png`, the link its own credential, kept an hour) that the agent shows in the chat.
Without a LumiLang MCP server, designs are checked here (structure, widget budget, spec compile) and nothing is drawn.

A screen may only show and control exposed entities, in a render as on the panel; bindings take no templates, and an
action is one `domain.service` on entities of that domain. An energy tile reads the sensors in HA's Energy settings,
so those must be exposed too. A room screen (`area`) leaves out the room's unexposed entities, now and at every
recompile, and `apply_screen` lists what it skipped. `apply_screen` replaces the panel's screen at once, as Assist's
own tools act; `revert_screen` or the panel's *Revert last AI change* button puts back the screen it replaced (one
step, kept across restarts).
