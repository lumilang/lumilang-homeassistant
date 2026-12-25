import { useEffect, useState } from "preact/hooks";
import type { Design, InstallLink, Panel } from "../api/types";
import { useApp } from "../context";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";

const FORUM = "https://community.home-assistant.io/c/third-party/15";

/**
 * "Install a panel" (journey.md §5): a one-time link to the install page, which carries everything but the Wi-Fi
 * password. Home Assistant asks for no board — the page picks or detects it — and design and room come once the panel
 * is on.  @req HA-84
 */
export function InstallDialog({ onClose, design, designs, replacePanel }: { onClose: () => void; design?: Design | null; designs: Design[]; replacePanel?: string }) {
  const { t, api, hass } = useApp();
  const [attempt, setAttempt] = useState(0);
  const [link, setLink] = useState<InstallLink | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!attempt) return;  // a link mints a broker login and restarts the add-on: never on opening the dialog
    let live = true;
    setErr(null);
    // `detect` instead of a board: a board in the link hides the install page's own chooser.
    api
      .installLink({ detect: true, ...(design ? { design_id: design.id, area_id: design.area_id ?? null } : {}), ...(replacePanel ? { replace_panel_id: replacePanel } : {}) })
      .then((l) => live && setLink(l))
      .catch((e) => live && setErr(e?.message ?? String(e)));
    return () => { live = false; };
  }, [attempt]);
  const making = attempt > 0 && !link && !err;
  const until = link ? new Date(link.expires * 1000).toLocaleTimeString(hass.locale?.language ?? hass.language, { hour: "2-digit", minute: "2-digit" }) : "";
  return (
    <Dialog
      title={t("install.title")}
      onClose={onClose}
      wide
      footer={link ? (
        <>
          <button class="btn text" onClick={onClose}>{t("common.close")}</button>
          <span class="grow" />
          <a class="btn" href={link.url} target="_blank" rel="noopener noreferrer">
            <Icon name="open-in-new" />{t("install.open")}
          </a>
        </>
      ) : (
        <>
          <button class="btn text" onClick={onClose}>{t("common.cancel")}</button>
          <span class="grow" />
          <button class="btn" disabled={making} onClick={() => setAttempt(attempt + 1)}>{making ? t("install.making") : t("install.make")}</button>
        </>
      )}
    >
      <p class="muted" style={{ margin: "0 0 12px" }}>{t("install.body")}</p>
      <ol class="steps">
        <li>{t("install.step1")}</li>
        <li>{t("install.step2")}</li>
      </ol>
      <p class="fine" style={{ margin: "4px 0 0" }}>{t("install.fine")}{link && <> {t("install.expires", { time: until })}</>}</p>
      {link?.broker_restart && <div class="alert warn" style={{ marginTop: 12 }}><Icon name="information-outline" />{t("install.broker_restart")}</div>}
      {err && <div class="alert err" role="alert" style={{ marginTop: 12 }}><Icon name="alert-circle-outline" />{t("install.failed", { reason: err })}</div>}
      {link && <AfterUp panelId={link.panel_id} design={design} designs={designs} />}
      <NeedHelp page={link ? link.url.split("#")[0].split("?")[0] : null} />
    </Dialog>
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
