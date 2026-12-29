# Design screens with your own AI

[Back to the README](../README.md)

To use your own AI you need an AI provider's integration in Home Assistant and the API key you get from the provider.
The provider charges for the key's use; LumiLang charges nothing and stores no key. Home Assistant's built-in agent
cannot design screens: it has no model.

Steps, checked in Home Assistant 2026.12.4 with the Anthropic integration (names as shown in English; German:
*Einstellungen → Geräte & Dienste → Integration hinzufügen*):

1. Open *Settings → Devices & services → Add integration*, search for **Anthropic** and choose it, or open
   `/config/integrations/dashboard/add?domain=anthropic` (2026.12 asks "Do you want to set up Anthropic?"; answer OK).
2. Paste the API key from the provider's console and press *Submit*.
3. Home Assistant adds, by itself, one conversation agent (*Claude conversation*) and one AI task (*Claude AI Task*),
   both on the model *Claude Haiku 5.5*; *Name and assign* only names the two devices and gives them an area. You
   choose nothing under *Voice assistants* for this.
4. In the editor, *Create it with AI* lists the conversation agents and uses the one you pick: nothing else is needed.
   It can only use entities shared with assistants (*Settings → Voice assistants → Expose*): lights, switches and the
   like are shared by default, helpers such as *input_boolean* are not.
5. For Assist by chat or voice, add an assistant: *Settings → Voice assistants → Add assistant*, give it a name and
   pick the agent under *Conversation agent*, then open Assist (the speech-bubble button, or the key `a`) and choose
   the assistant at the top.
6. Optional, for an agent that uses LumiLang's tools (below): in the agent's settings (the cogwheel beside *Claude
   conversation* on the Anthropic page), under *AI tools*, tick **LumiLang** (*Device control* is ticked already). *Create it with AI* in
   the editor does not need this from the release that sends the shared devices with the request; Assist does.
7. Optional, for pictures: set a **LumiLang MCP server** under *Designs → Settings → Design with Assist*, such as
   `https://lumilang.ai/mcp/anonymous` (the integration has no MCP sign-in, `/mcp` asks for one); it is one setting for every panel. That page and a panel's diagnostics name the agents that have LumiLang on.

Other providers, read from the source of Home Assistant 2026.12.4 (not run here): **OpenAI** (*ChatGPT*) and **Google
Gemini** take an API key and add a conversation agent and an AI task by themselves (and speech services); **Ollama**
takes the address of your Ollama server (and a key, if it has one), and you then use *Add conversation agent* on its
page to choose a model.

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
