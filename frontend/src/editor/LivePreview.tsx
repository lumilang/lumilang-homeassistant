import { useEffect, useRef, useState } from "preact/hooks";
import type { Design, Glass, LivePreview, Panel, PreviewEvent } from "../api/types";
import { useApp } from "../context";
import { Icon } from "../ui/Icon";
import { statusLine } from "../home/PanelRow";
import { wouldSay } from "./tryControl";
import { reachable } from "../model/panels";


const DEBOUNCE_MS = 300;
const MINE_KEY = "df-preview-mine";

/** The panels the user said are their own: a recent tap on one is no reason to ask. Per browser. */
const readMine = (): string[] => {
  try {
    return JSON.parse(localStorage.getItem(MINE_KEY) ?? "[]");
  } catch {
    return [];
  }
};
const markMine = (id: string) => {
  try {
    localStorage.setItem(MINE_KEY, JSON.stringify([...new Set([...readMine(), id])]));
  } catch {
    /* private mode: it asks again */
  }
};

/**
 * The editor's live preview on a real panel (docs/user-journeys.md §7): off unless asked for, in this editing session
 * only; each edit goes to the panel 300 ms after the last; a panel in use is asked about first; on save the preview
 * becomes the panel's screen. `ui` is the switch, `saved` is called after a save. Picking another panel while it runs
 * moves the preview there where it was (the page, the counters): one user, several devices; the one it leaves gets its
 * own screen back. "That is me" on the in-use question is remembered, so switching among one's own panels does not
 * ask again. @req HA-35 @req PRO-7
 */
export function useLivePreview(design: Design | null, page: number, panels: Panel[], glass?: Glass, /** Why nothing may reach a panel now, in words; the last state shown stays there. */ held?: string) {
  const { api, t, toast, confirm, hass } = useApp();
  const lang = hass?.locale?.language ?? hass?.language;
  const [target, setTarget] = useState<string>("");
  const [refused, setRefused] = useState<string | null>(null);
  const [blocked, setBlocked] = useState(false);  // asked for while `held`: the reason is shown until it is gone
  const [on, setOn] = useState(false);
  const live = useRef<LivePreview | null>(null);
  const livePanel = useRef("");
  const latest = useRef({ design, page, glass });
  latest.current = { design, page, glass };
  // Online panels first: a preview reaches only a panel that is there, so the picker offers those first and says of
  // each whether it is; the default is an online one (the design's own where it is online).
  const real = panels.filter((p) => !p.virtual).sort((a, b) => Number(!reachable(a)) - Number(!reachable(b)));
  const choice = real.find((p) => p.panel_id === target)
    ?? real.find((p) => p.design_id === design?.id && reachable(p)) ?? real.find(reachable)
    ?? real.find((p) => p.design_id === design?.id) ?? real[0];
  const name = choice?.name ?? "";

  const stop = () => {
    live.current?.stop();
    live.current = null;
    livePanel.current = "";
    setOn(false);
  };
  useEffect(() => stop, []);

  const onEvent = (e: PreviewEvent) => {
    if (e.would_run?.length) toast(wouldSay(t, e.would_run));
    else if (e.tapped) toast(t("preview.tapped", { panel: name }));
    else if (e.error) toast(t("common.error", { reason: e.error }));
    else if (e.ended === "moved") return; // the preview went to another panel: the new session is the live one
    else if (e.ended) {
      live.current = null;
      livePanel.current = "";
      setOn(false);
      if (e.ended !== "closed") toast(t(`preview.ended.${e.ended}` as any, { panel: name }));
    }
  };

  /** Preview on `to`; with `from`, the preview running there moves here and `to` continues where it was. */
  const start = async (force = false, to: Panel | undefined = choice, from = ""): Promise<void> => {
    if (!to || !latest.current.design) return;
    setBlocked(!!held);
    if (held) return;
    // An offline panel would take nothing: refused here, in words, never a "Stop the preview" that previews nothing.
    if (!reachable(to)) {
      setRefused(t("preview.offline", { panel: to.name, status: statusLine(to, t, lang) }));
      return;
    }
    setRefused(null);
    const mine = readMine().includes(to.panel_id);
    try {
      const next = await api.livePreview(
        { design: latest.current.design, page: latest.current.page, ...(latest.current.glass ? { glass: latest.current.glass } : {}), panel_id: to.panel_id, force, mine, ...(from ? { handoff_from: from } : {}) },
        onEvent,
      );
      live.current = next;
      livePanel.current = to.panel_id;
      setOn(true);
    } catch (err: any) {
      if (err?.code !== "in_use") return toast(t("common.error", { reason: err?.message ?? String(err) }));
      const busy = String(err.message ?? "");
      const body = busy.startsWith("tap:") ? t("preview.in_use.tap", { panel: to.name, s: busy.slice(4) }) : t("preview.in_use.alert", { panel: to.name });
      if (await confirm({ title: t("preview.in_use.title", { panel: to.name }), body, ok: t("preview.in_use.ok"), cancel: t("common.cancel") })) {
        markMine(to.panel_id);
        return start(true, to, from);
      }
    }
  };

  // Each edit, 300 ms after the last one.
  useEffect(() => {
    if (!on || !design || held) return;
    const id = setTimeout(() => live.current?.update(design, page, glass).catch(() => {}), DEBOUNCE_MS);
    return () => clearTimeout(id);
  }, [on, design, page, glass, held]);

  /** After a save: the previewed panel shows the design for real, then the preview gives the glass back to it. */
  const saved = async (designId: string) => {
    if (!on || !choice) return;
    if (choice.design_id !== designId) await api.assign(designId, [choice.panel_id]).catch(() => {});
    stop();
  };

  /** Another panel in the picker: while the preview runs, it moves there. */
  const switchTo = (id: string) => {
    setTarget(id);
    setRefused(null);
    const to = real.find((p) => p.panel_id === id);
    if (on && to && to.panel_id !== livePanel.current) {
      const previous = live.current;
      void start(false, to, livePanel.current).then(() => {
        if (previous && previous !== live.current) previous.stop(); // the server ended it already: this only lets go
      });
    }
  };

  const why = (blocked && held) || refused;
  const full = t(on ? "preview.on" : "preview.off", { panel: name }); // beside the picker, which names the panel, the key says less
  const ui = real.length && design ? (
    <span class="live-preview row" style={{ gap: 6 }}>
      <button class={`btn ${on ? "" : "out"}`} aria-pressed={on} aria-label={full} onClick={() => (on ? stop() : start())} title={t("preview.hint")}>
        <Icon name="tablet-dashboard" /><span class="lbl">{real.length > 1 ? t(on ? "preview.on_picked" : "preview.off_picked") : full}</span>
      </button>
      {real.length > 1 && (
        <select aria-label={t("preview.target")} value={choice?.panel_id} onChange={(e) => switchTo((e.target as HTMLSelectElement).value)}>
          {real.map((p) => <option value={p.panel_id}>{t("preview.option", { panel: p.name, status: reachable(p) ? t("panel.status.online") : t("panel.status.offline_nosince") })}</option>)}
        </select>
      )}
      {why && <span class="alert warn live-refused" role="alert"><Icon name="alert-circle-outline" /><span>{why}</span></span>}
    </span>
  ) : null;
  return { ui, saved, on };
}
