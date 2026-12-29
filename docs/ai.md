# Design screens with your own AI

<!-- @req HA-231 HA-232 -->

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

## Choose the model: Opus, low effort, 30,000 output tokens

Out of the box (Home Assistant 2026.12.4) the Anthropic integration uses *Claude Haiku 5.5*, effort *low* and at most
3,000 output tokens, and with *Recommended model settings* on you cannot change any of them. A design is long: in our
45 test runs (Claude Code, no HA) a design used 856 to 19,984 output tokens including thinking, median 4,038, and 29 of
the 45 used more than 3,000. The limit counts thinking too. At the limit Home Assistant stops with "Claude reached the
output token limit before completing the response." and the design is lost. To use Opus with low effort and room for
30,000 output tokens:

1. *Settings → Devices & services → Anthropic*. Beside *Claude conversation* open the cogwheel and choose *Reconfigure*.
   (*Create it with AI* in the editor asks this agent. Do the same for *Claude AI Task* if you want AI-drawn dashboard
   cards to use it too.)
2. Switch **Recommended model settings** off. Under **Model** pick **Claude Opus 5.5** (a newer Opus in the list works
   the same; the field also takes a model name you type). Submit.
3. On the next page, *Model-specific options*, set **Maximum tokens to return in response** to `30000`. Leave *Thinking
   type* on *Adaptive*. Set **Effort** to **Low**. Submit.

If you see the limit message, raise the number; the model's own ceiling is the top of that field. Steps read from the
source of Home Assistant 2026.12.4 (`anthropic/const.py`, `config_flow.py`, `entity.py`), not clicked through in a real
Home Assistant with a key; the labels are Home Assistant's English ones.

## What a design costs

With an API key the provider bills every request. Anthropic's list prices (platform.claude.com/docs/en/about-claude/pricing,
read 2026-12-29), per million tokens, input / output: Haiku 5.5 $0.10 / $0.50, Sonnet 5.5 $2 / $10, Opus 5.5 $4 / $20.
One request through Home Assistant, by our measured tokens (input 13,072, 9,617 and 9,617; output 8,021, 2,784 and an
assumed 3,000 for Opus at low effort; the measured ones came through Claude Code and so include its ~3,300 tokens of
system text):

| Model | one design with an API key | designs a month before Claude Pro ($20) is cheaper |
|---|---|---|
| Haiku 5.5 | about $0.005 | about 3,800 |
| Sonnet 5.5 | about $0.047 | about 425 |
| Opus 5.5, low effort | about $0.10 | about 200 |

Through a Claude plan and LumiLang's MCP server (*Connect your AI to Home Assistant* on lumilang.ai) nothing is billed
per design: the plan's fee covers it, within its usage limits (Anthropic publishes no token counts for them). The
assistant works in several steps (guide, check, render, fix), so the same design is worth more in API prices there:
three real Opus 5.5 designs at low effort in Claude Code against the public LumiLang MCP server cost $0.35, $0.22 and
$0.23 at list prices (mean $0.27; 121,070 to 228,615 tokens read or written as input, 3,101 to 4,486 output; Sonnet 5.5 one
design $0.19, Haiku 5.5 $0.016). So a plan is **not** cheaper than an API key for a light or regular user: 5 designs a
month cost about $0.50 with Opus and a key, and the plan costs $20. It is free to you if you pay for the plan anyway, and
it is the cheaper way once you make more than about 200 Opus designs a month (Pro). For a plan to be worth 20 times its fee
in API prices you need about 1,500 such Opus designs a month on Pro ($400), about 7,500 on Max ($2,000); whether the usage
limits allow that is not published, so we do not promise it. Prices change; check the page.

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
