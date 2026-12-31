/* Connect a screen made anywhere to this home's devices (R77, HA-145): what the panel shows now, a screen file, or a
 * pasted one. One row per need with the device that fills it (HA picks only one clear match, never a lock or alarm),
 * the range or unit HA fits, each button listed with the control it runs, a preview with the live values. Nothing runs
 * until "Allow and show", beside the count of buttons it allows: exactly the listed ones; which device fills what stays in
 * Home Assistant. */
import { useEffect, useRef, useState } from "preact/hooks";
import type { Board, ConnectButton, ConnectCheck, ConnectControl, ConnectMapping, ConnectSource, ConnectValue, Panel, StorePort } from "../api/types";
import { useApp } from "../context";
import { thumbScale } from "../editor/Glass";
import { boardById, onGlass } from "../model/boards";
import { reachable } from "../model/panels";
import { GlassShot, useHeld, useShot } from "../setup/draw";
import { CHECK_MS, defaultPanel } from "../store/AdoptSheet";
import { PortRow } from "../store/PortRow";
import { Dialog } from "../ui/Dialog";
import { ButtonPicker, ReadPicker, words, controlLabel } from "./ConnectPickers";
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

  // What the devices in use say now: the preview and each "Now" follow them while the sheet is open.
  const now = Object.values(mapping?.values ?? {}).map((v) => hass?.states[entityOf(v)]).map((s) => s && [s.state, s.attributes]);

  useEffect(() => {
    if (!from || !api.connectCheck) return;
    let gone = false;
    const input = { ...from, ...(panel && !from.panel_id ? { panel_id: panel } : {}), ...(mapping ? { mapping } : {}), propose: !touched };
    const key = JSON.stringify(input);
    const id = setTimeout(() => {
      asked.current = key;
      api.connectCheck!(input).then((c) => {
        if (gone || asked.current !== key) return;
        setError(null);
        setCheck(c);
        // HA's answer is the mapping: its picks, and the unit or scale it fits to a device the person chose.
        if (JSON.stringify(c.mapping) !== JSON.stringify(mapping)) setMapping(c.mapping);
      }).catch((e) => !gone && (setCheck(null), setError(e?.message ?? String(e))));
    }, CHECK_MS);
    return () => { gone = true; clearTimeout(id); };
  }, [JSON.stringify(from), panel, JSON.stringify(mapping), touched, JSON.stringify(now)]);

  /** A new document: what was mapped for the last one is dropped, and Home Assistant proposes again. */
  const paste = (value: string) => { setText(value); setMapping(null); setTouched(false); };
  /** A `.lumi.json` or `.lumi.xml` file goes where pasted text would; one over the size a paste takes says so. */
  const readFile = async (input: HTMLInputElement) => {
    const file = input.files?.[0];
    input.value = "";
    if (!file) return;
    if (file.size > MAX_PASTE) { setError(t("connect.file_big", { name: file.name, kb: Math.ceil(file.size / 1024), limit: MAX_PASTE / 1024 })); return; }
    paste(await file.text());
  };
  const change = (f: (m: ConnectMapping) => ConnectMapping) => { setTouched(true); setMapping((m) => f(m ?? { values: {}, controls: {} })); };
  const pickValue = (key: string, entity: ConnectValue) => change((m) => {
    const values = { ...m.values };
    if (entity) values[key] = entity; else delete values[key];
    return { ...m, values };
  });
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
  const drawn = useShot(null, JSON.stringify([glass?.id, check?.text ?? "", state]), async () => ({ screen: check ? { document: check.document as any, state, page: 0 } : null, crop: "glass" }), !!check, glass && { api, board: glass });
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

  /** A value by what a person sees on the screen: the words beside or inside it, never its bare key ("t"). */
  const needTitle = (n: ConnectCheck["needs"][number]): string => {
    if (n.name_hint) return n.name_hint;
    if (n.degrees && /^t$|temp|target|setpoint/i.test(n.key)) return n.near ? t("connect.temperature_of", { name: n.near }) : t("connect.temperature");
    if (n.near) return n.near;
    if (n.key.length > 2) return words(n.key);
    return t(n.control === "arc" ? "connect.value_dial" : n.control === "slider" ? "connect.value_slider" : "connect.value_screen");
  };
  /** "Living room temperature 22"; a list or a text is named without its made-up content. */
  const sampleText = (n: ConnectCheck["needs"][number]): string =>
    typeof samples[n.key] === "number" ? `${needTitle(n)} ${samples[n.key]}` : needTitle(n);
  const needRow = (n: ConnectCheck["needs"][number]) => {
    const spec = mapping?.values[n.key];
    const fit = fitText(spec);
    const port: StorePort = { ...n, auto: null, direction: "in" };
    const shows = check?.values[n.key];
    const title = needTitle(n);
    return (
      <PortRow key={n.key} port={port} title={title} value={entityOf(spec)} onChange={(eid) => pickValue(n.key, eid)}>
        {spec && <ReadPicker entity={entityOf(spec)} spec={spec} label={title} onChange={(v) => pickValue(n.key, v)} />}
        {spec && (fit || shows !== undefined) && <p class="muted" data-fit={n.key} style={{ margin: 0 }}>
          {[fit && t("connect.fit", { what: fit }), shows !== undefined && shows !== null && t("connect.shows", { what: String(shows) })].filter(Boolean).join(" · ")}</p>}
        {typeof samples[n.key] === "number" && <p class="muted" data-sample={n.key} style={{ margin: 0 }}>{t("connect.sample_here", { what: String(samples[n.key]) })}</p>}
      </PortRow>
    );
  };
  /** A button by what a person sees on the screen: its own words, else what stands beside it, else its name. */
  const buttonTitle = (b: ConnectButton): string => {
    if (b.name_hint) return b.name_hint;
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
    return (
      <div class="port-row" key={b.key} data-button={b.key}>
        <div class="row wrap"><b>{title}</b><code class="muted">{b.key}</code>{pick?.safety && <span class="chip warn">{t("connect.asks")}</span>}</div>
        <ButtonPicker button={b} value={now} label={title} onChange={(c) => pickButton(b.key, c)} />
        {!now && b.suggested && <button type="button" class="btn text port-offer" onClick={() => pickButton(b.key, b.suggested!)}>
          {t("connect.take_offer", { name: `${hass?.states[entityOf(b.suggested)]?.attributes.friendly_name ?? entityOf(b.suggested)} · ${controlLabel(t, b.suggested.slice(entityOf(b.suggested).length + 1))}` })}</button>}
        {fitText(mapping?.controls[b.key]) && <p class="muted" style={{ margin: 0 }}>{t("connect.fit", { what: fitText(mapping?.controls[b.key]) })}</p>}
      </div>
    );
  };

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
      <div class="adopt">
        <div class="adopt-form">
          <p class="muted" style={{ marginTop: 0 }}>{t("connect.body")}</p>
          {pasted && (
            <label class="fld"><span class="lbl">{t("connect.paste")}</span>
              <textarea class="inp" rows={4} maxLength={MAX_PASTE} value={text} onInput={(e) => paste((e.currentTarget as HTMLTextAreaElement).value)} />
            </label>
          )}
          {pasted && (
            <label class="fld"><span class="lbl">{t("connect.file")}</span>
              <input type="file" accept=".json,.xml,application/json,text/xml,application/xml" onChange={(e) => void readFile(e.currentTarget as HTMLInputElement)} />
            </label>
          )}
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
            <h3 class="sect">{t("connect.needs")}</h3>
            {!!check.needs.length && (() => {
              const n = check.needs.filter((p) => !!mapping?.values[p.key]).length;
              const open = check.needs.filter((p) => !mapping?.values[p.key]);
              // HA's first suggestion of the same unit or class for each: a name alone is no ground, safety ones are the person's.
              const offer = open.flatMap((p) => {
                const c = !p.safety && p.candidates.find((c) => c.why.some((w) => w === "unit" || w === "device_class"));
                return c ? [[p.key, c.entity_id] as const] : [];
              });
              return <>
                <p class="muted" role="status">{t(touched || check.kept ? "connect.filled" : "connect.filled_by_ha", { n, total: check.needs.length })}</p>
                {!!open.length && <p class="connect-open">{t("connect.unlinked", { what: open.map(needTitle).join(", ") })}</p>}
                {!!offer.length && <button type="button" class="btn out" onClick={() => change((m) => ({ ...m, values: { ...m.values, ...Object.fromEntries(offer) } }))}>{t("connect.use_suggested", { n: offer.length })}</button>}
              </>;
            })()}
            {check.source === "document" && !!check.needs.length && <p class="muted">{t("connect.legacy")}</p>}
            {!check.needs.length && <p class="muted">{t("adopt.no_ports")}</p>}
            {check.needs.map(needRow)}
            <h3 class="sect">{t("connect.buttons")}</h3>
            {!check.buttons.length ? <p class="muted">{t("connect.no_buttons")}</p> : <>
              {(() => {
                // Fills in the ordinary ones; "Allow and show" stays the only press that allows.
                const left = check.buttons.filter((b) => b.suggested && !controlOf(mapping?.controls[b.key]));
                const plain = left.filter((b) => !b.careful), careful = left.length - plain.length;
                return <>
                  {!!plain.length && <button type="button" class="btn out" onClick={() => change((m) => ({ ...m, controls: { ...m.controls, ...Object.fromEntries(plain.map((b) => [b.key, b.suggested!])) } }))}>{t("connect.take_all", { n: plain.length })}</button>}
                  {!!careful && <p class="muted" role="note">{t("connect.careful", { n: careful })}</p>}
                </>;
              })()}
              {check.buttons.map(buttonRow)}
              <p class="muted" role="note">{t("connect.only_these")}</p>
            </>}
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
          {check && glass && <div class="gl"><GlassShot board={glass} px={thumbScale(glass, Math.min(300, (globalThis.innerWidth || 1024) - 64))} drawn={drawn} label={previewName} /></div>}
          <p class="muted">{t(sampled.length && !Object.keys(check?.values ?? {}).length ? "connect.preview_taps" : "connect.preview_note")}</p>
        </section>
      </div>
    </Dialog>
  );
}
