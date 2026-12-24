import { useEffect, useState } from "preact/hooks";
import type { Diagnostics as Result, SetupData } from "../api/types";
import { useApp } from "../context";
import type { Key } from "../i18n";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { statusLine } from "./PanelRow";

type Level = "ok" | "warn" | "err";
const ICON: Record<Level, string> = { ok: "check-circle", warn: "alert-circle-outline", err: "alert-circle-outline" };

/** The one thing to do about a check, next to it: a link in this app, or a Home Assistant page. */
type Act = { label: string; href?: string; top?: boolean; run?: () => void };
function Check({ level, text, fix, act }: { level: Level; text: string; fix?: string; act?: Act }) {
  return (
    <div class={`check ${level}`}>
      <Icon name={ICON[level]} />
      <span class="grow">{text}{fix && <span class="fine" style={{ display: "block" }}>{fix}</span>}</span>
      {act && (act.href
        ? <a class="btn text" href={act.href} target={act.top ? "_top" : undefined}>{act.label}</a>
        : <button class="btn text" onClick={act.run}>{act.label}</button>)}
    </div>
  );
}

/** "Delete what this Home Assistant sent": every setup record an earlier release made when identifying a board, at once. */
function SetupDataDialog({ data, onClose, onSaved }: { data: SetupData; onClose: () => void; onSaved: (d: SetupData) => void }) {
  const { api, t } = useApp();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<SetupData | null>(null);
  const remove = () => {
    setBusy(true);
    setErr(null);
    api.deleteSetupData!()
      .then((d) => { onSaved(d); setDone(d); })
      .catch((e) => setErr(e?.message ?? String(e)))
      .finally(() => setBusy(false));
  };
  return (
    <Dialog
      title={t("setup_data.title")}
      onClose={onClose}
      footer={done
        ? <button class="btn" onClick={onClose}>{t("common.close")}</button>
        : <><button class="btn text" onClick={onClose}>{t("common.cancel")}</button><button class="btn" onClick={remove} disabled={busy}>{t("setup_data.delete")}</button></>}
    >
      {done
        ? <p role="status">{t(done.failed ? "setup_data.deleted_pending" : "setup_data.deleted", { deleted: done.deleted ?? 0, failed: done.failed ?? 0 })}</p>
        : <p>{t("setup_data.explain", { n: data.sent })}</p>}
      {err && <div class="alert err" role="alert"><Icon name="alert-circle-outline" />{t("common.error", { reason: err })}</div>}
    </Dialog>
  );
}

/** Displays → Panels → Diagnostics (docs/user-journeys.md §9): each check with its fix, and the lot as a download. */
export function Diagnostics() {
  const { api, t, hass, navigate } = useApp();
  const lang = hass.locale?.language ?? hass.language;
  const [result, setResult] = useState<Result | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [setupOpen, setSetupOpen] = useState(false);
  const run = () => {
    setResult(null);
    setErr(null);
    api.diagnostics().then(setResult).catch((e) => setErr(e?.message ?? String(e)));
  };
  useEffect(run, [api]);
  const download = () => {
    const body = { ...result, browser: { agent: navigator.userAgent, dpr: devicePixelRatio, language: lang }, at: new Date().toISOString() };
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(body, null, 2)], { type: "application/json" }));
    a.download = "lumilang-diagnostics.json";
    a.click();
    URL.revokeObjectURL(a.href);
  };
  const about = result?.integration;
  const waiting = result?.found.filter((f) => f.state === "waiting" && f.heard && !f.ignored).length ?? 0;
  return (
    <div class="pad">
      <div class="row diag-acts" style={{ marginBottom: 16, justifyContent: "flex-end", flexWrap: "wrap" }}>
        <button class="btn text" onClick={run} disabled={!result && !err}>{t("diag.again")}</button>
        <button class="btn" onClick={download} disabled={!result}><Icon name="download" />{t("diag.download")}</button>
      </div>
      {err && <div class="alert err" role="alert"><Icon name="alert-circle-outline" />{t("common.error", { reason: err })}</div>}
      {!result && !err && <div class="muted" aria-busy="true">{t("diag.running")}</div>}
      {result && (
        <div class="card checks-card">
          <Check level="ok" text={about?.sha ? t("diag.version", { version: about.version, ref: about.ref ?? "?", sha: about.sha.slice(0, 7) }) : t("diag.version_hand", { version: about?.version ?? "?" })}
            fix={about?.sha ? undefined : t("diag.version_fix")} />
          {result.brokers.map((b) => b.kind === "ha"
            ? <Check level={b.state === "connected" ? "ok" : "err"} text={t(`diag.ha_broker.${b.state}` as Key)} fix={b.state === "connected" ? undefined : t(`diag.ha_broker_fix.${b.state}` as Key)}
                act={b.state === "connected" ? undefined : { label: t("diag.open_integrations"), href: "/config/integrations/dashboard", top: true }} />
            : <Check level={b.state === "connected" ? "ok" : "err"} text={t(b.state === "connected" ? "diag.fleet_ok" : "diag.fleet_down", { broker: b.broker ?? "" })} />)}
          {result.entries_not_loaded.map((e) => <Check level="err" text={t("diag.not_loaded", { name: e.title, state: e.state })} fix={e.reason ?? undefined} />)}
          {result.panels.length === 0 && <Check level="warn" text={t("diag.no_panels")} act={{ label: t("home.panels"), run: () => navigate("/panels") }} />}
          {result.panels.map((p) => {
            const checks: { level: Level; text: string; fix?: string; act?: Act }[] = [];
            const live: Act = { label: t("panel.mirror"), href: `?mirror=${encodeURIComponent(p.panel_id)}` };
            checks.push({ level: p.status === "online" ? "ok" : "warn", act: p.status === "online" ? undefined : live, text: `${p.name}: ${statusLine({ panel_id: p.panel_id, name: p.name, status: p.status, since: p.since, last_seen: p.last_seen, board: p.board ?? null }, t, lang)}` });
            if (!p.screen) checks.push({ level: "warn", text: t("diag.no_screen", { name: p.name }), fix: t("diag.no_screen_fix"), act: live });
            if (p.refused) checks.push({ level: "err", text: t("diag.refused", { name: p.name, why: p.refused }) });
            if (p.dn === "unreadable") checks.push({ level: "err", text: t("diag.dn_unreadable", { name: p.name, id: p.panel_id }), fix: t("diag.dn_fix") });
            if (p.dn === "ok") checks.push({ level: "ok", text: t("diag.dn_ok", { name: p.name }) });
            return checks.map((c) => <Check {...c} />);
          })}
          {waiting > 0 && <Check level="warn" text={t("home.waiting", { n: waiting })} act={{ label: t("home.waiting_review"), run: () => navigate("/panels") }} />}
          {result.issues.length > 0 && <Check level="warn" text={t("diag.issues", { n: result.issues.length })} fix={t("diag.issues_fix")}
            act={{ label: t("panel.repairs"), href: "/config/repairs", top: true }} />}
          {result.setup_data && api.deleteSetupData && (
            <div class="check ok">
              <Icon name="information-outline" />
              <span class="grow">
                {t("diag.setup_data", { n: result.setup_data.sent })}
                {result.setup_data.undeleted > 0 && <span class="fine" style={{ display: "block" }}>{t("diag.setup_data_pending", { n: result.setup_data.undeleted })}</span>}
              </span>
              {result.setup_data.sent > 0 && <button class="btn text" onClick={() => setSetupOpen(true)}>{t("diag.setup_data_delete")}</button>}
            </div>
          )}
        </div>
      )}
      {setupOpen && result?.setup_data && (
        <SetupDataDialog data={result.setup_data} onClose={() => setSetupOpen(false)} onSaved={(d) => setResult({ ...result, setup_data: d })} />
      )}
    </div>
  );
}
