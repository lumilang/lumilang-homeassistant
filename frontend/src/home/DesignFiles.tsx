/** A display to and from a file, and another display's layout copied in (lumilang-ha issue 247). */
import { useState } from "preact/hooks";
import type { Api, Design } from "../api/types";
import { useApp } from "../context";
import type { T } from "../i18n";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { useAskPictures } from "../ui/AskPictures";

/** The most a screen file may be (designs.py MAX_YAML): said before it is sent, not after. */
export const MAX_FILE = 256 * 1024;

/** A file name for a design: its name, kept readable, never empty. */
export function fileName(name: string, id: string): string {
  const stem = name.trim().replace(/[\\/:*?"<>|\u0000-\u001f]+/g, "_").replace(/\s+/g, " ").slice(0, 60).trim();
  return `${stem || id}.yaml`;
}

/** The name a file's display starts with: its file name without the extension. */
export function nameOfFile(file: string): string {
  return file.replace(/\.(ya?ml|json)$/i, "").trim().slice(0, 60) || file;
}

/** Download the design as its screen file's YAML; the toast says the file's name, or why it failed. */
export async function exportDesign(api: Api, d: Design, t: T, toast: (m: string) => void): Promise<void> {
  try {
    const text = await api.exportDesign!(d.id);
    const file = fileName(d.name, d.id);
    const url = URL.createObjectURL(new Blob([text], { type: "application/yaml" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = file;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast(t("design.exported", { name: d.name, file }));
  } catch (e: any) {
    toast(t("common.error", { reason: e?.message ?? String(e) }));
  }
}

/** Pick a screen file, name the display it becomes, import; the reason stays in the dialog when it is refused. */
/** Whether a file holds a LumiLang screen (`.lumi.json`, `.lumi.xml`, or one by another name), not a display's YAML. */
export function isScreen(name: string, text: string): boolean {
  if (/\.lumi\.(json|xml)$/i.test(name) || text.trimStart().startsWith("<")) return true;
  try {
    const d = JSON.parse(text);
    return !!d && typeof d === "object" && ("lumilang" in d || "root" in d);
  } catch { return false; }
}

export function ImportDialog({ onClose, onDone, onScreen }: { onClose: () => void; onDone: (d: Design) => void; onScreen?: (text: string) => void }) {
  const { api, t } = useApp();
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const pick = (f: File | null) => {
    setErr(null);
    setFile(f);
    if (f) setName(nameOfFile(f.name));
    if (f && f.size > MAX_FILE) setErr(t("design.import_big", { file: f.name }));
  };
  const { ask, question } = useAskPictures();
  const run = async () => {
    if (!file) return;
    setBusy(true);
    setErr(null);
    try {
      const text = await file.text();
      // A screen made elsewhere is no display file: it goes on to Connect a screen, the one way in for it.
      if (onScreen && isScreen(file.name, text)) { onScreen(text); return; }
      const made = await ask((pictures, controls) => api.importDesign!(name.trim() || nameOfFile(file.name), text, pictures, controls));
      if (made) onDone(made);
    } catch (e: any) {
      setErr(t("design.import_failed", { file: file.name, reason: e?.message ?? String(e) }));
    } finally {
      setBusy(false);
    }
  };
  const blocked = !file || busy || (!!file && file.size > MAX_FILE);
  return (
    <Dialog title={t("design.import_title")} onClose={onClose} footer={<>
      <button class="btn text" onClick={onClose}>{t("common.cancel")}</button>
      <button class="btn" disabled={blocked} aria-busy={busy} onClick={run}><Icon name="upload" />{t("design.import_do")}</button>
    </>}>
      <p style={{ marginTop: 0 }}>{t("design.import_body")}</p>
      {question}
      <div class="fld">
        <label for="df-imp-file">{t("design.import_file")}</label>
        <input id="df-imp-file" type="file" accept=".yaml,.yml,.json,.xml,application/yaml,text/yaml,application/json,text/xml"
          onChange={(e) => pick((e.target as HTMLInputElement).files?.[0] ?? null)} />
      </div>
      {file && !/\.lumi\.(json|xml)$/i.test(file.name) && (
        <div class="fld">
          <label for="df-imp-name">{t("design.import_name")}</label>
          <input id="df-imp-name" value={name} maxLength={60} onInput={(e) => setName((e.target as HTMLInputElement).value)} />
        </div>
      )}
      {err && <div class="alert err" role="alert" style={{ marginTop: 12 }}><Icon name="alert-circle-outline" /><span class="grow">{err}</span></div>}
    </Dialog>
  );
}

/** Pick another display and take its pages and tiles; the toast offers to undo it (the version it replaced). */
export function CopyLayoutDialog({ design, designs, onClose }: { design: Design; designs: Design[]; onClose: () => void }) {
  const { api, t, toast } = useApp();
  const others = designs.filter((d) => d.id !== design.id);
  const [from, setFrom] = useState(others[0]?.id ?? "");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    const source = others.find((d) => d.id === from);
    if (!source) return;
    setBusy(true);
    setErr(null);
    try {
      const r = await api.copyLayout!(design.id, source.id, design.rev);
      onClose();
      const before = design.rev;
      toast(t("design.copied", { name: r.design.name, other: source.name }), api.restoreVersion ? {
        label: t("editor.undo"),
        run: () => void api.restoreVersion!(design.id, before, r.design.rev).catch((e: any) => toast(t("common.error", { reason: e?.message ?? String(e) }))),
      } : undefined);
    } catch (e: any) {
      setErr(e?.message ?? String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog title={t("design.copy_title", { name: design.name })} onClose={onClose} footer={<>
      <button class="btn text" onClick={onClose}>{t("common.cancel")}</button>
      <button class="btn" disabled={!from || busy} aria-busy={busy} onClick={run}>{t("design.copy_do")}</button>
    </>}>
      {others.length === 0 ? <p style={{ margin: 0 }}>{t("design.copy_none")}</p> : (
        <>
          <p style={{ marginTop: 0 }}>{t("design.copy_body")}</p>
          <div class="fld">
            <label for="df-copy-from">{t("design.copy_from")}</label>
            <select id="df-copy-from" value={from} onChange={(e) => setFrom((e.target as HTMLSelectElement).value)}>
              {others.map((d) => <option value={d.id}>{d.name}</option>)}
            </select>
          </div>
        </>
      )}
      {err && <div class="alert err" role="alert" style={{ marginTop: 12 }}><Icon name="alert-circle-outline" /><span class="grow">{t("common.error", { reason: err })}</span></div>}
    </Dialog>
  );
}
