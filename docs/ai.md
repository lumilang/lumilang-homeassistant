# Design screens with your own AI

<!-- @req HA-231 HA-232 -->

[Back to the README](../README.md) · [Deutsch](ai.de.md)

To use your own AI you need an AI provider's integration in Home Assistant and the API key you get from the provider.
The provider charges for the key's use; LumiLang charges nothing and stores no key. Home Assistant's built-in agent
cannot design screens: it has no model.

## 1. Connect an AI

Checked in Home Assistant 2026.12.4 with the Anthropic integration (names as Home Assistant shows them in English; in
German start at *Einstellungen → Geräte & Dienste → Integration hinzufügen*):

1. Open *Settings → Devices & services → Add integration*, search for **Anthropic** and choose it.
2. Paste the API key from the provider's console and press *Submit*.
3. Home Assistant adds a conversation agent (*Claude conversation*) and an AI task (*Claude AI Task*) by itself, both
   on *Claude Haiku 5.5*. Nothing is needed under *Voice assistants* for the editor.
4. The editor's **Ask AI** lists your conversation agents and uses the one you pick. It can only use entities shared
   with assistants (*Settings → Voice assistants → Expose*): lights and switches are shared by default, helpers such as
   *input_boolean* are not.

**OpenAI** (*ChatGPT*) and **Google Gemini** work the same way: an API key, and the agent and AI task are added by
themselves. **Ollama** takes the address of your Ollama server; then use *Add conversation agent* on its page to
choose a model. (Read from the source of Home Assistant 2026.12.4, not run.)

## 2. Choose the model

Home Assistant's default agent is cheap but small, so for the best results make a second agent only for LumiLang with
these three settings:

- **Model:** Claude Sonnet 5.5 or Claude Opus 5.5
- **Effort:** Low
- **Maximum tokens to return in response:** 30000

Leave the first agent as it is for voice control and everyday chat. The pictures show Opus.

1. Open *Settings → Devices & services* and the tile **Anthropic**.
   ![The Anthropic page](images/ai-opus/en-1-anthropic.png)
2. Press **Add conversation agent**. Under **Name** type `LumiLang designer`; leave **Instructions**. Untick
   **Recommended model settings**.
   ![The new agent](images/ai-opus/en-2-agent-form.png)
3. Click the field **Model**, type `sonnet` or `opus` and choose **Claude Sonnet 5.5** or **Claude Opus 5.5**. Press **Submit**.
   ![Model chosen](images/ai-opus/en-3-model.png)
4. On *Model-specific options* type `30000` into the box beside **Maximum tokens to return in response**. **Effort**
   already shows **Low**; leave it. Press **Submit**, then **Finish**.
   ![Tokens and effort](images/ai-opus/en-4-tokens.png)
5. For cards drawn by AI, press **Add AI task**, name it `LumiLang cards` and do steps 2 to 4 again.
   ![Agent and task added](images/ai-opus/en-5-both.png)

Leave **LumiLang** unticked under *AI tools* for these two: **Ask AI** and the card send the shared devices
themselves. Tick it only for an agent you chat with in Assist (it adds 7 tools and about 2,600 input tokens to every
request).

## 3. Ask for a design

In the editor, open a design, press **Ask AI**, choose `LumiLang designer` under **Assistant**, write what you want and
press **Draft it**, for example "make the kitchen panel a screen with the four lights" or "show my energy flow on the
living room panel".

![Ask AI](images/ai-opus/en-6-ask-ai.png)

For a drawn card you need a dashboard of your own (the generated *Overview* cannot be edited): *Settings → Dashboards
→ Add dashboard → New dashboard from scratch*, open it, **Edit dashboard**, **Add card**, the tab **By card**, search
`LumiLang` and choose the card **LumiLang**. Type into **Describe your card in a sentence**, choose `LumiLang cards` in the
list beside **Make it** (it shows when you have two AI tasks or more) and press **Make it**.

![The card editor](images/ai-opus/en-7-card.png)
![The card it made](images/ai-opus/en-8-card-made.png)

For chat with Assist, add an assistant (*Settings → Voice assistants → Add assistant*), pick the agent under
*Conversation agent*, tick **LumiLang** under *AI tools* in the agent's settings, open Assist (the speech-bubble
button, or the key `a`) and choose the assistant at the top. For pictures there, set a LumiLang MCP server under
*Displays → Settings → Design with Assist*, such as `https://lumilang.ai/mcp/anonymous`; it is one setting for every
panel.

### Photos and earlier requests

<!-- @req HA-320 HA-321 -->

Up to three photos can go with a request: a sketch of the screen, the controls of a device, a room, or a screen whose look
you like. Press the picture key beside the field (on a phone it offers the camera and your pictures), paste a picture or
drop one on the field. The AI uses a photo as an example; the photo itself does not become part of the design. In the
editor the AI chooses and arranges ready tiles, so a photo decides what is shown and where; a drawn card and *Change with
AI* can also follow the look of a screen on a photo.

Home Assistant hands photos only to an AI task, so with photos the AI task of the same account answers in place of the
conversation agent. LumiLang says before you send anything if an AI cannot take photos, and afterwards if the AI says it
could not see them or does not say what it saw.

**Conversation with your AI** (the speech-bubble key) shows every request for a design or a drawn card, the answers, the
ones that came to nothing, and each version, which you can look at and go back to. Whoever administers this Home
Assistant can read it.

Photos go only to the AI you set up. They are made smaller in your browser, without the place and the camera's data; Home
Assistant deletes its file as soon as the AI has answered, or at its next start if it was interrupted. The conversation
keeps small pictures of them until you delete it or the design, or remove LumiLang from Home Assistant; it is not part of a design you share, export or publish, but it is in Home Assistant's backups.

## 4. Use a plan you already pay for

If you have a Claude plan, an assistant that can add an MCP server (a connector) designs through LumiLang's MCP server,
and no API key is used. In Home Assistant open *Displays → Design with AI (MCP)*, sign in with a LumiLang account
(or make a trial link under *More options* to look first without one) and add the address shown there to your assistant.
ChatGPT offers custom MCP servers in developer mode; we have not tried it there. How to start: [Connect your AI to Home Assistant](https://lumilang.ai/home-assistant/ai/).
*Ask AI* in the editor is not something a plan runs; it uses the key.

## 5. What it costs

A drawn screen costs about 10 to 30 cents with an API key, depending on the model and the design. Over MCP with an AI
subscription you already have it costs far less: it counts against the plan's usage limits and brings no extra bill.
Prices as of 2026-12-29; they change.

## 6. If something goes wrong

- **Cut off at the token limit.** The limit counts thinking too. It is 3,000 by default with Anthropic and OpenAI, and
  for Google's conversation agent; Google's AI task starts at 19,400. LumiLang warns before you ask where it can read a
  limit that is too small, and says so when an answer was cut off or stopped in the middle. [How to raise the limit for
  each AI integration](https://lumilang.ai/home-assistant/ai/#token-limit).
- **No answer.** Opus at low effort answered in 1.4 s and 9.0 s here. A card gives up after 240 s ("Your AI took too
  long to answer"); the Anthropic library waits up to 10 minutes; the *Ask AI* dialog has no limit of its own.
- **Older Home Assistant.** Opus 5.5 needs Home Assistant 2026.12. Version 2026.2 has no *Effort* and no *Thinking
  type*, defaults to Claude Haiku 4.5 and sends thinking "disabled", which Opus 5.5 refuses.

## For assistants: tools and limits

The agent gets seven tools: `list_panels` (id, room, glass), `list_entities` (only what is exposed), `get_screen`,
`guide` (the LumiLang guide, from the LumiLang MCP server), `render_document`, `apply_screen` and `revert_screen`. It
designs a spec (the panel's own tiles) or, for a free design, a LumiLang document. `render_document` checks the design
for the panel's glass and draws it with live values; each picture is a link (`/api/lumilang/ai_render/…png`, the link
its own credential, kept an hour) that the agent shows in the chat. Without a LumiLang MCP server, designs are checked
here (structure, widget budget, spec compile) and nothing is drawn.

A screen may only show and control exposed entities, in a render as on the panel; bindings take no templates, and an
action is one `domain.service` on entities of that domain. An energy tile reads the sensors in HA's Energy settings,
so those must be exposed too. A room screen (`area`) leaves out the room's unexposed entities, now and at every
recompile, and `apply_screen` lists what it skipped. `apply_screen` replaces the panel's screen at once, as Assist's own
tools act; `revert_screen` or the panel's *Revert last AI change* button puts back the screen it replaced (one step,
kept across restarts).

## For the curious: how we measured

Home Assistant 2026.12.4 with LumiLang 0.4.5, made-up devices, one run each; list prices of Opus 5.5 ($4 input, $5
cache write, $20 output per million tokens) and Haiku 5.5 ($0.10, $0.125, $0.50), pricing page read 2026-12-29:

| Answer | Model | input | written to cache | output (of it thinking) | seconds | list price |
|---|---|---|---|---|---|---|
| *Ask AI*, LumiLang tool off | Opus 5.5, low | 425 | 3,240 | 106 (0) | 1.4 | $0.020 |
| *Ask AI*, LumiLang tool on | Opus 5.5, low | 424 | 5,871 | 168 (0) | 1.7 | $0.034 |
| *Ask AI*, the default agent | Haiku 5.5, low, 3,000 | 425 | 3,240 | 311 (205) | 2.5 | $0.0006 |
| a card, `LumiLang cards` | Opus 5.5, low | 4,742 | 0 | 1,218 (0) | 9.0 | $0.043 |

A free-form design written by an assistant is longer: three real Opus 5.5 designs at low effort in Claude Code through
LumiLang's MCP server cost $0.35, $0.22 and $0.23 at list prices (mean $0.27; 121,070 to 228,615 input tokens, 3,101 to
4,486 output), which is where 3,000 output tokens can cut. The same work on Sonnet 5.5 (one design) cost $0.19 and on
Haiku 5.5 $0.016. The limit test used an agent set to 60
tokens. Versions: Opus 5.5 accepts only adaptive thinking, which Home Assistant sets, so there is no thinking field.
Home Assistant 2026.2 was read from its source, not run; its refusal of Opus 5.5 with thinking disabled was one test
request ("thinking.type.disabled is not supported for this model").
