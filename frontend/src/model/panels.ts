import type { Panel } from "../api/types";

/** A panel that is there now: online, or online with a repair open ("attention", e.g. the harmless `theme_walked`).
 * What a preview can reach and what an install is shown on is judged by this one rule. */
export const reachable = (p: Pick<Panel, "status">): boolean => p.status === "online" || p.status === "attention";
