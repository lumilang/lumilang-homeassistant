/* Photos beside a request to the person's own AI: a sketch, a device's controls, a room, a screen to copy the look of. They are
 * made smaller in this browser (photos.js) and lie beside the request until it is sent. Home Assistant hands pictures to AI
 * tasks alone, so which one reads them is asked before anything is sent: an AI that cannot is said here, with the way out,
 * and Send waits. A photo is never left out without a word.  @req HA-320 */
import { useEffect, useRef, useState } from "preact/hooks";
import { MOST, filesOf, src, withFiles } from "../../../custom_components/lumilang/frontend/photos.js";
import { useApp } from "../context";
import type { T } from "../i18n";
import { Icon } from "../ui/Icon";

export interface Photo { id: string; name: string; /** What the AI is sent. */ full: string; /** What stays in the conversation. */ small: string }
/** The AI Task that reads photos for an AI; null where none can. */
export interface Reader { id: string; name: string }
interface Agent { id: string; name: string }

export interface Photos {
  list: Photo[];
  /** Photos can go along, or there are none: Send waits otherwise. */
  ready: boolean;
  /** Who is asked: the chosen AI, or with photos the AI Task that reads them. */
  asked: string;
  reader: Reader | null | undefined;
  /** An AI that could be sent them, where the chosen one cannot. */
  other?: Agent;
  problem: string | null;
  adding: boolean;
  add: (files: File[]) => void;
  remove: (id: string) => void;
  clear: () => void;
  /** Ask anew who can read them: an answer may have shown that one cannot. */
  again: () => void;
  onPaste: (e: ClipboardEvent) => void;
  onDragOver: (e: DragEvent) => void;
  onDrop: (e: DragEvent) => void;
}

export function usePhotos(agent: string, agents: Agent[] | null): Photos {
  const { hass } = useApp();
  const [list, setList] = useState<Photo[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [readers, setReaders] = useState<Record<string, Reader | null> | null>(null);
  const now = useRef(list), work = useRef<Promise<void>>(Promise.resolve());
  const set = (l: Photo[]) => { now.current = l; setList(l); };
  const any = list.length > 0, ids = (agents ?? []).map((a) => a.id);
  const again = () => void hass.callWS<Record<string, Reader | null>>({ type: "lumilang/draft/readers", agents: ids }).then(setReaders, () => setReaders({}));
  useEffect(() => { if (any && ids.length) again(); }, [any, ids.join(" ")]);
  const add = (files: File[]) => {
    if (!files.length) return;
    // One after the other: what is added next counts what was added before it.
    work.current = work.current.then(async () => {
      setAdding(true);
      const got = await withFiles(now.current, files);
      set(got.photos);
      setProblem(got.problem);
      setAdding(false);
    });
  };
  const reader = any ? readers?.[agent] ?? (readers ? null : undefined) : undefined;
  return {
    list, reader, problem, adding, add, again, ready: !adding && (!any || !!reader), asked: reader?.id ?? agent,
    other: any && readers && !reader ? agents?.find((a) => readers[a.id]) : undefined,
    remove: (id) => { set(now.current.filter((p) => p.id !== id)); setProblem(null); },
    clear: () => { set([]); setProblem(null); },
    onPaste: (e) => {
      const files = filesOf(e.clipboardData) as File[];
      if (!files.length || e.clipboardData?.getData("text/plain")) return;  // words copied with their picture are words
      e.preventDefault();
      add(files);
    },
    onDragOver: (e) => { if (e.dataTransfer?.types.includes("Files")) e.preventDefault(); },
    onDrop: (e) => {
      const files = filesOf(e.dataTransfer) as File[];
      if (!files.length) return;
      e.preventDefault();
      add(files);
    },
  };
}

/** The key that adds photos: a phone offers its camera and its pictures, a computer its files. `small`: the icon alone. */
export function PhotoKey({ photos, small, disabled }: { photos: Photos; small?: boolean; disabled?: boolean }) {
  const { t } = useApp();
  const input = useRef<HTMLInputElement>(null);
  const full = photos.list.length >= MOST, label = t(full ? "photos.full" : "photos.add", { n: MOST });
  return <>
    <button type="button" class={small ? "icb" : "btn out"} aria-label={small ? label : undefined} title={label} disabled={disabled || full || photos.adding} onClick={() => input.current?.click()}>
      <Icon name="image-plus" />{small ? null : t("photos.add", { n: MOST })}
    </button>
    <input ref={input} type="file" accept="image/*" multiple hidden onChange={(e) => {
      const field = e.target as HTMLInputElement, files = [...(field.files ?? [])];
      field.value = "";  // the same photo can be taken again after it was removed
      photos.add(files);
    }} />
  </>;
}

/** The photos beside the request, each with its key to remove it, and what stands in their way. */
export function PhotoRow({ photos, agent, agents, onAgent, busy }: { photos: Photos; agent: string; agents: Agent[] | null; onAgent: (id: string) => void; busy?: boolean }) {
  const { t } = useApp();
  const row = useRef<HTMLDivElement>(null);
  const { list, problem, adding, reader, other } = photos;
  if (!list.length && !problem && !adding) return null;
  const name = agents?.find((a) => a.id === agent)?.name ?? "";
  const remove = (id: string) => {
    photos.remove(id);
    setTimeout(() => row.current?.querySelector<HTMLElement>("li button")?.focus());
  };
  return (
    <div class="photos" ref={row}>
      {!!list.length && (
        <ul aria-label={t("photos.list")}>
          {list.map((p, i) => (
            <li>
              <img src={src(p.small)} alt={p.name ? t("photos.one_named", { n: i + 1, name: p.name }) : t("photos.one", { n: i + 1 })} />
              <button type="button" disabled={busy} aria-label={t("photos.remove", { n: i + 1 })} title={t("photos.remove", { n: i + 1 })} onClick={() => remove(p.id)}><Icon name="close" /></button>
            </li>
          ))}
        </ul>
      )}
      {adding && <p class="fine" role="status">{t("photos.adding")}</p>}
      {problem && <div class="alert warn" role="alert"><Icon name="alert-circle-outline" /><span class="grow">{t(problem === "many" ? "photos.many" : problem === "big" ? "photos.big" : "photos.kind", { n: MOST })}</span></div>}
      {!!list.length && reader === null && (
        <div class="alert warn" role="alert">
          <Icon name="alert-circle-outline" />
          <span class="grow">{other ? t("photos.cannot_other", { name, other: other.name }) : t("photos.cannot", { name })}</span>
          {other ? <button type="button" class="btn" onClick={() => onAgent(other.id)}>{t("photos.use_other", { other: other.name })}</button>
            : <a class="btn" href="/config/integrations/dashboard" target="_blank" rel="noopener">{t("photos.open")}</a>}
          <button type="button" class="btn out" onClick={photos.clear}>{t("photos.without")}</button>
        </div>
      )}
      {reader && reader.id !== agent && <p class="fine">{t("photos.reader", { name: reader.name })}</p>}
    </div>
  );
}

/** What the AI said it took from the photos, or that it did not say: a person then knows that they were looked at. */
export const seenSaid = (seen: string | null | undefined, t: T): string => (seen ? t("photos.seen", { seen }) : t("photos.unseen"));
