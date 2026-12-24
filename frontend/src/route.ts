/** What the Displays page shows for a URL: a panel element (lumilang.js's), or the app. */
export type Screen =
  | { kind: "panel" } // this browser as a virtual panel: `?panel=`, the one it remembers, or "Use this device as a panel"
  | { kind: "mirror"; id: string }
  | { kind: "app" };

/**
 * `?panel=<id>` and `?mirror=<id>` are a contract (journey.md §1). A user who isn't an admin can't design, and before
 * Displays this page was the kiosk's virtual panel: they still get it, remembered id or "Use this device as a panel".
 * An admin gets it at `?device`.
 */
export function screenFor(search: string, isAdmin: boolean): Screen {
  const q = new URLSearchParams(search);
  const mirror = q.get("mirror");
  if (mirror) return { kind: "mirror", id: mirror };
  if (q.get("panel") || q.has("device") || !isAdmin) return { kind: "panel" };
  return { kind: "app" };
}

export const REMEMBERED = "lumilang_panel_id"; // lumilang.js's KEY
