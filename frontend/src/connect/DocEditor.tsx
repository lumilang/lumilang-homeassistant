/* "Edit (advanced)" of a version an assistant drew: its LumiLang document and sample values as JSON, checked by Home
 * Assistant when a field is left (parse errors and findings with their paths), saved as a new version beside the old
 * one (versions are immutable). Text not yet saved survives a reload in this browser, keyed by the version. */
import { useEffect, useState } from "preact/hooks";
import type { DocCheck } from "../api/types";
import { docKeys } from "../compile/value";
import { useApp } from "../context";
import { Dialog } from "../ui/Dialog";

const DRAFT = (id: string) => `lumilang.doc_draft.${id}`;
type Tab = "document" | "state" | "ports";

function readDraft(id: string): { document: string; state: string } | null {
  try {
    const raw = localStorage.getItem(DRAFT(id));
    return raw ? JSON.parse(raw) : null;
  } catch { return null; }
}
function writeDraft(id: string, d: { document: string; state: string } | null) {
  try {
    if (d) localStorage.setItem(DRAFT(id), JSON.stringify(d));
    else localStorage.removeItem(DRAFT(id));
  } catch { /* a private window: the draft lives as long as the sheet */ }
}

/** The entity keys a document reads ("{sensor.x}", or a bare `$` that names one): what sharing turns into ports. */
export const entityKeys = (doc: unknown): string[] => docKeys(doc).filter((k) => /^[a-z_]+\.[a-z0-9_]+/.test(k)).sort();

export function DocEditor({ entryId, onClose, onSaved }: { entryId: string; onClose: () => void; onSaved: (id: string) => void }) {
  const { t, api } = useApp();
  const [tab, setTab] = useState<Tab>("document");
  const [doc, setDoc] = useState<string | null>(null);
  const [state, setState] = useState("{}");
  const [restored, setRestored] = useState(false);
  const [orig, setOrig] = useState<{ document: string; state: string } | null>(null);
  const [check, setCheck] = useState<DocCheck | null>(null);
  const [bad, setBad] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.assistEntry!(entryId).then((e) => {
      const o = { document: JSON.stringify(e.document, null, 2), state: JSON.stringify(e.state ?? {}, null, 2) };
      setOrig(o);
      const draft = readDraft(entryId);
      setRestored(!!draft);
      setDoc((draft ?? o).document);
      setState((draft ?? o).state);
    }).catch((e) => setError(e?.message ?? String(e)));
  }, [api, entryId]);
  useEffect(() => {
    if (doc === null || !orig) return;
    writeDraft(entryId, doc === orig.document && state === orig.state ? null : { document: doc, state });
  }, [doc, state]);

  const parsed = (): { document: unknown; state: Record<string, unknown> } | null => {
    try {
      const d = JSON.parse(doc ?? "");
      let s: unknown;
      try { s = JSON.parse(state || "{}"); } catch (e: any) { setBad(t("cai.edit.bad_json", { part: t("cai.edit.state"), reason: e.message })); return null; }
      setBad(null);
      return { document: d, state: (s && typeof s === "object" ? s : {}) as Record<string, unknown> };
    } catch (e: any) {
      setBad(t("cai.edit.bad_json", { part: t("cai.edit.document"), reason: e.message }));
      return null;
    }
  };
  const runCheck = async () => {
    const p = parsed();
    if (!p || !api.assistCheck) { setCheck(null); return null; }
    const c = await api.assistCheck(p);
    setCheck(c);
    return { p, c };
  };
  const save = async () => {
    setBusy(true);
    try {
      const got = await runCheck();
      if (!got || got.c.errors.length) return;
      const id = await api.assistSave!({ entry_id: entryId, document: got.p.document, state: got.p.state });
      writeDraft(entryId, null);
      onSaved(id);
    } catch (e: any) { setError(e?.message ?? String(e)); } finally { setBusy(false); }
  };
  const discard = () => { if (orig) { setDoc(orig.document); setState(orig.state); setRestored(false); setCheck(null); setBad(null); } };

  let keys: string[] = [];
  try { keys = entityKeys(JSON.parse(doc ?? "null")); } catch { /* shown as the parse error */ }
  return (
    <Dialog wide title={t("cai.edit.title")} onClose={onClose} footer={<>
      {restored && <button class="btn text" onClick={discard}>{t("cai.edit.discard")}</button>}
      <button class="btn text" onClick={onClose}>{t("common.close")}</button>
      <button class="btn out" disabled={doc === null} onClick={() => runCheck().catch((e) => setError(e?.message ?? String(e)))}>{t("cai.edit.check")}</button>
      <button class="btn" disabled={busy || doc === null} onClick={save}>{t("cai.edit.save")}</button>
    </>}>
      {error && <div class="alert err" role="alert">{t("common.error", { reason: error })}</div>}
      {doc === null && !error && <p class="muted" aria-busy="true">{t("common.loading")}</p>}
      {doc !== null && (
        <div class="doc-editor">
          {restored && <div class="alert" role="status">{t("cai.edit.draft")}</div>}
          <div class="seg" role="tablist">
            {(["document", "state", "ports"] as const).map((x) => (
              <button role="tab" aria-selected={tab === x} aria-pressed={tab === x} onClick={() => setTab(x)}>{t(`cai.edit.${x}`)}</button>
            ))}
          </div>
          <div role="tabpanel">
            {tab === "document" && <textarea class="inp code" spellcheck={false} aria-label={t("cai.edit.document")} rows={22} value={doc} onInput={(e) => setDoc((e.currentTarget as HTMLTextAreaElement).value)} onBlur={() => runCheck().catch(() => {})} />}
            {tab === "state" && <textarea class="inp code" spellcheck={false} aria-label={t("cai.edit.state")} rows={22} value={state} onInput={(e) => setState((e.currentTarget as HTMLTextAreaElement).value)} onBlur={() => runCheck().catch(() => {})} />}
            {tab === "ports" && (
              <>
                <p class="muted">{t("cai.edit.ports_help")}</p>
                <ul class="plain">{keys.map((k) => <li><code>{k}</code></li>)}</ul>
              </>
            )}
          </div>
          {bad && <div class="alert err" role="alert">{bad}</div>}
          {check && (
            <ul class="plain doc-check" aria-live="polite">
              {!check.errors.length && !check.findings.length && <li class="muted">{t("cai.edit.ok")}</li>}
              {check.errors.map((e) => <li><span class="chip err">!</span> <code>{e.path}</code> {e.message}</li>)}
              {check.findings.map((f) => <li><span class={`chip ${f.severity === "error" ? "err" : "warn"}`}>{f.severity}</span> <code>{f.path}</code> {f.message}</li>)}
            </ul>
          )}
        </div>
      )}
    </Dialog>
  );
}
