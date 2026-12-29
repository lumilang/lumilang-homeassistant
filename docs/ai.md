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

Home Assistant 2026.12.4 makes its Anthropic agent with *Claude Haiku 5.5*, effort *Low* and at most 3,000 output
tokens, and with *Recommended model settings* on none of it can be changed. The limit counts thinking too. When an
answer needs more, Home Assistant stops with "Claude reached the output token limit before completing the response."
Make a second agent only for LumiLang and leave the first one as it is: Opus costs about 40 times Haiku per token
(list prices, $4 against $0.10 input), so keep the cheap default for voice control and everyday chat. Every name below is as Home Assistant 2026.12.4
shows it in English (German: [ai.de.md](ai.de.md)); the pictures are from a real run with made-up devices.

1. Open *Settings → Devices & services* and the tile **Anthropic**.
   ![The Anthropic page](images/ai-opus/en-1-anthropic.png)
2. Press **Add conversation agent**. Under **Name** type `LumiLang designer`; leave **Instructions**. Under **AI tools**
   *Device control* stays ticked and **LumiLang** can stay off (see below). Untick **Recommended model settings**.
   ![The new agent](images/ai-opus/en-2-agent-form.png)
3. Click the field **Model**, type `opus` and choose **Claude Opus 5.5** (a model name you type works too). Leave
   **Caching strategy**. Press **Submit**.
   ![Model chosen](images/ai-opus/en-3-model.png)
4. On *Model-specific options* type `30000` into the box at the right of **Maximum tokens to return in response**. **Effort**
   already shows **Low**; leave it. There is no thinking field: Opus 5.5 accepts only *adaptive* thinking, and Home
   Assistant sets that. Press **Submit**, then **Finish**.
   ![Tokens and effort](images/ai-opus/en-4-tokens.png)
5. For cards drawn by AI, press **Add AI task**, name it `LumiLang cards` and do steps 2 to 4 again (an AI task has no
   *AI tools*).
   ![Agent and task added](images/ai-opus/en-5-both.png)
6. Use the agent: *Designs*, open a design, **Ask AI**, under **Assistant** choose `LumiLang designer`, type what you want,
   press **Draft it**.
   ![Ask AI](images/ai-opus/en-6-ask-ai.png)
7. Use the AI task: a dashboard card needs a dashboard of your own (2026.12's *Overview* is generated): *Settings →
   Dashboards → Add dashboard → New dashboard from scratch*, open it, **Edit dashboard**, **Add card**, the tab **By
   card**, search `LumiLang`, choose the LumiLang card. Type into **Describe your card in a sentence**, choose
   `LumiLang cards` in the list beside **Make it** (it shows when there are two AI tasks or more), press **Make it**.
   ![The card editor](images/ai-opus/en-7-card.png)
   ![The card it made](images/ai-opus/en-8-card-made.png)

**Is the LumiLang tool ticked for the agent?** Not for *Ask AI* or the card: the editor sends the shared devices with
the question (it worked with *LumiLang* off, above). Tick **LumiLang** (*Settings → Devices & services → Anthropic*, the
cogwheel of the agent, **AI tools**) only for chat with Assist, so the agent can use LumiLang's tools; that adds 7 tools
and about 2,600 input tokens to every request (5,871 against 3,240 tokens written to the cache).

**What it used**, Home Assistant 2026.12.4, one run each, in the lab with made-up devices; list prices of Opus 5.5
($4 input, $5 cache write, $20 output per million tokens) and Haiku 5.5 ($0.10, $0.125, $0.50), pricing page read
2026-12-29:

| Answer | Model | input | written to cache | output (of it thinking) | seconds | list price |
|---|---|---|---|---|---|---|
| *Ask AI*, LumiLang tool off | Opus 5.5, low | 425 | 3,240 | 106 (0) | 1.4 | $0.020 |
| *Ask AI*, LumiLang tool on | Opus 5.5, low | 424 | 5,871 | 168 (0) | 1.7 | $0.034 |
| *Ask AI*, the default agent | Haiku 5.5, low, 3,000 | 425 | 3,240 | 311 (205) | 2.5 | $0.0006 |
| a card, `LumiLang cards` | Opus 5.5, low | 4,742 | 0 | 1,218 (0) | 9.0 | $0.043 |

**Cut off at 3,000?** Not in these four answers: the largest was 1,218 output tokens. A free LumiLang document written by
an assistant is longer (3,101 to 4,486 output tokens in 3 earlier runs through Claude Code, not through Home Assistant),
so 3,000 can cut that kind. Seen at the limit (the agent set to 60): Home Assistant stops the answer, and *Ask AI* asks
twice (two requests are billed) and then says "The assistant did not come back with a design that uses your devices,
even on a second try." That text names the devices, not the limit: if you see it, raise **Maximum tokens**.

**Time out?** Not with Opus at low effort: 1.4 s and 9.0 s. The limits are: the Anthropic library waits up to 10 minutes
for an answer, a card waits 240 s ("Your AI took too long to answer"), the *Ask AI* dialog has no limit of its own.

**Home Assistant 2026.2 (read from its source, not run):** the integration has no *Effort* and no *Thinking type*. Its
pages are *Basic settings* (name, instructions, *Control Home Assistant*, *Recommended model settings*), *Advanced
settings* (*Model*, *Maximum tokens to return in response*, *Temperature*) and *Model-specific options* (*Thinking
budget*, web search); the default model is Claude Haiku 4.5. It sends thinking "disabled" unless a thinking budget of
1,024 or more is set. Anthropic's answer for Opus 5.5 with thinking disabled (one test request): "thinking.type.disabled
is not supported for this model", so Opus 5.5 needs 2026.12.

## What a design costs

With an API key the provider bills every request. The table above is what Home Assistant's *Ask AI* and card cost at
list prices: $0.02 to $0.04 with Opus 5.5, under a cent with Haiku 5.5, one run each. Those are tile screens. A free
LumiLang document written by an assistant through LumiLang's MCP server (*Connect your AI to Home Assistant* on
lumilang.ai) is bigger: three real Opus 5.5 designs at low effort in Claude Code cost $0.35, $0.22 and $0.23 at list
prices (mean $0.27; 121,070 to 228,615 input tokens, 3,101 to 4,486 output; Sonnet 5.5 one design $0.19, Haiku 5.5
$0.016).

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

## Use your own subscription instead

If you have a Claude plan, an assistant that can add an MCP server (a connector) can design through LumiLang's MCP server
and no API key is used. How to start: [Connect your AI to Home Assistant](https://lumilang.ai/home-assistant/ai/).
When is it cheaper? Through a Claude plan nothing is billed per design: the fee covers it, within the plan's usage limits
(Anthropic publishes no token counts for them). So a plan is **not** cheaper for a light user: 5 *Ask AI* designs a month
cost about $0.10 by key, the plan costs $20; *Ask AI* is not something a plan runs. It is free to you if you pay for the
plan anyway. A free document written by an assistant through LumiLang's MCP server costs about $0.27 when the API bills
the same work (mean of the three Claude Code runs above), so 5 a month are $1.35 against $20. The plan is cheaper than
the API above about 75 free documents a month (Pro $20). At about 1,490 free documents a month on Pro ($400 in API
prices) or about 7,460 on Max ($2,000) the plan's value is 20 times its fee, and more above that. Whether the usage
limits allow that is not published, so we do not promise it. Prices change; check the page.
