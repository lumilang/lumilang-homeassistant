/* Connect a screen made anywhere to this home's devices (R77, HA-145): what the panel shows now, a screen file, or a
 * pasted one. One row per need with the device that fills it (HA picks only one clear match, never a lock or alarm),
 * the range or unit HA fits, each button listed with the control it runs, a preview with the live values. Nothing runs
 * until "Allow and show", beside the count of buttons it allows: exactly the listed ones; which device fills what stays in
 * Home Assistant. */
import type { ComponentChildren } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { Board, ConnectButton, ConnectCheck, ConnectControl, ConnectMapping, ConnectSource, ConnectValue, Panel } from "../api/types";
import { useApp } from "../context";
import { thumbScale } from "../editor/Glass";
import { boardById, onGlass } from "../model/boards";
import { reachable } from "../model/panels";
import { GlassShot, useHeld, useShot } from "../setup/draw";
import { CHECK_MS, defaultPanel } from "../store/AdoptSheet";
import { Dialog } from "../ui/Dialog";
import { inOrder, placesOf, tagged } from "./connectPlaces";
import { PartsOverlay } from "./ConnectParts";
import { Pick, ReadPicker, ShareOf, buttonChoices, controlLabel, valueChoices, words } from "./ConnectPickers";
import { Icon } from "../ui/Icon";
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
  const form = useRef<HTMLDivElement>(null);

  // What the devices in use say now: the preview and each "Now" follow them while the sheet is open.
  const now = Object.values(mapping?.values ?? {}).map((v) => hass?.states[entityOf(v)]).map((s) => s && [s.state, s.attributes]);

  useEffect(() => {
    if (!from || !api.connectCheck) return;
    let gone = false;
    const input = { ...from, ...(panel && !from.panel_id ? { panel_id: panel } : {}), ...(mapping ? { mapping } : {}), propose: !touched, ...(device ? { device } : {}) };
    const key = JSON.stringify(input);
    const id = setTimeout(() => {
      asked.current = key;
      api.connectCheck!(input).then((c) => {
        if (gone || asked.current !== key) return;
        setError(null);
        setCheck(c);
        if (device) setDevice(null);
        // HA's answer is the mapping: its picks, and the unit or scale it fits to a device the person chose.
        if (JSON.stringify(c.mapping) !== JSON.stringify(mapping)) setMapping(c.mapping);
      }).catch((e) => !gone && (setCheck(null), setError(e?.message ?? String(e))));
    }, CHECK_MS);
    return () => { gone = true; clearTimeout(id); };
  }, [JSON.stringify(from), panel, JSON.stringify(mapping), touched, device, JSON.stringify(now)]);

  /** A new document: what was mapped for the last one is dropped, and Home Assistant proposes again. */
  const paste = (value: string) => { setText(value); setMapping(null); setTouched(false); setOpen(null); setChosen(null); byHand.current.clear(); };
  /** A `.lumi.json` or `.lumi.xml` file goes where pasted text would; one over the size a paste takes says so. */
  const readFile = async (input: HTMLInputElement) => {
    const file = input.files?.[0];
    input.value = "";
    if (!file) return;
    if (file.size > MAX_PASTE) { setError(t("connect.file_big", { name: file.name, kb: Math.ceil(file.size / 1024), limit: MAX_PASTE / 1024 })); return; }
    paste(await file.text());
  };
  const change = (f: (m: ConnectMapping) => ConnectMapping) => { setTouched(true); setMapping((m) => f(m ?? { values: {}, controls: {} })); };
  const pickValue = (key: string, entity: ConnectValue) => (byHand.current.add(key), change((m) => {
    const values = { ...m.values };
    if (entity) values[key] = entity; else delete values[key];
    return { ...m, values };
  }));
  /** Every value from one device: what the person picked by hand stays. */
  const pickDevice = (id: string) => {
    change((m) => ({ ...m, values: Object.fromEntries(Object.entries(m.values).filter(([k]) => byHand.current.has(k))) }));
    setDevice(id); setChosen(id);
  };
  const pickButton = (key: string, control: string) => change((m) => {
    const controls = { ...m.controls };
    if (control) controls[key] = control; else delete controls[key];
    return { ...m, controls };
  });

  const allowed = Object.keys(mapping?.controls ?? {});
  const docId = typeof (check?.document as any)?.id === "string" ? (check!.document as any).id as string : "";
  const newFile = pasted || (!source?.file && !panels.find((p) => p.panel_id === source?.panel_id)?.file);
  const errors = (check?.findings ?? []).filter((f) => f.level === "error");
  const target = panels.find((p) => p.panel_id === panel);
  // The chosen panel's own glass, as it announced it: a panel whose board the catalogue lacks is never drawn as another.
  const known = target || !source?.file ? boardById(boards, target?.board) : board;
  const glass = known && target?.display?.w ? onGlass(known, target.display) : known;
  useHeld(glass);
  // What nothing fills shows a made-up value here, said as one; a panel is never sent it (HA-166).
  const samples = Object.fromEntries(Object.entries(check?.samples ?? {}).filter(([k]) => !(k in (check?.state ?? {})) && !(k in (check?.values ?? {}))));
  const sampled = check?.needs.filter((n) => n.key in samples) ?? [];
  const state = { ...samples, ...(check?.state ?? {}), ...(check?.values ?? {}) };
  const parts = useMemo(() => tagged((check?.document ?? null) as any), [check?.text]);
  const drawn = useShot(null, JSON.stringify([glass?.id, check?.text ?? "", state]), async () => ({ screen: check ? { document: parts.document as any, state, page: 0 } : null, crop: "measured" }), !!check, glass && { api, board: glass });
  const blocked = !check || !panel || errors.length > 0 || busy || !api.connectScreen;

  const { ask, question } = useAskPictures();
  const run = async () => {
    if (!from || !mapping) return;
    setBusy(true);
    setNote(null);
    try {
      const r = await ask((pictures) => api.connectScreen!({ ...from, panel_id: panel, name: name.trim() || docId || "screen", mapping, allow: allowed, pictures }));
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

  const shot = drawn.shot, needs = check?.needs ?? [], buttons = check?.buttons ?? [];
  const places = useMemo(() => placesOf(parts.uses, shot?.tree ?? [], [...needs, ...buttons].map((n) => n.key), shot?.w ?? 0, shot?.h ?? 0, shot?.density), [parts, shot, needs, buttons]);
  const sorted = <N extends { key: string }>(list: N[]): N[] => (shot?.tree ? inOrder(list.map((n) => n.key), places, shot.h).map((k) => list.find((n) => n.key === k)!) : list);
  /** Opens a row and brings it into view; from the preview the row is what a press meets. */
  const openRow = (key: string | null) => {
    setOpen(key);
    if (key) requestAnimationFrame(() => form.current?.querySelector(`[data-row="${CSS.escape(key)}"]`)?.scrollIntoView({ block: "nearest" }));
  };

  /** A value by what a person sees on the screen: the words beside or inside it, never its bare key ("t"). */
  const needTitle = (n: ConnectCheck["needs"][number]): string => {
    if (n.name_hint) return n.name_hint;
    if (n.degrees && /^t$|temp|target|setpoint/i.test(n.key)) return n.near ? t("connect.temperature_of", { name: n.near }) : t("connect.temperature");
    const near = places.get(n.key)?.name ?? n.near;
    if (near) return near;
    if (n.key.length > 2) return words(n.key);
    return t(n.control === "arc" ? "connect.value_dial" : n.control === "slider" ? "connect.value_slider" : "connect.value_screen");
  };
  /** "Living room temperature 22"; a list or a text is named without its made-up content. */
  const sampleText = (n: ConnectCheck["needs"][number]): string =>
    typeof samples[n.key] === "number" ? `${needTitle(n)} ${samples[n.key]}` : needTitle(n);
  /** One row: what it is on the screen, the device behind it and what it says now; open, everything about it. */
  const row = (key: string, title: string, from: string, value: string, body: () => ComponentChildren) => (
    <div class={`crow${(hover ?? open) === key ? " lit" : ""}`} key={key} data-row={key} onMouseEnter={() => setHover(key)} onMouseLeave={() => setHover(null)}>
      <button type="button" class="crow-head" aria-expanded={open === key} onClick={() => openRow(open === key ? null : key)} onFocus={() => setHover(key)} onBlur={() => setHover(null)}>
        <b>{title}</b>
        <span class={`from${from ? "" : " none"}`}>{from || t("connect.not_yet")}</span>
        <span class="val">{value}</span>
        <Icon name={open === key ? "chevron-up" : "chevron-down"} />
      </button>
      {open === key && body()}
    </div>
  );
  /** Why a part is not on the preview now, and what shows it. */
  const hiddenNote = (key: string) => {
    const p = places.get(key);
    return p?.hidden && <p class="muted">{p.after ? t("connect.shown_after", { name: p.after }) : t("connect.hidden_now")}</p>;
  };
  const nameOf = (entity: string) => hass?.states[entity]?.attributes?.friendly_name ?? entity;
  const needRow = (n: ConnectCheck["needs"][number]) => {
    const spec = mapping?.values[n.key];
    const fit = fitText(spec);
    const shows = check?.values[n.key];
    const title = needTitle(n), entity = entityOf(spec), have = hass?.states[entity]?.attributes?.unit_of_measurement;
    const value = shows === undefined || shows === null ? "" : `${String(shows).slice(0, 24)}${n.unit ? ` ${n.unit}` : ""}`;
    const share = have === "%" && n.unit && n.unit !== "%" && typeof spec === "object" && spec.scale?.length === 4;
    return row(n.key, title, entity && nameOf(entity), value, () => (
      <div class="crow-body" data-port={n.key}>
        {n.description && <p class="muted">{n.description}</p>}
        {hiddenNote(n.key)}
        {n.safety && <p class="muted" role="note">{t("adopt.safety_manual")}</p>}
        {share ? <ShareOf now={`${hass?.states[entity]?.state} %`} unit={n.unit!} spec={spec} shows={shows} onChange={(v) => pickValue(n.key, v)} />
          : fit && <p class="muted" data-fit={n.key}>{[t("connect.fit", { what: fit }), shows !== undefined && shows !== null && t("connect.shows", { what: String(shows) })].filter(Boolean).join(" · ")}</p>}
        <Pick choices={valueChoices(hass, n)} value={entity} label={title} onChange={(eid) => pickValue(n.key, eid)} />
        {spec && <ReadPicker entity={entity} spec={spec} label={title} onChange={(v) => pickValue(n.key, v)} />}
        {typeof samples[n.key] === "number" && <p class="muted" data-sample={n.key}>{t("connect.sample_here", { what: String(samples[n.key]) })}</p>}
        <p class="crow-key">{t("connect.key", { key: n.key })}</p>
      </div>
    ));
  };
  /** A button by what a person sees on the screen: its own words, else what stands beside it, else its name. */
  const buttonTitle = (b: ConnectButton): string => {
    if (b.name_hint) return b.name_hint;
    const on = places.get(b.key)?.name;
    if (on) return t(b.type === "slider" || b.type === "arc" ? "connect.slider_named" : "connect.button_named", { name: on });
    const kind = b.type === "slider" || b.type === "arc" ? "connect.slider_named" : "connect.button_named";
    const own = b.text || (kind === "connect.slider_named" ? b.near : "");
    if (!own) return b.near ? `${b.near}: ${words(b.key)}` : words(b.key);
    const named = t(kind, { name: own });
    return b.near && b.near !== own ? `${named} · ${b.near}` : named;
  };
  const buttonRow = (b: ConnectButton) => {
    const now = controlOf(mapping?.controls[b.key]);
    const pick = b.candidates.find((c) => now.startsWith(`${c.entity_id}.`));
    const title = buttonTitle(b);
    const entity = entityOf(mapping?.controls[b.key]);
    return row(b.key, title, now && `${nameOf(entity)} · ${controlLabel(t, now.slice(entity.length + 1))}`, "", () => (
      <div class="crow-body" data-button={b.key}>
        {hiddenNote(b.key)}
        {pick?.safety && <div class="row wrap"><span class="chip warn">{t("connect.asks")}</span></div>}
        <Pick choices={buttonChoices(t, hass, b)} value={now} label={title} onChange={(c) => pickButton(b.key, c)} />
        {fitText(mapping?.controls[b.key]) && <p class="muted">{t("connect.fit", { what: fitText(mapping?.controls[b.key]) })}</p>}
        <p class="crow-key">{t("connect.key", { key: b.key })}</p>
      </div>
    ));
  };
  const overlay = shot?.tree && (
    <PartsOverlay w={shot.w} h={shot.h} lit={hover ?? open} onLit={setHover} onPick={openRow}
      parts={[...needs.map((n) => ({ key: n.key, title: needTitle(n), open: !mapping?.values[n.key], place: places.get(n.key)! })), ...buttons.map((b) => ({ key: b.key, title: buttonTitle(b), open: !mapping?.controls[b.key], place: places.get(b.key)! }))].filter((p) => p.place)} />
  );

  type Line = ConnectCheck["needs"][number] | ConnectButton;
  const filled = (n: Line) => !!(n.direction === "in" ? mapping?.values[n.key] : mapping?.controls[n.key]);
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
  const offer = check?.ask_device && !chosen ? [] : needs.filter((n) => !filled(n) && !n.safety).flatMap((n) => {
    const c = n.candidates.find((c) => c.state !== "unavailable" && c.state !== "unknown" && c.why.some((w) => w === "unit" || w === "device_class"));
    return c ? [[n.key, c.entity_id] as const] : [];
  });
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
  const previewName = t(sampled.length ? "connect.preview_samples" : "adopt.preview");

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
          <p class="muted" style={{ marginTop: 0 }}>{t("connect.body")}</p>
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
                <input value={name} placeholder={docId || "screen"} maxLength={80} onInput={(e) => setName((e.currentTarget as HTMLInputElement).value)} /></label>}
            </div>
          )}
          {error && <div class="alert err" role="alert">{t("common.error", { reason: error })}</div>}
          {check && <>
            {(check.devices?.length ?? 0) > 1 && <div class="row wrap" role="group" aria-label={t("connect.which")}>
              <b>{t("connect.which")}</b>
              {check.devices!.map((d) => <button type="button" class={`chip chipbtn${chosen === d.id ? " info" : ""}`} aria-pressed={chosen === d.id} onClick={() => pickDevice(d.id)}>{t("connect.which_fits", { name: d.name, n: d.n })}</button>)}
            </div>}
            {!needs.length && !buttons.length && <p class="muted">{t("adopt.no_ports")}</p>}
            {!!todo.length && <>
              <h3 class="sect" role="status">{openCount()}</h3>
              {!!offer.length && <button type="button" class="btn out" onClick={() => change((m) => ({ ...m, values: { ...m.values, ...Object.fromEntries(offer) } }))}>{t("connect.use_suggested", { n: offer.length })}</button>}
              {todo.map(anyRow)}
            </>}
            {!!done.length && <>
              <h3 class="sect">{t(touched || check.kept ? "connect.filled" : "connect.filled_by_ha", { n: done.length, total: needs.length + buttons.length })}</h3>
              {groups.length < 2 ? done.map(anyRow) : groups.map((g) => <section key={g}><h4 class="muted">{g || t("connect.group_rest")}</h4>{done.filter((n) => groupOf(n) === g).map(anyRow)}</section>)}
            </>}
            {!!buttons.length && <p class="muted" role="note">{t("connect.only_these")}</p>}
            {!!check.findings.length && (
              <ul class="plain adopt-findings" aria-live="polite">
                {check.findings.map((f) => <li><span class={`chip ${f.level === "error" ? "err" : "warn"}`}>!</span> {f.detail || f.code}</li>)}
              </ul>
            )}
          </>}
          {note && (note.bad ? <div class="alert warn" role="status">{note.text}</div> : <p class="muted" role="status">{note.text}</p>)}
        </div>
        <section class="adopt-preview" aria-label={previewName}>
          <h3 class="sect">{previewName}</h3>
          {!!sampled.length && <p class="connect-samples" role="note">
            <span class="chip warn">{t("connect.sample_chip")}</span> {t("connect.sample_note", { what: sampleNames.slice(0, 4).join(", ") + (sampleNames.length > 4 ? ", …" : "") })}</p>}
          {/* the whole glass in the column, a tall or a round one too */}
          {check && glass && <div class="gl"><GlassShot board={glass} px={thumbScale(glass, Math.min(420, (globalThis.innerWidth || 1024) - 64))} drawn={drawn} label={previewName}>{overlay}</GlassShot></div>}
          <p class="muted">{t(sampled.length && !Object.keys(check?.values ?? {}).length ? "connect.preview_taps" : "connect.preview_note")}</p>
        </section>
      </div>
    </Dialog>
  );
}
