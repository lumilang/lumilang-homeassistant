import { useEffect, useMemo, useState } from "preact/hooks";
import type { Design, InstallBoard, InstallLink, Panel } from "../api/types";
import { useApp } from "../context";
import { boardSource, installBoardOf, productBoards } from "../model/boards";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";

const DETECT = "detect";
const GLASS_PX = 130; // the widest glass drawn, in px; every other at the same millimetre scale
const FORUM = "https://community.home-assistant.io/c/third-party/15";

/**
 * "Install a panel" (journey.md §5): the board first, then a one-time link to the install page that carries everything
 * but the Wi-Fi password. Design and room are not asked before: they come once the panel is on.  @req HA-84
 */
export function InstallDialog({ onClose, design, designs, replacePanel }: { onClose: () => void; design?: Design | null; designs: Design[]; replacePanel?: string }) {
  const { t, api, hass, boards: editorBoards } = useApp();
  const [list, setList] = useState<InstallBoard[] | null>(null);
  const [shown, setShown] = useState<InstallBoard[] | null>(null);
  const [query, setQuery] = useState("");
  const [probe, setProbe] = useState(false);
  const [pick, setPick] = useState<string | null>(null);
  const [step, setStep] = useState<"board" | "install">("board");
  const source = useMemo(() => boardSource(api, () => productBoards(editorBoards).map(installBoardOf)), [api]);
  const [link, setLink] = useState<InstallLink | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    source.listBoards().then((l) => {
      if (!live) return;
      setList(l);
      setShown(l);
      setPick((p) => p ?? (design && l.some((b) => b.id === design.board) ? design.board : null));
    });
    return () => { live = false; };
  }, [api]);
  useEffect(() => {
    let live = true;
    source.listBoards({ text: query }).then((l) => live && setShown(l));
    return () => { live = false; };
  }, [query]);
  const board = list?.find((b) => b.id === pick) ?? null;
  useEffect(() => {
    if (step !== "install" || !(board || probe)) return;
    let live = true;
    setLink(null);
    setErr(null);
    api
      .installLink({ ...(probe ? { detect: true } : { board: board!.id }), ...(design ? { design_id: design.id, area_id: design.area_id ?? null } : {}), ...(replacePanel ? { replace_panel_id: replacePanel } : {}) })
      .then((l) => live && setLink(l))
      .catch((e) => live && setErr(e?.message ?? String(e)));
    return () => { live = false; };
  }, [step, board?.id, probe]);
  const until = link ? new Date(link.expires * 1000).toLocaleTimeString(hass.locale?.language ?? hass.language, { hour: "2-digit", minute: "2-digit" }) : "";
  return (
    <Dialog
      title={t("install.title")}
      onClose={onClose}
      wide
      footer={step === "board" ? (
        <>
          <button class="btn text" onClick={onClose}>{t("common.cancel")}</button>
          <span class="grow" />
          <button class="btn" disabled={!board} onClick={() => { setProbe(false); setStep("install"); }}>{t("setup.next")}</button>
        </>
      ) : (
        <>
          <button class="btn text" onClick={() => setStep("board")}>{t("setup.back")}</button>
          <span class="grow" />
          <button class="btn text" onClick={onClose}>{t("common.close")}</button>
          <a class="btn" href={link?.url} target="_blank" rel="noopener noreferrer" aria-disabled={!link} onClick={(e) => { if (!link) e.preventDefault(); }} style={link ? undefined : { opacity: 0.5, pointerEvents: "none" }}>
            <Icon name="open-in-new" />{link ? t("install.open") : t("install.making")}
          </a>
        </>
      )}
    >
      {step === "board" || !(board || probe) ? (
        <BoardStep list={shown} query={query} onQuery={setQuery} onProbe={() => { setProbe(true); setStep("install"); }} pick={pick} onPick={setPick} onNext={() => setStep("install")} />
      ) : (
        <>
          <p class="muted setup-step">{t("setup.step", { n: 2, of: 2, name: t("install.step.install") })}</p>
          <p style={{ margin: "0 0 8px" }}><b>{probe ? t("install.probe.name") : board!.name}</b></p>
          <ol class="steps">
            <li>{t("install.step1")}</li>
            <li>{t("install.step2")}</li>
          </ol>
          <p class="fine" style={{ margin: "4px 0 0" }}>{t("install.fine")}{link && <> {t("install.expires", { time: until })}</>}</p>
          {link?.broker_restart && <div class="alert warn" style={{ marginTop: 12 }}><Icon name="information-outline" />{t("install.broker_restart")}</div>}
          {err && <div class="alert err" role="alert" style={{ marginTop: 12 }}><Icon name="alert-circle-outline" />{t("install.failed", { reason: err })}</div>}
          {link && <AfterUp panelId={link.panel_id} design={design} designs={designs} />}
          <NeedHelp page={link ? link.url.split("#")[0].split("?")[0] : null} />
        </>
      )}
    </Dialog>
  );
}

/** Every board at one millimetre scale, supported first, experimental labelled; the probe on top. */
function BoardStep({ list, query, onQuery, onProbe, pick, onPick, onNext }: {
  list: InstallBoard[] | null; query: string; onQuery: (q: string) => void; onProbe: () => void; pick: string | null; onPick: (id: string | null) => void;
  onNext: () => void;
}) {
  const { t } = useApp();
  const scale = GLASS_PX / Math.max(1, ...(list ?? []).map((b) => b.mm?.[0] ?? 0));
  const ids = [DETECT, ...(list ?? []).map((b) => b.id)];
  const key = (e: KeyboardEvent) => {
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const to = ids[(Math.max(0, ids.indexOf(pick ?? DETECT)) + step + ids.length) % ids.length];
    onPick(to);
    ((e.currentTarget as HTMLElement).querySelector(`[data-board="${to}"]`) as HTMLElement | null)?.focus();
  };
  const chosen = pick && pick !== DETECT ? pick : null;
  return (
    <>
      <p class="muted setup-step">{t("setup.step", { n: 1, of: 2, name: t("install.step.board") })}</p>
      <p class="muted" style={{ margin: "0 0 12px" }}>{t("install.board.body")}</p>
      <div class="fld" style={{ margin: "0 0 10px" }}>
        <label for="df-i-search">{t("install.search")}</label>
        <input id="df-i-search" type="search" value={query} placeholder={t("install.search.hint")} onInput={(e) => onQuery((e.target as HTMLInputElement).value)} />
      </div>
      {list?.some((b) => b.builtin) && <div class="alert warn" role="status"><Icon name="information-outline" />{t("install.board.offline")}</div>}
      {!list ? <p class="muted" role="status">{t("common.loading")}</p> : (
        <div class="bgrid thumbs" role="radiogroup" aria-label={t("install.step.board")} onKeyDown={key}>
          <button class="bcard" role="radio" data-board={DETECT} aria-checked={pick === DETECT} tabIndex={!pick || pick === DETECT ? 0 : -1} onClick={() => onPick(DETECT)}>
            <span class="gl"><Icon name="magnify" size={40} /></span>
            <h4>{t("install.detect.title")}</h4>
            <span class="spec">{t("install.detect.hint")}</span>
          </button>
          {list.map((b) => (
            <button class="bcard" role="radio" data-board={b.id} aria-checked={pick === b.id} tabIndex={pick === b.id ? 0 : -1} onClick={() => onPick(b.id)} onDblClick={() => { onPick(b.id); onNext(); }}>
              <span class="gl"><Outline board={b} scale={scale} /></span>
              <h4>{b.name}</h4>
              <span class="spec">{boardFacts(b, t)}</span>
              {b.experimental && <span class="chip warn" style={{ justifySelf: "start" }}>{t("install.experimental")}</span>}
            </button>
          ))}
        </div>
      )}
      {pick === DETECT && <Detect onProbe={onProbe} />}
      {list?.some((b) => b.id === chosen && b.experimental) && <div class="alert warn" role="status"><Icon name="information-outline" />{t("install.experimental.what")}</div>}
    </>
  );
}

function boardFacts(b: InstallBoard, t: ReturnType<typeof useApp>["t"]): string {
  const cm = b.mm && b.diagonal_in ? t("board.glass", { cm: `${(b.mm[0] / 10).toFixed(1)} × ${(b.mm[1] / 10).toFixed(1)}`, inch: b.diagonal_in.toFixed(1) }) : null;
  return [b.chip, cm, b.px && t("board.px", { w: b.px[0], h: b.px[1] }), b.shape === "round" ? t("board.round") : null, b.touch ? t("board.touch") : t("board.no_touch")].filter(Boolean).join(" · ");
}

/** The glass as an outline at the common scale (a picture of the board is not on file). */
function Outline({ board, scale }: { board: InstallBoard; scale: number }) {
  const [w, h] = board.mm ?? [40, 30];
  return <span class="inst-glass" aria-hidden="true" style={{ width: Math.max(16, w * scale), height: Math.max(16, h * scale), borderRadius: board.shape === "round" ? "50%" : 4 }} />;
}

/** The probe identifies the board on the install page; the notice says what it sends. */
function Detect({ onProbe }: { onProbe: () => void }) {
  const { t } = useApp();
  return (
    <div class="inst-detect" style={{ margin: "4px 0 12px" }}>
      <p class="fine" style={{ margin: "0 0 8px" }}>{t("install.detect.notice")}</p>
      <button class="btn" onClick={onProbe}>{t("install.detect.probe")}</button>
    </div>
  );
}

/**
 * Where help is (display-fleet HA-86): the install page's Get help makes the support link, because the setup session lives in that
 * browser; Home Assistant holds no key and makes no link. The page is linked without the install token.  @req HA-86
 */
function NeedHelp({ page }: { page: string | null }) {
  const { t } = useApp();
  return (
    <section class="fine" style={{ marginTop: 16 }} aria-label={t("install.help.title")}>
      <b>{t("install.help.title")}</b> {t("install.help.text")}{" "}
      {page && <><a href={page} target="_blank" rel="noopener noreferrer">{t("install.help.page")}</a>{" · "}</>}
      <a href={FORUM} target="_blank" rel="noopener noreferrer">{t("install.help.forum")}</a>
    </section>
  );
}

/** What comes after the install, all optional. */
function AfterUp({ panelId, design, designs }: { panelId: string; design?: Design | null; designs: Design[] }) {
  const { t, api, toast } = useApp();
  const [panel, setPanel] = useState<Panel | null>(null);
  const [designId, setDesignId] = useState("");
  const [shown, setShown] = useState(false);
  useEffect(() => {
    let off: (() => void) | undefined;
    let live = true;
    api.subscribePanels((all) => live && setPanel(all.find((p) => p.panel_id === panelId) ?? null)).then((u) => (live ? (off = u) : u()));
    return () => { live = false; off?.(); };
  }, [api, panelId]);
  const show = async () => {
    try {
      await api.assign(designId, [panelId]);
      setShown(true);
    } catch (e: any) {
      toast(t("common.error", { reason: e?.message ?? String(e) }));
    }
  };
  return (
    <section style={{ marginTop: 16 }} aria-live="polite">
      <h3 class="sect">{t("install.after.title")}</h3>
      {design && <p class="fine">{t("install.design_fixed", { design: design.name })}</p>}
      {!panel && <p class="muted">{t("install.after.waiting")}</p>}
      {panel && (
        <>
          <p><Icon name="check-circle" /> {t("install.after.up", { name: panel.name })}</p>
          {!design && designs.length > 0 && (
            <div class="row" style={{ gap: 12, flexWrap: "wrap", alignItems: "end" }}>
              <div class="fld grow" style={{ minWidth: 180 }}>
                <label for="df-i-design">{t("install.after.design")}</label>
                <select id="df-i-design" value={designId} onChange={(e) => { setShown(false); setDesignId((e.target as HTMLSelectElement).value); }}>
                  <option value="">{t("install.after.leave")}</option>
                  {designs.map((d) => <option value={d.id}>{d.name}</option>)}
                </select>
              </div>
              <button class="btn" disabled={!designId || shown} onClick={show}>{shown ? t("install.after.shown") : t("install.after.show")}</button>
            </div>
          )}
          <p class="fine">
            {t("install.after.room")}{" "}
            {panel.device_id && <a href={`/config/devices/device/${panel.device_id}`} target="_top">{t("panels.device")}</a>}
          </p>
          {/* Board-settings confirmation (the LumiLang board-confirm change) goes here, after the panel is up. */}
        </>
      )}
    </section>
  );
}
