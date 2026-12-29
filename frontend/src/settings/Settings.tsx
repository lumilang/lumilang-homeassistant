import type { ComponentChildren } from "preact";
import { useEffect, useState } from "preact/hooks";
import type { HomeSettings, SettingsChanges } from "../api/types";
import { useApp } from "../context";
import type { Key } from "../i18n";
import { useDomainTitles } from "../hass";

/** Displays → Settings (HA-157): what every panel shares. Each card saves its own field. */
export function Settings() {
  const { api, t, hass, toast, confirm } = useApp();
  const [s, setS] = useState<HomeSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api.settings!().then(setS).catch((e) => setError(e?.message ?? String(e))); }, [api]);
  const title = useDomainTitles(hass, s?.studio.choices ?? []);
  if (error) return <div class="pad"><div class="alert err" role="alert">{t("common.error", { reason: error })}</div></div>;
  if (!s) return <div class="pad muted" aria-busy="true">{t("common.loading")}</div>;

  const run = async (what: () => Promise<unknown>, done: string) => {
    try {
      await what();
      toast(done);
    } catch (e: any) {
      toast(t("common.error", { reason: e?.message ?? String(e) }));
    }
  };
  const save = (changes: SettingsChanges) => run(async () => setS(await api.setSettings!(changes)), t("settings.saved"));
  const name = (id: string) => hass.states[id]?.attributes?.friendly_name ?? id;
  const url = (field: "ai_url" | "store_url" | "cloud_url", head: Key, help: Key, example: string, extra?: ComponentChildren) => (
    <Card title={t(head)} help={t(help, { example })}>
      {extra}
      <form class="row" onSubmit={(e) => { e.preventDefault(); save({ [field]: (new FormData(e.currentTarget as HTMLFormElement).get(field) as string).trim() }); }}>
        <input class="inp grow" type="url" name={field} aria-label={t(head)} key={s[field]} defaultValue={s[field]} placeholder={example} />
        <button class="btn" type="submit">{t("settings.save")}</button>
      </form>
    </Card>
  );
  const others = Object.keys(hass.states).filter((id) => !s.ask.includes(id) && /^(switch|input_boolean|light|fan|cover|valve|lock|button|input_button|script|scene|automation)\./.test(id)).sort((a, b) => name(a).localeCompare(name(b)));
  const toggle = (list: string[], one: string) => (list.includes(one) ? list.filter((x) => x !== one) : [...list, one]);
  const reset = async () => {
    if (!(await confirm({ title: t("settings.identity.reset"), body: t("settings.identity.confirm", { count: s.assistant_links }), ok: t("settings.identity.reset"), cancel: t("common.cancel"), danger: true }))) return;
    await run(async () => { await api.resetIdentity!(); setS(await api.settings!()); }, t("settings.identity.done"));
  };
  const remove = async () => {
    if (!(await confirm({ title: t("settings.records.delete"), body: t("settings.records.confirm"), ok: t("settings.records.delete"), cancel: t("common.cancel"), danger: true }))) return;
    try {
      const done = await api.deleteRecords!();
      setS(await api.settings!());
      toast(t(done.failed ? "settings.records.pending" : "settings.records.done", { deleted: done.deleted, failed: done.failed }));
    } catch (e: any) {
      toast(t("common.error", { reason: e?.message ?? String(e) }));
    }
  };

  return (
    <div class="pad settings">
      <p class="fine">{t("settings.every")}</p>
      <Card title={t("settings.ask")} help={t("settings.ask.help")}>
        {s.ask.map((id) => (
          <div class="row" key={id}>
            <span class="grow">{name(id)}</span>
            <button class="btn text" aria-label={t("settings.ask.remove_name", { name: name(id) })} onClick={() => save({ ask: s.ask.filter((x) => x !== id) })}>{t("settings.ask.remove")}</button>
          </div>
        ))}
        <select class="inp" aria-label={t("settings.ask.add")} value="" onChange={(e) => { const id = (e.currentTarget as HTMLSelectElement).value; if (id) save({ ask: [...s.ask, id] }); }}>
          <option value="">{t("settings.ask.add")}</option>
          {others.map((id) => <option value={id}>{`${name(id)} (${id})`}</option>)}
        </select>
      </Card>
      {url("ai_url", "settings.ai", "settings.ai.help", "https://lumilang.ai/mcp/anonymous", <><p class="fine">{t("settings.ai.agents", { agents: s.agents.join(", ") || "-" })}</p>
        {/* Assist talks to Home Assistant's own agent until an assistant uses an agent with LumiLang; null: not readable, so the step stays. */}
        {!s.assistants?.length && <p class="fine" role="note">{t("settings.ai.assistant")}</p>}</>)}
      {url("cloud_url", "settings.cloud", "settings.cloud.help", "https://cloud.example.ts.net")}
      {url("store_url", "settings.store", "settings.store.help", "https://store.example.ts.net")}
      <Card title={t("settings.firmware")} help={t("settings.firmware.help")}>
        <label class="row"><input type="checkbox" checked={s.firmware_feed} onChange={() => save({ firmware_feed: !s.firmware_feed })} />{t("settings.firmware.allow")}</label>
      </Card>
      <Card title={t("settings.studio")} help={t("settings.studio.help")}>
        <label class="row"><input type="checkbox" checked={s.studio.allowed} onChange={() => save({ studio: { allowed: !s.studio.allowed, domains: s.studio.domains } })} />{t("settings.studio.allow")}</label>
        <div class="types" role="group" aria-label={t("settings.studio.types")}>
          <span class="fine">{t("settings.studio.types")}</span>
          {s.studio.choices.map((d) => (
            <label class="row" key={d}><input type="checkbox" checked={s.studio.domains.includes(d)} onChange={() => save({ studio: { allowed: s.studio.allowed, domains: toggle(s.studio.domains, d) } })} />{title(d)}</label>
          ))}
        </div>
      </Card>
      <Card title={t("settings.identity")} help={t("settings.identity.help")}>
        <div class="row"><span class="grow">{t("settings.identity.links", { count: s.assistant_links })}</span><button class="btn out" onClick={reset}>{t("settings.identity.reset")}</button></div>
      </Card>
      <Card title={t("settings.records")} help={t("settings.records.help")}>
        <div class="row">
          <span class="grow">{t("settings.records.count", { sent: s.records.sent, undeleted: s.records.undeleted })}</span>
          <button class="btn out" disabled={!s.records.sent && !s.records.undeleted} onClick={remove}>{t("settings.records.delete")}</button>
        </div>
      </Card>
    </div>
  );
}

export function Card({ title, help, children }: { title: string; help?: string; children: ComponentChildren }) {
  return (
    <section class="card scard" aria-label={title}>
      <h2 class="sect">{title}</h2>
      {help && <p class="fine">{help}</p>}
      {children}
    </section>
  );
}
