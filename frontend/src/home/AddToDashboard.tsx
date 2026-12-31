/* A design or a kept screen as a card on one of the person's dashboards (HA-300), with the commands Home Assistant's own pages use. */
import { useEffect, useRef, useState } from "preact/hooks";
import type { Design, ScreenFile } from "../api/types";
import { useApp } from "../context";
import type { Hass } from "../hass";
import { Dialog } from "../ui/Dialog";
import { screenName } from "./PanelRow";

interface View { title?: string; path?: string; type?: string; strategy?: unknown; cards?: unknown[]; sections?: { type?: string; strategy?: unknown; cards?: unknown[] }[] }
interface Config { strategy?: unknown; views?: View[] }
interface Place { /** null: Home Assistant's own Overview, edited, until a restart lists it as the others. */ url: string | null; title: string; view: number; name: string }

/** What goes on the dashboard: a card, and the name it is spoken of by. */
export interface DashCard { name: string; card: Record<string, unknown>; /** Columns of a new dashboard it takes, about its real size. */ span?: number }
const WIDE = 800; // px: made for a panel this wide, a screen is too small to read in one column
export const designCard = (d: Design): DashCard => ({ name: d.name, card: { type: "custom:lumilang-card", screen: d.id } });
/** A kept screen: in the colours it was drawn in, and in the shape of the glass it was drawn for (card.js `fileCard`). */
export const fileCard = ({ file, glass }: ScreenFile): DashCard => ({
  name: screenName(file),
  card: { type: "custom:lumilang-card", file, colours: "own", ...(glass && { grid_options: glass.w >= WIDE ? { columns: "full", rows: "auto" } : { columns: 12, rows: Math.max(2, Math.min(12, Math.round((500 * glass.h / glass.w + 8) / 64))) } }) },
  ...(glass && glass.w >= WIDE && { span: Math.max(2, Math.round(glass.w / 500)) }), // a column is at most 500 px
});

const written = (card: Record<string, unknown>, by = ""): string => Object.entries(card).map(([k, v]) => `${by}${k}: ${v && typeof v === "object" ? `\n${written(v as Record<string, unknown>, "  ")}` : /^[\w.:-]+$/.test(String(v)) ? v : JSON.stringify(v)}`.replace(": \n", ":\n")).join("\n");
const read = (hass: Hass, url: string | null) => hass.callWS<Config>({ type: "lovelace/config", url_path: url, force: false });

/** Whether a card can be added there: not to a view Home Assistant makes itself, nor to one a single card fills. */
const takes = (v: View) => !v.strategy && v.type !== "panel" && !(v.type === "sections" && v.sections?.length && v.sections.every((s) => s.strategy));

/** `config` with `card` at the end of its view `at`; everything else in it stays as it is. */
export function withCard(config: Config, at: number, card: unknown): Config {
  const views = [...(config.views ?? [])], v = views[at];
  if (v.type === "sections") {
    const sections = [...(v.sections ?? [])], last = sections.map((s) => !s.strategy).lastIndexOf(true);
    if (last < 0) sections.push({ type: "grid", cards: [card] });
    else sections[last] = { ...sections[last], cards: [...(sections[last].cards ?? []), card] };
    views[at] = { ...v, sections };
  } else views[at] = { ...v, cards: [...(v.cards ?? []), card] };
  return { ...config, views };
}

/** The views of the person's own dashboards a card can be added to; those written in YAML can only be edited there. */
async function places(hass: Hass, overview: string): Promise<{ taken: string[]; found: Place[] }> {
  const all = await hass.callWS<{ url_path: string; title: string; mode?: string }[]>({ type: "lovelace/dashboards/list" });
  const own: { url_path: string | null; title: string }[] = all.filter((d) => d.mode !== "yaml");
  if (!all.some((d) => d.url_path === "lovelace")) own.unshift({ url_path: null, title: overview });
  const found = await Promise.all(own.map(async (d) => {
    const config = await read(hass, d.url_path).catch(() => null); // one Home Assistant fills itself has none
    return config && !config.strategy ? (config.views ?? []).map((v, view) => ({ v, place: { url: d.url_path, title: d.title, view, name: v.title ?? "" } })).filter((x) => takes(x.v)).map((x) => x.place) : [];
  }));
  return { taken: all.map((d) => d.url_path), found: found.flat() };
}

export function AddToDashboard({ it: { name, card, span }, onClose }: { it: DashCard; onClose: () => void }) {
  const { t, hass } = useApp();
  const [got, setGot] = useState<{ taken: string[]; found: Place[] } | null>(null);
  const [pick, setPick] = useState(0);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const [done, setDone] = useState<{ title: string; href: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const fail = (e: any) => setFailed(e?.message ?? String(e));
  useEffect(() => { places(hass, t("dash.overview")).then(setGot, (e) => { setGot({ taken: [], found: [] }); fail(e); }); }, []);
  const made = useRef<string | null>(null); // the dashboard made for this design: a second try saves into it
  const yaml = written(card);

  const add = async () => {
    setBusy(true);
    setFailed(null);
    try {
      let at = got!.found[pick];
      if (at) {
        // Read again right before it is written: someone may have changed the dashboard since the list was made.
        const config = await read(hass, at.url), v = config.views?.[at.view];
        if (!v || !takes(v) || (v.title ?? "") !== at.name) throw new Error(t("dash.changed"));
        await hass.callWS({ type: "lovelace/config/save", url_path: at.url, config: withCard(config, at.view, card) });
        setDone({ title: at.title, href: `/${at.url ?? "lovelace"}/${v.path ?? at.view}` });
      } else {
        let url = made.current ?? "dashboard-lumilang";
        if (!made.current) {
          for (let n = 2; got!.taken.includes(url); n++) url = `dashboard-lumilang-${n}`;
          await hass.callWS({ type: "lovelace/dashboards/create", url_path: url, title: name, icon: "mdi:view-dashboard", mode: "storage", show_in_sidebar: true, require_admin: false });
          made.current = url;
        }
        await hass.callWS({ type: "lovelace/config/save", url_path: url, config: { views: [{ type: "sections", title: name, sections: [{ type: "grid", ...(span && { column_span: span }), cards: [card] }] }] } });
        setDone({ title: name, href: `/${url}/0` });
      }
    } catch (e) { fail(e); }
    setBusy(false);
  };
  const copy = async () => { try { await navigator.clipboard.writeText(yaml); setCopied(true); } catch { /* the text is there to select */ } };

  if (done) return (
    <Dialog title={t("dash.title", { name: name })} onClose={onClose} footer={<>
      <button class="btn text" onClick={onClose}>{t("common.close")}</button>
      <a class="btn" href={done.href}>{t("dash.open")}</a>
    </>}>
      <p role="status" style={{ margin: 0 }}>{t("dash.done", { dashboard: done.title })}</p>
    </Dialog>
  );
  return (
    <Dialog title={t("dash.title", { name: name })} onClose={onClose} footer={<>
      <button class="btn text" onClick={onClose}>{t("common.cancel")}</button>
      <button class="btn" disabled={!got || busy} onClick={add}>{t("dash.add")}</button>
    </>}>
      {!got ? <p class="muted" aria-busy="true">{t("common.loading")}</p> : (
        <label class="fld"><span class="lbl">{t("dash.where")}</span>
          <select id="df-dash" value={String(pick)} onChange={(e) => setPick(Number((e.target as HTMLSelectElement).value))}>
            {got.found.map((p, i) => <option value={String(i)}>{p.title} – {p.name || t("dash.view", { n: p.view + 1 })}</option>)}
            <option value={String(got.found.length)}>{t("dash.new")}</option>
          </select>
        </label>
      )}
      {failed && <div class="alert err" role="alert" style={{ marginTop: 12 }}><span class="grow">{t("common.error", { reason: failed })}</span></div>}
      <details class="more" style={{ marginTop: 16 }} open={!!failed || undefined}>
        <summary>{t("dash.self")}</summary>
        <ol style={{ margin: "8px 0", paddingLeft: 20 }}><li>{t("dash.self_1")}</li><li>{t("dash.self_2")}</li><li>{t("dash.self_3")}</li></ol>
        <pre style={{ margin: "0 0 8px", whiteSpace: "pre-wrap", overflowWrap: "anywhere", userSelect: "text" }}>{yaml}</pre>
        <button type="button" class="btn out" onClick={copy}>{copied ? t("link.copied") : t("dash.copy")}</button>
      </details>
    </Dialog>
  );
}
