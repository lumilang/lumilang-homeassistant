/* How long an assistant may read this home (HA-176): the person's choice with Connect and with Extend. */
import type { Assistant, Maker } from "../api/types";
import { useApp } from "../context";
import type { T } from "../i18n";

const HOUR = 3600, DAY = 24 * HOUR;
const CHOICES = [[HOUR, "life.hour"], [DAY, "life.day"], [3 * DAY, "life.days3"], [7 * DAY, "life.days7"], [14 * DAY, "life.days14"]] as const;
export const LIFETIME = 7 * DAY;

/** The chosen time in words; null for a time that is none of the choices, or none. */
export const lifeText = (t: T, seconds: number | null | undefined) => { const found = CHOICES.find(([s]) => s === seconds); return found ? t(found[1]) : null; };

/** An assistant as a person can check it: its own name, which is only its claim, and the host its sign-in came from. */
export const called = (t: T, it: { name: string | null; host?: string | null }) =>
  it.host ? `${it.name ?? t("link.item.nameless")} (${it.host})` : it.name ?? t("link.item.nameless");

/** The assistant that made a version; null where that is not known. */
export const makerOf = (t: T, by: Maker | undefined) => (by?.name || by?.host ? called(t, { name: by.name ?? null, host: by.host }) : null);

/** An assistant that wants the waiting connection and gets it only with the person's yes: it belongs to another home, or the person ended it a moment ago. */
export function Asks({ it, onYes }: { it: Assistant; onYes: () => void }) {
  const { t } = useApp();
  const who = it.elsewhere;
  if (!who) return null;
  return (
    <div class="link-asks" role="status">
      <p>{who.revoked ? t("link.item.again", { name: called(t, who) }) : who.name ? t("link.item.elsewhere", { name: called(t, who) }) : t("link.item.elsewhere_nameless")}</p>
      <button class="btn" onClick={onYes}>{t(who.revoked ? "link.again" : "link.move")}</button>
    </div>
  );
}

export function Lifetime({ value, onChange, more = false }: { value: number; onChange: (seconds: number) => void; more?: boolean }) {
  const { t } = useApp();
  return (
    <label class="lifetime">{t(more ? "life.more" : "life.label")}
      <select value={String(value)} onChange={(e) => onChange(Number((e.target as HTMLSelectElement).value))}>
        {CHOICES.map(([seconds, key]) => <option value={String(seconds)}>{t(key)}</option>)}
      </select>
    </label>
  );
}
