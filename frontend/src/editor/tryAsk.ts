/* What a tap in Try it asks before it moves the real home: one question for an assistant's version and a design. */
import type { TryQuestion } from "../api/types";
import type { Confirm } from "../context";
import type { T } from "../i18n";

/** What a tap in Try it is about to do on the real home, as the server says (assist.py).  @req HA-174 */
export function askBody(q: TryQuestion, t: T): string {
  if (q.wide) {
    const where = [q.wide.all && t("assist.wide_all"), ...q.wide.where].filter(Boolean).join(", ");
    return [t("assist.ask_wide_body", { action: q.action }), where && t("assist.ask_wide_where", { where }),
      q.also?.length && t("assist.ask_also", { names: q.also.join(", ") })].filter(Boolean).join(" ");
  }
  return [q.opens ? t(`assist.real.${q.opens}`, { device: q.device }) : t("assist.ask_body", { device: q.device, action: q.action }),
    q.also?.length && t("assist.ask_also", { names: q.also.join(", ") })].filter(Boolean).join(" ");
}

/** The question of a tap that reaches what guards the home, on the page: true for yes. One question for an assistant's
 * version and for a design in the editor.  @req HA-174 */
export const askTap = (confirm: (q: Confirm) => Promise<boolean>, q: TryQuestion, t: T): Promise<boolean> =>
  confirm({ title: q.wide ? t("assist.ask_wide_title") : t("assist.ask_title", { device: q.device }), body: askBody(q, t), ok: t("assist.ask_ok"), cancel: t("common.cancel"), danger: true });
