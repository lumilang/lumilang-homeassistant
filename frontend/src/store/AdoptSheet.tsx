/* Adopt a store design (HA-30, HA-76): a panel and a file name, then one row per port mapped to this home's entities,
 * checked by HA on every change (a required port left empty or an entity of the wrong kind blocks Install; a unit or
 * device class that differs warns), the design previewed on the panel's renderer with your live values, the version
 * pinned. In update mode it installs the newer version with the earlier choices kept and asks only new or changed
 * ports; in re-map mode it maps the installed version again. It starts on the panel the design is on, else one that is
 * online, and never says a panel shows what it could not have received (store E2E 2026-10-13, B5 and B6). In make mode
 * ("Make it yours", HA-284) one button makes the copy, with or without a panel, and opens it where it is changed. */
import { useEffect, useMemo, useState } from "preact/hooks";
import { ApiError, type AdoptFinding, type Board, type Panel, type PortMapping, type StoreCheck, type StoreItem, type StorePort, type StorePorts } from "../api/types";
import { useApp } from "../context";
import { boardById } from "../model/boards";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { liveValue, PortRow } from "./PortRow";
import { reachable } from "../model/panels";
import { refusal } from "./RatingInput";
import { StorePreview, versionOf } from "./StoreCard";
import { useAskPictures } from "../ui/AskPictures";

/** ms after the last change before HA checks the mapping again. */
export const CHECK_MS = 250;

/** A finding as one sentence. */
/** What the check found, with the device named as its row names it. */
export function findingText(t: ReturnType<typeof useApp>["t"], f: AdoptFinding, ports: StorePort[] = []): string {
  const port = ports.find((p) => p.key === f.port)?.name_hint || (f.port ?? "").replace(/_/g, " ");
  const d = { port, have: f.detail?.have ?? "", want: f.detail?.want ?? "" };
  switch (f.code) {
    case "missing_required": return t("adopt.err.missing_required", d);
    case "wrong_domain": return t("adopt.err.wrong_domain", d);
    case "unit_mismatch": return t("adopt.warn.unit_mismatch", d);
    case "device_class_mismatch": return t("adopt.warn.device_class", d);
    case "entity_unavailable": return t("adopt.warn.unavailable", d);
    default: return t("adopt.warn.other", { port, code: f.code });
  }
}

const stemOf = (item: StoreItem) => item.installed?.file.replace(/\.lumi\.json$/, "") ?? item.title;

/** Domains that run something or switch power: of these only HA's one strong match is picked for the person. */
const RUNS = new Set(["automation", "button", "fan", "group", "humidifier", "input_boolean", "input_button", "lawn_mower", "remote", "scene", "script", "siren", "switch", "update", "vacuum", "valve", "water_heater"]);

/** The entity a port starts with: the one strong match, else for what the design needs the best one, unless it runs or switches. */
function picked(p: StorePort, design: boolean): string | undefined {
  if (p.auto) return p.auto;
  const best = p.required || design ? p.candidates[0]?.entity_id : undefined;
  return best && !RUNS.has(best.split(".")[0]) ? best : undefined;
}

export type AdoptMode = "adopt" | "update" | "remap" | "make";

/** The panel a sheet starts on: where the design is installed (update, re-map), else the first panel that is reachable (online, or online with a repair open);
 * none at all when no panel is online, so the person chooses rather than an offline panel being picked silently. */
export function defaultPanel(panels: Panel[], installedOn: string[] = []): string {
  const where = installedOn.find((id) => panels.some((p) => p.panel_id === id));
  return where ?? panels.find(reachable)?.panel_id ?? "";
}

export function AdoptSheet({ item, mode, panels, board, onClose, onDone }: { item: StoreItem; mode: AdoptMode; panels: Panel[]; board: Board; onClose: () => void; onDone: () => void }) {
  const { t, api, hass, boards, toast, navigate } = useApp();
  const update = mode === "update", remap = mode === "remap", make = mode === "make";
  const pin = item.installed;
  const version = update && item.update ? item.update.version : remap && pin ? pin.version : item.version;
  const label = update && item.update ? versionOf(item.update) : remap && pin ? versionOf(pin) : versionOf(item);
  const [ports, setPorts] = useState<StorePorts | null>(null);
  // Update and re-map start from the mapping it was installed with: only what is new or changed needs the person.
  const [mapping, setMapping] = useState<PortMapping>(update || remap ? { ...(pin?.mapping ?? {}) } : {});
  const [check, setCheck] = useState<StoreCheck | null>(null);
  const [panel, setPanel] = useState(() => defaultPanel(panels, update || remap ? pin?.panel_ids : []));
  const [name, setName] = useState(make ? item.title : stemOf(item));
  // Told once, here, that panels showing it are counted; and where a photo of it goes, once it is on a panel.
  const [counted, setCounted] = useState(false);
  const [photo, setPhoto] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ bad: boolean; text: string } | null>(null);
  const [fresh, setFresh] = useState<string[] | null>(update ? null : []);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (remap || update) return;
    let gone = false;
    api.storeCounting?.().then((c) => {
      if (gone || !c.available || !c.on || c.said) return;
      setCounted(true);
      void api.storeCounting!({ said: true }).catch(() => {});
    }).catch(() => {});
    return () => { gone = true; };
  }, [api]);
  useEffect(() => { if (!panel && panels.length) setPanel(defaultPanel(panels, update || remap ? pin?.panel_ids : [])); }, [panels]);
  useEffect(() => {
    let gone = false;
    api.storePorts!(version, panel || undefined).then((p) => {
      if (gone) return;
      setPorts(p);
      // So that nothing is left to choose in the usual home; never a lock, cover or alarm, and never over a choice already there.
      setMapping((m) => ({ ...Object.fromEntries(p.ports.filter((x) => !x.safety).flatMap((x) => { const first = picked(x, p.source === "design"); return first ? [[x.key, first]] : []; })), ...m }));
    }).catch((e) => !gone && setError(e?.message ?? String(e)));
    return () => { gone = true; };
  }, [api, version, panel]);
  useEffect(() => {
    if (!update) return;
    let gone = false;
    (api.storeUpdates?.() ?? Promise.resolve([])).then((u) => {
      if (gone) return;
      const mine = u.find((x) => x.pin.item === item.id);
      setFresh(mine?.new_ports ?? []);
      if (mine?.mapping) setMapping((m) => ({ ...mine.mapping, ...m }));
      if (mine?.panel_ids.length && !pin?.panel_ids?.length) setPanel((p) => defaultPanel(panels, mine.panel_ids) || p);
    }).catch(() => !gone && setFresh([]));
    return () => { gone = true; };
  }, [api, item.id]);
  useEffect(() => {
    if (!ports || !api.storeCheck) return;
    let gone = false;
    const id = setTimeout(() => {
      api.storeCheck!({ version, mapping, ...(panel ? { panel_id: panel } : {}) }).then((c) => !gone && setCheck(c)).catch(() => {});
    }, CHECK_MS);
    return () => { gone = true; clearTimeout(id); };
  }, [ports, mapping, panel]);

  // The preview's values: each mapped port's live value, else the port's demo value. A tile design is laid out for these
  // devices when it is put on the panel, so until then it shows what its author shared it with.
  const example = ports?.source === "design";
  const state = useMemo(() => example ? ports!.sample ?? {} : Object.fromEntries((ports?.ports ?? []).map((p) => {
    const live = mapping[p.key] ? liveValue(hass, p, mapping[p.key]) : undefined;
    return [p.key, live !== undefined ? live : p.sample ?? null];
  })), [ports, mapping, hass]);
  const errors = (check?.findings ?? []).filter((f) => f.level === "error");
  const missing = (ports?.ports ?? []).some((p) => p.required && !mapping[p.key]);
  const blocked = !ports || (!remap && !make && !panel) || missing || errors.length > 0 || (check !== null && !check.ok);
  const target = panels.find((p) => p.panel_id === panel);
  const glass = target?.board ? boardById(boards, target.board) : board;
  // In update mode a port is asked when it is new or changed, has no entity while required, or has an error; the
  // earlier choices stay folded away (still there to change).
  /** What an action's slot is called here: the device chosen for it, else what the design calls it. */
  const device = (key: string) => (mapping[key] && (hass.states[mapping[key]]?.attributes?.friendly_name ?? mapping[key])) || ports?.ports.find((p) => p.key === key)?.name_hint || key.replace(/_/g, " ");
  const named = (text: string) => text.replace(/\{\{(\w+)\}\}/g, (_, k) => device(k));
  const asked = (p: StorePort) => !update || (fresh ?? []).includes(p.key) || (p.required && !mapping[p.key]) || errors.some((f) => f.port === p.key);
  const shown = (ports?.ports ?? []).filter(asked), kept = (ports?.ports ?? []).filter((p) => !asked(p));

  const { ask, question } = useAskPictures();
  const install = async () => {
    setBusy(true);
    setNote(null);
    const clean = Object.fromEntries(Object.entries(mapping).filter(([, v]) => v));
    try {
      if (remap) {
        const r = await api.storeRemap!({ file: pin!.file, mapping: clean });
        const unmapped = r.unmapped.length ? ` ${t("adopt.unmapped_empty", { n: r.unmapped.length })}` : "";
        setNote({ bad: false, text: t("adopt.remapped", { file: r.file }) + unmapped });
      } else if (make) {
        const r = await ask((pictures) => api.storeMake!({ item: item.id, version, ...(panel ? { panelId: panel } : {}), name, mapping: clean, pictures }));
        if (!r) return;
        const where = { panel: target?.name ?? panel };
        const online = r.online ?? (target ? reachable(target) : false);
        // Said over the page the copy opens on: the sheet is gone by then.
        toast(r.problem ? t("adopt.made.problem", { problem: r.problem }) : !panel ? t("adopt.made.no_panel") : online ? t("adopt.made", where) : t("adopt.made.offline", where));
        onDone();
        onClose();
        navigate(r.design_id ? `/design/${encodeURIComponent(r.design_id)}` : "/ai");
        return;
      } else {
        const r = await ask((pictures) => api.storeInstall!({ item: item.id, version, panelId: panel, name, mapping: clean, pictures }));
        if (!r) return;
        const unmapped = r.unmapped?.length ? ` ${t("adopt.unmapped_empty", { n: r.unmapped.length })}` : "";
        const where = { panel: target?.name ?? panel, file: r.file ?? r.name ?? name };
        // Sent is not shown: an offline panel shows it once it is back.
        const online = r.online ?? (target ? reachable(target) : false);
        setNote(!r.shown ? { bad: true, text: t("store.saved", { file: r.file ?? r.name ?? name, problem: r.problem ?? "" }) }
          : !online ? { bad: true, text: t("adopt.done_offline", where) + unmapped }
          : { bad: false, text: t("adopt.done", where) + unmapped });
        // The photo page takes people who have it on a panel: asked for only once it is there.
        if (r.shown) api.storeItem?.(item.id, item.share).then((d) => setPhoto(d.item.made_url ?? null)).catch(() => {});
      }
      onDone();
    } catch (e) {
      setNote({ bad: true, text: t("store.err", { reason: refusal(t, e instanceof ApiError ? e.code : "unknown") }) });
    } finally { setBusy(false); }
  };
  const row = (p: StorePort) => (
    <PortRow key={p.key} port={p} value={mapping[p.key] ?? ""} isNew={(fresh ?? []).includes(p.key)} onChange={(eid) => setMapping((m) => ({ ...m, [p.key]: eid }))} />
  );
  const option = (p: Panel) => (pin?.panel_ids ?? []).includes(p.panel_id) ? t("adopt.panel.installed", { name: p.name })
    : reachable(p) ? p.name : t("adopt.panel.offline", { name: p.name });
  const title = update ? t("adopt.update_title", { title: item.title, label }) : remap ? t("adopt.remap_title", { title: item.title }) : make ? t("adopt.make_title", { title: item.title }) : t("adopt.title", { title: item.title });

  return (
    <Dialog wide title={title} onClose={onClose}
      footer={<>
        <button class="btn text" onClick={onClose}>{t("common.close")}</button>
        <button class="btn" disabled={blocked || busy} onClick={install}>{update ? t("adopt.apply_update") : remap ? t("adopt.remap_save") : make ? t("adopt.make") : t("adopt.install")}</button>
      </>}>
      {question}
      <div class="adopt">
        <div class="adopt-form">
          {!panels.length && !remap && <p class="muted">{t("adopt.no_panel")}</p>}
          {!remap && (
            <div class="row wrap">
              {!!panels.length && (
                <label class="fld grow"><span class="lbl">{t("adopt.panel")}</span>
                  <select value={panel} onChange={(e) => setPanel((e.currentTarget as HTMLSelectElement).value)}>
                    {!panel && <option value="">{t("adopt.panel.choose")}</option>}
                    {panels.map((p) => <option value={p.panel_id}>{option(p)}</option>)}
                  </select>
                </label>
              )}
              <label class="fld grow"><span class="lbl">{t("adopt.name")}</span>
                <input value={name} maxLength={80} onInput={(e) => setName((e.currentTarget as HTMLInputElement).value)} />
              </label>
            </div>
          )}
          <p class="muted">{t("adopt.version", { label })}</p>
          {update && <div class="alert" role="note">{t("adopt.only_new_ports")}</div>}
          {error && <div class="alert err" role="alert">{t("common.error", { reason: error })}</div>}
          <h3 class="sect">{t("adopt.ports")}</h3>
          {ports?.source === "state_keys" && <p class="muted">{t("adopt.legacy")}</p>}
          {ports?.source === "state_keys" && Object.values(mapping).some((e) => e?.startsWith("climate.")) && <p class="muted">{t("adopt.legacy_climate")}</p>}
          {ports && !ports.ports.length && <p class="muted">{t("adopt.no_ports")}</p>}
          {(!update || fresh !== null) && shown.map(row)}
          {(!update || fresh !== null) && !!kept.length && (
            <details class="adopt-earlier">
              <summary>{t("adopt.earlier", { n: kept.length })}</summary>
              {kept.map(row)}
            </details>
          )}
          {!!ports?.actions?.length && (
            <section class="adopt-actions">
              <h3 class="sect">{t("adopt.actions")}</h3>
              <p class="muted">{t("adopt.actions.help")}</p>
              <ul class="plain">{ports.actions.map((a) => <li><b>{named(a.tile)}</b> <code>{named(a.call)}</code> <span class="muted">{[...a.reaches.map((x) => (x === "all" ? t("adopt.actions.all") : x)), ...a.slots.map(device), named(a.data)].filter(Boolean).join(" · ")}</span></li>)}</ul>
            </section>
          )}
          {!!ports?.left_out && <p class="muted" role="note">{t("adopt.left_out", { n: ports.left_out })}</p>}
          {!!check?.findings.length && (
            <ul class="plain adopt-findings" aria-live="polite">
              {check.findings.map((f) => <li><span class={`chip ${f.level === "error" ? "err" : "warn"}`}>{f.level === "error" ? "!" : "⚠"}</span> {findingText(t, f, ports?.ports)}</li>)}
            </ul>
          )}
          {make && !!panels.length && !panel && <p class="muted" role="note">{t("adopt.make.no_panel")}</p>}
          {counted && <p class="muted" role="note">{t("adopt.counted")}</p>}
          {photo && <p><a class="btn out" href={photo} target="_blank" rel="noopener noreferrer"><Icon name="open-in-new" />{t("store.add_photo")}</a></p>}
          {note && (note.bad ? <div class="alert warn" role="status">{note.text}</div> : <p class="muted" role="status">{note.text}</p>)}
        </div>
        <section class="adopt-preview" aria-label={t(example ? "adopt.preview_example" : "adopt.preview")}>
          <h3 class="sect">{t(example ? "adopt.preview_example" : "adopt.preview")}</h3>
          {ports && <StorePreview key={glass.id} entry={item} version={version} board={glass} state={state} px={Math.min(1, 300 / glass.w)} />}
        </section>
      </div>
    </Dialog>
  );
}
