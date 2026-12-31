/* Try it in the editor (trying.py): a tap acts on the person's real devices once they said so, and says beside the finger
 * what became of it. Until then nothing reaches a device: the first tap asks, "look only" stays visible with the way
 * out of it, and the yes is kept for this person in this browser, for the designs it was given on (tryKnown.ts).  @req HA-34 */
import type { RefObject } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import type { Board, Design, TryNote, TrySession, TryStatus } from "../api/types";
import { useApp } from "../context";
import type { Hass } from "../hass";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { askTap } from "./tryAsk";
import type { LocalSession } from "./PanelPreview";
import type { Key } from "../i18n";
import { forgetKnown, known, vouch, type Tried } from "./tryKnown";

/** What the person chose: taps act, taps are only named, or not asked yet (then nothing acts either). */
export type TryChoice = "on" | "look" | null;

const KEY = "df-try-devices:";
/** The choice where the browser keeps nothing, or Home Assistant names no person: for this visit only. */
const kept = new Map<string, TryChoice>();
export function readChoice(hass: Hass): TryChoice {
  const id = hass.user?.id;
  let v: unknown = kept.get(id ?? "");
  if (id) try { v = localStorage.getItem(KEY + id) ?? v; } catch { /* private mode */ }
  return v === "on" || v === "look" ? v : null;
}
/** Every glass on the page follows the choice made at one of them. */
const glasses = new Set<() => void>();
function keepChoice(hass: Hass, choice: "on" | "look") {
  const id = hass.user?.id;
  kept.set(id ?? "", choice);
  if (id) try { localStorage.setItem(KEY + id, choice); } catch { /* private mode: kept for this visit */ }
  glasses.forEach((follow) => follow());
}
export const forgetChoices = () => { kept.clear(); forgetKnown(); }; // tests

/** The person changed `before` into `after` by hand: a yes that covered the one covers the other. */
export function vouchEdit(hass: Hass, before: Design, after: Design) {
  if (readChoice(hass) === "on" && known(hass, before)) vouch(hass, after);
}

/** What a tap would do, in plain words: "This tap would turn on Lamp." `steps` as Home Assistant names them ("light.turn_on · Lamp"). */
const DOES: Record<string, "on" | "off" | "toggle" | "open" | "close" | "lock" | "unlock"> = {
  turn_on: "on", turn_off: "off", toggle: "toggle", open_cover: "open", close_cover: "close", open_valve: "open", close_valve: "close", lock: "lock", unlock: "unlock",
};
export function wouldSay(t: ReturnType<typeof useApp>["t"], steps: string[]): string {
  const calls = steps.map((s) => { const [what = "", ...names] = s.split(" · "); return { verb: what.split(".")[1] ?? "", name: names.join(" · ") }; }).filter((c) => c.name);
  if (!calls.length) return t("editor.try.would.any");
  const does = calls.length === 1 ? DOES[calls[0]!.verb] : undefined;
  return t(`editor.try.would.${does ?? "control"}`, { name: [...new Set(calls.map((c) => c.name))].join(", ") });
}

/** An emit counts as the person's this long after the finger left the glass: a slow renderer reports a tap late. */
export const TAP_MS = 1500;
/** A second tap that comes this soon after the question is the rest of a double tap, not an answer to it. */
export const ARMED_MS = 600;
const SHOWN_MS = { ran: 2500, on: 8000, look: 8000, err: 12000 };

interface Said { kind: keyof typeof SHOWN_MS; text: string; x: number; y: number; n: number; under?: number;
  /** What the tap was made on: a yes given on this note is for it, not for what came to the glass since. */
  of: Tried }

/** On a small glass (a phone) a note beside the finger would cover the other tiles: it goes under the glass, and
 * under the row that says the page and the two keys where they stand there, if it fits. */
function underGlass(el: HTMLElement | null, high: number): number | undefined {
  const g = el?.querySelector(".glass")?.getBoundingClientRect(), r = el?.getBoundingClientRect();
  if (!g || !r || !g.width || g.width >= 480) return undefined;
  const end = Math.max(g.bottom, ...[".pager", ".trybar"].map((q) => el!.querySelector(q)?.getBoundingClientRect().bottom ?? 0)) + 10;
  return end + high > r.bottom ? undefined : end - r.top + el!.scrollTop;
}

export function useTryControl(stage: RefObject<HTMLElement>, active: boolean, design: Tried) {
  const { api, hass, t, confirm } = useApp();
  const [kept, setChoiceState] = useState<TryChoice>(() => readChoice(hass));
  const now = useRef(kept);
  /** The yes covers the designs it was given on: another one is looked at until its first tap asked. */
  const forDesign = (d: Tried): TryChoice => (now.current === "on" && !known(hass, d) ? null : now.current);
  const choice = forDesign(design);
  const [asking, setAsking] = useState<Tried | null>(null); // the design whose tap asks
  const [said, setSaid] = useState<Said | null>(null);
  const [status, setStatus] = useState<{ entry: string; status: TryStatus } | null>(null); // what a version says of itself
  const [again, setAgain] = useState(0); // a session that is gone is opened anew
  const owed = useRef(false); // "look only" that no session was told yet: it also ends what still runs
  const live = useRef<{ s: TrySession; design: Tried } | null>(null);
  const finger = useRef({ down: false, at: -Infinity, x: 0, y: 0, n: 0 });

  useEffect(() => {
    const el = stage.current;
    if (!active || !el) return;
    const down = (e: PointerEvent) => {
      if (!(e.target as Element | null)?.closest?.(".glass")) return;
      const r = el.getBoundingClientRect(), f = finger.current;
      Object.assign(f, { down: true, x: e.clientX - r.left + el.scrollLeft, y: e.clientY - r.top + el.scrollTop, n: f.n + 1 });
      setSaid(null);
    };
    const up = () => { const f = finger.current; if (f.down) { f.down = false; f.at = performance.now(); } };
    el.addEventListener("pointerdown", down, true);
    window.addEventListener("pointerup", up, true);
    window.addEventListener("pointercancel", up, true);
    return () => {
      el.removeEventListener("pointerdown", down, true);
      window.removeEventListener("pointerup", up, true);
      window.removeEventListener("pointercancel", up, true);
      finger.current.down = false;
      finger.current.at = -Infinity;
      setSaid(null);
      setAsking(null);
    };
  }, [active]);
  useEffect(() => { if (!said) return; const id = setTimeout(() => setSaid(null), SHOWN_MS[said.kind]); return () => clearTimeout(id); }, [said]);

  const say = (kind: Said["kind"], text: string) => { const { x, y, n } = finger.current; setSaid({ kind, text, x, y, n, of: live.current?.design ?? design, under: underGlass(stage.current, kind === "look" ? 130 : 66) }); };
  const failed = (e: unknown) => say("err", t("editor.try.say.press_failed", { why: e instanceof Error ? e.message : String((e as { message?: string })?.message ?? e) }));

  const choose = (next: "on" | "look", of = asking ?? design) => {
    if (next === "on") vouch(hass, of); // the design they were asked about, not one that came meanwhile
    now.current = next;
    keepChoice(hass, next);
    apply(next);
  };
  const apply = (next: "on" | "look") => {
    setChoiceState(next);
    setAsking(null);
    setSaid(null);
    const l = live.current;
    owed.current = next === "look" && !l;
    l?.s.act?.(forDesign(l.design) === "on").catch((e) => {
      // Not told: what the page says must stay true, so it goes back to looking only.
      if (next === "on") { now.current = "look"; setChoiceState("look"); keepChoice(hass, "look"); }
      else { owed.current = true; setAgain((n) => n + 1); }
      failed(e);
    });
  };

  const follow = useRef(() => {});
  follow.current = () => {
    const c = readChoice(hass);
    if (c && c !== now.current) { now.current = c; apply(c); }
  };
  useEffect(() => { const f = () => follow.current(); glasses.add(f); return () => void glasses.delete(f); }, []);

  /** The design's session on the glass. Only a finger's emit leaves it, but for the page turns the glass did itself. */
  const session = (design: Tried, board: Board, page: number, at = page): LocalSession => ({ // `at`: the page shown now, where one opened anew goes on
    name: "entry" in design ? `${design.entry} ${again}` : JSON.stringify([again, (design as { area?: unknown }).area ?? null, design.pages, design.theme, design.look, page]),
    start: async (onMessage) => {
      finger.current.at = -Infinity; // the tap before was meant for the session before
      const acts = forDesign(design) === "on";
      let later = 0, stopped = false;
      const truth = (payload: string) => {
        clearTimeout(later);
        if (stopped) return;
        if (finger.current.down) later = window.setTimeout(() => truth(payload), 200); // not under a finger
        else onMessage("dn/lumilang/patch", payload);
      };
      const heard = (leaf: string, payload: string) => {
        if (leaf === "true") truth(payload);
        else if (leaf === "status" && "entry" in design) { if (!stopped) setStatus({ entry: design.entry, status: JSON.parse(payload) }); }
        else onMessage(leaf, payload);
      };
      const s = "entry" in design ? await api.tryEntry!({ entry_id: design.entry, board: board.id, ...(acts ? { acts } : {}) }, heard)
        : await api.tryIt({ design, board: board.id, page: at, ...(board.caps?.length ? { caps: board.caps } : {}), ...(acts ? { acts } : {}) }, heard);
      const own: TrySession = {
        ...s,
        emit: async (leaf, payload) => {
          const f = finger.current;
          if (!f.down && performance.now() - f.at > TAP_MS && !turns(payload)) return;
          await s.emit(leaf, payload).catch((e) => {
            if (stopped) return;
            if ((e as { code?: string })?.code === "not_found") say("err", t("editor.try.lost")); // Home Assistant restarted, or the line was cut
            else failed(e);
            setAgain((n) => n + 1);
          });
        },
        stop: () => { stopped = true; clearTimeout(later); if (live.current?.s === own) live.current = null; s.stop(); },
      };
      live.current = { s: own, design };
      const want = forDesign(design) === "on"; // chosen while it opened
      if (want !== acts || owed.current) await s.act?.(want).catch((e) => { own.stop(); throw e; });
      owed.current = false;
      return own;
    },
  });

  const onWouldRun = (steps: string[]) => {
    const d = live.current?.design ?? design, c = forDesign(d);
    if (!steps.length || c === "on") return;
    if (c === "look") say("look", wouldSay(t, steps));
    else setAsking(d);
  };
  const onNote = async (note: TryNote, value: any, s: TrySession | null): Promise<unknown> => {
    if (note === "ran") {
      if (finger.current.down) return;
      const away = value.away?.length ? t("editor.try.away", { devices: value.away.join(", ") }) : "";
      const names: string[] = value.devices ?? [value.device];
      const sent = names.length ? t("editor.try.ran", { devices: names.join(", ") }) : away ? "" : t("editor.try.ran_plain");
      return say(away ? "err" : "ran", [sent, away].filter(Boolean).join(" "));
    }
    if (note === "say") return say("err", t(`editor.try.say.${value.key}` as Key, value.with));
    if (note === "dead") return say("err", t("assist.dead", { cause: value.why }));
    if (note !== "ask") return;
    const asked = performance.now(), yes = (await askTap(confirm, value, t)) && performance.now() - asked >= ARMED_MS;
    (yes ? s?.confirm : s?.decline)?.(value.token).catch(failed);
  };
  const dismiss = () => setAsking(null);
  return { status: "entry" in design && status?.entry === design.entry ? status.status : null, choice, choose, asking: !!asking, again: kept === "on", dismiss, said, hush: () => setSaid(null), tellOn: () => { if (forDesign(design) === "on") say("on", t("editor.try.now_on")); }, session, onWouldRun, onNote, stage };
}
export type TryControl = ReturnType<typeof useTryControl>;

/** The three page turns, which run nothing; a design may call an action of its own "page.…" too. */
const turns = (payload: string) => { try { return ["page.next", "page.prev", "page.show"].includes(JSON.parse(payload).v); } catch { return false; } };

/** Beside the finger: what became of the tap, or why nothing did; and the question the first tap asks. */
export function TrySay({ control: c }: { control: TryControl }) {
  const { t } = useApp();
  const w = c.stage.current?.clientWidth ?? 0, s = c.said;
  const half = Math.min(150, Math.max(0, w / 2 - 8));
  const above = !!s && !s.under && s.y - (c.stage.current?.scrollTop ?? 0) > 150;
  return (
    <>
      <div role="status" aria-live="polite" style={{ display: "contents" }}>
        {s && (
          <div class={`try-say say-${s.kind}`} onClick={c.hush} /* it may cover a tile: a tap takes it away and reaches nothing under it */
            style={{ left: Math.max(half + 8, Math.min(s.x, w - half - 8)), top: s.under ?? (above ? s.y - 28 : s.y + 28), transform: `translate(-50%, ${above ? "-100%" : "0"})` }}>
            {s.kind === "look" && <b>{t("editor.try.nothing")}</b>}
            <span>{s.text}</span>
            {s.kind === "look" && <div><button class="btn" type="button" onClick={(e) => { e.stopPropagation(); c.choose("on", s.of); c.tellOn(); }}>{t("editor.try.turn_on")}</button></div>}
          </div>
        )}
      </div>
      {c.asking && <AskDevices control={c} />}
    </>
  );
}

function AskDevices({ control: c }: { control: TryControl }) {
  const { t } = useApp();
  const since = useRef(performance.now());
  const armed = (run: () => void) => () => { if (performance.now() - since.current >= ARMED_MS) run(); };
  const title = t("editor.try.ask_title"), body = [c.again && t("editor.try.ask_again"), t("editor.try.ask_body")].filter(Boolean).join(" ");
  return (
    <Dialog title={title} label={`${title} ${body}`} onClose={armed(c.dismiss)} footer={<>
      <button class="btn text" type="button" onClick={armed(() => c.choose("look"))}>{t("editor.try.look")}</button>
      <button class="btn" type="button" onClick={armed(() => { c.choose("on"); c.tellOn(); })}>{t("editor.try.ask_yes")}</button>
    </>}>
      <p>{body}</p>
    </Dialog>
  );
}

/** Under the glass, always while a design is tried: what a tap does now, and the two keys that change it. */
export function TryBar({ control: c, more }: { control: TryControl; more: string }) {
  const { t } = useApp();
  const on = c.choice === "on";
  const said = [t(on ? "editor.try.banner_on" : "editor.try.banner"), more].filter(Boolean).join(" ");
  return (
    <div class={`trybar${on ? " on" : ""}`}>
      <span class={`said${more ? " long" : ""}`} role="status" title={said}><Icon name="gesture-tap" /><span>{said}</span></span>
      <div class="seg" role="group" aria-label={t("editor.try.choice")}>
        <button type="button" aria-pressed={!on} onClick={() => c.choose("look")}>{t("editor.try.look")}</button>
        <button type="button" aria-pressed={on} onClick={() => c.choose("on")}>{t("editor.try.control")}</button>
      </div>
    </div>
  );
}
