/* A new design's setup after its board (docs/ux/journey.md §2, display-fleet HA-48): a layout and a style, each drawn on
 * the chosen board by the panel's renderer. The choices stay here until Finish; nothing is created before it. @req HA-48 */
import type { ComponentChildren } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { Board, CustomTheme } from "../api/types";
import type { Layout } from "../api/types";
import { useApp } from "../context";
import { thumbScale } from "../editor/Glass";
import { isPaper } from "../editor/paper";
import { paletteItems } from "../editor/Palette";
import { STRINGS, type Key } from "../i18n";
import { boardById } from "../model/boards";
import { pickLayout } from "../model/layout";
import { derived, lookOf, PIN } from "../theme/custom";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { useSubscription } from "../util";
import type { CompilerInfo } from "../compile/index";
import type { Hass } from "../hass";
import { demoEnergy, demoFeatured, demoSetup, demoStates } from "./demo";
import { demoKnown } from "./demoValues";
import { AI, entityOf, featuredFor, readyFor } from "./featured";
import { DevicesStep } from "./Devices";
import { compilerOf, GlassShot, useCompilerInfo, useHeld, useInView, useShot, type Compiler } from "./draw";
import { BUILTIN_STYLES, designOf, draft, initialChoice, naturalLayout, sampleOf, styleFor, type Choice, type Start } from "./model";
import { snapshotsFor, type Snapshots } from "./Snapshots";
import { withLook } from "./remix";
import { StoreCards } from "./StoreCards";
import { STYLES } from "../compile/styles";

type Step = "look" | "devices";
const STEPS: Step[] = ["look", "devices"];
/** The board step and the setup's own. */
export const STEP_COUNT = STEPS.length + 1;

export interface SetupProps {
  start: Start;
  /** Back to the board step, with what it had. */
  onBack: (s: Start) => void;
  onClose: () => void;
  /** Creates the design as chosen and opens it; a rejection's message is shown. */
  onDone: (c: Choice) => Promise<void>;
}

export function Setup(p: SetupProps) {
  const { t, api, hass, boards } = useApp();
  const board = boardById(boards, p.start.board);
  // The style starts on HA's mode, and follows it until one is picked.
  const mode = styleFor(hass);
  const [choice, setChoice] = useState<Choice>(() => initialChoice(p.start, board, mode));
  const [stylePicked, setStylePicked] = useState(!!p.start.from);
  useEffect(() => { if (!stylePicked) setChoice((c) => (c.theme === mode ? c : { ...c, theme: mode })); }, [mode, stylePicked]);
  const [step, setStep] = useState<Step>(p.start.from ? "devices" : "look");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [themes, setThemes] = useState<CustomTheme[]>([]);
  useSubscription(() => api.subscribeThemes(setThemes), null, [api]);
  const info = useCompilerInfo(api, themes);
  // One renderer for every drawing of the setup: the board's, started as the Displays page opened where it could be.
  const snaps = useMemo(() => snapshotsFor(api, board), [api, board.id]);
  useHeld(board);
  const [noRenderer, setNoRenderer] = useState<string | null>(null);
  useEffect(() => { snaps.ready().catch((e) => setNoRenderer(e?.message ?? String(e))); }, [snaps]);
  const compiler = useMemo(() => compilerOf(api, board, hass, info), [api, board, hass.states, info]);
  const ready = info !== undefined ? snaps : null;

  const finish = async (c: Choice) => {
    setBusy(true);
    setErr(null);
    // Remixed colours are saved as a theme of their own first, and the design wears it (editor.md "Themes": Use for this design).
    let made: string | null = null;
    try {
      if (c.remix) {
        const variants = derived(c.remix.variants);
        if (!variants) throw new Error(t("setup.colours.blocked"));
        const taken = new Set(themes.map((x) => x.name.toLowerCase()));
        const base = c.remix.name?.trim() || c.name;
        let name = base;
        for (let n = 2; taken.has(name.toLowerCase()); n++) name = `${base} ${n}`;
        made = (await api.createTheme({ name, variants, pin: PIN })).id;
        c = { ...c, theme: lookOf(made), remix: null };
      }
      await p.onDone(c);
    } catch (e: any) {
      // A design that could not be made leaves no theme behind either.
      if (made) api.deleteTheme(made).catch(() => {});
      setErr(e?.message ?? String(e));
      setBusy(false);
    }
  };
  // "Design with AI" at the board step: the design is made with the usual look and the editor's AI sheet opens. A
  // failure stays here with its reason, and Finish is still offered. @req HA-172
  useEffect(() => { if (p.start.ai) void finish({ ...choice, start: AI }); }, []);
  const at = STEPS.indexOf(step);
  // A step is taller than the view (cards at 1x): the next opens at its top, not where the last was scrolled to.
  const head = useRef<HTMLParagraphElement>(null);
  useEffect(() => void head.current?.closest(".body")?.scrollTo(0, 0), [step]);
  // From a panel this step is the only one: Back leads to where it was opened, not into the steps it left out.
  const back = () => (at > 0 && !p.start.from ? setStep(STEPS[at - 1]) : p.onBack(p.start));
  // The AI start makes the display at once: the editor's AI sheet chooses its widgets (HA-58).
  const next = (c: Choice) => (at < STEPS.length - 1 && c.start !== AI ? (setChoice(c), setStep(STEPS[at + 1])) : finish(c));
  // Skip goes on with what the layout and style step would have chosen by itself: the usual look.
  const skip = () => next({ ...initialChoice(p.start, board, mode), picked: choice.picked, start: null });
  return (
    <Dialog title={p.start.from ? t("setup.title_panel", { panel: p.start.panel_name ?? p.start.name }) : t("setup.title")} onClose={p.onClose} wide footer={<>
      <button class="btn text" onClick={back}>{t("setup.back")}</button>
      <span class="grow" />
      {/* The last step has none: Finish with nothing added is what it would do, and two ways out read as two outcomes. */}
      {at < STEPS.length - 1 && <button class="btn text" disabled={busy} onClick={skip}>{t("setup.skip")}</button>}
      <button class="btn" disabled={busy} onClick={() => next(choice)}>{busy ? t("common.loading") : at < STEPS.length - 1 && choice.start !== AI ? t("setup.next") : t("setup.finish")}</button>
    </>}>
      {!p.start.from && <p class="muted setup-step" ref={head}>{t("setup.step", { n: at + 2, of: STEPS.length + 1, name: t(`setup.step.${step}`) })}</p>}
      {noRenderer && <div class="alert err" role="alert"><Icon name="alert-circle-outline" />{t("preview.failed", { reason: noRenderer })}</div>}
      {step === "look" && <LookStep board={board} choice={choice} onChoice={(c) => { if (c.theme !== choice.theme) setStylePicked(true); setChoice(c); }} themes={themes} snaps={ready} info={info} mode={mode} />}
      {step === "devices" && <DevicesStep board={board} choice={choice} onChoice={(c) => { if (c.theme !== choice.theme) setStylePicked(true); setChoice(c); }} themes={themes} snaps={ready} compiler={compiler} />}
      {err && <div class="alert err" role="alert">{t("common.error", { reason: err })}</div>}
    </Dialog>
  );
}

/** The layout and style cards, each the choice's devices drawn on the board in it. */
function LookStep({ board, choice, onChoice, themes, snaps, info, mode }: { board: Board; choice: Choice; onChoice: (c: Choice) => void; themes: CustomTheme[]; snaps: Snapshots | null; info: CompilerInfo | null | undefined; mode: string }) {
  const { t, hass, api } = useApp();
  const ids = useMemo(() => paletteItems(hass, t).map((i) => i.entityId), [hass.states, hass.entities, t]);
  const mine = useMemo(() => (choice.picked.length ? choice.picked : sampleOf(hass, choice.area_id, ids)), [choice.picked, choice.area_id, ids]);
  // Too few devices of the person's own to fill a layout: a demo home fills the cards (drawn only, never added).
  const demo = mine.length < 3;
  const [drawHass, sample] = useMemo(() => {
    // Each promoted design shows an entity of its own; a domain Home Assistant lacks is drawn from the demo's.
    const states = { ...demoFeatured(t), ...demoStates(t) };
    const energy = demoEnergy(t);
    const more = Object.fromEntries(Object.entries(states).filter(([id]) => demo || !entityOf(hass, id.split(".")[0])));
    const added = { ...energy, ...more };
    const shown = Object.fromEntries(Object.entries(added).map(([id, { state, attributes }]) => [id, { state, attributes }]));
    return [{ ...hass, states: { ...added, ...hass.states } }, { states: shown, energy: demoSetup(t) }] as const;
  }, [demo, hass, t]);
  const devices = useMemo(() => (demo ? sampleOf(drawHass, null, [...mine, ...Object.keys(demoStates(t))]) : mine), [demo, mine, drawHass]);
  // The cards' compile has a demo Energy setup, as its states have the sensors: the energy design is drawn, never empty.
  const demoInfo = useMemo(() => info && { ...info, energy: demoSetup(t) }, [info, t]);
  const compiler = useMemo(() => compilerOf(api, board, drawHass, demoInfo, demoKnown(t), sample), [drawHass, demoInfo, t]);
  const natural = naturalLayout(board);
  const styles = [...BUILTIN_STYLES.map((s) => ({ id: s as string, name: t(`inspector.theme.${s}` as Key), hint: t(`setup.style.${s}` as Key) })),
    ...themes.map((x) => ({ id: lookOf(x.id), name: x.name, hint: t("setup.style.custom") }))];
  // Every choice side by side at one thumbnail width (the editor shows the design at its own pixels).
  const px = thumbScale(board);
  // The widgets' style is a finer choice: folded away until opened, or open when one other than the first is chosen.
  const [widgetsOpen, setWidgetsOpen] = useState(!!choice.look && choice.look !== STYLES[0]);
  return (
    <div>
      <p class="muted" style={{ margin: "0 0 12px" }}>{t("setup.look.body")}</p>
      {demo && <p class="muted" style={{ margin: "0 0 12px" }}>{t("setup.demo")}</p>}
      <h3 class="sect" id="df-setup-start">{t("setup.start")}</h3>
      <div class="bgrid thumbs" role="radiogroup" aria-labelledby="df-setup-start">
        {featuredFor(hass, isPaper(board)).map((f) => {
          const title = t(`featured.${f.id}` as Key);
          const offered = readyFor(f, hass);
          return (
            <button class="bcard" role="radio" data-value={f.id} aria-checked={choice.start === f.id} aria-label={title} aria-disabled={!offered || undefined}
              onClick={() => offered && onChoice({ ...choice, start: choice.start === f.id ? null : f.id })}>
              <Card board={board} px={px} snaps={snaps} compiler={compiler} choice={{ ...choice, start: f.id }} devices={[]} label={title} themes={themes} hass={drawHass} />
              <h4>{title}</h4>
              <span class="spec">{t(`featured.${f.id}.hint` as Key)}</span>
              <span class={`chip ${offered ? "info" : ""}`} style={{ justifySelf: "start" }}>{offered ? t("featured.store") : t("featured.needs", { what: t(`featured.needs.${f.needs}` as Key) })}</span>
            </button>
          );
        })}
        <button class="bcard" role="radio" data-value={AI} aria-checked={choice.start === AI} aria-label={t("setup.ai")} onClick={() => onChoice({ ...choice, start: choice.start === AI ? null : AI })}>
          <div class="gl ai-art" aria-hidden="true"><Icon name="creation" size={40} /></div>
          <h4>{t("setup.ai")}</h4>
          <span class="spec">{t("setup.ai.hint")}</span>
        </button>
      </div>
      <StoreCards board={board} snaps={snaps} />
      <h3 class="sect" id="df-setup-layout">{t("layout.title")}</h3>
      <Radios label="df-setup-layout" items={[natural]} value={choice.start ? (null as unknown as Layout) : choice.layout} onPick={(layout) => onChoice({ ...choice, layout, start: null })} render={(l) => {
        const [to, why] = pickLayout(l, board);
        const hint = `setup.hint.${l}` in STRINGS.en ? t(`setup.hint.${l}` as Key) : "";
        return {
          title: t(`layout.${l}` as Key),
          body: (
            <>
              <Card board={board} px={px} snaps={snaps} compiler={compiler} choice={{ ...choice, layout: l, start: null }} devices={devices} label={t(`layout.${l}` as Key)} themes={themes} hass={drawHass} />
              <h4>{t(`layout.${l}` as Key)}</h4>
              {hint && <span class="spec">{hint}</span>}
              {why && <span class="chip warn" style={{ justifySelf: "start" }}>{t("compare.fallback", { layout: t(`layout.${to}` as Key) })}</span>}
              {l === natural && <span class="chip info" style={{ justifySelf: "start" }}>{t("setup.recommended")}</span>}
            </>
          ),
        };
      }} />
      <h3 class="sect" id="df-setup-style">{t("setup.style")}</h3>
      <Radios label="df-setup-style" items={styles.map((x) => x.id)} value={choice.theme} onPick={(theme) => onChoice({ ...choice, theme, remix: null })} render={(id) => {
        const x = styles.find((y) => y.id === id)!;
        return {
          title: x.name,
          body: (
            <>
              <Card board={board} px={px} snaps={snaps} compiler={compiler} choice={{ ...choice, theme: id }} devices={devices} label={x.name} themes={themes} hass={drawHass} />
              <h4>{x.name}</h4>
              <span class="spec">{x.hint}</span>
              {id === mode && <span class="chip info" style={{ justifySelf: "start" }}>{t("setup.recommended")}</span>}
            </>
          ),
        };
      }} />
      <details class="sect-more" open={widgetsOpen} onToggle={(e) => setWidgetsOpen((e.currentTarget as HTMLDetailsElement).open)}>
        <summary><h3 class="sect" id="df-setup-widgets" style={{ margin: 0 }}>{t("look.title")}</h3><Icon name="chevron-down" /></summary>
        <p class="muted" style={{ margin: "0 0 12px" }}>{t("look.body")}</p>
        <Radios label="df-setup-widgets" items={STYLES} value={choice.look || STYLES[0]} onPick={(look) => onChoice(withLook(choice, look))} render={(look) => {
          const name = t(`look.${look}` as Key);
          return {
            title: name,
            body: (
              <>
                <Card board={board} px={px} snaps={snaps} compiler={compiler} choice={{ ...choice, look }} devices={devices} label={name} themes={themes} hass={drawHass} />
                <h4>{name}</h4>
                <span class="spec">{t(`look.${look}.hint` as Key)}</span>
              </>
            ),
          };
        }} />
      </details>
    </div>
  );
}

/** A radio group of cards (arrow keys move the choice, as the board picker's). */
function Radios<V extends string>({ label, items, value, onPick, render }: { label: string; items: readonly V[]; value: V; onPick: (v: V) => void; render: (v: V) => { title: string; body: ComponentChildren } }) {
  const key = (e: KeyboardEvent) => {
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = items[(items.indexOf(value) + step + items.length) % items.length];
    onPick(next);
    ((e.currentTarget as HTMLElement).querySelector(`[data-value="${next}"]`) as HTMLElement | null)?.focus();
  };
  return (
    <div class="bgrid thumbs" role="radiogroup" aria-labelledby={label} onKeyDown={key}>
      {items.map((v) => {
        const r = render(v);
        return <button class="bcard" role="radio" data-value={v} aria-checked={value === v} aria-label={r.title} tabIndex={value === v ? 0 : -1} onClick={() => onPick(v)}>{r.body}</button>;
      })}
    </div>
  );
}

/** One choice drawn: the devices in that layout and style on the board, page 1, drawn once the card is in view. */
function Card({ board, px, snaps, compiler, choice, devices, label, themes, hass }: { board: Board; px: number; snaps: Snapshots | null; compiler: Compiler; choice: Choice; devices: string[]; label: string; themes: CustomTheme[]; hass: Hass }) {
  const ref = useRef<HTMLDivElement>(null);
  const visible = useInView(ref);
  const design = designOf(choice, draft(choice), hass, board, devices);
  // A custom theme's saved version is part of what is drawn.
  const own = themes.find((x) => lookOf(x.id) === design.theme);
  const key = JSON.stringify([design.pages, design.layout, design.theme, design.look, own?.rev]);
  const drawn = useShot(snaps, key, async () => ({ screen: await compiler.screen(design, 0), crop: "glass" }), visible);
  return <div class="gl" ref={ref}><GlassShot board={board} px={px} drawn={drawn} label={label} /></div>;
}
