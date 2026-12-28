/* What keeps a version from being shared, each said where it is, with a text to put there instead (R107). */
import { useState } from "preact/hooks";
import type { PublishLeak } from "../api/types";
import { useApp } from "../context";

const WHY = ["name", "entity_id", "host", "email", "secret"] as const;

/** A text of the document or of its sample values: what the person can change here. A port's is changed in the table. */
export const fixable = (l: PublishLeak): boolean => l.value !== undefined && /^(main\.lumi|state\/sample)\.json#/.test(l.path) && !l.path.endsWith("/~key");

/** What to put there: a neutral word for a name, the same for a node's id (numbered); nothing safe for the rest. */
export const suggestion = (l: PublishLeak, i: number, name: string): string => (l.field === "id" ? `item_${i + 1}` : l.why === "name" ? name : "");

export function Leaks({ leaks, onReplace }: { leaks: PublishLeak[]; onReplace: (said: Record<string, string>) => void }) {
  const { t } = useApp();
  const [typed, setTyped] = useState<Record<string, string>>({});
  const text = (l: PublishLeak, i: number) => typed[l.path] ?? suggestion(l, i, t("publish.leak.neutral"));
  const where = (l: PublishLeak) => {
    if (l.node) return t("publish.leak.node", { node: l.node, id: l.id ?? "", field: l.field ?? "" });
    if (l.path.startsWith("state/")) return t("publish.leak.sample", { field: l.field ?? "" });
    if (l.path.startsWith("bindings")) return t("publish.leak.port", { n: Number(/ports\/(\d+)/.exec(l.path)?.[1] ?? 0) + 1, field: l.field ?? "" });
    return t("publish.leak.doc", { field: l.field ?? l.path });
  };
  const ready = leaks.map((l, i) => [l, text(l, i)] as const).filter(([l, v]) => fixable(l) && v.trim());
  if (!leaks.length) return null;
  return (
    <section class="alert err publish-leaks" role="alert">
      <p>{t("publish.leak.intro", { n: leaks.length })}</p>
      <ul class="plain">
        {leaks.map((l, i) => (
          <li key={l.path}>
            <div><b>{where(l)}</b> <span>{t(`publish.leak.why.${WHY.find((w) => w === l.why) ?? "other"}`, { value: l.value ?? "" })}</span></div>
            {fixable(l) ? (
              <div class="row">
                <input class="inp grow" aria-label={t("publish.leak.replacement", { where: where(l) })} value={text(l, i)} maxLength={200}
                  onInput={(e) => setTyped({ ...typed, [l.path]: (e.currentTarget as HTMLInputElement).value })} />
                <button type="button" class="btn text" disabled={!text(l, i).trim()} onClick={() => onReplace({ [l.path]: text(l, i).trim() })}>{t("publish.leak.replace")}</button>
              </div>
            ) : <div class="muted">{t("publish.leak.in_table")}</div>}
          </li>
        ))}
      </ul>
      {ready.length > 1 && <button type="button" class="btn out" onClick={() => onReplace(Object.fromEntries(ready.map(([l, v]) => [l.path, v.trim()])))}>{t("publish.leak.replace_all")}</button>}
    </section>
  );
}
