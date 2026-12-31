/* Keep what an assistant made as a screen file (display-fleet HA-82): the person sees what changed, what the assistant
 * added and what still needs an entity, then replaces an earlier copy (undo kept) or saves a new one. The result is a
 * screen file pair, never a tile design.  @req HA-82 */
import { useEffect, useState } from "preact/hooks";
import type { ClaimPad, ClaimResult, ClaimReview, ClaimSource, Panel } from "../api/types";
import { useApp } from "../context";
import { screenName } from "../home/PanelRow";
import type { T } from "../i18n";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";

const list = (items: string[]) => items.map((x) => <li><code>{x}</code></li>);

function Pad({ pad, t }: { pad: ClaimPad; t: T }) {
  const d = pad.diff;
  return (
    <section>
      <h4>{t("claim.pages", { n: pad.pages })}</h4>
      {d ? (
        <>
          <p>{t("claim.diff", { a: d.pages[0], b: d.pages[1], x: d.nodes[0], y: d.nodes[1] })}</p>
          {d.texts_added.length > 0 && <><p class="muted">{t("claim.texts_added")}</p><ul class="plain">{list(d.texts_added)}</ul></>}
          {d.texts_removed.length > 0 && <><p class="muted">{t("claim.texts_removed")}</p><ul class="plain">{list(d.texts_removed)}</ul></>}
          {d.entities_removed.length > 0 && <><p class="muted">{t("claim.removed")}</p><ul class="plain">{list(d.entities_removed)}</ul></>}
        </>
      ) : (
        <p class="muted">{t("claim.no_design")}</p>
      )}
      <p class="muted">{t("claim.introduced")}</p>
      {pad.introduced.length ? (
        <ul class="plain">
          {pad.introduced.map((e) => (
            <li>
              <code>{e.entity_id}</code>{" "}
              <span class={`chip ${e.problem ? "warn" : "ok"}`}>{e.problem ? t(`claim.problem.${e.problem}`) : t("claim.checked")}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p>{t("claim.none")}</p>
      )}
      {pad.controls && (
        <>
          <p class="muted">{t("claim.controls")}</p>
          {pad.controls.length || pad.calls?.length ? (
            <ul class="plain">
              {pad.controls.map((c) => <li>{c.name} <code>{c.entity_id}</code>: {c.controls.join(", ")}</li>)}
              {pad.calls?.map((c) => <li><code>{c.action}</code>{c.aim && <>: <code>{c.aim}</code></>}</li>)}
            </ul>
          ) : (
            <p>{t("claim.controls_none")}</p>
          )}
        </>
      )}
      {!!pad.not_allowed?.length && (
        <>
          <p class="muted">{t("claim.not_allowed")}</p>
          <ul class="plain">{pad.not_allowed.map((c) => <li><code>{c.entity_id}</code>{c.control && `: ${c.control}`} <span class="chip warn">{t(`claim.problem.${c.problem}`)}</span></li>)}</ul>
        </>
      )}
      {pad.needs_entity.length > 0 && (
        <>
          <p class="muted">{t("claim.needs_entity")}</p>
          <ul class="plain">{pad.needs_entity.map((k) => <li><code>{k}</code> <span class="chip warn">{t("claim.needs_an_entity")}</span></li>)}</ul>
        </>
      )}
      {pad.findings.length > 0 && <ul class="plain">{[...new Set(pad.findings.map((f) => f.message))].map((message) => <li class="muted">{message}</li>)}</ul>}
      {pad.skipped.length > 0 && <p class="muted">{t("claim.skipped", { n: pad.skipped.length })}</p>}
    </section>
  );
}

/** What the person agrees to, in words; ids, counts and calls are under "More options" (`Pad`). */
function Plain({ pads, t }: { pads: ClaimPad[]; t: T }) {
  const names = [...new Set(pads.flatMap((p) => (p.controls ?? []).map((c) => c.name)))];
  const calls = pads.reduce((n, p) => n + (p.calls?.length ?? 0), 0);
  const gone = new Set(pads.flatMap((p) => [...(p.not_allowed ?? []), ...p.introduced.filter((e) => e.problem === "unknown_entity")].map((e) => e.entity_id))).size;
  const empty = pads.reduce((n, p) => n + p.needs_entity.length, 0);
  const damaged = pads.flatMap((p) => p.problems);
  return (
    <>
      <p>{names.length ? t("claim.operates", { names: names.join(", ") }) : !calls && t("claim.controls_none")}{calls > 0 && ` ${t("claim.operates_more", { n: calls })}`}</p>
      {gone > 0 && <p>{t("claim.gone", { n: gone })}</p>}
      {empty > 0 && <p>{t("claim.empty", { n: empty })}</p>}
      {damaged.length > 0 && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("claim.damaged", { files: damaged.join(", ") })}</span></div>}
    </>
  );
}

/** Each kept screen on a panel with one press, where that was not part of keeping it. */
function ShowKept({ files, names, panels, onShow }: { files: ClaimResult["files"]; names: string[]; panels: Panel[]; onShow: (file: string, panel: string) => void }) {
  const { t } = useApp();
  if (!panels.length) return <p>{t("claim.no_panel")}</p>;
  return (
    <>
      {files.map(({ file }, i) => (
        <section>
          {panels.filter((p) => p.file === file).map((p) => <p role="status"><span class="chip ok">{t("claim.shown_on", { panel: p.name })}</span></p>)}
          {panels.some((p) => p.file !== file) && <p>{t(panels.some((p) => p.file === file) ? "claim.show_also" : "claim.show_on", { file: names[i] })}</p>}
          <div class="row" style={{ flexWrap: "wrap" }}>
            {panels.filter((p) => p.file !== file).map((p) => <button class="btn out" onClick={() => onShow(file, p.panel_id)}>{p.name}</button>)}
          </div>
        </section>
      ))}
    </>
  );
}

export function Claim({ source, onClose, onDone }: { source: ClaimSource; onClose: () => void; onDone?: () => void }) {
  const { api, t, toast, navigate } = useApp();
  const [review, setReview] = useState<ClaimReview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<"replace" | "new">("new");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<ClaimResult | null>(null);
  const [panels, setPanels] = useState<Panel[] | null>(null);
  const [on, setOn] = useState("");
  useEffect(() => { api.listPanels().then(setPanels).catch(() => {}); }, []);
  const shownOn = (panels ?? []).filter((p) => p.file && review?.existing.includes(screenName(p.file))).map((p) => p.name).join(", ");
  useEffect(() => {
    api.claimReview!(source).then((r) => { setReview(r); setName(r.named === false ? "" : r.name); /* no design behind it: the person names it */ setMode(r.same ? "replace" : "new"); }).catch((e) => setError(e.message));
  }, []);
  const opens = [...new Set(review?.pads.flatMap((p) => p.opens ?? []))];
  // One file goes on one panel with the same press: the one that shows what this began from, or the only one.
  const one = !!api.assignScreen && review?.pads.length === 1 && review.pads[0].pages === 1 && !!panels?.length;
  const now = one ? panels!.filter((p) => (p.file ? p.file === review!.began || review!.existing.includes(screenName(p.file)) : !!p.design_id && p.design_id === review!.began)) : [];
  const panel = one ? panels!.find((p) => p.panel_id === on) ?? (panels!.length === 1 ? panels![0] : now.length === 1 ? now[0] : undefined) : undefined;
  const show = async (file: string, id: string) => {
    try { setPanels(await api.assignScreen!(file, [id])); } catch (e: any) { setError(t("claim.not_shown", { reason: e?.message ?? String(e) })); }
  };
  const apply = async (then?: Panel) => {
    if (!review) return;
    setBusy(true);
    setError(null);
    try {
      const kept = await api.claimApply!({ claim_id: review.claim_id, mode, name: mode === "new" ? name : review.name });
      if (then) await show(kept.files[0].file, then.panel_id);
      setDone(kept);
      onDone?.();
    } catch (e: any) {
      setError(e.message);
    }
    setBusy(false);
  };
  const undo = async (stem: string) => {
    try { await api.claimUndo!(stem); toast(t("claim.undone")); } catch (e: any) { setError(e.message); }
  };
  const stuck = busy || !!review?.blocked || (mode === "new" && !name.trim());
  const called = mode === "new" ? name.trim() : review?.name ?? "";
  return (
    <Dialog title={t("claim.title")} onClose={onClose} wide footer={<>
      <button class="btn text" onClick={onClose}>{done ? t("link.close") : t("common.cancel")}</button>
      {review && !done && one && <button class="btn text" disabled={stuck} onClick={() => apply()}>{t(opens.length ? "claim.allow_only" : "claim.only")}</button>}
      {review && !done && <button class="btn" disabled={stuck || (one && !panel)} onClick={() => apply(panel)}>{one
        ? t(opens.length ? "claim.allow_show" : "claim.keep_show", { panel: panel?.name ?? t("claim.a_panel") })
        : t(opens.length ? "claim.allow_keep" : "claim.keep")}</button>}
    </>}>
      {!review && !error && <p class="muted">{t("claim.loading")}</p>}
      {error && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{error}</span></div>}
      {review && !done && (
        <>
          {review.existing.length > 0 && <div class="fld">
            {review.existing.length > 0 && <label><input type="radio" name="df-claim-mode" checked={mode === "replace"} onChange={() => setMode("replace")} /> {t("claim.replace", { files: review.existing.join(", ") })}
              {shownOn && <small class="fine" style={{ display: "block", marginLeft: 24 }}>{t("claim.on_panels", { panels: shownOn })}</small>}</label>}
            <label><input type="radio" name="df-claim-mode" checked={mode === "new"} onChange={() => setMode("new")} /> {t("claim.new")}</label>
          </div>}
          {mode === "new" && (
            <div class="fld">
              <label for="df-claim-name">{t("claim.name")}</label>
              <input id="df-claim-name" value={name} maxLength={80} onInput={(e) => setName((e.target as HTMLInputElement).value)} />
            </div>
          )}
          {one && panels!.length > 1 && (
            <div class="fld">
              <label for="df-claim-panel">{t("claim.which")}</label>
              <select id="df-claim-panel" value={panel?.panel_id ?? ""} onChange={(e) => setOn((e.target as HTMLSelectElement).value)}>
                {!panel && <option value="">{t("claim.choose")}</option>}
                {panels!.map((p) => <option value={p.panel_id}>{p.name}</option>)}
              </select>
            </div>
          )}
          <Plain pads={review.pads} t={t} />
          {opens.length > 0 && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("claim.opens", { names: opens.join(", ") })}</span></div>}
          <p class="muted">{t("claim.final")}</p>
          <details>
            <summary>{t("path.more")}</summary>
            {review.pads.map((p) => <Pad pad={p} t={t} />)}
          </details>
        </>
      )}
      {done && (
        <>
          <p>{t("claim.saved", { name: called })} <button class="btn text" onClick={() => { onClose(); navigate(""); }}>{t("claim.show_list")}</button></p>
          {panels && api.assignScreen && <ShowKept files={done.files} names={done.files.map((f, i) => (i ? screenName(f.file) : called))} panels={panels} onShow={show} />}
          {done.handed_over === false && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("claim.not_told")}</span></div>}
          {done.undo.map((stem) => <button class="btn text" onClick={() => undo(stem)}>{t("claim.undo", { name: stem })}</button>)}
          <details>
            <summary>{t("path.more")}</summary>
            <p>{t("claim.files", { n: done.files.length, folder: done.folder })}</p>
            <ul class="plain">{done.files.map((f) => <li><code>{f.file}</code></li>)}</ul>
          </details>
        </>
      )}
    </Dialog>
  );
}
