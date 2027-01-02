# When something is wrong

[Back to the README](../README.md)

- **The panel says Offline.** It has not been heard from: check its power and Wi-Fi. Offline comes first on its
  row, before any open repair, since nothing else can be fixed while it is away.
- **After Home Assistant restarts, a swipe or a tap does nothing.** Fixed in this version: the panel keeps working
  through a restart. If you still see it, update the integration.
- **After the broker restarts, the panel shows old states.** Fixed in this version: Home Assistant sends the screen
  and its states again once the broker is back, usually within half a minute (the broker connection's retry time).
  A broker that lost everything it kept gets the whole screen again.
- **The Wi-Fi dropped for a while.** The panel reconnects by itself and shows the current states; nothing to do.
- **Restart or Identify on the panel's page says it did not answer.** The panel is offline; an answer that comes at
  once is no longer missed.
- **A repair says the panel adjusted the theme's colours.** It opens only for a change you could see; a tiny shift
  opens none.
- **You removed a panel and want it back.** Removing it clears its screen from the broker, so it shows its own
  "add me" screen; it then appears under *Waiting to be added* again.

## Removing the integration

*Settings → Devices & services → LumiLang*: remove each panel (its broker login made by *Add a panel* goes with
it, and a WebSocket link's secret is forgotten), the account link if there is one, which revokes the grant, and last the
entry that is left. Removing the last entry deletes your conversations with the AI, with the photos in them. Then
remove the integration in HACS, or delete `custom_components/lumilang`, and restart Home Assistant. What the
panels show stays retained on their broker until something else is sent; designs and assistant history stay in
`.storage/lumilang*` until you delete those files.
