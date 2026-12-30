/* The integrations a design works with (HA-282): in the Share sheet a list its author can change, on a shared design a
 * list with a quick link for what this home does not have. Information only: nothing waits for it. The links are built
 * here from the checked domain and `owner/repository`, never taken from the store. @req HA-282 */
import { useEffect, useState } from "preact/hooks";
import type { ShareSource, WorksWithEntry } from "../api/types";
import { useApp } from "../context";
import { Icon } from "../ui/Icon";

const MY = "https://my.home-assistant.io/redirect";
export const MOST = 20;

/** Where one press leads to add it: Home Assistant's own dialog, or the page of a custom one; null without either. */
export function addLink(e: WorksWithEntry): string | null {
  if (!/^[a-z0-9_]{1,64}$/.test(e.domain)) return null;
  if (!e.custom) return `${MY}/config_flow_start/?domain=${e.domain}`;
  const m = /^([A-Za-z0-9][A-Za-z0-9-]{0,38})\/(?!\.{1,2}$)([A-Za-z0-9._-]{1,100})$/.exec(e.repository ?? "");
  return m ? `${MY}/marketplace_repository/?${new URLSearchParams({ owner: m[1], repository: m[2], category: "integration" })}` : null;
}

/** What a link really adds, where the name (its author's words) does not say it: a third party's repository, a built-in one's domain. */
const plainly = (s: string) => s.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
export const really = (e: WorksWithEntry): string | null => (e.custom ? e.repository ?? null : plainly(e.name) === plainly(e.domain) ? null : e.domain);

export function WorksWith({ list }: { list: (WorksWithEntry & { here?: boolean })[] }) {
  const { t } = useApp();
  if (!list.length) return null;
  return (
    <section class="works-with">
      <h3 class="sect">{t("works.title")}</h3>
      <ul class="plain">
        {list.map((e) => {
          const link = addLink(e);
          return (
            <li class="row wrap" data-domain={e.domain}>
              <span class="grow"><b>{e.name}</b>{e.custom && <span class="muted"> · {t("works.third_party")}</span>}{really(e) && <span class="muted"> · {really(e)}</span>}</span>
              {e.here ? <span class="chip ok">{t("works.here")}</span>
                : link && <a class="btn text" href={link} target="_blank" rel="noopener noreferrer"><Icon name="open-in-new" />{t("works.add", { name: (e.custom && e.repository) || e.name })}</a>}
            </li>
          );
        })}
      </ul>
      <p class="muted">{t("works.help")}</p>
    </section>
  );
}

/** The author's list: found in the design, each with a way out, and one more to add from what this home has. */
export function WorksWithEdit({ source, list, onChange }: { source: ShareSource; list: WorksWithEntry[] | null; onChange: (list: WorksWithEntry[]) => void }) {
  const { t, api } = useApp();
  const [offered, setOffered] = useState<WorksWithEntry[]>([]);
  useEffect(() => { let gone = false; api.shareWorksWith!({}).then((all) => !gone && setOffered(all)).catch(() => {}); return () => { gone = true; }; }, [api]);
  const [busy, setBusy] = useState(false);
  const have = new Set((list ?? []).map((e) => e.domain));
  const more = offered.filter((e) => !have.has(e.domain));
  const add = async (domain: string) => {
    if (!domain) return;
    setBusy(true);
    try {
      const got = await api.shareWorksWith!({ domains: [domain] });
      onChange([...(list ?? []), ...got.filter((e) => !have.has(e.domain))].slice(0, MOST));
    } catch { /* the list stays; it is information */ } finally { setBusy(false); }
  };
  return (
    <section class="works-edit" data-source={source.kind}>
      <span class="lbl">{t("works.title")}</span>
      <div class="row wrap">
        {list === null && <span class="muted" aria-busy="true">{t("works.looking")}</span>}
        {list?.map((e) => (
          <button type="button" class="chip chipbtn" aria-label={t("works.remove", { name: e.name })} title={e.repository ? `github.com/${e.repository}` : undefined}
            onClick={() => onChange(list.filter((x) => x.domain !== e.domain))}>{e.name} ×</button>
        ))}
        {list?.length === 0 && <span class="muted">{t("works.none")}</span>}
        {list && list.length < MOST && more.length > 0 && (
          <select class="inp" disabled={busy} aria-label={t("works.add_one")} value="" onChange={(e) => { const s = e.currentTarget as HTMLSelectElement; void add(s.value); s.value = ""; }}>
            <option value="">{t("works.add_one")}</option>
            {more.map((d) => <option value={d.domain}>{d.name}</option>)}
          </select>
        )}
      </div>
    </section>
  );
}
