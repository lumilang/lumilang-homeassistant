/* "Create your own with AI" (display-fleet HA-58): the person describes the screen, and their own conversation agent,
 * with LumiLang's LLM API (ai.py), drafts it. Nothing is sent before they ask (HA-18); the draft is one undoable
 * edit of the design's pages, added after the person's own unless they say replace, and made only of entities Home
 * Assistant has.  @req HA-58 HA-80 HA-172 */
import { useEffect, useState } from "preact/hooks";
import type { ActionSeq, Board, Page, Tile } from "../api/types";
import { apiError } from "../api/ws";
import { useApp } from "../context";
import { newTile } from "../model/tiles";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";

interface Agent { id: string; name: string }
/** The answer's shape, as ai.py's prompt describes a spec. */
const EXAMPLE = '{"pages": [{"title": "Living room", "tiles": [{"entity": "light.living_room", "size": "1x1"}]}]}';

type States = Record<string, unknown>;
const ICON = /^mdi:[a-z0-9-]+$/;

const SWITCH = ["turn_on", "turn_off", "toggle"];
/** What an answer's action may do, by domain: nothing that unlocks, opens or disarms, and nothing whose reach Home
 * Assistant cannot tell (a script, a scene, a button). A list of what is allowed, never of what is not. */
const MAY: Record<string, string[]> = {
  light: SWITCH, switch: SWITCH, input_boolean: SWITCH, fan: SWITCH, humidifier: SWITCH,
  media_player: [...SWITCH, "media_play_pause", "media_next_track", "media_previous_track", "volume_set"],
  climate: ["set_temperature", "set_hvac_mode"], cover: ["close_cover", "stop_cover"], valve: ["close_valve", "stop_valve"],
  lock: ["lock"], alarm_control_panel: ["alarm_arm_home", "alarm_arm_away", "alarm_arm_night", "alarm_arm_vacation"],
};
const AIMS = ["entity_id", "device_id", "area_id", "floor_id", "label_id"];
/** A cover that shades: every other one (a garage, a gate, a door, a window, one without a kind) opens the home. */
const SHADES = ["awning", "blind", "curtain", "damper", "shade", "shutter"];

/** Whether a tap on this device's own tile can open the home or disarm it (what HA-103 asks about). */
export function opensHome(id: string, states: States): boolean {
  const domain = id.split(".")[0], kind = (states[id] as { attributes?: { device_class?: string } })?.attributes?.device_class;
  return domain === "lock" || domain === "alarm_control_panel" || domain === "valve" || (domain === "cover" && !SHADES.includes(kind ?? ""));
}

/** An action list an answer may bring: each step one literal action of `MAY` on an existing entity of its own domain.
 * Anything else is dropped, never run on a tap. */
function actionsOf(v: unknown, states: States): ActionSeq | undefined {
  if (!Array.isArray(v) || !v.length) return undefined;
  const ok = v.every((s) => {
    const id = s?.target?.entity_id;
    const [domain, service] = typeof s?.action === "string" ? s.action.split(".") : [];
    return typeof id === "string" && id in states && domain === id.split(".")[0] && !!MAY[domain]?.includes(service)
      && !AIMS.some((k) => k in (s.data ?? {}))
      && Object.keys(s).every((k) => ["action", "target", "data"].includes(k)) && Object.keys(s.target).length === 1
      && !JSON.stringify(s).includes("{{") && !JSON.stringify(s).includes("{%");
  });
  return ok ? (v as ActionSeq) : undefined;
}

/** The name, icon, tap and hold of an answer's tile, each only where the design can keep it. */
function ownOf(x: any, states: States): Partial<Tile> {
  const out: Partial<Tile> = {};
  if (typeof x?.name === "string" && x.name.trim()) out.name = x.name.trim().slice(0, 60);
  if (typeof x?.icon === "string" && ICON.test(x.icon)) out.icon = x.icon;
  const tap = x?.tap === "toggle" || x?.tap === "none" ? x.tap : actionsOf(x?.tap, states);
  if (tap !== undefined) out.tap = tap;
  const hold = x?.hold === "more_info" || x?.hold === "none" ? x.hold : Number.isInteger(x?.hold?.page) && x.hold.page >= 1 ? { page: x.hold.page as number } : actionsOf(x?.hold, states);
  if (hold !== undefined) out.hold = hold;
  return out;
}

const pageHold = (t: Tile): number | null => (t.hold && typeof t.hold === "object" && !Array.isArray(t.hold) ? t.hold.page : null);
/** `t` with the page its hold opens moved by `to`; a page `to` does not know loses the hold. */
function movedHold(t: Tile, to: (page: number) => number | undefined): Tile {
  const n = pageHold(t);
  if (n === null) return t;
  const { hold: _, ...rest } = t;
  const at = to(n);
  return at === undefined ? rest : { ...rest, hold: { page: at } };
}

/** The design's pages with a draft in them. Added: after the person's own, which stay as they are (a design without a
 * tile takes the draft alone). Replaced: the draft alone, a device the person had already named, given an icon or a tap
 * keeping those, and one that opens the home keeping the tap and hold it had, the usual ones too. */
export function withDraft(pages: Page[], draft: Page[], replace: boolean, states: States = {}): Page[] {
  if (!pages.some((p) => p.tiles.length)) return draft;
  if (!replace) return [...pages, ...draft.map((p) => ({ ...p, tiles: p.tiles.map((t) => movedHold(t, (n) => n + pages.length)) }))];
  const had = new Map<string, Partial<Tile>>();
  for (const t of pages.flatMap((p) => p.tiles)) {
    if (!t.entity) continue;
    const { name, icon, tap, hold } = t;
    // A hold that opens a page is left behind: the pages it counted are gone.
    const own = { name, icon, tap, ...(t.hold && pageHold(t) === null ? { hold } : {}) };
    had.set(t.entity, { ...had.get(t.entity), ...Object.fromEntries(Object.entries(own).filter(([, v]) => v !== undefined)) });
  }
  return draft.map((p) => ({ ...p, tiles: p.tiles.map((t): Tile => {
    const own = had.get(t.entity ?? "");
    if (!own || !opensHome(t.entity!, states)) return { ...t, ...own };
    const { tap: _, hold: __, ...rest } = t;
    return { ...rest, ...own };
  }) }));
}

/** A draft's pages from an agent's answer: the first JSON object in it with `pages` (or `tiles`), only entities that exist. */
export function draftOf(answer: string, states: Record<string, unknown>): Page[] | null {
  for (let i = answer.indexOf("{"); i >= 0; i = answer.indexOf("{", i + 1)) {
    for (let j = answer.lastIndexOf("}"); j > i; j = answer.lastIndexOf("}", j - 1)) {
      let spec: any;
      try { spec = JSON.parse(answer.slice(i, j + 1)); } catch { continue; }
      const pages: any[] = Array.isArray(spec?.pages) ? spec.pages : Array.isArray(spec?.tiles) ? [{ title: spec.title, tiles: spec.tiles }] : [];
      const made: Page[] = pages.map((p) => ({
        ...(typeof p?.title === "string" ? { title: p.title } : {}),
        tiles: (Array.isArray(p?.tiles) ? p.tiles : []).flatMap((x: any): Tile[] => {
          const id = typeof x === "string" ? x : x?.entity;
          if (typeof id !== "string" || !(id in states)) return [];
          const size = typeof x === "object" && ["1x1", "2x1", "2x2"].includes(x.size) ? { size: x.size } : {};
          // A device that can open the home comes without a tap or a hold: only the person gives it one.
          const off = opensHome(id, states) ? { tap: "none" as const, hold: "none" as const } : {};
          return [{ ...newTile(id, states[id] as any), ...size, ...ownOf(x, states), ...off }];
        }),
      }));
      // A page without a known device is left out; a hold's page follows the pages that are left.
      const left = made.flatMap((p, i) => (p.tiles.length ? [i + 1] : []));
      const out = made.filter((p) => p.tiles.length).map((p) => ({ ...p, tiles: p.tiles.map((t) => movedHold(t, (n) => (left.indexOf(n) >= 0 ? left.indexOf(n) + 1 : undefined))) }));
      if (out.length) return out;
    }
  }
  return null;
}

/** The person's own conversation agents (HA's own answers intents, not designs); null until listed. */
export function useAgents() {
  const { hass } = useApp();
  const [agents, setAgents] = useState<Agent[] | null>(null);
  const [agent, setAgent] = useState("");
  useEffect(() => {
    hass.callWS<{ agents: Agent[] }>({ type: "conversation/agent/list", language: hass.language })
      .then((r) => {
        const own = (r?.agents ?? []).filter((x) => x.id !== "conversation.home_assistant" && x.id !== "homeassistant");
        setAgents(own);
        setAgent(own[0]?.id ?? "");
      })
      .catch(() => setAgents([]));
  }, []);
  return { agents, agent, setAgent };
}

/** One wish to the agent: a draft's pages, or the words to tell the person. Nothing else is sent or kept. @req HA-185 */
export function useAsk(name: string, board: Board, agent: string) {
  const { hass, t } = useApp();
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  const ask = async (what: string): Promise<Page[] | null> => {
    setBusy(true);
    setSaid(null);
    const prompt = `${t("ai.prompt", { name, w: String(board.w), h: String(board.h), what: what.trim() })} ${EXAMPLE}`;
    try {
      const r = await hass.callWS<{ response?: { speech?: { plain?: { speech?: string } } } }>({ type: "conversation/process", text: prompt, agent_id: agent, language: hass.language });
      const answer = r?.response?.speech?.plain?.speech ?? "";
      const pages = draftOf(answer, hass.states);
      if (!pages) setSaid(t("ai.no_draft", { answer: answer.slice(0, 300) || "…" }));
      return pages;
    } catch (e) {
      setSaid(t("ai.failed", { reason: (await apiError(hass, e)).message }));
      return null;
    } finally {
      setBusy(false);
    }
  };
  return { ask, busy, said, clear: () => setSaid(null) };
}

/** One quiet line: the person's own assistant (Claude Code, ChatGPT) through MCP, offered whether or not Home Assistant
 * has an AI. Where one is already connected it will lead to the start prompt of the design (the hand-off, not built). */
export function OwnAi({ onOpen }: { onOpen: () => void }) {
  const { t } = useApp();
  return <p class="muted own-ai"><span>{t("ai.own_ask")}</span> <button type="button" class="btn text" onClick={onOpen}>{t("ai.own_connect")}</button></p>;
}

export function AiSheet({ name, board, filled, onDraft, onClose, onLink }: { name: string; board: Board; /** The design has tiles of its own: the person says where the draft goes. */ filled?: boolean; onDraft: (pages: Page[], replace: boolean) => void; onClose: () => void; onLink?: () => void }) {
  const { t } = useApp();
  const { agents, agent, setAgent } = useAgents();
  const [text, setText] = useState("");
  const [replace, setReplace] = useState(false);
  const { ask: wish, busy, said } = useAsk(name, board, agent);
  const ask = async () => {
    const pages = await wish(text);
    if (pages) { onDraft(pages, replace); onClose(); }
  };
  const none = agents !== null && agents.length === 0;
  return (
    <Dialog title={t("ai.title")} onClose={onClose} footer={<>
      <button class="btn text" onClick={onClose}>{t("ai.later")}</button>
      <button class="btn" disabled={busy || none || !text.trim() || !agent} onClick={ask}>{busy ? t("ai.drafting") : t("ai.draft")}</button>
    </>}>
      <p class="muted" style={{ marginTop: 0 }}>{t("ai.body")}</p>
      {none ? (
        <>
          <div class="alert" role="status"><Icon name="information-outline" /><span>{t("ai.no_agent")}</span></div>
          {onLink && (
            <>
              <p class="muted">{t("ai.external")}</p>
              <button class="btn" onClick={onLink}>{t("ai.connect")}</button>
            </>
          )}
        </>
      ) : (
        <>
          {agents && agents.length > 1 && (
            <div class="fld">
              <label for="df-ai-agent">{t("ai.agent")}</label>
              <select id="df-ai-agent" value={agent} onChange={(e) => setAgent((e.target as HTMLSelectElement).value)}>
                {agents.map((a) => <option value={a.id}>{a.name}</option>)}
              </select>
            </div>
          )}
          <div class="fld">
            <label for="df-ai-text">{t("ai.what")}</label>
            <textarea id="df-ai-text" rows={4} value={text} placeholder={t("ai.placeholder")} onInput={(e) => setText((e.target as HTMLTextAreaElement).value)} />
          </div>
          <p class="fine">{t("ai.guarded")}</p>
          {filled && (
            <div class="fld" role="radiogroup" aria-label={t("ai.into")}>
              <span>{t("ai.into")}</span>
              {[false, true].map((r) => (
                <label class="chk"><input type="radio" name="df-ai-into" checked={replace === r} onChange={() => setReplace(r)} />{t(r ? "ai.replace" : "ai.add")}</label>
              ))}
            </div>
          )}
          {onLink && <OwnAi onOpen={onLink} />}
        </>
      )}
      {said && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{said}</span></div>}
    </Dialog>
  );
}
