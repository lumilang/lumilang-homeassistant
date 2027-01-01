/* Editing a screen somebody imported (HA-150): its parts can be removed and renamed, a device added, and its text
 * changed as written. The file stays the screen; only the parts touched change, nothing reaches a panel before Save,
 * and the version a save replaces can be put back. Devices of what is there are changed in the Connect sheet. */
import { useEffect, useRef, useState } from "preact/hooks";
import type { Panel, ScreenAdded, ScreenDraft, ScreenFile, ScreenOp, ScreenPart } from "../api/types";
import { CodeField } from "../codeeditor/CodeField";
import { useApp } from "../context";
import { thumbScale } from "../editor/Glass";
import { boardById, boardOfPanel, boardOfScreen } from "../model/boards";
import { GlassShot, useHeld, useShot } from "../setup/draw";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { AskAi } from "./AskAi";
import { ConnectSheet } from "./ConnectSheet";
import { screenName } from "./PanelRow";
import { usePages } from "./usePages";

/** How long after the last key the typed text is read again. */
export const READ_MS = 600;
const MATCHES = 8;

type Step = { text: string; added: ScreenAdded };

/**
 * The editor of screen files for a page that lists them: which can be edited, and the sheet itself. A store screen is
 * pinned to its version and has its own sheet; a `.yaml` screen is no document.
 */
export function useScreenEditor(panels: Panel[], onSaved?: () => void) {
  const { api, boards } = useApp();
  const [files, setFiles] = useState<ScreenFile[]>([]);
  const [editing, setEditing] = useState<string | null>(null);
  const [connecting, setConnecting] = useState<string | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const shown = panels.map((p) => p.file).join();
  useEffect(() => { if (api.editScreen) api.listScreens?.().then(setFiles).catch(() => {}); }, [api, shown]);
  const canEdit = (file: string | null | undefined, list: ScreenFile[] = files): boolean =>
    !!api.editScreen && !!file && /\.lumi\.(json|xml)$/.test(file) && list.some((f) => f.file === file && f.origin !== "store");
  // Only a kept screen: a new version replaces it when it is kept, which one written by hand never allows.
  const canAsk = (file: string | null | undefined, list: ScreenFile[] = files): boolean =>
    !!api.linkStatus && canEdit(file, list) && list.some((f) => f.file === file && f.origin === "assistant");
  const on = panels.find((p) => p.file === connecting);
  const sheet = (
    <>
      {editing && <ScreenEdit file={editing} drawnFor={files.find((f) => f.file === editing)?.board} panels={panels} onClose={() => setEditing(null)} onSaved={onSaved} onAsk={canAsk(editing) ? () => { setAsking(editing); setEditing(null); } : undefined}
        onConnect={api.connectCheck ? () => { setConnecting(editing); setEditing(null); } : undefined} />}
      {asking && <AskAi file={asking} panels={panels} onClose={() => setAsking(null)} />}
      {connecting && <ConnectSheet board={boardOfScreen(boards, panels, files.find((f) => f.file === connecting))} source={{ file: connecting, ...(on ? { panel_id: on.panel_id } : {}) }} panels={panels} onClose={() => setConnecting(null)} onDone={onSaved} />}
    </>
  );
  return { canEdit, edit: setEditing, canAsk, ask: setAsking, sheet };
}

export function ScreenEdit({ file, drawnFor, panels, onClose, onSaved, onConnect, onAsk }: {
  file: string; drawnFor?: string | null; panels: Panel[]; onClose: () => void; onSaved?: () => void; onConnect?: () => void; onAsk?: () => void;
}) {
  const { t, api, hass, boards, toast, confirm } = useApp();
  const [opened, setOpened] = useState<ScreenDraft | null>(null);
  const [draft, setDraft] = useState<ScreenDraft | null>(null);
  const [steps, setSteps] = useState<Step[]>([]);
  const [tab, setTab] = useState<"parts" | "code">("parts");
  const [typed, setTyped] = useState<string | null>(null); // the code as typed, until Home Assistant has read it
  const [search, setSearch] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const reading = useRef(0);
  const name = screenName(file);

  const reason = (e: any): string => (e?.code === "changed" ? t("screen.changed") : e?.message ?? String(e));
  const take = (d: ScreenDraft) => { setOpened(d); setDraft(d); setSteps([]); setTyped(null); };
  useEffect(() => { api.editScreen!({ file }).then(take).catch((e) => setError(reason(e))); }, [file]);

  const dirty = !!opened && !!draft && (typed ?? draft.text) !== opened.text;
  const ask = async (input: { text: string; added: ScreenAdded; op?: ScreenOp }) => {
    const mine = ++reading.current;
    setError(null);
    const d = await api.editScreen!({ file, ...input });
    if (mine !== reading.current) return null;
    setDraft(d);
    return d;
  };
  const change = async (op: ScreenOp) => {
    if (!draft || busy || unread) return; // the parts follow the typed code first
    setBusy(true);
    try {
      const before = { text: draft.text, added: draft.added };
      const d = await ask({ ...before, op });
      if (!d) return;
      setTyped(null); // what was typed is read and part of `before`
      if (d.text !== before.text) setSteps((s) => [...s, before]);
    } catch (e: any) { setError(reason(e)); } finally { setBusy(false); }
  };
  // Typed code is read a moment after the last key; one undo step per pause.
  useEffect(() => {
    if (typed === null || !draft || typed === draft.text) return;
    const id = setTimeout(() => {
      const before = { text: draft.text, added: draft.added };
      ask({ text: typed, added: draft.added }).then((d) => d && setSteps((s) => [...s, before])).catch((e) => setError(reason(e)));
    }, READ_MS);
    return () => clearTimeout(id);
  }, [typed]);
  const undo = async () => {
    const last = steps[steps.length - 1];
    if (!last || busy) return;
    setBusy(true);
    try {
      if (await ask(last)) { setSteps((s) => s.slice(0, -1)); setTyped(null); }
    } catch (e: any) { setError(reason(e)); } finally { setBusy(false); }
  };

  const buttons = Object.keys(draft?.added.controls ?? {}).length;
  const unread = typed !== null && draft !== null && typed !== draft.text;
  const save = async () => {
    if (!draft || !opened) return;
    setBusy(true);
    setError(null);
    try {
      const saved = await api.saveScreen!({ file, text: draft.text, base: opened.base!, added: draft.added });
      take(saved);
      toast(saved.idle ? t("screen.saved_idle", { name, n: saved.idle }) : t("screen.saved", { name }));
      onSaved?.();
    } catch (e: any) { setError(reason(e)); } finally { setBusy(false); }
  };
  const restore = async (version: string) => {
    setBusy(true);
    setError(null);
    try {
      take(await api.restoreScreen!(file, version));
      toast(t("screen.restored", { name }));
      onSaved?.();
    } catch (e: any) { setError(reason(e)); } finally { setBusy(false); }
  };
  const leaving = async (then: () => void) => {
    if (dirty && !(await confirm({ title: t("screen.discard_title"), body: t("screen.discard_body"), ok: t("screen.discard"), cancel: t("common.cancel"), danger: true }))) return;
    then();
  };

  // No panel shows it and nothing says its size: the person picks the panel it is for, and it is drawn on that one's glass.
  const [picked, setPicked] = useState("");
  const own = boardOfScreen(boards, panels, { file, board: drawnFor });
  const others = panels.filter((p) => p.display?.w && p.display.h);
  const glass = own ?? (picked ? boardById(boards, picked) : undefined);
  useHeld(glass);
  const shown = draft?.document ? draft : null;
  const pages = usePages(shown?.document, shown?.state as any);
  const drawn = useShot(null, JSON.stringify([glass?.id, shown?.text ?? "", pages.state ?? {}]), async () => ({ screen: shown ? { document: shown.document as any, state: pages.state as any, page: 0 } : null, crop: "glass" }), !!shown, glass && { api, board: glass });
  const undrawn = !drawn.shot && (shown ? drawn.fresh : !!draft);

  const friendly = (id: string): string => (hass.states[id]?.attributes?.friendly_name as string | undefined) ?? id;
  const title = (p: ScreenPart): string => (p.clock ? t("screen.clock") : p.text || (p.devices.length ? p.devices.map(friendly).join(", ") : p.type));
  const wanted = search.trim().toLowerCase();
  const found = !wanted ? [] : Object.keys(hass.states)
    .filter((id) => `${friendly(id)} ${id}`.toLowerCase().includes(wanted))
    .sort((a, b) => friendly(a).localeCompare(friendly(b)));

  return (
    <Dialog wide title={t("screen.edit_title", { name })} onClose={() => void leaving(onClose)} footer={<>
      <button class="btn text" style={{ marginRight: "auto" }} disabled={!steps.length || busy} onClick={undo}>{t("editor.undo")}</button>
      <button class="btn text" onClick={() => void leaving(onClose)}>{t("common.close")}</button>
      <button class="btn" disabled={!dirty || busy || unread || !!draft?.problem} aria-busy={busy} onClick={save}>
        {buttons ? t("screen.save_allow", { n: buttons }) : t("screen.save")}
      </button>
    </>}>
      {error && <div class="alert err" role="alert">{t("common.error", { reason: error })}</div>}
      {!draft && !error && <p class="muted" aria-busy="true">{t("common.loading")}</p>}
      {draft && (
        <div class="adopt">
          <div class="adopt-form">
            {onAsk && <div class="row wrap" style={{ marginBottom: 12 }}>
              <span class="grow" style={{ flexBasis: 220 }}>{t("screen.by_hand")}</span>
              <button class="btn out" onClick={() => void leaving(onAsk)}><Icon name="robot-outline" />{t("ask_ai.open")}</button>
            </div>}
            <div class="seg" role="tablist">
              {(["parts", "code"] as const).map((x) => (
                <button role="tab" aria-selected={tab === x} aria-pressed={tab === x} onClick={() => setTab(x)}>{t(`screen.${x}`)}</button>
              ))}
            </div>
            {!!opened?.idle && !dirty && <div class="alert warn" role="status" data-idle style={{ flexWrap: "wrap", margin: "10px 0" }}><Icon name="alert-circle-outline" />
              <span class="grow" style={{ flexBasis: 200 }}><b>{t("connect.idle", { n: opened.idle })}</b><br />{t("screen.idle_how")}</span>
              {onConnect && <button class="btn" onClick={onConnect}>{t("connect.allow_open")}</button>}</div>}
            {draft.problem && <div class="alert err" role="alert">{t("screen.problem", { reason: draft.problem })}</div>}
            {tab === "parts" ? <>
              <ul class="plain" data-parts>
                {draft.parts.filter((p) => p.removable || p.text !== null).map((p) => (
                  <li key={`${p.path} ${p.text}`} class="row" data-part={p.path} style={{ gap: 8, marginBottom: 10, paddingLeft: Math.max(0, p.depth - 1) * 16 }}>
                    <span class="grow">
                      {p.text !== null
                        ? <input class="inp" aria-label={t("screen.text_of", { name: title(p) })} value={p.text} disabled={busy}
                            onChange={(e) => void change({ op: "text", path: p.path, text: (e.currentTarget as HTMLInputElement).value })} />
                        : <span>{title(p)}</span>}
                      <small class="fine" style={{ display: "block" }}>{[p.clock ? t("screen.clock") : p.type, ...p.devices.map(friendly)].join(" · ")}</small>
                    </span>
                    {p.removable && <button class="icb" aria-label={t("screen.remove", { name: title(p) })} title={t("screen.remove", { name: title(p) })} disabled={busy}
                      onClick={() => void change({ op: "remove", path: p.path })}><Icon name="delete-outline" /></button>}
                  </li>
                ))}
              </ul>
              <h3 class="sect">{t("screen.add")}</h3>
              {draft.can_add === false ? <p class="muted">{t("screen.cannot_add")}</p> : <>
                <label class="fld"><span class="lbl">{t("screen.add_search")}</span>
                  <input class="inp" type="search" value={search} onInput={(e) => setSearch((e.currentTarget as HTMLInputElement).value)} />
                </label>
                <div class="findings" data-devices>
                  {found.slice(0, MATCHES).map((id) => (
                    <button class="finding" disabled={busy} onClick={() => void change({ op: "add", entity_id: id })}>
                      <Icon name="plus" /><span><span>{friendly(id)}</span><small class="fine" style={{ display: "block" }}>{id}</small></span>
                    </button>
                  ))}
                </div>
                {found.length > MATCHES && <p class="fine">{t("screen.more", { n: found.length - MATCHES })}</p>}
              </>}
              {onConnect && <>
                <button class="btn out" disabled={dirty} onClick={onConnect}><Icon name="link-variant" />{t("screen.devices")}</button>
                {dirty && <p class="fine">{t("screen.save_first")}</p>}
              </>}
              {!!opened?.versions?.length && <>
                <h3 class="sect">{t("screen.versions")}</h3>
                <ul class="plain" data-versions>
                  {opened.versions.map((v) => (
                    <li class="row" style={{ gap: 8 }}>
                      <span class="grow">{new Date(v.at).toLocaleString(hass.locale?.language ?? hass.language)}</span>
                      <button class="btn text" disabled={busy || dirty} onClick={() => void restore(v.id)}>{t("screen.restore")}</button>
                    </li>
                  ))}
                </ul>
              </>}
            </> : file.endsWith(".json")
              ? <CodeField key={`json ${opened?.base}`} kind="document" label={t("screen.code")} value={typed ?? draft.text}
                  state={() => ({ ...Object.fromEntries(Object.entries(hass.states).map(([k, s]) => [k, s.state])), ...draft.state })}
                  onInput={setTyped} onBlur={() => {}} />
              : <textarea class="inp code" spellcheck={false} rows={22} aria-label={t("screen.code")} value={typed ?? draft.text} onInput={(e) => setTyped((e.currentTarget as HTMLTextAreaElement).value)} />}
          </div>
          <section class="adopt-preview" aria-label={t("adopt.preview")}>
            <h3 class="sect">{t("adopt.preview")}</h3>
            {!own && <label class="fld"><span class="lbl">{t("screen.pick_size")}</span>
              <select class="inp" value={picked} onChange={(e) => setPicked((e.currentTarget as HTMLSelectElement).value)}>
                <option value="" disabled>{t("screen.pick_size_none")}</option>
                {(others.length ? others.map((p) => ({ id: boardOfPanel(p, boards), name: p.name })) : boards).map((b) => <option value={b.id}>{b.name}</option>)}
              </select>
            </label>}
            {glass && <div class="gl">{pages.keys(<GlassShot board={glass} px={thumbScale(glass, 300 - pages.beside)} drawn={drawn} label={t("adopt.preview")} />)}</div>}
            {glass && undrawn && <p class="muted" role="status">{t("screen.no_preview")}</p>}
          </section>
        </div>
      )}
    </Dialog>
  );
}
