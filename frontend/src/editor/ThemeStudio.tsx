import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { Board, CustomTheme, Design, LaidPage, Panel, Screen } from "../api/types";
import { wear } from "../compile/looks";
import type { Obj } from "../compile/py";
import { useApp } from "../context";
import { DEFAULT_MODE, DIRECTIONS, PIN, derived, fresh, grade, kindOf, lookOf, modesOf, tokensOf, type Kind, type Mode, type VariantDraft } from "../theme/custom";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { Menu } from "../ui/Menu";
import { Glass } from "./Glass";
import { mmScale, naturalScale } from "./paper";
import { PanelPreview } from "./PanelPreview";
import { ThemeFields, modeIn } from "./ThemeFields";

/** The theme being edited: a saved one (`id`), a new one, or a YAML one (read-only), its name and its variants. */
interface Open { id: string | null; name: string; kind: Kind; variants: Partial<Record<Mode, VariantDraft>>; readOnly: boolean }
const keyOf = (o: Open) => JSON.stringify([o.name, o.kind, o.variants]);
const openOf = (x: CustomTheme): Open => ({
  id: x.id, name: x.name, kind: kindOf(x.variants), readOnly: !!x.read_only,
  variants: Object.fromEntries(Object.entries(x.variants).map(([m, v]) => [m, { seed: v!.seed, direction: v!.direction ?? DIRECTIONS[0].id, overrides: { ...v!.overrides } }])),
});
const LUMILANG = ""; // the contract select's "any panel": lumilang-theme's tokens

export interface ThemeStudioProps {
  design: Design;
  board: Board;
  /** The compiled page the editor shows: the preview draws it. */
  page: number;
  themes: CustomTheme[];
  /** The panels: each names the colour tokens it defines (its own contract, else lumilang-theme's). */
  panels: Panel[];
  /** The theme to open first (the design's own); else the first, else a new one. */
  openId?: string | null;
  /** The design wears the theme (an edit, saved with the design). */
  onUse: (id: string, name: string) => void;
  onClose: () => void;
}

/** A few of a theme's colours, as its list row shows it. */
function Strip({ theme }: { theme: CustomTheme }) {
  const v = Object.values(theme.variants)[0];
  const colors = v?.shown ?? v?.message?.colors;
  const keys = ["bg", "surface-1", "accent", "fg", "ok", "danger"];
  return <span class="th-strip" aria-hidden="true">{keys.map((k) => <i style={{ background: colors?.[k] ?? "transparent" }} />)}</span>;
}

/**
 * Themes, from the editor: the person's own themes (new, duplicate, rename, delete) and the ones registered in YAML
 * (read-only: duplicate to change one); the one open built from one colour, a style and a brightness (or a light and a
 * dark variant that follow Home Assistant's mode), or Random. Every colour the chosen panel defines can be changed: the
 * panel's contrast floors say at once which it would move and to what; a token of the panel's own is a plain colour. A
 * theme no colour can be placed for can't be saved or worn, and says why. The design's glass shows it on the panel's
 * own renderer, in the colours the panel shows (at night its own night colours). Menus, fields and pickers are HTML.
 */
export function ThemeStudio(p: ThemeStudioProps) {
  const { api, t, toast, confirm } = useApp();
  /** A free name: `base`, else `base 2`, ... */
  const free = (base: string) => {
    const taken = new Set(p.themes.map((x) => x.name.toLowerCase()));
    let name = base;
    for (let n = 2; taken.has(name.toLowerCase()); n++) name = `${base} ${n}`;
    return name;
  };
  /** A new theme from the panel's own default, under a name no theme has. */
  const blank = (): Open => ({ id: null, name: free(t("theme.new_name")), kind: DEFAULT_MODE, variants: { [DEFAULT_MODE]: fresh() }, readOnly: false });
  const first = p.themes.find((x) => x.id === p.openId) ?? p.themes[0];
  const [open, setOpen] = useState<Open>(() => (first ? openOf(first) : blank()));
  // What the open theme was when opened or last saved: a change since then is unsaved.
  const [savedKey, setSavedKey] = useState(() => keyOf(open));
  const [at, setAt] = useState<Mode>(() => modesOf(open.kind)[0]);
  const load = (o: Open) => { setOpen(o); setSavedKey(keyOf(o)); setAt(modesOf(o.kind)[0]); };
  const [busy, setBusy] = useState(false);
  const nameRef = useRef<HTMLInputElement>(null);
  const dirty = keyOf(open) !== savedKey;
  const mode: Mode = modeIn(open, at);
  const d = open.variants[mode] ?? fresh();
  const g = useMemo(() => grade({ ...d, mode }), [JSON.stringify(d), mode]);
  const all = useMemo(() => derived(open.variants), [JSON.stringify(open.variants)]);

  // The colours a panel defines: the chosen panel's contract (the design's own panel first), else lumilang-theme's.
  const [contract, setContract] = useState<string>(() => p.panels.find((x) => x.design_id === p.design.id)?.panel_id ?? LUMILANG);
  const tokens = tokensOf(p.panels.find((x) => x.panel_id === contract));

  // The colours on the preview's glass: the last variant that could be made (a panel keeps its old theme too); at
  // night the panel's own night colours, which ignore the theme's.
  const shown = useRef<Record<string, string> | null>(null);
  if (g.tokens) shown.current = g.tokens;

  // The design's page in the panel's own look, once: a custom theme's document is that one with its tokens as the
  // theme's colours (theme.py `palette`, for a renderer that takes no dn/lumilang/theme, as this one), so a change of
  // colour is one walk over it, no compile.
  const [base, setBase] = useState<{ screen: Screen; laid: LaidPage } | null>(null);
  const [preview, setPreview] = useState<{ s: "loading" | "ready" | "failed"; reason?: string }>({ s: "loading" });
  useEffect(() => {
    let gone = false;
    api.compile({ ...p.design, theme: "panel" }, p.design.board, { page: Math.max(0, p.page), preview: true }).then((c) => {
      const laid = c.screen && c.layout?.find((l) => l.page === c.screen!.page);
      if (!gone && c.screen && laid) setBase({ screen: c.screen, laid });
      else if (!gone) setPreview({ s: "failed" });
    }).catch((e) => !gone && setPreview({ s: "failed", reason: e?.message }));
    return () => { gone = true; };
  }, []);
  const shownKey = JSON.stringify(shown.current);
  const screen = useMemo((): Screen | null => {
    if (!base) return null;
    const now = shown.current;
    return now ? { ...base.screen, document: wear(base.screen.document as Obj, now), theme: g.message ?? undefined } : base.screen;
  }, [base, shownKey]);

  /** Leaving the open theme with changes asks first. */
  const mayLeave = async () => !dirty || confirm({ title: t("theme.leave_title"), body: t("theme.leave_body", { name: open.name }), ok: t("leave.leave"), cancel: t("leave.keep"), danger: true });
  const switchTo = async (o: Open) => { if (await mayLeave()) load(o); };
  const fail = (e: any) => toast(t("common.error", { reason: e?.message ?? String(e) }));

  /** Saves the open theme; its id. */
  const save = async (): Promise<string | null> => {
    if (!all || open.readOnly) return null;
    const sent = open;
    const body = { name: sent.name.trim() || free(t("theme.new_name")), variants: all, pin: PIN };
    setBusy(true);
    try {
      const done = sent.id ? await api.updateTheme(sent.id, body) : await api.createTheme(body);
      // What was saved is what was sent: a change made while it was on its way stays unsaved.
      setOpen((o) => ({ ...o, id: done.id, name: o.name === sent.name ? done.name : o.name }));
      setSavedKey(keyOf({ ...sent, id: done.id, name: done.name }));
      return done.id;
    } catch (e) {
      fail(e);
      return null;
    } finally {
      setBusy(false);
    }
  };
  const use = async () => {
    const id = open.readOnly ? open.id : dirty || !open.id ? await save() : open.id;
    if (id) p.onUse(id, open.name);
  };
  const close = async () => { if (await mayLeave()) p.onClose(); };
  const remove = async (x: CustomTheme) => {
    if (!(await confirm({ title: t("theme.delete_title", { name: x.name }), body: t("theme.delete_body"), ok: t("theme.delete"), cancel: t("common.cancel"), danger: true }))) return;
    try {
      await api.deleteTheme(x.id);
      const rest = p.themes.find((y) => y.id !== x.id);
      if (open.id === x.id) load(rest ? openOf(rest) : blank());
    } catch (e: any) {
      if (e?.code === "in_use") toast(t("theme.in_use", { name: x.name, why: e.placeholders?.designs ?? String(e.message) }));
      else fail(e);
    }
  };
  /** A copy to change: an editor theme is copied by the integration; a YAML one opens as a new, unsaved theme. */
  const duplicate = async (x: CustomTheme) => {
    if (x.read_only) return switchTo({ ...openOf(x), id: null, name: free(t("theme.copy_name", { name: x.name })), readOnly: false });
    try { const made = await api.duplicateTheme(x.id); await switchTo(openOf(made)); } catch (e) { fail(e); }
  };

  const wearing = !!open.id && p.design.theme === lookOf(open.id) && !dirty;
  // The glass at 1x: the figure beside the colours crops (scrolls) what its width cannot hold, never shrinks it.
  const px = naturalScale();
  const blocked = !all ? t("theme.blocked") : undefined;

  return (
    <Dialog wide title={t("theme.title")} onClose={close} footer={<>
      {dirty && <span class="th-unsaved" role="status">{t("theme.unsaved")}</span>}
      <button class="btn text" onClick={close}>{t("common.close")}</button>
      <button class="btn out" onClick={use} disabled={busy || !all || wearing || (open.readOnly && dirty)} title={blocked}>
        <Icon name={wearing ? "check" : "palette"} />{wearing ? t("theme.using") : t("theme.use")}
      </button>
      {!open.readOnly && <button class="btn" onClick={save} disabled={busy || !all || (!dirty && !!open.id)} title={blocked}>{t("theme.save")}</button>}
    </>}>
      <div class="th">
        <nav class="th-list" aria-label={t("theme.list")}>
          <button class="btn out" onClick={() => switchTo(blank())}><Icon name="plus" />{t("theme.new")}</button>
          {!p.themes.length && <p class="fine">{t("theme.none")}</p>}
          {p.themes.map((x) => (
            <div class={`th-row${open.id === x.id ? " on" : ""}`}>
              <button class="th-pick" aria-current={open.id === x.id ? "true" : undefined} onClick={() => open.id !== x.id && switchTo(openOf(x))}>
                <Strip theme={x} />
                <span class="th-name">{x.name}
                  {x.read_only && <small class="th-note">{t("theme.yaml")}</small>}
                  {x.rederived && <small class="th-note">{t("theme.updated")}</small>}
                </span>
                {p.design.theme === lookOf(x.id) && <Icon name="check" />}
              </button>
              <Menu label={t("theme.menu", { name: x.name })} items={[
                ...(x.read_only ? [] : [{ label: t("theme.rename"), icon: "pencil", run: async () => { if (open.id !== x.id) await switchTo(openOf(x)); setTimeout(() => nameRef.current?.select(), 0); } }]),
                { label: t("theme.duplicate"), icon: "content-copy", run: () => duplicate(x) },
                ...(x.read_only ? [] : [{ label: t("theme.delete"), icon: "delete-outline", danger: true, run: () => remove(x) }]),
              ]} />
            </div>
          ))}
        </nav>
        <section class="th-edit" aria-label={open.name}>
          {open.readOnly && (
            <div class="alert" role="status" style={{ alignItems: "center" }}>
              <Icon name="information-outline" /><span class="grow">{t("theme.yaml_hint")}</span>
              <button class="btn text" onClick={() => duplicate(p.themes.find((x) => x.id === open.id)!)}>{t("theme.duplicate_to_change")}</button>
            </div>
          )}
          <ThemeFields value={open} at={mode} onAt={setAt} onChange={(v) => setOpen((o) => ({ ...o, ...v }))} tokens={tokens} readOnly={open.readOnly}
            top={(
              <div class="fld th-nm">
                <label for="df-th-name">{t("theme.name")}</label>
                <input id="df-th-name" ref={nameRef} value={open.name} maxLength={60} onInput={(e) => setOpen({ ...open, name: (e.target as HTMLInputElement).value })} />
              </div>
            )}
            extra={p.panels.length > 0 && (
              <div class="fld">
                <label for="df-th-panel">{t("theme.contract")}</label>
                <select id="df-th-panel" value={contract} title={t("theme.contract_hint")} onChange={(e) => setContract((e.target as HTMLSelectElement).value)}>
                  <option value={LUMILANG}>{t("theme.contract_any")}</option>
                  {p.panels.map((x) => <option value={x.panel_id}>{x.name}</option>)}
                </select>
              </div>
            )}
            preview={(
              <figure class="th-preview" aria-label={t("theme.preview")}>
                {screen ? (
                  <div class="th-glass"><Glass board={p.board} s={mmScale(p.board, px)} px={px} mode="edit" light={mode === "light"}>
                    <PanelPreview board={p.board} screen={screen} laid={base!.laid} onState={(st, reason) => setPreview({ s: st, reason })} />
                  </Glass></div>
                ) : null}
                <figcaption class="fine">
                  {preview.s === "failed" ? (preview.reason ? t("theme.preview_failed", { reason: preview.reason }) : t("theme.preview_none"))
                    : mode === "night" ? t("theme.preview_night") : t("theme.preview")}
                  <br />{p.board.name} · {t("board.px", { w: p.board.w, h: p.board.h })}
                </figcaption>
              </figure>
            )} />
        </section>
      </div>
    </Dialog>
  );
}
