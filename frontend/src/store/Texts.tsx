/* Everything written in a screen that is about to be shared, each with a field to put something else there (HA-30).
 * What must not leave (an entity ID, an address, a secret) is marked; names are the person's to judge. */
import type { PublishLeak, PublishText } from "../api/types";
import { useApp } from "../context";

const WHY = ["entity_id", "host", "email", "secret"] as const;

export function Texts({ texts, leaks, onReplace }: { texts: PublishText[]; leaks: PublishLeak[]; onReplace: (said: Record<string, string>) => void }) {
  const { t } = useApp();
  const where = (l: PublishLeak | PublishText) => {
    if (l.node) return t("publish.leak.node", { node: l.node, id: l.id ?? "", field: l.field ?? "" });
    if (l.path.startsWith("state/")) return t("publish.leak.sample", { field: l.field ?? "" });
    if (l.path.startsWith("generator/")) return t("publish.leak.tile", { field: l.field ?? "" });
    if (l.path.startsWith("bindings")) return t("publish.leak.port", { n: Number(/ports\/(\d+)/.exec(l.path)?.[1] ?? 0) + 1, field: l.field ?? "" });
    return t("publish.leak.doc", { field: l.field ?? l.path });
  };
  const why = (code: string) => t(`publish.leak.why.${WHY.find((w) => w === code) ?? "other"}`);
  // Found where this list has no field: a port's row, or the name of a sample value.
  const elsewhere = leaks.filter((l) => !texts.some((x) => x.path === l.path));
  return (
    <section class="publish-texts">
      <p class="muted">{t("publish.texts.help")}</p>
      {!!leaks.length && <div class="alert err" role="alert">{t("publish.texts.check", { n: leaks.length })}</div>}
      {!!elsewhere.length && <ul class="plain">{elsewhere.map((l) => <li key={l.path}><b>{where(l)}</b> {why(l.why)}</li>)}</ul>}
      {!texts.length && <p class="muted">{t("publish.texts.none")}</p>}
      <ul class="plain">
        {texts.map((x) => (
          <li key={x.path}>
            <label>
              <span><b>{where(x)}</b> {x.why && <span class="chip err">{why(x.why)}</span>}</span>
              <input class="inp" value={x.value} maxLength={20000} aria-invalid={x.why ? "true" : undefined}
                onChange={(e) => onReplace({ [x.path]: (e.currentTarget as HTMLInputElement).value })} />
            </label>
          </li>
        ))}
      </ul>
    </section>
  );
}
