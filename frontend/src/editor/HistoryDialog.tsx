/** A design's saved versions, newest first, each restorable as a new save (lumilang-ha issue 247). */
import { useEffect, useState } from "preact/hooks";
import type { Design, DesignHistory, SaveResult } from "../api/types";
import { useApp } from "../context";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";

export function HistoryDialog({ design, dirty, onClose, onRestored }: {
  design: Design;
  /** Unsaved edits the restore replaces: the question says so. */
  dirty: boolean;
  onClose: () => void;
  onRestored: (r: SaveResult, rev: number) => void;
}) {
  const app = useApp();
  const { api, t } = app;
  const [h, setH] = useState<DesignHistory | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  useEffect(() => {
    let gone = false;
    api.history!(design.id).then((x) => !gone && setH(x)).catch((e) => !gone && setErr(e?.message ?? String(e)));
    return () => { gone = true; };
  }, [design.id, design.rev]);
  const when = (iso: string) => { const d = new Date(iso); return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(); };
  const restore = async (rev: number, saved: string) => {
    const ok = await app.confirm({
      title: t("history.restore_title", { rev }),
      body: t(dirty ? "history.restore_body_unsaved" : "history.restore_body", { name: design.name, time: when(saved) }),
      ok: t("history.restore"),
      cancel: t("common.cancel"),
      danger: dirty,
    });
    if (!ok) return;
    setBusy(rev);
    setErr(null);
    try {
      onRestored(await api.restoreVersion!(design.id, rev, design.rev), rev);
    } catch (e: any) {
      setErr(e?.message ?? String(e));
    } finally {
      setBusy(null);
    }
  };
  return (
    <Dialog title={t("history.title", { name: design.name })} onClose={onClose} footer={<button class="btn text" onClick={onClose}>{t("common.close")}</button>}>
      {!h && !err && <p class="muted" aria-busy="true" style={{ margin: 0 }}>{t("common.loading")}</p>}
      {h && h.versions.length === 0 && <p style={{ margin: 0 }}>{t("history.empty")}</p>}
      {h && h.versions.length > 0 && (
        <ul class="hist" style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 8 }}>
          {h.versions.map((v) => (
            <li class="row" style={{ alignItems: "center", gap: 12 }}>
              <div class="grow">
                <b>{t("history.version", { rev: v.rev })}</b>
                {v.rev === design.rev && <span class="chip ok" style={{ marginLeft: 8 }}>{t("history.current")}</span>}
                <div class="fine">{when(v.saved)} · {v.changes?.length ? v.changes.map((c) => t(`history.change.${c.what}`, { n: c.n ?? 0, name: c.name ?? "" })).join(", ") : v.room ? t("history.room") : t("history.summary", { pages: v.pages, tiles: v.tiles })}{v.name !== design.name ? ` · ${v.name}` : ""}</div>
              </div>
              {v.rev !== design.rev && (
                <button class="btn text" disabled={busy !== null} aria-busy={busy === v.rev} onClick={() => restore(v.rev, v.saved)}>{t("history.restore")}</button>
              )}
            </li>
          ))}
        </ul>
      )}
      {h && h.dropped > 0 && <p class="fine" role="note" style={{ marginBottom: 0 }}>{t("history.kept", { max: h.max, n: h.dropped })}</p>}
      {err && <div class="alert err" role="alert" style={{ marginTop: 12 }}><Icon name="alert-circle-outline" /><span class="grow">{t("common.error", { reason: err })}</span></div>}
    </Dialog>
  );
}
