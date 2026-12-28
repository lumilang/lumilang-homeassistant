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
      {pad.problems.length > 0 && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("claim.damaged", { files: pad.problems.join(", ") })}</span></div>}
    </section>
  );
}

/** The step after keeping: each kept screen on a panel with one press. */
function ShowKept({ files }: { files: ClaimResult["files"] }) {
  const { api, t, toast } = useApp();
  const [panels, setPanels] = useState<Panel[] | null>(null);
  useEffect(() => { if (api.assignScreen) api.listPanels().then(setPanels).catch(() => {}); }, []);
  if (!panels || !api.assignScreen) return null;
  if (!panels.length) return <p>{t("claim.no_panel")}</p>;
  const show = async (file: string, panel: Panel) => {
    try { setPanels(await api.assignScreen!(file, [panel.panel_id])); } catch (e: any) { toast(t("common.error", { reason: e?.message ?? String(e) })); }
  };
  return (
    <>
      {files.map(({ file }) => (
        <section>
          <p>{t("claim.show_on", { file: screenName(file) })}</p>
          <div class="row" style={{ flexWrap: "wrap" }}>
            {panels.map((p) => (p.file === file
              ? <span class="chip ok" role="status">{t("claim.shown_on", { panel: p.name })}</span>
              : <button class="btn" onClick={() => show(file, p)}>{p.name}</button>))}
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
  const [allow, setAllow] = useState<string[]>([]); // the critical devices ticked: none until the person ticks one
  useEffect(() => {
    api.claimReview!(source).then((r) => { setReview(r); setName(r.name); setMode(r.existing.length ? "replace" : "new"); }).catch((e) => setError(e.message));
  }, []);
  const apply = async () => {
    if (!review) return;
    setBusy(true);
    setError(null);
    try {
      setDone(await api.claimApply!({ claim_id: review.claim_id, mode, ...(mode === "new" ? { name } : {}), ...(allow.length ? { allow } : {}) }));
      onDone?.();
    } catch (e: any) {
      setError(e.message);
    }
    setBusy(false);
  };
  const undo = async (stem: string) => {
    try { await api.claimUndo!(stem); toast(t("claim.undone")); } catch (e: any) { setError(e.message); }
  };
  return (
    <Dialog title={t("claim.title")} onClose={onClose} wide footer={<>
      <button class="btn text" onClick={onClose}>{done ? t("link.close") : t("common.cancel")}</button>
      {review && !done && <button class="btn" disabled={busy || review.blocked || (mode === "new" && !name.trim())} onClick={apply}>{t("claim.keep")}</button>}
    </>}>
      {!review && !error && <p class="muted">{t("claim.loading")}</p>}
      {error && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{error}</span></div>}
      {review && !done && (
        <>
          <div class="alert warn" role="status"><Icon name="information-outline" /><span>{t("claim.final")}</span></div>
          {review.pads.map((p) => <Pad pad={p} t={t} />)}
          {!!review.critical?.length && (
            <fieldset class="fld claim-critical">
              <legend>{t("claim.critical")}</legend>
              <p>{t("claim.critical_why")}</p>
              {review.critical.map((c) => (
                <label key={c.entity_id}>
                  <input type="checkbox" checked={allow.includes(c.entity_id)} onChange={(e) => setAllow((e.target as HTMLInputElement).checked ? [...allow, c.entity_id] : allow.filter((x) => x !== c.entity_id))} />{" "}
                  {t("claim.critical_allow", { name: c.name })} <code>{c.entity_id}</code>
                </label>
              ))}
            </fieldset>
          )}
          <div class="fld">
            {review.existing.length > 0 && <label><input type="radio" name="df-claim-mode" checked={mode === "replace"} onChange={() => setMode("replace")} /> {t("claim.replace", { files: review.existing.join(", ") })}</label>}
            <label><input type="radio" name="df-claim-mode" checked={mode === "new"} onChange={() => setMode("new")} /> {t("claim.new")}</label>
          </div>
          {mode === "new" && (
            <div class="fld">
              <label for="df-claim-name">{t("claim.name")}</label>
              <input id="df-claim-name" value={name} maxLength={80} onInput={(e) => setName((e.target as HTMLInputElement).value)} />
            </div>
          )}
        </>
      )}
      {done && (
        <>
          <p>{t("claim.saved", { n: done.files.length, folder: done.folder })}</p>
          <ul class="plain">{done.files.map((f) => <li><code>{f.file}</code></li>)}</ul>
          <p>{t("claim.listed")} <button class="btn text" onClick={() => { onClose(); navigate(""); }}>{t("claim.show_list")}</button></p>
          <ShowKept files={done.files} />
          {done.handed_over === false && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("claim.not_told")}</span></div>}
          {done.undo.map((stem) => <button class="btn text" onClick={() => undo(stem)}>{t("claim.undo", { name: stem })}</button>)}
        </>
      )}
    </Dialog>
  );
}
