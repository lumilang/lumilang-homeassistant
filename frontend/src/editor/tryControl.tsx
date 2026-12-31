/* Try it in the editor (trying.py): a tap acts on the person's real devices once they said so, and says beside the finger
 * what became of it. Until then nothing reaches a device: the first tap asks, "look only" stays visible with the way
 * out of it, and the choice is kept for this person in this browser.  @req HA-34 */
import type { RefObject } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import type { Board, Design, TryNote, TrySession } from "../api/types";
import { useApp } from "../context";
import type { Hass } from "../hass";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { askTap } from "./AssistHistory";
import type { LocalSession } from "./PanelPreview";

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
function keepChoice(hass: Hass, choice: "on" | "look") {
  const id = hass.user?.id;
  kept.set(id ?? "", choice);
  if (id) try { localStorage.setItem(KEY + id, choice); } catch { /* private mode: kept for this visit */ }
}
export const forgetChoices = () => kept.clear(); // tests

/** An emit counts as the person's this long after the finger left the glass: a slow renderer reports a tap late. */
export const TAP_MS = 1500;
/** A second tap that comes this soon after the question is the rest of a double tap, not an answer to it. */
export const ARMED_MS = 600;
const SHOWN_MS = { ran: 2500, on: 8000, look: 8000, err: 12000 };

interface Said { kind: keyof typeof SHOWN_MS; text: string; x: number; y: number; n: number }

export function useTryControl(stage: RefObject<HTMLElement>, active: boolean) {
  const { api, hass, t, confirm } = useApp();
  const [choice, setChoiceState] = useState<TryChoice>(() => readChoice(hass));
  const now = useRef(choice);
  const [asking, setAsking] = useState(false);
  const [said, setSaid] = useState<Said | null>(null);
  const live = useRef<TrySession | null>(null);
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
      setAsking(false);
    };
  }, [active]);
  useEffect(() => { if (!said) return; const id = setTimeout(() => setSaid(null), SHOWN_MS[said.kind]); return () => clearTimeout(id); }, [said]);

  const say = (kind: Said["kind"], text: string) => { const { x, y, n } = finger.current; setSaid({ kind, text, x, y, n }); };
  const failed = (e: unknown) => say("err", t("editor.try.say.press_failed", { why: e instanceof Error ? e.message : String((e as { message?: string })?.message ?? e) }));

  const choose = (next: "on" | "look") => {
    now.current = next;
    setChoiceState(next);
    keepChoice(hass, next);
    setAsking(false);
    setSaid(null);
    live.current?.act?.(next === "on").catch((e) => {
      // Not told: what the page says must stay true, so it goes back to looking only.
      if (next === "on") { now.current = "look"; setChoiceState("look"); keepChoice(hass, "look"); }
      failed(e);
    });
  };

  /** The design's session on the glass. Only a finger's emit leaves it, but for the page turns the glass did itself. */
  const session = (design: Design, board: Board, page: number): LocalSession => ({
    name: JSON.stringify([design.pages, design.theme, design.look, page]),
    start: async (onMessage) => {
      const acts = now.current === "on";
      let later = 0, stopped = false;
      const truth = (payload: string) => {
        clearTimeout(later);
        if (stopped) return;
        if (finger.current.down) later = window.setTimeout(() => truth(payload), 200); // not under a finger
        else onMessage("dn/lumilang/patch", payload);
      };
      const s = await api.tryIt({ design, board: board.id, page, ...(board.caps?.length ? { caps: board.caps } : {}), ...(acts ? { acts } : {}) },
        (leaf, payload) => (leaf === "true" ? truth(payload) : onMessage(leaf, payload)));
      const own: TrySession = {
        ...s,
        emit: async (leaf, payload) => {
          const f = finger.current;
          if (!f.down && performance.now() - f.at > TAP_MS && !turns(payload)) return;
          await s.emit(leaf, payload);
        },
        stop: () => { stopped = true; clearTimeout(later); if (live.current === own) live.current = null; s.stop(); },
      };
      live.current = own;
      if ((now.current === "on") !== acts) await s.act?.(!acts); // chosen while it opened
      return own;
    },
  });

  const onWouldRun = (steps: string[]) => {
    if (!steps.length || now.current === "on") return;
    if (now.current === "look") say("look", t("editor.try.would_run", { steps: steps.join("; ") }));
    else setAsking(true);
  };
  const onNote = async (note: TryNote, value: any, s: TrySession | null): Promise<unknown> => {
    if (note === "ran") return finger.current.down || say("ran", value.devices?.length ? t("editor.try.ran", { devices: value.devices.join(", ") }) : t("editor.try.ran_plain"));
    if (note === "say") return say("err", t(`editor.try.say.${value.key}`, value.with));
    if (note !== "ask") return;
    const asked = performance.now(), yes = (await askTap(confirm, value, t)) && performance.now() - asked >= ARMED_MS;
    (yes ? s?.confirm : s?.decline)?.(value.token).catch(failed);
  };
  const dismiss = () => setAsking(false);
  return { choice, choose, asking, dismiss, said, hush: () => setSaid(null), tellOn: () => say("on", t("editor.try.now_on")), session, onWouldRun, onNote, stage };
}
export type TryControl = ReturnType<typeof useTryControl>;

const turns = (payload: string) => { try { return String(JSON.parse(payload).v).startsWith("page."); } catch { return false; } };

/** Beside the finger: what became of the tap, or why nothing did; and the question the first tap asks. */
export function TrySay({ control: c }: { control: TryControl }) {
  const { t } = useApp();
  const w = c.stage.current?.clientWidth ?? 0, s = c.said;
  const half = Math.min(150, Math.max(0, w / 2 - 8));
  const above = !!s && s.y - (c.stage.current?.scrollTop ?? 0) > 150;
  return (
    <>
      <div role="status" aria-live="polite" style={{ display: "contents" }}>
        {s && (
          <div class={`try-say ${s.kind}`} style={{ left: Math.max(half + 8, Math.min(s.x, w - half - 8)), top: above ? s.y - 28 : s.y + 28, transform: `translate(-50%, ${above ? "-100%" : "0"})` }}>
            {s.kind === "look" && <b>{t("editor.try.nothing")}</b>}
            <span>{s.text}</span>
            {s.kind === "look" && <div><button class="btn" type="button" onClick={() => { c.choose("on"); c.tellOn(); }}>{t("editor.try.turn_on")}</button></div>}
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
  const title = t("editor.try.ask_title"), body = t("editor.try.ask_body");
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
      <span class="said" role="status" title={said}><Icon name="gesture-tap" /><span>{said}</span></span>
      <div class="seg" role="group" aria-label={t("editor.try.choice")}>
        <button type="button" aria-pressed={!on} onClick={() => c.choose("look")}>{t("editor.try.look")}</button>
        <button type="button" aria-pressed={on} onClick={() => c.choose("on")}>{t("editor.try.control")}</button>
      </div>
    </div>
  );
}
