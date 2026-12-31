import { useEffect, useRef, useState } from "preact/hooks";
import type { Fleet, FoundPanel, Panel, Reach } from "../api/types";
import { useApp } from "../context";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { InstallDialog } from "./InstallDialog";
import { AddDialog, PendingRow } from "./Panels";

/** How long the panel may take to show up before the dialog says what to do: it asks the network for 10 s. */
export const HELP_AFTER = 15000;

/** "Add a panel": is LumiLang on it, what to do on the panel, its code, done. A panel that waits already is where it
 * starts, and one that appears meanwhile opens its code form by itself.  @req HA-291 */
export function AddPanel({ fleet, onDesign, onClose }: { fleet: Fleet | null; onDesign?: (p: Panel) => void; onClose: () => void }) {
  const { api, t } = useApp();
  const found = (fleet?.found ?? []).filter((f) => f.heard && (f.state === "waiting" || f.state === "connecting"));
  const ready = found.filter((f) => f.state === "waiting");
  const [step, setStep] = useState<"have" | "install" | "look">(ready.length ? "look" : "have");
  const [picked, setPicked] = useState<FoundPanel | null>(ready.length === 1 ? ready[0] : null);
  const [left, setLeft] = useState<string[]>([]); // the ones a person went back from: they open no more by themselves
  const [done, setDone] = useState<{ id: string; name: string; again?: boolean } | null>(null);
  const [reach, setReach] = useState<Reach | null>(null);
  const [late, setLate] = useState(false);
  useEffect(() => void api.panelReach?.().then(setReach).catch(() => {}), [api]);
  useEffect(() => {
    if (step !== "look" || found.length) return setLate(false);
    const timer = setTimeout(() => setLate(true), HELP_AFTER);
    return () => clearTimeout(timer);
  }, [step, !found.length]);
  const alone = step === "look" && !picked && !done && ready.length === 1 && !left.includes(ready[0].panel_id) ? ready[0] : null;
  useEffect(() => { if (alone) setPicked(alone); }, [alone?.panel_id]);

  if (done) {
    const panel = fleet?.panels.find((p) => p.panel_id === done.id);
    const online = panel?.status === "online";
    return (
      <Dialog key="done" title={t(done.again ? "guide.again" : "guide.done", { name: panel?.name ?? done.name })} onClose={onClose} footer={<>
        {panel && onDesign && <button class="btn text" onClick={() => { onClose(); onDesign(panel); }}>{t("guide.design")}</button>}
        <button class="btn" autoFocus onClick={onClose}>{t("guide.finish")}</button>
      </>}>
        <p class="row seek" role="status">{online ? <Icon name="check" /> : <span class="wait" aria-hidden="true" />}{t(online ? "guide.online" : "guide.connecting")}</p>
      </Dialog>
    );
  }
  if (picked) {
    const now = found.find((f) => f.panel_id === picked.panel_id) ?? picked;
    return (
      <AddDialog key={`code ${picked.panel_id}`} f={now} onClose={onClose}
        onBack={() => { setLeft([...left, picked.panel_id]); setPicked(null); setStep("look"); }}
        onDone={(name) => setDone({ id: picked.panel_id, name, again: picked.again })}
        note={now.code && !!reach?.others.length && t("guide.others", { names: reach.others.join(", "), n: reach.others.length })} />
    );
  }
  if (step === "have") {
    return (
      <Dialog key="have" title={t("guide.have")} onClose={onClose} footer={<>
        <button class="btn text" onClick={() => setStep("install")}>{t("guide.have_no")}</button>
        <button class="btn" autoFocus onClick={() => setStep("look")}>{t("guide.have_yes")}</button>
      </>}>
        <p style={{ margin: 0 }}>{t("guide.have_hint")}</p>
      </Dialog>
    );
  }
  if (step === "install") return <InstallDialog key="install" onClose={onClose} onBack={() => setStep("have")} onNext={() => setStep("look")} />;
  return (
    <Dialog key="look" title={t(found.length ? "guide.which" : "guide.look")} onClose={onClose} footer={
      <button class="btn text" onClick={() => setStep("have")}>{t("guide.back")}</button>
    }>
      {found.length > 0 ? <div class="card plist">{found.map((f) => <PendingRow f={f} onAdd={() => setPicked(f)} />)}</div> : (
        <ol class="todo">
          <li>{t("guide.do_power")}</li>
          <li>{t("guide.do_wait")}</li>
          <li>{t("guide.do_join")}</li>
        </ol>
      )}
      <p class="row seek" role="status"><span class="wait" aria-hidden="true" />{t("guide.looking")}</p>
      {late && reach && <Help reach={reach} />}
    </Dialog>
  );
}

/** What is true for this home once nothing has shown up: why, and the address to type on the panel. */
function Help({ reach }: { reach: Reach }) {
  const { t } = useApp();
  return (
    <section class="nofind" role="status">
      {reach.problem && <div class="alert warn"><Icon name="alert-circle-outline" /><span>{t(`guide.problem.${reach.problem}`)}</span></div>}
      {reach.address && <>
        <h3>{t("guide.not_found")}</h3>
        <Address address={reach.address} />
        <p class="fine">{t("guide.same_network")}</p>
      </>}
    </section>
  );
}

function Address({ address }: { address: string }) {
  const { t } = useApp();
  const box = useRef<HTMLInputElement>(null);
  const [said, setSaid] = useState<"copied" | "manual" | null>(null);
  const copy = async () => {
    box.current?.select();
    try {
      if (!navigator.clipboard?.writeText) throw new Error("no clipboard");
      await navigator.clipboard.writeText(address);
      setSaid("copied");
    } catch { // a page over plain http may not write there: the address is selected
      setSaid("manual");
    }
  };
  return (
    <div class="fld address">
      <label for="df-reach">{t("guide.type")}</label>
      <div class="row">
        <input id="df-reach" ref={box} readOnly value={address} onFocus={(e) => (e.target as HTMLInputElement).select()} />
        <button class="btn out" onClick={copy}><Icon name={said === "copied" ? "check" : "content-copy"} />{t(said === "copied" ? "link.copied" : "link.copy_address")}</button>
      </div>
      {said === "manual" && <p class="fine" role="status">{t("guide.copy_manual")}</p>}
    </div>
  );
}
