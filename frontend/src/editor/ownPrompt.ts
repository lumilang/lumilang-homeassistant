/* The text a person copies for their own AI to go on with a design that exists: the one place it is made. */
import type { T } from "../i18n";

/** A name on one line: a line break in it would read as a line of the prompt's own. */
const oneLine = (name: string) => name.replace(/[\s\p{Cc}]+/gu, " ").trim();

/** Says the first step (open it, show it), then names the design. Names stand on lines of their own, without quotation marks:
 * a name that ends in an inch sign (4.0") reads broken inside them. The id is what `screens.read` takes where two designs
 * have one name. The last line is for a prompt sent without a wish: the AI then shows the design before it asks. @req HA-176 */
export function ownPrompt(t: T, design: { name: string; id?: string }, panel?: string | null): string {
  const own = oneLine(design.name), name = design.id ? t("handoff.with_id", { name: own, id: oneLine(design.id) }) : own;
  return [t("handoff.prompt"), t("handoff.prompt_design", { name }), ...(panel ? [t("handoff.prompt_panel", { name: oneLine(panel) })] : []), t("handoff.prompt_ask")].join("\n");
}
