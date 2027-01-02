/* Connect a screen made anywhere to this home's devices (R77, HA-145): what the panel shows now, a screen file, or a
 * pasted one. One row per need with the device that fills it (HA picks only one clear match, never a lock or alarm),
 * the range or unit HA fits, each button listed with the control it runs, a preview with the live values. Nothing runs
 * until "Allow and show", beside the count of buttons it allows: exactly the listed ones; which device fills what stays in
 * Home Assistant. */
import type { ComponentChildren } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { Board, ConnectButton, ConnectCheck, ConnectControl, ConnectMapping, ConnectSource, ConnectValue, Panel } from "../api/types";
import { useApp } from "../context";
import { Glass, thumbScale } from "../editor/Glass";
import { mmScale } from "../editor/paper";
import { PanelPreview, type PreviewControl } from "../editor/PanelPreview";
import { boardById, onGlass } from "../model/boards";
import { reachable } from "../model/panels";
import { CHECK_MS, defaultPanel } from "../store/AdoptSheet";
import { Dialog } from "../ui/Dialog";
import { groupOf as pageGroup, inOrder, pageNames, pageShown, namedBy, pagesOf, placesOf, stateShowing, tagged, toldApart, wayTo, type Off } from "./connectPlaces";
import { OffArrow, PartsOverlay, points } from "./ConnectParts";
import { nameFrom, Pick, ReadPicker, ShareOf, buttonChoices, controlLabel, saidOf, shownValue, valueChoices, words, toLine } from "./ConnectPickers";
import { Icon } from "../ui/Icon";
import { Pager, pagerRoom } from "../ui/Pager";
import { useAskPictures } from "../ui/AskPictures";

/** The most a paste or file is read, so a huge one cannot freeze the page; the design itself is measured without its
 * white space by Home Assistant, which says how large it is and the limit. */
const MAX_PASTE = 2 * 1024 * 1024;

/** The entity a value or control names: `light.x` of `light.x.brightness` or `{entity_id}`/`{control}`. */
export const entityOf = (spec: ConnectValue | ConnectControl | undefined): string =>
  !spec ? "" : (typeof spec === "string" ? spec : "entity_id" in spec ? spec.entity_id : spec.control).split(".").slice(0, 2).join(".");
/** A control's name, `light.x.toggle`. */
export const controlOf = (spec: ConnectControl | undefined): string => (!spec ? "" : typeof spec === "string" ? spec : spec.control);

/** How the device's number becomes the screen's: "0–255 → 0–100", "°F", "" when it is used as it is. */
export function fitText(spec: ConnectValue | ConnectControl | undefined): string {
  if (!spec || typeof spec === "string") return "";
  if (spec.unit) return spec.unit;
  const s = spec.scale;
  return s && s.length === 4 ? `${s[0]}–${s[1]} → ${s[2]}–${s[3]}` : "";
}

/** How often, at most, the sheet asks what its devices say now. */
const LIVE_MS = 1000;

export function ConnectSheet({ source, board, panels, onClose, onDone }: { source: ConnectSource | null; /** The glass a screen file is for, until a panel is picked. */ board?: Board; panels: Panel[]; onClose: () => void; onDone?: () => void }) {
  const { t, api, boards, toast, hass } = useApp();
  const [text, setText] = useState("");
  const pasted = source === null;
  const from: ConnectSource | null = pasted ? (text.trim() ? { document: text } : null) : source;
  const [panel, setPanel] = useState(() => source?.panel_id ?? defaultPanel(panels));
  const [name, setName] = useState("");
  const [mapping, setMapping] = useState<ConnectMapping | null>(null);
  const [touched, setTouched] = useState(false);
  const [check, setCheck] = useState<ConnectCheck | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ bad: boolean; text: string } | null>(null);
  const asked = useRef("");
  /** The row that is open, and the part pointed at: either stands out on the preview. */
  const [open, setOpen] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  /** The device just picked for the design's values, until Home Assistant has filled what it can from it. */
  const [device, setDevice] = useState<string | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const byHand = useRef(new Set<string>());
  /** The values Home Assistant filled in this sheet: only these make way for another device's. */
  const guessed = useRef(new Set<string>());
  const newest = useRef<ConnectMapping | null>(null);
  newest.current = mapping;
  const form = useRef<HTMLDivElement>(null);

  // What the devices in use say now: the preview and each "Now" follow them while the sheet is open.
  const now = Object.values(mapping?.values ?? {}).map((v) => hass?.states[entityOf(v)]).map((s) => s && [s.state, s.attributes]);

  useEffect(() => {
    if (!from || !api.connectCheck) return;
    let gone = false;
    const leave = [...byHand.current].filter((k) => mapping && !(k in mapping.values)); // disconnected by hand
    const input = { ...from, ...(panel && !from.panel_id ? { panel_id: panel } : {}), ...(mapping ? { mapping } : {}), propose: !touched, ...(device ? { device } : {}), ...(leave.length ? { leave } : {}) };
    const key = JSON.stringify(input);
    const id = setTimeout(() => {
      asked.current = key;
      api.connectCheck!(input).then((c) => {
        if (gone || asked.current !== key) return;
        setError(null);
        setCheck(c);
        for (const k of c.guessed ?? []) guessed.current.add(k);
        if (device) setDevice(null);
        // HA's answer is the mapping: its picks, and the unit or scale it fits to a device the person chose.
        if (JSON.stringify(c.mapping) !== JSON.stringify(mapping)) setMapping(c.mapping);
      }).catch((e) => !gone && (setCheck(null), setError(e?.message ?? String(e))));
    }, CHECK_MS);
    return () => { gone = true; clearTimeout(id); };
  }, [JSON.stringify(from), panel, JSON.stringify(mapping), touched, device]);

  // A device that says something new changes what is shown, not what is connected: asked for by itself, at most once in
  // LIVE_MS however often a meter speaks.
  const nowKey = JSON.stringify(now), live = useRef<ReturnType<typeof setTimeout> | null>(null), lastNow = useRef(nowKey);
  useEffect(() => () => { if (live.current) clearTimeout(live.current); }, []);
  useEffect(() => {
    if (lastNow.current === nowKey) return;
    lastNow.current = nowKey;
    if (!from || !api.connectLive || !check || live.current) return;
    live.current = setTimeout(() => {
      live.current = null;
      const of = asked.current, held = newest.current;
      if (held) api.connectLive!({ ...from, mapping: held }).then((c) => { if (asked.current === of) setCheck((was) => was && { ...was, values: c.values }); }, () => undefined);
    }, LIVE_MS);
  }, [nowKey]);

  /** A new document: what was mapped for the last one is dropped, and Home Assistant proposes again. */
  const paste = (value: string) => { setText(value); setMapping(null); setTouched(false); setOpen(null); setChosen(null); byHand.current.clear(); guessed.current.clear(); };
  /** A `.lumi.json` or `.lumi.xml` file goes where pasted text would; one over the size a paste takes says so. */
  const readFile = async (input: HTMLInputElement) => {
    const file = input.files?.[0];
    input.value = "";
    if (!file) return;
    if (file.size > MAX_PASTE) { setError(t("connect.file_big", { name: file.name, kb: Math.ceil(file.size / 1024), limit: MAX_PASTE / 1024 })); return; }
    paste(await file.text());
  };
  const change = (f: (m: ConnectMapping) => ConnectMapping) => { asked.current = ""; /* an answer under way knows nothing of this */ setTouched(true); setMapping((m) => f(m ?? { values: {}, controls: {} })); };
  const pickValue = (key: string, entity: ConnectValue) => (byHand.current.add(key), guessed.current.delete(key), change((m) => {
    const values = { ...m.values };
    if (entity) values[key] = entity; else delete values[key];
    return { ...m, values };
  }));
  /** Every value from one device: what the person picked by hand, now or when it was connected before, stays. */
  const pickDevice = (id: string) => {
    const old = new Set(guessed.current);
    guessed.current.clear();
    change((m) => ({ ...m, values: Object.fromEntries(Object.entries(m.values).filter(([k]) => !old.has(k))) }));
    setDevice(id); setChosen(id);
  };
  const pickButton = (key: string, control: string) => change((m) => {
    const controls = { ...m.controls };
    if (control) controls[key] = control; else delete controls[key];
    return { ...m, controls };
  });

  const allowed = Object.keys(mapping?.controls ?? {});
  const docId = typeof (check?.document as any)?.id === "string" ? (check!.document as any).id as string : "";
  const suggested = nameFrom(docId || "screen");
  const newFile = pasted || (!source?.file && !panels.find((p) => p.panel_id === source?.panel_id)?.file);
  const errors = (check?.findings ?? []).filter((f) => f.level === "error");
  const target = panels.find((p) => p.panel_id === panel);
  // The chosen panel's own glass, as it announced it: a panel whose board the catalogue lacks is never drawn as another.
  const known = target || !source?.file ? boardById(boards, target?.board) : board;
  const glass = known && target?.display?.w ? onGlass(known, target.display) : known;
  // What nothing fills shows a made-up value here, said as one; a panel is never sent it (HA-166).
  const samples = Object.fromEntries(Object.entries(check?.samples ?? {}).filter(([k]) => !(k in (check?.state ?? {})) && !(k in (check?.values ?? {}))));
  const sampled = check?.needs.filter((n) => n.key in samples) ?? [];
  const state = { ...samples, ...(check?.state ?? {}), ...(check?.values ?? {}) };
  const parts = useMemo(() => tagged((check?.document ?? null) as any), [check?.text]);
  const pages = useMemo(() => pagesOf(parts.uses), [parts]);
  /** Where the preview stands: the page turned to, and the state that shows a hidden part, said to be an example. */
  const [page, setPage] = useState<number | null>(null);
  /** The groups the person opened or closed; the page turned to opens by itself. */
  const [folded, setFolded] = useState<Map<number | "all" | "popup" | "none", boolean>>(new Map());
  const [example, setExample] = useState<{ key: string; state: Record<string, unknown> } | null>(null);
  const [tree, setTree] = useState<any[] | null>(null);
  const side = useRef<HTMLElement>(null), [column, setColumn] = useState(() => Math.min(420, (globalThis.innerWidth || 1024) - 32));
  useEffect(() => {
    if (!side.current || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => { if (side.current?.clientWidth) setColumn(side.current.clientWidth); });
    ro.observe(side.current);
    return () => ro.disconnect();
  }, []);
  const control = useRef<PreviewControl | null>(null);
  const seen = useRef("");
  const laid = useRef({ page: 0, tiles: [] });
  /** The line being brought into view, and how often it was tried. */
  const goal = useRef<{ key: string; tries: number } | null>(null);
  useEffect(() => { setPage(null); setExample(null); setTree(null); goal.current = null; seen.current = ""; }, [check?.text, glass?.id]);
  // The pictures of the cameras picked: links of their own, which end with the sheet; a panel is given its own.
  const picked = (check?.needs ?? []).filter((n) => n.domain === "camera").flatMap((n) => { const v = mapping?.values[n.key], id = typeof v === "string" ? v : v?.entity_id; return id ? [[n.key, id.split(".").slice(0, 2).join(".")]] : []; });
  const cameraKey = picked.length && check?.text && glass ? JSON.stringify([picked, check.text, glass.w, glass.h]) : "";
  const [shots, setShots] = useState<Record<string, unknown>>({});
  useEffect(() => {
    setShots({});
    if (!cameraKey || !api.connectPictures) return;
    let off: (() => void) | undefined, gone = false;
    api.connectPictures({ document: check!.text!, cameras: Object.fromEntries(picked), size: [glass!.w, glass!.h] }, (values) => { if (!gone) setShots((s) => ({ ...s, ...values })); })
      .then((stop) => (gone ? stop() : (off = stop)), () => undefined); // without a link the design's own placeholder stands there
    return () => { gone = true; off?.(); };
  }, [cameraKey]);
  const view = { ...state, ...(pages && page !== null ? { [pages.key]: page } : {}), ...example?.state, ...Object.fromEntries(picked.map(([k]) => [k, shots[k] ?? ""])) };
  const viewKey = JSON.stringify(view);
  const drawn = useMemo(() => (check ? { document: parts.document as any, state: view, page: 0 } : null), [parts, viewKey]);
  const blocked = !check || !panel || errors.length > 0 || busy || !api.connectScreen;

  const { ask, question } = useAskPictures();
  const run = async () => {
    if (!from || !mapping) return;
    setBusy(true);
    setNote(null);
    try {
      const r = await ask((pictures) => api.connectScreen!({ ...from, panel_id: panel, name: name.trim() || suggested, mapping, allow: allowed, pictures }));
      if (!r) return;
      const where = { panel: target?.name ?? panel, file: r.file };
      onDone?.();
      // Shown: said where it stays readable, and the sheet goes. Anything else keeps the sheet and says why.
      if (r.shown && r.online) { toast(t("adopt.done", where)); onClose(); return; }
      setNote(!r.shown ? { bad: true, text: t("store.saved", { file: r.file, problem: r.problem ?? "" }) } : { bad: true, text: t("adopt.done_offline", where) });
    } catch (e: any) {
      setNote({ bad: true, text: t("common.error", { reason: e?.message ?? String(e) }) });
    } finally { setBusy(false); }
  };

  const needs = check?.needs ?? [], buttons = check?.buttons ?? [];
  const W = glass?.w ?? 1, H = glass?.h ?? 1;
  const places = useMemo(() => placesOf(parts.uses, tree ?? [], [...needs, ...buttons].map((n) => n.key), W, H, 1, pages), [parts, tree, needs, buttons]);
  const shownPage = tree ? pageShown(parts.uses, tree, pages) : undefined;
  useEffect(() => { setFolded(new Map()); }, [shownPage]);
  // The page the design's own tabs turned to is kept, or the next value would turn it back.
  useEffect(() => { if (shownPage !== undefined && page !== null && shownPage !== page) setPage(shownPage); }, [shownPage]);
  // Names and order are kept from when a part was first seen: neither changes while the preview turns or scrolls.
  const names = useRef<{ of: string; at: Map<string, string>; order: string[] }>({ of: "", at: new Map(), order: [] });
  if (names.current.of !== (check?.text ?? "")) names.current = { of: check?.text ?? "", at: new Map(), order: [] };
  if (tree?.length) {
    for (const [k, p] of places) if (p.name && !names.current.at.has(k)) names.current.at.set(k, p.name);
    if (!names.current.order.length) names.current.order = inOrder([...needs, ...buttons].map((n) => n.key), places, H);
  }
  const rank = (key: string) => { const i = names.current.order.indexOf(key); return i < 0 ? 1e6 : i; };
  const sorted = <N extends { key: string }>(list: N[]): N[] => [...list].sort((a, b) => rank(a.key) - rank(b.key));
  /** A part that is not on the glass is brought there: its page, its state, then its scroller, a stroke at a time. */
  const bring = () => {
    const g = goal.current, p = g && places.get(g.key);
    if (!g || !p || !tree) return;
    const off = p.off[0];
    if (p.boxes.length || !off || g.tries++ > 14) { goal.current = null; return; }
    // Covered by the popup shown as an example: back to the screen as it is.
    if (off.why === "under") { if (example) setExample(null); else goal.current = null; return; }
    if (off.why === "page") return void setPage(off.page!);
    if (off.why === "cond") {
      const show = example?.key === g.key ? null : stateShowing(parts.uses, off.id, view, pages);
      if (show) setExample({ key: g.key, state: show }); else goal.current = null;
      return;
    }
    const n = tree.find((x) => x.name === off.id), i = tree.indexOf(n), side = off.dir === "left" || off.dir === "right" ? "x" : "y";
    let roof: any = null;
    for (let k = i - 1, d = n?.depth ?? 0; k >= 0 && !roof; k--) if ((tree[k].depth ?? 0) < d) { d = tree[k].depth ?? 0; if (String(tree[k].scroll ?? "").includes(side)) roof = tree[k]; }
    if (!roof) { goal.current = null; return; }
    const c = { x: roof.x + roof.w / 2, y: roof.y + roof.h / 2 }, far = side === "y" ? n.y + n.h / 2 - c.y : n.x + n.w / 2 - c.x;
    const step = Math.sign(far) * Math.min(Math.abs(far), (side === "y" ? roof.h : roof.w) * 0.4);
    void control.current?.scroll(c.x - (side === "x" ? -step / 2 : 0), c.y - (side === "y" ? -step / 2 : 0), side === "x" ? step : 0, side === "y" ? step : 0);
  };
  useEffect(() => { const id = setTimeout(bring, 160); return () => clearTimeout(id); }, [tree]);
  /** Opens a row and brings it into view; from the preview the row is what a press meets. */
  const openRow = (key: string | null) => {
    setOpen(key);
    setHover(null);
    if (example && example.key !== key) setExample(null);
    goal.current = key ? { key, tries: 0 } : null;
    if (key) setTimeout(bring, 0);
    if (key) requestAnimationFrame(() => form.current?.querySelector(`[data-row="${CSS.escape(key)}"]`)?.scrollIntoView({ block: "nearest" }));
  };

  /** A value by what a person sees on the screen: the words beside or inside it, never its bare key ("t"). */
  /** What stands beside a part, as the design is written; the drawn picture says it where the design does not. */
  const beside = (key: string, near?: string): string | undefined => {
    const said = parts.uses.said.get(key), drawnIn = parts.uses.shown.get(key)?.some((id) => parts.uses.drawn.has(id));
    if (said && said.nth > 1) {
      // The second of "219 / 220 °C": what another page calls it ("Soll") says more than its number.
      const else_ = (parts.uses.shown.get(key) ?? []).map((id) => parts.uses.heads.get(id)?.[0]).find((h) => h && h !== said.word && (parts.uses.heads.get(parts.uses.shown.get(key)![0]) ?? []).indexOf(h) < 0);
      return else_ ? `${said.word} · ${else_}` : t("connect.nth_value", { name: said.word, n: said.nth });
    }
    if (said) return said.word;
    const heading = parts.uses.heads.get(namedBy(parts.uses, key))?.[0];
    if (!drawnIn && !heading && parts.uses.spot.has(namedBy(parts.uses, key))) return undefined; // said by its place
    return drawnIn ? names.current.at.get(key) || near : heading || near || names.current.at.get(key);
  };
  const needTitle = (n: ConnectCheck["needs"][number]): string => titles.get(n.key) ?? needPlain(n);
  const needPlain = (n: ConnectCheck["needs"][number]): string => {
    if (n.name_hint) return n.name_hint;
    if (n.degrees && /^t$|temp|target|setpoint/i.test(n.key)) return n.near ? t("connect.temperature_of", { name: n.near }) : t("connect.temperature");
    if (n.domain === "camera") return t("connect.camera");
    const near = beside(n.key, n.near);
    if (near) return near;
    const spot = parts.uses.spot.get(namedBy(parts.uses, n.key));
    if (spot) return t(`connect.text_${spot}`);
    if (n.unit && n.key.length < 5) return t("connect.value_unit", { unit: n.unit }); // "pct" is no name
    if (n.key.length > 2) return words(n.key);
    return t(n.control === "arc" ? "connect.value_dial" : n.control === "slider" ? "connect.value_slider" : "connect.value_screen");
  };
  /** "Living room temperature 22"; a list or a text is named without its made-up content. */
  const sampleText = (n: ConnectCheck["needs"][number]): string =>
    typeof samples[n.key] === "number" ? `${needTitle(n)} ${samples[n.key]}` : needTitle(n);
  /** One row: what it is on the screen, the device behind it and what it says now; open, everything about it. */
  const row = (key: string, title: string, from: string, value: string, body: () => ComponentChildren, offer?: ComponentChildren) => (
    <div class={`crow${(hover ?? open) === key ? " lit" : ""}`} key={key} data-row={key} onPointerEnter={(e) => points(e) && setHover(key)} onPointerLeave={(e) => points(e) && setHover(null)}>
      <button type="button" class="crow-head" aria-expanded={open === key} onClick={() => openRow(open === key ? null : key)} onFocus={() => setHover(key)} onBlur={() => setHover(null)}>
        <b>{title}</b>
        <span class={`from${from ? "" : " none"}`}>{from || t("connect.not_yet")}</span>
        {whereLine(key)}
        <span class="val">{value}</span>
        <Icon name={open === key ? "chevron-up" : "chevron-down"} />
      </button>
      {offer}
      {open === key && body()}
    </div>
  );
  /** Where a part is that is not on the glass, in words. */
  const offWords = (o: Off): string =>
    o.why === "page" ? t("connect.on_page", { n: pages!.at.indexOf(o.page!) + 1 })
      : o.why === "scroll" ? t(`connect.off_${o.dir!}`)
        : o.why === "under" ? t("connect.under_popup") : o.after ? t("connect.shown_after", { name: o.after }) : t(parts.uses.layer.has(o.id) ? "connect.in_window" : "connect.hidden_now");
  const OFF_ICON = { page: "file-document-outline", scroll: "swap-vertical", cond: "eye-off-outline", under: "eye-off-outline" } as const;
  /** Under a line's name, with an icon: where its part is while the glass does not show it, and how many more there are. */
  const whereLine = (key: string) => {
    const p = tree && places.get(key);
    if (!p) return null;
    if (!p.boxes.length && !p.off.length) return <span class="where"><Icon name="information-outline" />{t("connect.not_drawn")}</span>;
    if (!p.boxes.length && p.off[0].why === "page" && pages) return null; // the group says it
    if (!p.boxes.length) return <span class="where" data-off={p.off[0].why}><Icon name={OFF_ICON[p.off[0].why]} />{offWords(p.off[0])}</span>;
    if (!p.off.length) return null;
    const more = new Map<string, number>();
    for (const o of p.off) more.set(offWords(o), (more.get(offWords(o)) ?? 0) + 1);
    return <span class="where" data-more={p.off.length}><Icon name={OFF_ICON[p.off[0].why]} />{[...more].map(([what, n]) => t("connect.more_places", { n, what })).join(", ")}</span>;
  };
  const nameOf = (entity: string) => hass?.states[entity]?.attributes?.friendly_name ?? entity;
  const needRow = (n: ConnectCheck["needs"][number]) => {
    const spec = mapping?.values[n.key];
    const fit = fitText(spec);
    const shows = check?.values[n.key];
    const title = needTitle(n), entity = entityOf(spec), st = hass?.states[entity], have = st?.attributes?.unit_of_measurement;
    const value = shows === undefined || shows === null ? "" : `${(st && shows === st.state ? saidOf(hass!, st) : shownValue(shows, hass?.language)).slice(0, 24)}${n.unit ? ` ${n.unit}` : ""}`;
    const share = have === "%" && n.unit && n.unit !== "%" && typeof spec === "object" && spec.scale?.length === 4;
    return row(n.key, title, entity ? nameOf(entity) : n.own_source ? t("connect.own_source") : "", value, () => (
      <div class="crow-body" data-port={n.key}>
        {n.description && <p class="muted">{n.description}</p>}
        {n.own_source && !entity && <p class="muted" role="note">{t("connect.own_source_note")}</p>}
        {n.safety && <p class="muted" role="note">{t("adopt.safety_manual")}</p>}
        {share ? <ShareOf now={`${hass?.states[entity]?.state} %`} unit={n.unit!} spec={spec} shows={shows} onChange={(v) => pickValue(n.key, v)} />
          : fit && <p class="muted" data-fit={n.key}>{[t("connect.fit", { what: fit }), shows !== undefined && shows !== null && t("connect.shows", { what: shownValue(shows, hass?.language) })].filter(Boolean).join(" · ")}</p>}
        {n.lacks && !entity && <p class="muted" role="note">{t(`connect.lacks_${n.lacks}`)}</p>}
        <Pick choices={valueChoices(t, hass, n)} value={entity} label={title} onChange={(eid) => pickValue(n.key, eid)} />
        {spec && n.domain !== "camera" && <ReadPicker entity={entity} spec={spec} label={title} onChange={(v) => pickValue(n.key, v)} />}
        {typeof samples[n.key] === "number" && <p class="muted" data-sample={n.key}>{t("connect.sample_here", { what: String(samples[n.key]) })}</p>}
        <p class="crow-key">{t("connect.key", { key: n.key })}</p>
      </div>
    ));
  };
  /** A button by what a person sees on the screen: its own words, else what stands beside it, else its name. */
  const buttonTitle = (b: ConnectButton): string => titles.get(b.key) ?? buttonPlain(b);
  const buttonPlain = (b: ConnectButton): string => {
    if (b.name_hint) return b.name_hint;
    const on = names.current.at.get(b.key);
    if (on) return t(b.type === "slider" || b.type === "arc" ? "connect.slider_named" : "connect.button_named", { name: on });
    const kind = b.type === "slider" || b.type === "arc" ? "connect.slider_named" : "connect.button_named";
    const own = b.text || (kind === "connect.slider_named" ? b.near : "");
    if (!own) return b.near ? `${b.near}: ${words(b.key)}` : words(b.key);
    const named = t(kind, { name: own });
    return b.near && b.near !== own && (b.text ?? "").replace(/[^\p{L}]/gu, "").length < 3 ? `${named} · ${b.near}` : named; // "+" says too little alone
  };
  const outward = new Set(buttons.map((b) => b.key));
  const titles = toldApart(parts.uses, new Map([...needs.map((n) => [n.key, needPlain(n)] as const), ...buttons.map((b) => [b.key, buttonPlain(b)] as const)]), {
    head: (title, head, key) => (outward.has(key) ? `${title} · ${head}` : `${head} · ${title}`),
    row: (title, n) => t("connect.row_n", { name: title, n }),
    nth: (title, n, of) => t("connect.nth_of", { name: title, n, of }),
  });
  const buttonRow = (b: ConnectButton) => {
    const now = controlOf(mapping?.controls[b.key]);
    const pick = b.candidates.find((c) => now.startsWith(`${c.entity_id}.`));
    const title = buttonTitle(b);
    const entity = entityOf(mapping?.controls[b.key]);
    return row(b.key, title, now && `${nameOf(entity)} · ${controlLabel(t, now.slice(entity.length + 1))}`, "", () => (
      <div class="crow-body" data-button={b.key}>
        {pick?.safety && <div class="row wrap"><span class="chip warn">{t("connect.asks")}</span></div>}
        <Pick choices={buttonChoices(t, hass, b)} value={now} label={title} onChange={(c) => pickButton(b.key, c)} />
        {fitText(mapping?.controls[b.key]) && <p class="muted">{t("connect.fit", { what: fitText(mapping?.controls[b.key]) })}</p>}
        <p class="crow-key">{t("connect.key", { key: b.key })}</p>
      </div>
    ), !now && b.suggested ? <button type="button" class="btn text crow-offer" onClick={(e) => { toLine(e); pickButton(b.key, b.suggested!); }}>
      {t("connect.take_offer", { name: `${nameOf(entityOf(b.suggested))} · ${controlLabel(t, b.suggested.slice(entityOf(b.suggested).length + 1))}` })}</button> : undefined);
  };
  const lit = hover ?? open, litOff = lit && !places.get(lit)?.boxes.length ? places.get(lit)?.off[0] : undefined;
  const partOf = (key: string, title: string, isOpen: boolean) => { const place = places.get(key)!; return { key, title, open: isOpen, place, way: place && !place.boxes.length ? wayTo(parts.uses, tree ?? [], place.off[0]) : undefined }; };
  // The keys stand beside the glass; in a narrow column under it, and the glass has the whole width.
  const under = column < 480;
  const px = glass ? thumbScale(glass, Math.min(600, column - (under ? 0 : pagerRoom(true, !!pages).w))) : 1;
  const taken = (tree ?? []).filter((n) => !n.hidden && (n.type === "label" ? !!n.text : /^(slider|arc|bar|toggle|button)$/.test(n.type)));
  const overlay = tree && <>
    <PartsOverlay w={W} h={H} px={px} taken={taken} round={glass?.shape === "round"} lit={lit} onLit={setHover} onPick={openRow}
      parts={[...needs.map((n) => partOf(n.key, needTitle(n), !mapping?.values[n.key] && !n.own_source)), ...buttons.map((b) => partOf(b.key, buttonTitle(b), !mapping?.controls[b.key]))].filter((p) => p.place)} />
    {litOff && <OffArrow off={litOff} now={shownPage} words={offWords(litOff)} />}
  </>;
  const pageAt = pages ? Math.max(0, pages.at.indexOf(shownPage ?? page ?? pages.at[0])) : 0;
  const turn = (step: number) => { const to = pages?.at[pageAt + step]; if (to !== undefined) { goal.current = null; setPage(to); } };
  const scrolls = !!tree?.some((n) => n.scroll && n.type !== "label" && ((n.scroll_y_max ?? 0) > 0 || (n.scroll_x_max ?? 0) > 0));
  const wheel = (e: WheelEvent) => {
    if (!scrolls || !glass) return;
    e.preventDefault();
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect(), k = glass.w / r.width;
    void control.current?.scroll((e.clientX - r.left) * k, (e.clientY - r.top) * k, 0, Math.sign(e.deltaY) * Math.min(120, Math.abs(e.deltaY)));
  };

  const previewName = t("connect.preview");
  const shown = check && glass && drawn && <div class={`gl connect-glass${scrolls ? " scrolls" : pages ? " turns" : ""}`} role="img" aria-label={previewName}>
    <Glass board={glass} s={mmScale(glass, px)} px={px} mode="edit" onWheel={wheel}>
      <PanelPreview board={glass} screen={drawn} laid={laid.current} scrolls control={(c) => { control.current = c; }} onTree={(nodes) => {
        const now = JSON.stringify(nodes.map((n) => [n.name, n.x, n.y, n.w, n.h, n.hidden]));
        if (now !== seen.current) { seen.current = now; setTree(nodes); }
      }} pan={pages ? { prev: pageAt > 0, next: pageAt < pages.at.length - 1, turn } : null} />
      {overlay}
    </Glass>
  </div>;

  type Line = ConnectCheck["needs"][number] | ConnectButton;
  const filled = (n: Line) => !!(n.direction === "in" ? mapping?.values[n.key] || n.own_source : mapping?.controls[n.key]);
  // What was open when Home Assistant had filled what it could stands first, and stays there while the person fills it.
  const first = useRef<{ of: string; keys: Set<string> } | null>(null);
  const of = `${check?.text ?? ""}\n${chosen ?? ""}`;
  if (check && !device && mapping && first.current?.of !== of) first.current = { of, keys: new Set([...needs, ...buttons].filter((n) => !filled(n)).map((n) => n.key)) };
  const lines = sorted<Line>([...needs, ...buttons]), was = (n: Line) => (first.current ? first.current.keys.has(n.key) : !filled(n));
  const todo = lines.filter(was), done = lines.filter((n) => !was(n));
  const groupOf = (n: Line) => (n.direction === "in" ? n.group ?? "" : ""), groups = [...new Set(done.map(groupOf))];
  const anyRow = (n: Line) => (n.direction === "in" ? needRow(n) : buttonRow(n));
  /** "2 values and 3 buttons open", of what is open now. */
  const openCount = (): string => {
    const open = todo.filter((n) => !filled(n)), b = open.filter((n) => n.direction === "out").length, v = open.length - b;
    return open.length ? [v && t("connect.open_values", { n: v }), b && t("connect.open_buttons", { n: b })].filter(Boolean).join(", ") : t("connect.all_done");
  };
  // The best suggestion of the same unit or class for each open value: a name alone is no ground, safety ones are the
  // person's, and where two devices fit alike the person says which first.
  const offer = check?.ask_device && !chosen ? [] : needs.filter((n) => !filled(n) && !n.safety && n.open !== "your_choice" && !byHand.current.has(n.key)).flatMap((n) => {
    const c = n.candidates.find((c) => !c.unlike && !c.by_hand && c.state !== "unavailable" && c.state !== "unknown" && c.why.some((w) => w === "unit" || w === "device_class"));
    return c ? [[n.key, c.entity_id] as const] : [];
  });
  const useOffer = !!offer.length && <button type="button" class="btn out" onClick={() => { for (const [k] of offer) guessed.current.add(k); change((m) => ({ ...m, values: { ...m.values, ...Object.fromEntries(offer) } })); }}>{t("connect.use_suggested", { n: offer.length })}</button>;
  // The ordinary buttons at once; one that can do harm is taken by itself, and "Allow and show" stays the only press that allows.
  const offered = buttons.filter((b) => b.suggested && !filled(b)), plain = offered.filter((b) => !b.careful), careful = offered.length - plain.length;
  const takeAll = <>
    {!!plain.length && <button type="button" class="btn out" onClick={() => change((m) => ({ ...m, controls: { ...m.controls, ...Object.fromEntries(plain.map((b) => [b.key, b.suggested!])) } }))}>{t("connect.take_all", { n: plain.length })}</button>}
    {!!careful && <p class="muted" role="note">{t("connect.careful", { n: careful })}</p>}
  </>;
  // A design of several pages: a group a page, the page the preview shows open, the others folded with their count.
  const written = (n: Line) => parts.uses.seq.get(parts.uses.shown.get(n.key)?.[0] ?? parts.uses.used.get(n.key)?.[0] ?? "") ?? 1e6;
  const byWritten = [...todo, ...done].sort((a, b) => written(a) - written(b)), called = pages ? pageNames(parts.uses, check?.document as any, pages) : new Map<number, string>();
  const folds = !pages ? [] : [...pages.at, "all", "popup", "none"].map((id) => ({
    id: id as number | "all" | "popup" | "none",
    name: typeof id === "number" ? [t("connect.page_n", { n: pages.at.indexOf(id) + 1 }), called.get(id)].filter(Boolean).join(": ") : t(`connect.group_${id as "all" | "popup" | "none"}`),
    lines: [...byWritten.filter(was), ...byWritten.filter((n) => !was(n))].filter((n) => pageGroup(parts.uses, n.key, pages) === id),
  })).filter((f) => f.lines.length);
  const shownIn = (id: number | "all" | "popup" | "none"): boolean => folded.get(id) ?? (id === pages?.at[pageAt] || folds.find((f) => f.id === id)!.lines.some((n) => n.key === open));
  const pasteBox = (
    <>
      <label class="fld"><span class="lbl">{t("connect.paste")}</span>
        <textarea class="inp" rows={4} maxLength={MAX_PASTE} value={text} onInput={(e) => paste((e.currentTarget as HTMLTextAreaElement).value)} />
      </label>
      <label class="fld"><span class="lbl">{t("connect.file")}</span>
        <input type="file" accept=".json,.xml,application/json,text/xml,application/xml" onChange={(e) => void readFile(e.currentTarget as HTMLInputElement)} />
      </label>
    </>
  );
  const sampleNames = [...new Set(sampled.map(sampleText))];

  return (
    <Dialog wide title={t("connect.title")} onClose={onClose}
      footer={<>
        {!!allowed.length && <span class="muted" role="status" style={{ marginRight: "auto" }}>{[t("connect.allow_count", { n: allowed.length }), target?.name].filter(Boolean).join(" · ")}</span>}
        <button class="btn text" onClick={onClose}>{t("common.close")}</button>
        <button class="btn" disabled={blocked} aria-busy={busy} onClick={run}>
          {allowed.length ? t("connect.allow") : target ? t("connect.show", { panel: target.name }) : t("connect.show_pick")}
        </button>
      </>}>
      {question}
      <div class="adopt places">
        <div class="adopt-form" ref={form}>
          <p class="muted" style={{ marginTop: 0 }}>{t(globalThis.matchMedia?.("(hover: none)").matches ? "connect.body_touch" : "connect.body")}</p>
          {/* once a design is read, its text folds away: what matters then is what it needs */}
          {pasted && (check ? <details class="connect-paste"><summary>{t("connect.other")}</summary>{pasteBox}</details> : pasteBox)}
          {(pasted || !source?.panel_id || newFile) && (
            <div class="row wrap">
              {(pasted || !source?.panel_id) && <label class="fld grow"><span class="lbl">{t("adopt.panel")}</span>
                <select value={panel} onChange={(e) => setPanel((e.currentTarget as HTMLSelectElement).value)}>
                  {!panel && <option value="">{t("connect.panel_choose")}</option>}
                  {panels.map((p) => <option value={p.panel_id}>{reachable(p) ? p.name : t("adopt.panel.offline", { name: p.name })}</option>)}
                </select>
              </label>}
              {newFile && <label class="fld grow"><span class="lbl">{t("adopt.name")}</span>
                <input value={name} placeholder={suggested} maxLength={80} onInput={(e) => setName((e.currentTarget as HTMLInputElement).value)} /></label>}
            </div>
          )}
          {error && <div class="alert err" role="alert">{t("common.error", { reason: error })}</div>}
          {check && <>
            {(check.devices?.length ?? 0) > 1 && <div class="row wrap" role="group" aria-label={t("connect.which")}>
              <b>{t("connect.which")}</b>
              {check.devices!.map((d) => <button type="button" class={`chip chipbtn${chosen === d.id ? " info" : ""}`} aria-pressed={chosen === d.id} onClick={() => pickDevice(d.id)}>{t("connect.which_fits", { name: d.name, n: d.n })}</button>)}
            </div>}
            {!needs.length && !buttons.length && <p class="muted">{t("adopt.no_ports")}</p>}
            {!!lines.length && pages && <>
              <h3 class="sect"><span role="status">{openCount()}</span></h3>
              {!!done.length && <p class="muted">{t(touched || check.kept ? "connect.filled" : "connect.filled_by_ha", { n: done.length, total: lines.length })}</p>}
              {useOffer}{takeAll}
              {folds.map((f) => {
                const open = shownIn(f.id), left = f.lines.filter((n) => !filled(n)).length;
                return <section class="fold" key={String(f.id)} data-group={String(f.id)}>
                  <button type="button" class={`fold-head${!open && f.lines.some((n) => n.key === lit) ? " lit" : ""}`} aria-expanded={open} onClick={() => setFolded(new Map(folded).set(f.id, !open))}>
                    <b>{f.name}</b><span class="muted">{left ? t("connect.fold_open", { n: left }) : t("connect.fold_done", { n: f.lines.length })}</span><Icon name={open ? "chevron-up" : "chevron-down"} />
                  </button>
                  {open && f.lines.map(anyRow)}
                </section>;
              })}
            </>}
            {!pages && <>
            {!!todo.length && <>
              <h3 class="sect"><span role="status">{openCount()}</span></h3>
              {useOffer}{takeAll}
              {todo.map(anyRow)}
            </>}
            {!!done.length && <>
              <h3 class="sect">{t(touched || check.kept ? "connect.filled" : "connect.filled_by_ha", { n: done.length, total: needs.length + buttons.length })}</h3>
              {groups.length < 2 ? done.map(anyRow) : groups.map((g) => <section key={g}><h4 class="muted">{g || t("connect.group_rest")}</h4>{done.filter((n) => groupOf(n) === g).map(anyRow)}</section>)}
            </>}
            </>}
            {!!check.more_buttons && <p class="muted" role="note">{t("connect.more_buttons", { n: check.more_buttons })}</p>}
            {!!buttons.length && <p class="muted" role="note">{t("connect.only_these")}</p>}
            {!!check.findings.length && (
              <ul class="plain adopt-findings" aria-live="polite">
                {check.findings.map((f) => <li><span class={`chip ${f.level === "error" ? "err" : "warn"}`}>!</span> {f.was ? t(f.now ? "connect.link_changed" : "connect.link_ended", { was: f.was, now: f.now ?? "" }) : f.detail || f.code}</li>)}
              </ul>
            )}
          </>}
          {target?.connect?.follows && <div class="alert" role="note">{t("connect.ends_follow", { panel: target.name })}</div>}
          {note && (note.bad ? <div class="alert warn" role="status">{note.text}</div> : <p class="muted" role="status">{note.text}</p>)}
        </div>
        <section class="adopt-preview" ref={side} aria-label={previewName}>
          <h3 class="sect">{previewName}</h3>
          <p class="muted" role="note">{sampled.length ? sampleNames.length > 4 ? t("connect.sample_many", { n: sampleNames.length }) : t("connect.sample_note", { what: sampleNames.join(", ") }) : t("connect.preview_note")}</p>
          {/* the whole glass in the column, a tall or a round one too; it runs for itself, and nothing it sends goes anywhere */}
          {check && glass && drawn && (pages ? <Pager at={pageAt} count={pages.at.length} names={pages.at.map((id) => called.get(id))} onTurn={turn} small under={under}>{shown}</Pager> : shown)}
          {example && <p class="connect-samples" role="note"><span class="chip warn">{t("connect.example")}</span> {t("connect.example_note")}{" "}
            <button type="button" class="btn text" onClick={() => { goal.current = null; setExample(null); }}>{t("connect.example_off")}</button></p>}
        </section>
      </div>
    </Dialog>
  );
}
