/* LumiLang's browser panel: the sidebar page (/lumilang?panel=<id>) and the dashboard card.
 * panel.js, wasi.js and render.wasm come from HA at the firmware version it names (lumilang/virtual/bundle). */
/* The LumiLang mark as an icon set, `lumilang:logo`, for the Displays sidebar entry (HA-118): every page loads this
 * module without awaiting it, as for HACS's set: should the sidebar draw before it ran, the entry stays blank until the
 * page is reloaded. The small mark (L and firefly) of lumilang/private-brand 0015. */
const MARK = "M12 8H44V43C33.51 43 25 51.51 25 62C25 72.49 33.51 81 44 81C54.49 81 63 72.49 63 62H90V92H12Z"
    + "M55 62C55 68.08 50.08 73 44 73C37.92 73 33 68.08 33 62C33 55.92 37.92 51 44 51C50.08 51 55 55.92 55 62Z";
window.customIcons = window.customIcons || {};
window.customIcons.lumilang = {
    getIcon: async (name) => (name === "logo" ? { path: MARK, viewBox: "1 0 100 100" } : undefined),
    getIconList: async () => [{ name: "logo", keywords: ["lumilang", "displays"] }],
};
const KEY = "lumilang_panel_id";
const WS = { connect: "lumilang/virtual/connect", publish: "lumilang/virtual/publish",
    mirror: "lumilang/virtual/mirror", bundle: "lumilang/virtual/bundle", resend: "lumilang/panels/resend", size: "lumilang/virtual/size" };
const FIRST_FRAME_MS = 10000;   // a live view with a screen to show and no frame by then says why it may be
const PARK_MS = 5 * 60 * 1000;   // a panel whose card is gone stays running this long, for the card that comes back
/* What went wrong, in words: Home Assistant's HTTP API rejects with { error, status_code, body }.  @req HA-306 */
const reasonOf = (e) => e?.body?.message || e?.message || (typeof e?.error === "string" ? e.error : e instanceof Object ? JSON.stringify(e) : String(e));
const NODES = 200;       // how many widgets a page here may hold, said in the announce: what the larger boards take  @req HA-306
const LOST_MS = 30000;   // without Home Assistant this long, the glass is taken away
const TEXT = fetch(Object.assign(new URL("text.json", import.meta.url), { search: new URL(import.meta.url).search })).then((r) => r.json());   // the module's ?v=: HA serves this folder cached for a month
const beside = (name) => Object.assign(new URL(name, import.meta.url), { search: new URL(import.meta.url).search }).href;
let fit = null;   // card.js once loaded: a LumiLang screen as a card, and what suits a home (HA-110)
const CARD = import(beside("card.js")).then((m) => (fit = m));
CARD.catch(() => {});   // each user of it says so itself; without this the page logs it as lost
const LINKS = import(beside("picture_links.js"));   // which linked pictures are asked for (HA-170)
let links = null;
LINKS.then((m) => (links = m)).catch(() => {});
const PICTURE_CODES = { source: 1, refused: 1, ended: 1, unreachable: 1, insecure: 1, format: 1, address: 1, many: 1, panel: 1 };
const bundles = new Map();
const gpus = new Map();
const lists = new Map();
const parked = new Set();

function load(url) {
    if (!bundles.has(url)) {
        const wasm = fetch(`${url}render.wasm`).then((r) => r.arrayBuffer()).then((b) => WebAssembly.compile(b));
        bundles.set(url, Promise.all([import(`${url}panel.js`), wasm]));
        bundles.get(url).catch(() => bundles.delete(url));
    }
    return bundles.get(url);
}

/* The bundle's draw_mode.js where it carries the GPU drawing modes (WEB-109), else null: the glass is pixel-exact. */
function gpuOf({ url, drawing_modes: carried }) {
    if (!gpus.has(url)) gpus.set(url, carried ? import(`${url}draw_mode.js`).catch(() => null) : null);
    return gpus.get(url);
}

/* render.list.wasm, fetched only once a mode other than Pixel-exact is chosen; null when it can't be had. */
function listOf(url) {
    if (!lists.has(url)) {
        const module = fetch(`${url}render.list.wasm`).then((r) => (r.ok ? r.arrayBuffer() : null)).then((b) => b && WebAssembly.compile(b)).catch(() => null);
        module.then((got) => { if (!got) lists.delete(url); });
        lists.set(url, module);
    }
    return lists.get(url);
}

/* A card's panel outlives the card for PARK_MS: its instance, relay subscription and last frame wait in `parked`, and the next
 * card of the same panel, size and firmware takes them over, so a page change boots nothing and replays nothing. */
function forget(session) {
    clearTimeout(session.timer);
    session.conn.removeEventListener("ready", session.onReady);
    parked.delete(session);
}

function park(session, canvas, held) {
    if (held) session.panel.touch(...held, false);   // a press whose release this card will not see
    if (!canvas.hidden && canvas.width) {
        session.still = Object.assign(document.createElement("canvas"), { width: canvas.width, height: canvas.height });
        session.still.getContext("2d").drawImage(canvas, 0, 0);
    }
    session.hold = { end: () => forget(session) };   // the relay has let go: nothing left to close
    session.onReady = () => forget(session);   // a reconnected HA connection has not resubscribed it
    session.conn.addEventListener("ready", session.onReady);
    session.timer = setTimeout(() => { forget(session); session.panel.close(); }, PARK_MS);
    parked.add(session);
}

function unpark(match) {
    const found = [...parked].find(match);
    if (found) forget(found);
    return found;
}

/* A hidden tab is a closed socket, parked panels included. */
document.addEventListener("visibilitychange", () => {
    if (document.hidden) for (const session of [...parked]) { forget(session); session.panel.close(); }
});

/* panel.js's transport over the relay: `dn/` in, `up/` out, on the page's own HA connection. `session.hold` is whoever
 * listens now: `end(why)`, and for a live view `status(state)`. */
export function relay(conn, id, type, session) {
    let unsub = null;
    return {
        async connect({ onMessage, onConnect }) {
            unsub = await conn.subscribeMessage((ev) => {
                if (ev.end) {
                    unsub = null;
                    session.hold.end(ev.end);
                } else if (ev.status) {
                    session.status = ev.status;   // a live view's state (virtual.py mirror_status)
                    session.hold.status?.(ev.status);
                } else {
                    for (const [leaf, text] of heard(session, ev.leaf.slice(3), ev.payload)) onMessage(leaf, text);
                }
            }, { type, panel_id: id }, { resubscribe: false });
            onConnect();
        },
        publish(leaf, payload, how) {
            if (type !== WS.connect) return true;   // a mirror says nothing
            if (leaf === "announce") {
                const said = JSON.parse(payload);
                payload = JSON.stringify({ ...said, display: { nodes: NODES, ...said.display } });
            }
            conn.sendMessagePromise({ type: WS.publish, panel_id: id, leaf: `up/${leaf}`, payload,
                retain: Boolean(how?.retain) }).catch(() => {});
            return true;
        },
        close() {
            const u = unsub;
            unsub = null;
            if (u) u().catch(() => {});
        },
    };
}

/* The document on the glass and the page it shows: what a swipe needs to know. Returns the messages for the panel: HA
 * repeats the page it last sent with every value, and only another one turns the page here, as on a board. @req HA-60 */
export function heard(session, leaf, text) {
    const pass = [[leaf, text]];
    if (leaf !== "lumilang/doc" && leaf !== "lumilang/state" && leaf !== "lumilang/patch") return pass;
    let v = null;
    try { v = text ? JSON.parse(text) : null; } catch { return pass; }
    const screen = session.screen ??= { doc: null, page: 0 };
    if (leaf === "lumilang/doc") {
        if (text !== screen.text && screen.sent !== undefined) {   // other content, whatever its id: on the page HA sent for it
            screen.page = screen.sent;
            if (v) pass.push(["lumilang/patch", JSON.stringify({ page: screen.sent })]);
        }
        screen.doc = v;
        screen.text = text;
        session.gate?.of(text);   // not its id: another document can have the same
        session.iconsHeld = links?.iconsHeld(v);
        session.hold?.pictures?.();
    }
    else if (typeof v?.last === "number") screen.last = v.last;
    if (leaf !== "lumilang/doc" && typeof v?.page === "number") {
        // A whole page and nothing else is a board without stamps turning itself (virtual.py `turned`): HA never sent it.
        const turned = leaf === "lumilang/patch" && v.page % 1 === 0 && Object.keys(v).length === 1;
        if (!turned && v.page === screen.sent) return [[leaf, JSON.stringify({ ...v, page: screen.page })]];
        screen.page = v.page;
        if (!turned) screen.sent = v.page;
    }
    return pass;
}

/* A sideways drag turns the page of a screen that claims the swipe, as a panel's own system layer does: the renderer has
 * none. Not from a control that takes the press, nor from a sideways scroller. A control answers a finger beyond its own
 * box, so which it is comes from the renderer: the node its tree marks "pressed" once it has read the press. */
const CLAIM_SHARE = 0.04, TURN_SHARE = 0.25, FLING_SHARE = 0.6;   // of the glass's width; the last one a second
const READ_MS = 40;   // longer than the renderer's pointer read period (LVGL's 33 ms)

export function swipeStart(session, nodes, w, x, y, at) {
    const act = session?.screen?.doc?.on?.swipe;
    if (!act?.left && !act?.right) return null;
    const open = [];   // the boxes around the node: what is outside one is not there (a closed sheet's children)
    const scrolls = nodes.some((n) => {
        const d = n.depth ?? 1, up = open[d - 1] ?? [-Infinity, -Infinity, Infinity, Infinity];
        const b = open[d] = [Math.max(up[0], n.x), Math.max(up[1], n.y), Math.min(up[2], n.x + n.w), Math.min(up[3], n.y + n.h)];
        return d > 0 && n.type !== "label" && /x/.test(n.scroll ?? "") && x >= b[0] && x < b[2] && y >= b[1] && y < b[3];
    });
    return scrolls ? null : { x, y, at, w, claimed: false, dropped: false, control: undefined, read: 0 };
}

/* After each frame until it is known whether a control took the press: `ms` is that frame's. True once it is. */
export function swipeRead(s, nodes, ms) {
    if (!s || s.control !== undefined) return false;
    const held = nodes.some((n) => n.state?.includes("pressed")
        && (n.gesture === "exclude" || /^(slider|arc|toggle)$/.test(n.type ?? "")));
    s.read += ms;
    if (held || s.read >= READ_MS) s.control = held;
    return s.control !== undefined;
}

/* True from the moment the drag is the page's: the document's press is over then. */
export function swipeMove(s, x, y) {
    if (!s || s.dropped) return false;
    const dx = Math.abs(x - s.x), dy = Math.abs(y - s.y), claim = s.w * CLAIM_SHARE;
    if (!s.claimed && dy >= claim && dy > dx) s.dropped = true;
    else if (dx >= claim && dx > dy) s.claimed = true;
    return s.claimed;
}

/* "left" or "right" where the released drag turns the page, else null. */
export function swipeEnd(s, x, at) {
    if (!s?.claimed) return null;
    const dx = x - s.x, speed = (Math.abs(dx) / Math.max(at - s.at, 1)) * 1000;
    if (Math.abs(dx) < s.w * TURN_SHARE && !(speed >= s.w * FLING_SHARE && Math.abs(dx) >= s.w * 2 * CLAIM_SHARE)) return null;
    return dx < 0 ? "left" : "right";
}

/* The document's own swipe: the page it sets itself, shown at once, and its verb said, as a panel does both. */
export function swipeTurn(session, panel, dir, emit) {
    const screen = session.screen, act = screen.doc.on.swipe[dir];
    const verb = typeof act === "string" ? act : act?.emit;
    const m = /^\{floor\(page\) (>=|<=) (\d+) \? (\d+) : floor\(page\) [+-] 1\}$/.exec((act?.set?.page ?? "").replaceAll("last", screen.last));
    let said = {};
    if (m) {
        const k = Math.floor(screen.page);
        const to = m[1] === ">=" ? (k >= +m[2] ? +m[3] : k + 1) : (k <= +m[2] ? +m[3] : k - 1);
        screen.page = to;
        panel.receive("lumilang/patch", JSON.stringify({ page: to }));
        said = { from: "page", value: to };
    }
    if (typeof verb === "string") emit(JSON.stringify({ doc: screen.doc.id ?? "", v: verb, ...said }));
}

/* The zoom that shows a w x h screen in aw x ah px: a whole number where that wastes little room (crisp pixels), else
 * the exact fit. */
const CRISP_MIN = 0.7;
export function fitScale(w, h, aw, ah) {
    const s = Math.min(aw / w, ah / h);
    if (!(s > 0)) return 1;
    const whole = Math.floor(s);
    return whole >= 1 && whole / s >= CRISP_MIN ? whole : s;
}

/* A browser panel's glass (HA-154): the stored size, a device's own screen turned as the device is held, else the
 * window it is in. */
export function glassFor(kept, turns, window_, portrait) {
    if (!kept) return window_;
    const swap = turns && portrait !== (kept.h > kept.w);
    const glass = { w: swap ? kept.h : kept.w, h: swap ? kept.w : kept.h, dpi: kept.dpi, shape: kept.shape };
    if (kept.color && kept.color !== "rgb565") glass.color = kept.color;
    return glass;
}

/* The sizes the sheet proposes: this device's whole screen and this window, within what the renderer takes, their shape
 * kept. */
export const MOST_PX = 2400;
export function sizeOf(w, h) {
    const k = Math.min(1, MOST_PX / Math.max(w, h));
    return { w: Math.max(120, Math.round(w * k)), h: Math.max(120, Math.round(h * k)) };
}

const portraitNow = () => window.screen.orientation?.type?.startsWith("portrait") ?? window.screen.height > window.screen.width;
const NOTE_MS = 8000;   // how long "Shown at 80 %" stays

const ICON = {
    back: "M20,11V13H8L13.5,18.5L12.08,19.92L4.16,12L12.08,4.08L13.5,5.5L8,11H20Z",
    info: "M11,9H13V7H11M12,20C7.59,20 4,16.41 4,12C4,7.59 7.59,4 12,4C16.41,4 20,7.59 20,12C20,16.41 16.41,20 12,20M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2M11,17H13V11H11V17Z",
    open: "M14,3V5H17.59L7.76,14.83L9.17,16.24L19,6.41V10H21V3M19,19H5V5H12V3H5C3.89,3 3,3.9 3,5V19A2,2 0 0,0 5,21H19A2,2 0 0,0 21,19V12H19V19Z",
    dots: "M12,16A2,2 0 0,1 14,18A2,2 0 0,1 12,20A2,2 0 0,1 10,18A2,2 0 0,1 12,16M12,10A2,2 0 0,1 14,12A2,2 0 0,1 12,14A2,2 0 0,1 10,12A2,2 0 0,1 12,10M12,4A2,2 0 0,1 14,6A2,2 0 0,1 12,8A2,2 0 0,1 10,6A2,2 0 0,1 12,4Z",
    alert: "M12,2L1,21H23M12,6L19.53,19H4.47M11,10V14H13V10M11,16V18H13V16",
};
const svg = (d) => `<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><path fill="currentColor" d="${d}"/></svg>`;
const FONT = "var(--paper-font-body1_-_font-family, var(--ha-font-family-body, Roboto, sans-serif))";

class Screen extends HTMLElement {
    constructor() {
        super();
        this.attachShadow({ mode: "open" }).innerHTML = `<style>
            :host { display: block; position: relative; background: #000; color: #e1e1e1; overflow: hidden; font: 14px/1.4 ${FONT}; }
            :host([view="live"]), :host([view="intro"]) { display: flex; flex-direction: column; background: var(--primary-background-color, #fafafa);
                color: var(--primary-text-color, #212121); }
            :host([view="panel"]) { display: flex; flex-direction: column; }
            *, *::before, *::after { box-sizing: border-box; }
            [hidden] { display: none !important; }
            button, a { font: inherit; }
            :focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 2px; }
            canvas { display: block; touch-action: none; flex: none; }
            canvas[hidden] { display: none; }
            :host([view="live"]) canvas { box-shadow: 0 0 0 1px var(--divider-color, rgba(0,0,0,.12)), 0 4px 16px rgba(0,0,0,.2); }
            .bar { display: flex; align-items: center; gap: 4px; height: 56px; padding: 0 8px 0 4px; flex: none;
                border-bottom: 1px solid var(--divider-color, rgba(0,0,0,.12));
                background: var(--app-header-background-color, var(--primary-background-color, #fafafa));
                color: var(--app-header-text-color, var(--primary-text-color, #212121)); }
            .bar[hidden], .alerts:empty, .detail[hidden], .intro[hidden], .menu[hidden], .kebab[hidden], .scaled[hidden], .size[hidden], .say:empty, .note:empty, .dev[hidden] { display: none; }
            .ttl { flex: 1; min-width: 0; margin: 0 8px; }
            h1 { margin: 0; font-size: 20px; font-weight: 400; line-height: 1.2; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
            .sub { display: flex; align-items: center; gap: 6px; font-size: 12px; opacity: .75; min-height: 16px; }
            .sub:empty { display: none; }
            .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--disabled-text-color, #9e9e9e); flex: none; }
            .dot.on { background: var(--success-color, #43a047); }
            .icb { width: 40px; height: 40px; border-radius: 50%; border: 0; background: none; color: inherit; display: inline-grid; place-items: center;
                cursor: pointer; flex: none; text-decoration: none; }
            .icb:hover, .btn.text:hover, .menu button:hover { background: color-mix(in srgb, currentColor 10%, transparent); }
            .icb[aria-expanded="true"] { background: color-mix(in srgb, currentColor 16%, transparent); }
            .btn { display: inline-flex; align-items: center; justify-content: center; gap: 8px; height: 36px; padding: 0 16px; border-radius: 18px; border: 0;
                background: var(--primary-color, #03a9f4); color: var(--text-primary-color, #fff); font-weight: 500; cursor: pointer; text-decoration: none; white-space: nowrap; }
            .btn.text { background: none; color: var(--primary-color, #03a9f4); padding: 0 12px; }
            .bar .btn.text { color: inherit; }
            .stage { flex: 1; min-height: 0; position: relative; display: flex; align-items: center; justify-content: center; overflow: auto; }
            :host([view="live"]) .stage { padding: 16px; }
            :host([view="intro"]) .stage { align-items: flex-start; padding: 24px 16px; }
            .say { padding: 24px; font-size: 16px; line-height: 1.5; text-align: center; max-width: 560px; white-space: pre-line; }
            .say .btn { margin: 12px 4px 0; }
            .alerts { display: flex; flex-direction: column; gap: 8px; padding: 0 16px 12px; flex: none; }
            .alert { display: flex; gap: 10px; align-items: flex-start; padding: 10px 12px; border-radius: 8px; font-size: 13px; line-height: 1.45;
                background: color-mix(in srgb, var(--info-color, var(--primary-color, #03a9f4)) 13%, transparent); }
            .alert.warn { background: color-mix(in srgb, var(--warning-color, #ffa600) 16%, transparent); }
            .alert svg { width: 20px; height: 20px; flex: none; margin-top: 1px; }
            .alert.warn svg { color: var(--warning-color, #ffa600); }
            .alert.info svg { color: var(--info-color, var(--primary-color, #03a9f4)); }
            .alert span { flex: 1; white-space: pre-line; }
            /* Over the glass, as the size question: in the page it would take room from the glass, which then starts anew. */
            .ask { position: absolute; z-index: 3; left: 8px; right: 8px; bottom: 8px; max-width: 460px; margin: 0 auto; padding: 8px 16px; border-radius: 12px; font-size: 13px; text-align: left;
                background: var(--card-background-color, #fff); color: var(--primary-text-color, #212121); box-shadow: 0 4px 24px rgba(0,0,0,.45); overflow-wrap: anywhere; }
            .ask:empty { display: none; }
            .detail { margin: 0 16px 16px; padding: 12px 14px; border-radius: 8px; font-size: 13px; line-height: 1.45; flex: none;
                color: var(--secondary-text-color, #727272); border: 1px solid var(--divider-color, rgba(0,0,0,.12)); background: var(--card-background-color, #fff); }
            .detail:empty { display: none; }
            .modes { display: flex; padding: 0 16px 12px; flex: none; font-size: 13px; color: var(--secondary-text-color, #727272); }
            .drawmode { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 4px; }
            .drawmode button { height: 28px; padding: 0 10px; border-radius: 14px; border: 1px solid var(--divider-color, rgba(0,0,0,.12)); background: none;
                color: var(--primary-text-color, #212121); cursor: pointer; }
            .drawmode button.on { border-color: var(--primary-color, #03a9f4); color: var(--primary-color, #03a9f4); }
            .drawmode-note { font-style: normal; color: var(--warning-color, #ffa600); }
            .drawmode-note:empty { display: none; }
            .note { padding: 6px 12px; background: rgba(0, 0, 0, .75); white-space: pre-line; font-size: 13px; }
            :host([view]) .note { display: none; }
            .intro { width: 100%; max-width: 560px; margin: 0 auto; padding: 24px; border-radius: var(--ha-card-border-radius, 12px);
                background: var(--card-background-color, #fff); border: 1px solid var(--divider-color, rgba(0,0,0,.12)); }
            .intro h2 { margin: 0 0 8px; font-size: 22px; font-weight: 400; }
            .intro p { margin: 0 0 12px; color: var(--secondary-text-color, #727272); line-height: 1.5; }
            .intro ul { margin: 0 0 20px; padding-left: 20px; color: var(--primary-text-color, #212121); line-height: 1.5; }
            .intro li { margin-bottom: 8px; }
            .intro .acts { display: flex; gap: 8px; flex-wrap: wrap; justify-content: flex-end; }
            .intro .alert { margin-top: 16px; }
            /* The page's own controls sit in a strip above the glass, never over it (R-ha-defects): on a phone the menu button
             * lay over the picture's top right corner and covered a control there. The strip is there only while it holds one. @req HA-203 */
            .tools { position: relative; display: flex; align-items: center; justify-content: space-between; gap: 8px; flex: none; min-height: 44px; padding: 2px 8px; }
            .tools:not(:has(> :not([hidden]))) { display: none; }
            .kebab { margin-left: auto; background: rgba(0,0,0,.45); color: #fff; opacity: .6; transition: opacity .2s; }
            .kebab:hover, .kebab:focus-visible, .kebab[aria-expanded="true"] { opacity: 1; }
            .menu { position: absolute; top: calc(100% - 4px); right: 8px; z-index: 3; min-width: 220px; padding: 8px 0; border-radius: 8px;
                background: var(--card-background-color, #fff); color: var(--primary-text-color, #212121); box-shadow: 0 4px 16px rgba(0,0,0,.35); }
            .menu button { display: block; width: 100%; text-align: left; border: 0; background: none; color: inherit; padding: 12px 16px; cursor: pointer; }
            :host([kept]) .stage { overflow: hidden; }
            .scaled { display: flex; align-items: center; gap: 8px; padding: 4px 4px 4px 12px;
                min-height: 36px; border-radius: 18px; background: rgba(0,0,0,.7); color: #fff; font-size: 13px; }
            .scaled .btn { height: 28px; padding: 0 12px; }
            .size { position: absolute; z-index: 4; left: 8px; right: 8px; bottom: 8px; max-width: 460px; max-height: calc(100% - 16px); overflow: auto;
                margin: 0 auto; padding: 16px 20px; border-radius: 12px; background: var(--card-background-color, #fff);
                color: var(--primary-text-color, #212121); box-shadow: 0 4px 24px rgba(0,0,0,.45); font-size: 14px; text-align: left; }
            .size h2 { margin: 0 0 4px; font-size: 18px; font-weight: 500; }
            .size p { margin: 0 0 8px; color: var(--secondary-text-color, #727272); }
            .size label { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; min-height: 40px; cursor: pointer; }
            .size input[type="number"] { width: 84px; }
            .size input[type="number"], .size select { font: inherit; min-height: 32px; max-width: 100%; }
            .size .acts { display: flex; justify-content: flex-end; gap: 8px; margin-top: 8px; }
            @media (max-width: 600px) { .dev .lbl { display: none; } .dev { width: 40px; padding: 0; border-radius: 50%; } .intro { padding: 16px; } }
        </style>
        <header class="bar" hidden>
            <button class="icb back" type="button">${svg(ICON.back)}</button>
            <div class="ttl"><h1></h1><div class="sub"><span class="dot"></span><span class="st"></span></div></div>
            <a class="btn text dev" hidden>${svg(ICON.open)}<span class="lbl"></span></a>
            <button class="icb info" type="button" aria-expanded="false" hidden>${svg(ICON.info)}</button>
        </header>
        <div class="tools"><div class="scaled" hidden></div>
            <button class="icb kebab" type="button" aria-haspopup="menu" aria-expanded="false" hidden>${svg(ICON.dots)}</button>
            <div class="menu" role="menu" hidden></div></div>
        <div class="stage"><div class="say"></div><section class="intro" hidden></section><canvas hidden></canvas>
            <div class="ask" role="status"></div><section class="size" role="dialog" hidden></section></div>
        <div class="alerts" role="status"></div><div class="modes" hidden></div><div class="detail" hidden></div>
        <div class="note" role="status"></div>`;
        const $ = (q) => this.shadowRoot.querySelector(q);
        this._say = $(".say");
        this._note = $(".note");
        this._ask = $(".ask");
        this._canvas = $("canvas");
        this._bar = $(".bar");
        this._stage = $(".stage");
        this._alerts = $(".alerts");
        this._detail = $(".detail");
        this._modes = $(".modes");
        this._intro = $(".intro");
        this._kebab = $(".kebab");
        this._menu = $(".menu");
        this._scaled = $(".scaled");
        this._sheet = $(".size");
        $(".back").addEventListener("click", () => this._back());
        $(".info").addEventListener("click", () => this._toggleDetail());
        this._kebab.addEventListener("click", () => this._toggleMenu());
        this._menu.addEventListener("click", () => this._toggleMenu(false));
        this._onKey = (e) => { if (e.key === "Escape") this._toggleMenu(false); };
        this._onAway = (e) => { if (!e.composedPath().includes(this._menu) && !e.composedPath().includes(this._kebab)) this._toggleMenu(false); };
        this._gen = 0;
        this._panel = null;
        this._onVisible = () => { this._awake(); if (document.hidden) this._stop(); else this._start(); };
        this._onFull = () => this._awake();
        this._onReady = () => this._start();
        const touch = (down) => (e) => {
            if (!this._panel || this.mirrorOf || (e.type === "pointermove" && !e.buttons)) return;
            if (e.type === "pointerdown") this._canvas.setPointerCapture(e.pointerId);   // the release comes here too
            const r = this._canvas.getBoundingClientRect();
            const at = [(e.clientX - r.left) * this._canvas.width / r.width, (e.clientY - r.top) * this._canvas.height / r.height];
            if (e.type === "pointerdown") {
                if (this._drag?.up) this._release();   // a release still waiting goes first
                this._drag = swipeStart(this._session, this._panel.tree?.() ?? [], this._canvas.width, ...at, e.timeStamp);
            } else if (this._drag) {
                swipeMove(this._drag, ...at);
                if (!down) {
                    this._drag.up = { at, time: e.timeStamp, cancelled: e.type !== "pointerup" };
                    // Not read yet: the release waits for the frame that says whose the press is.
                    if (!this._drag.claimed || this._drag.control !== undefined) this._release();
                    return;
                }
                if (this._drag.claimed && this._drag.control === false) return this._take();
            }
            this._held = down ? at : null;
            this._panel.touch(...at, down);
        };
        this._canvas.addEventListener("pointerdown", touch(true));
        this._canvas.addEventListener("pointermove", touch(true));
        this._canvas.addEventListener("pointerup", touch(false));
        this._canvas.addEventListener("pointercancel", touch(false));
        let settle = 0;
        this._resized = new ResizeObserver(() => {
            this._fit();
            clearTimeout(settle);
            settle = setTimeout(() => {
                const now = this._panel && !this.mirrorOf && this.size();
                if (now && (now.w !== this._shown.w || now.h !== this._shown.h)) this._start();
            }, 500);
        });
    }

    _say_up(leaf, payload) {
        const s = this._session;
        s.conn.sendMessagePromise({ type: WS.publish, panel_id: s.id, leaf: `up/${leaf}`, payload, retain: false }).catch(() => {});
    }

    /* "live" (a live view as a page), "intro" (this browser is no panel yet), "panel" (it is one), or null (a dashboard card). */
    get view() { return null; }

    /* The page's frame for the current view: header, title, back. */
    _chrome() {
        const view = this.view, root = this.shadowRoot;
        if (view) this.setAttribute("view", view); else this.removeAttribute("view");
        this._bar.hidden = view !== "live" && view !== "intro";
        const $ = (q) => root.querySelector(q);
        if (!this._strings) return;
        const back = $(".back"), s = (k) => this._str(k);
        back.hidden = !this.canLeave;
        back.setAttribute("aria-label", s("back"));
        back.title = s("back");
        const dev = $(".dev"), info = $(".info");
        $(".dev .lbl").textContent = s("open_device");
        dev.title = s("open_device");
        info.setAttribute("aria-label", s("details"));
        info.title = s("details");
        this._kebab.setAttribute("aria-label", s("menu"));
        this._kebab.title = s("menu");
        this._kebab.hidden = view !== "panel";
        if (view === "intro") {
            $("h1").textContent = s("intro_title");
            $(".sub").style.display = "none";
            $(".dev").hidden = $(".info").hidden = true;
        }
        if (view === "live") this._head();
        if (view !== "panel") this._toggleMenu(false);
        if (view !== "live") { this._detail.hidden = true; this._alerts.replaceChildren(); this._modes.hidden = true; }
        this._fit();
    }

    /* The live view's title (the panel's name, else its id), its status and the link to its device page. */
    _head() {
        const s = this._status || {}, name = this._info?.name || this.panelId || this._str("live_title");
        const $ = (q) => this.shadowRoot.querySelector(q);
        $("h1").textContent = name;
        const on = s.online === true;
        $(".dot").className = on ? "dot on" : "dot";
        $(".st").textContent = s.online === undefined ? "" : on ? this._str("st_online") : this._str("st_offline", { since: this._when(s.since) });
        $(".sub").style.display = s.online === undefined ? "none" : "";
        const dev = $(".dev"), id = this._info?.device_id;
        dev.hidden = !id;
        if (id) {
            dev.href = `/config/devices/device/${id}`;
            dev.onclick = (e) => { if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return; e.preventDefault(); this._go(`/config/devices/device/${id}`); };
        }
        $(".info").hidden = !this._info;
    }

    get canLeave() { return true; }

    _go(path) {
        history.pushState(null, "", path);
        window.dispatchEvent(new CustomEvent("location-changed"));
    }

    /* Back to where this page was opened from (the Displays app, usually), else to Displays → Panels. */
    _back() {
        let same = false;
        try { same = Boolean(document.referrer) && new URL(document.referrer).origin === location.origin; } catch { /* none */ }
        if (same && history.length > 1) history.back(); else this._openPanels();
    }

    _toggleDetail(show = this._detail.hidden) {
        this._detail.hidden = !show;
        this.shadowRoot.querySelector(".info").setAttribute("aria-expanded", String(show));
        this._fit();
    }

    _toggleMenu(show = this._menu.hidden) {
        if (show === !this._menu.hidden) return;
        this._menu.hidden = !show;
        this._kebab.setAttribute("aria-expanded", String(show));
        if (show) {
            this._menu.replaceChildren(...this._menuItems().map(({ key, text, checked, run }) => {
                const b = document.createElement("button");
                b.type = "button";
                b.setAttribute("role", checked === undefined ? "menuitem" : "menuitemradio");
                if (checked !== undefined) b.setAttribute("aria-checked", String(checked));
                b.textContent = text ?? this._str(key);
                b.addEventListener("click", run);
                return b;
            }));
            this._menu.querySelector("button")?.focus();
            document.addEventListener("keydown", this._onKey);
            document.addEventListener("pointerdown", this._onAway, true);
        } else {
            document.removeEventListener("keydown", this._onKey);
            document.removeEventListener("pointerdown", this._onAway, true);
        }
    }

    _menuItems() { return []; }

    /* The glass at a whole-number zoom where that wastes little room, else fitted to the stage: the live view, and a
     * browser panel of a stored size (HA-154). A dashboard card only shrinks it to its width. */
    _fit() {
        const c = this._canvas, live = this.view === "live", kept = !this.mirrorOf && Boolean(this._info?.size);
        this.toggleAttribute("kept", kept);
        if (c.hidden || !c.width) return;
        if (this.view === "panel" && !kept && !this._config?.fit) {   // fit: the panel's page in Displays (HA-158)
            c.style.width = c.style.height = "";
            this._shrunk(1);
            return;
        }
        const st = this._stage, cs = getComputedStyle(st);
        const aw = st.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
        const ah = st.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
        if (aw <= 0 || (ah <= 0 && this.view)) return;
        const k = this.view ? fitScale(c.width, c.height, aw, ah) : Math.min(1, aw / c.width);
        c.style.width = `${Math.round(c.width * k)}px`;
        c.style.height = `${Math.round(c.height * k)}px`;
        c.style.imageRendering = Number.isInteger(k) ? "pixelated" : "auto";
        if (this.view === "panel") this._shrunk(k);
    }

    /* The note that the screen is shown at another size than it is, with the way to the whole screen. */
    _shrunk(k) {
        const percent = Math.round(k * 100);
        if (percent === this._percent) return;
        this._percent = percent;
        clearTimeout(this._noteTimer);
        this._scaled.hidden = percent === 100 || !this._strings;
        if (this._scaled.hidden) return;
        this._scaled.replaceChildren(Object.assign(document.createElement("span"), { textContent: this._str("size_shown", { percent }) }));
        if (document.fullscreenEnabled && !document.fullscreenElement) {
            const b = Object.assign(document.createElement("button"), { type: "button", className: "btn", textContent: this._str("size_full") });
            b.addEventListener("click", () => { this.requestFullscreen().catch(() => {}); this._scaled.hidden = true; });
            this._scaled.append(b);
        } else this._scaled.style.paddingRight = "12px";
        this._noteTimer = setTimeout(() => { this._scaled.hidden = true; }, NOTE_MS);
    }

    /* The bars beside a screen of another shape take the colour of its corner; a round one's corners are not there. */
    _bars(ctx) {
        if (this._canvas.style.borderRadius) return;
        try {
            const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
            if (a) this._stage.style.background = `rgb(${r}, ${g}, ${b})`;
        } catch { /* a renderer that draws without a 2D context: the bars stay black */ }
    }

    set hass(hass) {
        const first = !this._hass;
        this._hass = hass;
        if (first && this.isConnected) this._start();
    }

    get hass() { return this._hass; }

    connectedCallback() {
        document.addEventListener("visibilitychange", this._onVisible);
        document.addEventListener("fullscreenchange", this._onFull);
        this._chrome();
        this._resized.observe(this);
        if (this._hass) this._start();
    }

    disconnectedCallback() {
        document.removeEventListener("visibilitychange", this._onVisible);
        document.removeEventListener("fullscreenchange", this._onFull);
        this._awake();
        this._resized.disconnect();
        this._toggleMenu(false);
        this._unlisten();
        this._conn = null;
        this._stop(!document.hidden);
    }

    /* A panel in full screen keeps the device's screen on, where the browser can (over https). @req HA-306 */
    async _awake() {
        const want = this.isConnected && this.view === "panel" && !document.hidden && this.matches(":fullscreen");
        if (want === Boolean(this._wantAwake)) return;
        this._wantAwake = want;
        if (!want) { this._lock?.release().catch(() => {}); this._lock = null; return; }
        const lock = await navigator.wakeLock?.request("screen").catch(() => null);
        if (!lock) this._wantAwake = false;   // not given (a battery saver): the next change asks again
        else if (this._wantAwake) this._lock = lock;
        else lock.release().catch(() => {});
    }

    _unlisten() {
        clearTimeout(this._lostTimer);
        this._conn?.removeEventListener("ready", this._onReady);
        this._conn?.removeEventListener("disconnected", this._onLost);
    }

    _str(key, vars = {}) {
        const all = this._strings;
        const lang = (this._hass?.locale?.language || this._hass?.language || "en").split("-")[0];
        let s = (all[lang] || all.en)[key] || all.en[key];
        for (const [k, v] of Object.entries(vars)) s = s.replace(`{${k}}`, v);
        return s;
    }

    /* An error in HA's language when the integration sent it by translation key (strings.json `exceptions`). */
    async _why(e) {
        const h = this._hass;
        if (e?.translation_key && e.translation_domain && h?.loadBackendTranslation) {
            try {
                const localize = await h.loadBackendTranslation("exceptions", e.translation_domain);
                const s = localize(`component.${e.translation_domain}.exceptions.${e.translation_key}.message`, e.translation_placeholders || {});
                if (s) return s;
            } catch { /* English below */ }
        }
        return e?.message || e?.code || String(e);
    }

    /* The message shown instead of the glass, with a button per action ({key, run}). */
    _text(key, vars = {}, ...actions) {
        this._intro.hidden = true;
        this._say.textContent = this._str(key, vars);
        if (actions.length) this._say.append(document.createElement("br"));
        for (const action of actions.filter(Boolean)) {
            const b = document.createElement("button");
            b.type = "button";
            b.className = this._say.querySelector(".btn") ? "btn text" : "btn";
            b.textContent = this._str(action.key);
            b.addEventListener("click", action.run);
            this._say.append(b);
        }
    }

    _when(iso) {
        if (!iso) return "?";
        const d = new Date(iso), lang = this._hass?.locale?.language || this._hass?.language;
        const tf = this._hass?.locale?.time_format;   // "language" and "system" follow the language: 24 h in German
        const hour12 = tf === "12" ? true : tf === "24" ? false : undefined;
        return d.toDateString() === new Date().toDateString()
            ? d.toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit", hour12 })
            : d.toLocaleDateString(lang, { day: "numeric", month: "short" });
    }

    /* A live view's state: why there is no glass yet, and notes over the glass once there is. */
    /* The camera feed's own words (camera_feed.py), in the person's. */
    _reason(text) {
        const key = { "source timed out": "timed_out", "source unreachable": "unreachable", "not an image": "not_image", "too large": "too_large", "too many pixels": "too_many", truncated: "truncated", "no new picture": "stale" }[text];
        return key ? this._str(`note_picture_reason_${key}`) : text;
    }

    _showStatus(gen) {
        if (gen !== this._gen) return;
        const s = this._status || {}, id = this.panelId, retry = { key: "retry", run: () => this._start() };
        const notes = [];
        if (s.source === "integration") notes.push(this._str("note_integration", { id }));
        if (s.online === false) notes.push(this._str("note_offline", { since: this._when(s.since) }));
        if (s.app && s.app !== "lumilang-remote") notes.push(this._str("note_other_app", { app: s.app }));
        if (s.theme === null && s.screen) notes.push(this._str("note_theme_unknown"));
        if (this._info?.board_fw) notes.push(this._str("note_other_fw", { fw: this._info.fw, board: this._info.board_fw }));
        const pictures = this._canvas.hidden ? [] : (this._pictureFaults || []).map((f) => this._str(`note_picture_${f.code in PICTURE_CODES ? f.code : "source"}`, { reason: this._reason(f.reason || "") }));   // a picture that did not load says why (HA-170)
        notes.push(...pictures);
        const gate = this._session?.gate, held = this._canvas.hidden ? [] : gate?.held() ?? [];   // links into the home: the person's to load
        const icons = !this._canvas.hidden && this._session?.iconsHeld && !this._session.iconsSaid;   // said once
        this._ask.replaceChildren(...(held.length ? [links.heldNote(held, (key, vars) => this._str(key, vars), gate)] : []), ...(icons ? [links.iconNote((key) => this._str(key), !!this.mirrorOf, () => { this._session.iconsSaid = true; this._showStatus(this._gen); })] : []));
        if (this.view === "live") {
            // Notes sit in alerts under the glass; which renderer drew it is behind the info button.
            this._head();
            const alerts = [];
            if (!this._canvas.hidden) {
                if (s.source === "integration") alerts.push(["warn", this._str("note_integration", { id })]);
                if (s.online === false) alerts.push(["warn", this._str("note_offline", { since: this._when(s.since) })]);
                if (s.app && s.app !== "lumilang-remote") alerts.push(["info", this._str("note_other_app", { app: s.app })]);
                if (s.theme === null && s.screen) alerts.push(["info", this._str("note_theme_unknown")]);
                for (const text of pictures) alerts.push(["warn", text]);
            }
            this._alerts.replaceChildren(...alerts.map(([kind, text]) => {
                const el = document.createElement("div");
                el.className = `alert ${kind}`;
                el.innerHTML = svg(kind === "warn" ? ICON.alert : ICON.info);
                el.append(Object.assign(document.createElement("span"), { textContent: text }));
                return el;
            }));
            const fw = this._info;
            this._detail.textContent = !fw ? "" : fw.board_fw
                ? this._str("note_other_fw", { fw: fw.fw, board: fw.board_fw }) : this._str("detail_renderer", { fw: fw.fw });
            this._fit();
        } else {
            this._note.textContent = this._canvas.hidden ? "" : notes.join("\n");
        }
        if (!this._canvas.hidden || !this.mirrorOf) return;   // what follows waits for a panel's screen: a live view's
        if (s.screen === false) {
            this._text("mirror_no_screen", {}, { key: "push", run: () => this._push(gen) }, retry);
        } else if (this._late) {
            this._text("mirror_timeout", { id }, retry);
        } else if (s.online === false) {
            this._text("mirror_offline", { since: this._when(s.since) });
        } else {
            this._text("mirror_waiting_frame");
        }
    }

    async _push(gen) {
        try {
            await this._hass.callWS({ type: WS.resend, panel_id: this.panelId });
        } catch (e) {
            const error = await this._why(e);
            if (gen === this._gen) this._text("failed", { error }, { key: "retry", run: () => this._start() });
        }
    }

    /* `keep`: the panel goes on running, parked, for the next card of it; else it is closed and says offline. */
    _stop(keep = false) {
        this._gen += 1;
        cancelAnimationFrame(this._raf);
        clearTimeout(this._lateTimer);
        this._status = this._info = this._draw = null;
        if (this._sheet) this._sheet.hidden = true;
        if (this._scaled) this._scaled.hidden = true;
        this._percent = undefined;
        this._late = false;
        if (this._note) this._note.textContent = "";
        this._alerts?.replaceChildren();
        this._ask?.replaceChildren();
        const [panel, session] = [this._panel, this._session];
        this._panel = this._session = null;
        if (panel && keep) park(session, this._canvas, this._held);
        else panel?.close();
    }

    /* A hidden tab is a closed socket and the relay then says offline, as a board's will does; a card that goes parks its panel (PARK_MS). */
    /* The press is taken from the document: off the glass, never a click. */
    _take() {
        if (!this._held) return;
        this._held = null;
        this._panel.touch(-1000, -1000, true);
        this._panel.touch(-1000, -1000, false);
    }

    _release() {
        const d = this._drag, up = d.up;
        this._drag = null;
        if (d.claimed && d.control === false) {
            this._take();
            const dir = !up.cancelled && swipeEnd(d, up.at[0], up.time);
            if (dir) swipeTurn(this._session, this._panel, dir, (payload) => this._say_up("lumilang/emit", payload));
            return;
        }
        this._held = null;
        this._panel.touch(...up.at, false);
    }

    /* A frame of the panel is drawn: a drag still asking whose its press is, asks its tree. */
    _framed(ms) {
        const d = this._drag;
        if (!d || !swipeRead(d, d.control === undefined ? this._panel.tree?.() ?? [] : [], ms)) return;
        if (d.up) this._release();
        else if (d.claimed && !d.control) this._take();
    }

    async _start() {
        this._stop();
        const gen = this._gen, hass = this._hass, id = this.panelId;
        if (!hass || !this.isConnected || document.hidden) return;
        this._strings ??= await TEXT;
        if (gen !== this._gen) return;
        this._chrome();
        if (!id) return this.noPanel();
        if (this._conn !== hass.connection) {
            this._unlisten();
            this._conn = hass.connection;
            this._conn.addEventListener("ready", this._onReady);
            this._conn.addEventListener("disconnected", this._onLost ??= () => {
                clearTimeout(this._lostTimer);
                this._lostTimer = setTimeout(() => {   // a screen that hears nothing shows no camera's picture as of now (HA-170)
                    this._lost = true;
                    this._canvas.hidden = true;
                    this._stage.style.background = "";   // the glass's black would swallow the words
                    this._text("card_reconnecting");
                }, LOST_MS);
            });
        }
        clearTimeout(this._lostTimer);
        this._lost = false;
        this._canvas.hidden = true;
        this._text("waiting");
        try {
            const info = this._info = await hass.callWS({ type: WS.bundle, panel_id: id });
            this._head?.();
            const [[{ startPanel }, module], draw] = await Promise.all([load(info.url), gpuOf(info)]);
            const mode = draw ? draw.chosenMode(this._modeView) : "exact";
            const listModule = mode === "exact" ? null : await listOf(info.url);
            await new Promise(requestAnimationFrame);   // laid out, so size() measures the page
            if (gen !== this._gen) return;
            const display = this.mirrorOf ? info.display : this.size();
            this._canvas.style.borderRadius = display?.shape === "round" ? "50%" : "";   // what a round glass does not show
            this._stage.style.background = "";
            const type = this.mirrorOf ? WS.mirror : WS.connect;
            const hold = { end: (why) => this._replaced(gen, why), status: this.mirrorOf ? (state) => { this._status = state; this._showStatus(gen); } : null, pictures: () => this._showStatus(gen) };
            const key = JSON.stringify([type, id, info.fw, display, !!listModule]);
            let session = unpark((candidate) => candidate.key === key && candidate.conn === hass.connection);
            if (session) {
                session.hold = hold;
                this._status = session.status;
            } else {
                unpark((candidate) => type === WS.connect && candidate.type === type && candidate.id === id)?.panel.close();   // one holder of a panel's id
                const made = session = { key, type, id, conn: hass.connection, hold, status: null, still: null };
                session.gate = (await LINKS).pictureGate(() => made.hold.pictures?.());
                session.panel = await startPanel({ module, transport: relay(hass.connection, id, type, session), id, fw: info.fw, display, ...(listModule ? { listModule } : {}),
                    fetcher: session.gate.fetch, onPictures: (list) => { this._pictureFaults = list.filter((f) => f.state === "failed"); this._showStatus(this._gen); } });
                if (gen !== this._gen) return session.panel.close();
            }
            const panel = session.panel;
            panel.drawMode?.(listModule ? mode : "exact");
            this._draw = draw && { mode, why: listModule ? panel.exactWhy ?? "" : mode === "exact" ? "" : this._str("mode_unavailable") };
            this._showModes(draw);
            this._session = session;
            this._panel = panel;
            this._shown = display;
            this._remember?.(id);
            if (this.view !== "live") this._canvas.style.imageRendering = Number.isInteger(devicePixelRatio) ? "pixelated" : "auto";   // even pixels
            if (this.mirrorOf) {
                this._showStatus(gen);
                this._lateTimer = setTimeout(() => { this._late = true; this._showStatus(gen); }, FIRST_FRAME_MS);
            }
            this._loop(panel, display, session.still);
            session.still = null;
            if (info.ask_size && this.view === "panel") this._askSize();
        } catch (e) {
            if (gen !== this._gen) return;
            const retry = { key: "retry", run: () => this._start() };
            if (e?.code === "not_added") this._text("mirror_not_added", {}, { key: "open_panels", run: () => this._openPanels() }, retry);
            else {
                const error = await this._why(e);
                if (gen === this._gen) this._text("failed", { error }, retry);
            }
        }
    }

    _openPanels() { this._go("/lumilang/panels"); }

    /* Which view's drawing mode this is (draw_mode.js remembers one per view). */
    get _modeView() { return `ha-${this.view || "card"}`; }

    _modeNames() {
        return { accelerated: this._str("mode_accelerated"), exact: this._str("mode_exact"), diff: this._str("mode_diff") };
    }

    /* The switch under the live view's glass; the panel view has it in its menu, a dashboard card has none. A pick starts
     * the panel again, with or without the frame list. */
    _showModes(draw) {
        this._modes.replaceChildren();
        this._modes.hidden = !draw || this.view !== "live";
        if (this._modes.hidden) return;
        const control = draw.modeSwitch(this._modes, { view: this._modeView, names: this._modeNames(), label: this._str("drawing"), onChange: () => this._start() });
        control.explain(this._draw.why);
    }

    _replaced(gen, why) {
        if (gen !== this._gen) return;
        this._panel = null;   // the relay has already let go
        this._stop();
        this._canvas.hidden = true;
        if (why === "removed") return this._removed();
        this._text("replaced", {}, { key: "use_here", run: () => this._start() });
    }

    _removed() {
        this._text("removed", {}, ...(this.removedActions?.() || []));
    }

    _reveal(w, h) {
        if (this._lost) return;
        [this._canvas.width, this._canvas.height] = [w, h];
        this._canvas.hidden = false;
        this._say.textContent = "";
        this._fit();
        this._showStatus(this._gen);   // what was to be said while there was no glass yet
    }

    /* `still`: the frame a parked panel last drew, shown until it draws something new. */
    _loop(panel, { w, h }, still) {
        const ctx = this._canvas.getContext("2d");
        const image = ctx.createImageData(w, h);
        let last = performance.now();
        if (still) {
            this._reveal(w, h);
            ctx.drawImage(still, 0, 0);
        }
        this._drag = null;
        let sampled = 0;
        const step = async (now) => {
            if (this._panel !== panel) return;
            try {
                if (this._info?.size && !this.mirrorOf && !this._canvas.hidden && now - sampled > 1000) {
                    sampled = now;
                    this._bars(ctx);
                }
                const ms = now - last;
                const f = await panel.frame(ms);
                last = now;
                if (this._panel === panel) this._framed(ms);
                if (f && this._panel === panel) {
                    if (this._canvas.hidden) this._reveal(w, h);
                    if (f.list && panel.paint) {
                        panel.paint(f, this._canvas);   // the GPU drawing modes (display-fleet WEB-109): the bundle draws it
                    } else if (f.image) {
                        // A renderer that draws what changed (display-fleet #1191): its memory, valid until its next frame.
                        ctx.putImageData(f.image, 0, 0, ...f.dirty);
                    } else {
                        const rgb = f.rgb;  // an older board's renderer: the whole panel as RGB
                        for (let i = 0, j = 0; i < rgb.length; i += 3, j += 4) {
                            image.data[j] = rgb[i];
                            image.data[j + 1] = rgb[i + 1];
                            image.data[j + 2] = rgb[i + 2];
                            image.data[j + 3] = 255;
                        }
                        ctx.putImageData(image, 0, 0);
                    }
                }
            } catch (e) {
                console.warn("LumiLang: frame", e);
            }
            this._raf = requestAnimationFrame(step);
        };
        this._raf = requestAnimationFrame(step);
    }
}

/* The sidebar page: the panel `?panel=` names, remembered by this browser. */
class LumiLangPanel extends Screen {
    get panelId() {
        return new URLSearchParams(location.search).get("panel") || localStorage.getItem(KEY);
    }

    /* The browser keeps the panel an address names once Home Assistant has taken it, not before: a real panel's id is refused. */
    _remember(id) {
        try { localStorage.setItem(KEY, id); } catch { /* private mode */ }
    }

    get view() { return this.panelId ? "panel" : "intro"; }

    get _admin() { return this._hass?.user?.is_admin !== false; }

    /* A kiosk's user can't open Displays, so there is nowhere to go back to. */
    get canLeave() { return this._admin; }

    connectedCallback() {
        this.style.height = "100dvh";   // the page is the panel; HA's wrapper gives no height
        super.connectedCallback();
    }

    size() {
        return glassFor(this._info?.size, this._info?.turns, this._window(), portraitNow());
    }

    _window() {
        const r = this._stage.getBoundingClientRect();
        return { w: Math.max(120, Math.floor(r.width)), h: Math.max(120, Math.floor(r.height)), dpi: 96, shape: "rect" };
    }

    /* How big this panel's screen is (HA-154): asked once of a new browser panel, and from its menu. The screen goes on
     * running behind the sheet. `asked`: opened from the menu, so it can be closed without choosing. */
    async _askSize(asked = false) {
        const info = this._info, sheet = this._sheet, gen = this._gen, id = this.panelId;
        if (!info || !sheet.hidden) return;
        let others = [];
        if (this._admin) {
            try {
                others = (await this._hass.callWS({ type: "lumilang/panels/list" })).panels.filter((p) => !p.virtual && p.sized && p.display);
            } catch { /* the sheet offers the other choices */ }
        }
        if (gen !== this._gen || !sheet.hidden) return;
        const el = (tag, props = {}) => Object.assign(document.createElement(tag), props);
        const device = sizeOf(window.screen.width, window.screen.height), now = sizeOf(this._window().w, this._window().h);
        const kept = info.size;
        const chosen = !kept ? (info.ask_size ? "screen" : "follow") : info.turns ? "screen" : "custom";
        const rows = [];
        const choice = (value, text, ...more) => {
            const radio = el("input", { type: "radio", name: "size", value, checked: value === chosen });
            const label = el("label");
            label.append(radio, el("span", { textContent: text }), ...more);
            for (const field of more) field.addEventListener("focus", () => { radio.checked = true; });
            rows.push(label);
        };
        choice("screen", this._str("size_screen", device));
        choice("window", this._str("size_window", now));
        let pick;
        if (others.length) {
            pick = el("select", { ariaLabel: this._str("size_panel") });
            pick.append(...others.map((p, i) => el("option", { value: i, textContent: `${p.name} · ${p.display.w} × ${p.display.h}` })));
            choice("panel", this._str("size_panel"), pick);
        }
        const num = (value, text) => el("input", { type: "number", min: 120, max: MOST_PX, value, ariaLabel: this._str(text), inputMode: "numeric" });
        const w = num((kept ?? now).w, "size_width"), h = num((kept ?? now).h, "size_height");
        choice("custom", this._str("size_custom"), w, el("span", { textContent: "×" }), h);
        choice("follow", this._str("size_follow"));
        const acts = el("div", { className: "acts" });
        const use = el("button", { type: "button", className: "btn", textContent: this._str("size_use") });
        if (asked) {
            const cancel = el("button", { type: "button", className: "btn text", textContent: this._str("cancel") });
            cancel.addEventListener("click", () => { sheet.hidden = true; });
            acts.append(cancel);
        }
        acts.append(use);
        const fail = el("p", { role: "alert" });
        use.addEventListener("click", async () => {
            const value = sheet.querySelector('input[name="size"]:checked')?.value;
            let size = null;
            if (value === "screen") size = { ...device, turns: true };
            else if (value === "window") size = now;
            else if (value === "panel") {
                const { w, h, dpi, shape, color, nodes } = others[pick.value].display;
                size = { w, h, dpi, shape, color, nodes };
            } else if (value === "custom") size = { w: Math.round(Number(w.value)), h: Math.round(Number(h.value)) };
            use.disabled = true;
            try {
                await this._hass.callWS({ type: WS.size, panel_id: id, size });
                sheet.hidden = true;
                this._start();
            } catch (e) {
                use.disabled = false;
                fail.textContent = this._str("failed", { error: await this._why(e) });
            }
        });
        const title = el("h2", { textContent: this._str("size_title") });
        sheet.setAttribute("aria-label", title.textContent);
        sheet.replaceChildren(title, el("p", { textContent: this._str("size_lead") }), ...rows, fail, acts);
        sheet.hidden = false;
    }

    _back() { this._go("/lumilang"); }

    noPanel() {
        const el = (tag, text, cls) => Object.assign(document.createElement(tag), { textContent: text ?? "", className: cls ?? "" });
        const list = el("ul");
        for (const k of ["intro_1", "intro_2", "intro_3"]) list.append(el("li", this._str(k)));
        const acts = el("div", "", "acts");
        if (this.canLeave) {
            const cancel = el("button", this._str("cancel"), "btn text");
            cancel.type = "button";
            cancel.addEventListener("click", () => this._back());
            acts.append(cancel);
        }
        if (!this._admin) {   // only an administrator can add a panel: say so instead of a button that fails  @req HA-306
            this._say.textContent = "";
            this._intro.replaceChildren(el("h2", this._str("intro_title")), el("p", this._str("intro_admin")));
            this._intro.hidden = false;
            return;
        }
        const go = el("button", this._str("adopt"), "btn");
        go.type = "button";
        go.addEventListener("click", () => { go.disabled = true; this._adopt().finally(() => { go.disabled = false; }); });
        acts.append(go);
        this._say.textContent = "";
        this._canvas.hidden = true;
        this._intro.replaceChildren(el("h2", this._str("intro_title")), el("p", this._str("intro_lead")), list, acts);
        this._intro.hidden = false;
    }

    _menuItems() {
        const id = this._info?.device_id;
        return [
            ...(this._admin && id ? [{ key: "open_device", run: () => this._leaveTo(`/config/devices/device/${id}`) }] : []),
            ...(this._admin ? [{ key: "open_displays", run: () => this._leaveTo("/lumilang/panels") }] : []),
            ...(this._info ? [{ key: "size_menu", run: () => this._askSize(true) }] : []),
            // Always here, while the note's button beside the glass goes after a moment.  @req HA-306
            ...(document.fullscreenEnabled ? [document.fullscreenElement ? { key: "size_full_end", run: () => document.exitFullscreen().catch(() => {}) }
                : { key: "size_full", run: () => this.requestFullscreen().catch(() => {}) }] : []),
            { key: "exit_panel", run: () => this._leaveTo(null) },
            ...this._modeItems(),
        ];
    }

    /* The drawing modes as menu choices, where the bundle has them (WEB-109). */
    _modeItems() {
        const draw = this._draw;
        if (!draw) return [];
        const names = this._modeNames(), label = this._str("drawing");
        return ["accelerated", "exact", "diff"].map((mode) => ({
            text: `${label}: ${names[mode]}${mode === draw.mode && draw.why ? ` (${draw.why})` : ""}`, checked: mode === draw.mode,
            run: () => { gpuOf(this._info).then((got) => { got?.rememberMode(mode, this._modeView); this._start(); }); },
        }));
    }

    /* Leaving panel mode: this browser forgets the panel (it stays in Home Assistant), then goes on to `path`. */
    _leaveTo(path) {
        this._forget();
        this._stop();
        if (path) return this._go(path);
        if (this._admin) return this._go("/lumilang");
        history.replaceState(null, "", location.pathname);
        this._start();
    }

    _forget() {
        try { localStorage.removeItem(KEY); } catch { /* private mode */ }
    }

    _removed() {
        this._forget();
        super._removed();
    }

    removedActions() {
        return [
            { key: "adopt", run: () => { history.replaceState(null, "", location.pathname); this._start(); } },
            ...(this._admin ? [{ key: "open_displays", run: () => this._go("/lumilang/panels") }] : []),
        ];
    }

    /* "Add a panel" -> Virtual panel from this browser: the entry's link carries the id and nothing else. */
    async _adopt() {
        try {
            const api = (path, body) => this._hass.callApi("POST", `config/config_entries/flow${path}`, body);
            const flow = await api("", { handler: "lumilang" });
            // It opens on the panels waiting on the broker where there are any; "other" is that list's way to the menu.
            if (flow.step_id === "pick") await api(`/${flow.flow_id}`, { panel_id: "other" });
            const done = await api(`/${flow.flow_id}`, { next_step_id: "virtual" });
            const id = new URL(done.description_placeholders.link, location.href).searchParams.get("panel");
            history.replaceState(null, "", `${location.pathname}?panel=${id}`);
            this._start();
        } catch (e) {
            this._intro.querySelector(".alert")?.remove();
            const alert = document.createElement("div");
            alert.className = "alert warn";
            alert.innerHTML = svg(ICON.alert);
            alert.append(Object.assign(document.createElement("span"), { textContent: this._str("failed", { error: reasonOf(e) }) }));
            this._intro.append(alert);
        }
    }
}

/* The dashboard card: a screen (`screen`, or `ready` with its `entities`: card.js); or, as before, this browser as a
 * panel (`panel_id`, else the one it remembers), or `mirror: <panel id>`. */
const rowsOf = ({ ready, entities = [] }) => {
    if (ready !== "room") return ({ lights: 2, blinds: 3, heating: 3, music: 3 }[ready] ?? 6) * (ready === "lights" || ready === "blinds" ? Math.min(3, entities.length || 1) : 1);
    const lights = entities.filter((e) => e.startsWith("light.")).length;   // two to a row; anything else has a row of controls
    return Math.max(2, Math.ceil(lights / 2) + 2 * (entities.length - lights));
};
class LumiLangCard extends Screen {
    /* Home Assistant says after setConfig that the card stands in a grid, whose place decides its height. */
    get layout() { return this._layout; }
    set layout(v) { this._layout = v; this._view?.least(); }

    setConfig(config) {
        const shows = Boolean(config?.screen || config?.file || config?.ready);
        if (this._config && shows !== this._shows) {   // a panel and a screen are two elements: Home Assistant makes this one anew
            queueMicrotask(() => this.dispatchEvent(new CustomEvent("ll-rebuild", { bubbles: true, composed: true })));
            return;
        }
        this._config = config || {};
        if (!this._shows) { if (this._hass && this.isConnected) this._start(); return; }
        this._mount();
        this._view?.configure(this._config);
    }

    /* Whether this card shows a screen of its own, rather than being or mirroring a panel. */
    get _shows() { return Boolean(this._config?.screen || this._config?.file || this._config?.ready); }

    async _mount() {
        if (this._mounting) return;
        this._mounting = true;
        const [card, rule, all] = await Promise.all([CARD.catch(() => null), LINKS.catch(() => null), TEXT]);
        this._strings = all;
        if (!card || !rule) { this._text("card_no_engine"); return; }   // the file did not arrive: a reload asks again
        const { CardView } = card;
        const box = document.createElement("div");
        box.style.height = "100%";
        this.shadowRoot.replaceChildren(Object.assign(document.createElement("style"), { textContent: ":host { display: block; height: 100%; }" }), box);
        this._view = new CardView(this, box.attachShadow({ mode: "open" }), (key, vars) => this._str(key, vars), rule);
        this._view.configure(this._config);
        if (this._hass) this._view.hass(this._hass);
        if (this.isConnected) this._view.connect();
    }

    set hass(hass) {
        if (!this._shows) { super.hass = hass; return; }
        this._hass = hass;
        this._view?.hass(hass);
    }

    get hass() { return this._hass; }

    connectedCallback() { if (this._shows) this._view?.connect(); else super.connectedCallback(); }

    disconnectedCallback() { if (this._shows) this._view?.disconnect(); else super.disconnectedCallback(); }

    getGridOptions() { return this._shows ? { columns: 12, rows: rowsOf(this._config), min_columns: 6, min_rows: 2 } : {}; }

    /* The engine's own account of what it drew, once it stands (the editor's check). */
    async drawnTree(most) {
        const until = performance.now() + most;
        while (performance.now() < until) {
            const v = this._view;
            if (v?.panel && !v.canvas.hidden && v.draws > 3) {
                await new Promise((r) => setTimeout(r, 300));
                const tree = v.panel?.tree() ?? [];
                if (tree.length) return tree; // empty: a neighbour's fault took the shared engine down; the next frame draws again
            }
            await new Promise((r) => setTimeout(r, 50));
        }
        throw new Error("not drawn");
    }

    get mirrorOf() { return this._config?.mirror || null; }

    /* `page: true` (the Displays page's live view) is a whole page with a header; on a dashboard it is a card. */
    get view() { return this.mirrorOf && this._config?.page ? "live" : null; }

    get panelId() { return this.mirrorOf || this._config?.panel_id || localStorage.getItem(KEY); }

    getCardSize() { return this._shows ? rowsOf(this._config) : 6; }

    size() {
        const w = Math.max(120, Math.floor(this.getBoundingClientRect().width));
        // A browser panel of a stored size keeps it in a card too: the card shows the panel, it is no size of its own.
        return glassFor(this._info?.size, this._info?.turns, { w, h: Math.round(w * 0.6), dpi: 96, shape: "rect" }, portraitNow());
    }

    noPanel() { this._text("no_panel_card"); }

    /* A new card: the room this home has most to use in, else its lights. */
    static async getStubConfig(hass) {
        const { devicesFor } = await CARD, room = devicesFor(hass, "room");
        const stub = room.length ? { ready: "room", entities: room } : { ready: "lights", entities: devicesFor(hass, "lights") };
        LumiLangCard.offered = JSON.stringify(stub);   // nobody chose it: the editor starts with the choice
        return stub;
    }

    static texts() { return TEXT; }

    static async getConfigElement() {
        const { defineEditor } = await import(beside("card-editor.js"));
        defineEditor(await CARD, LumiLangCard);
        return document.createElement("lumilang-card-editor");
    }
}

/* HA's app can swap a scoped-registry polyfill in for window.customElements after this module ran: define in the
 * registry it uses, once it has defined its own root element there. */
(function define() {
    if (!customElements.get("home-assistant")) return setTimeout(define, 50);
    if (customElements.get("lumilang-panel")) return;
    customElements.define("lumilang-panel", LumiLangPanel);
    customElements.define("lumilang-card", LumiLangCard);
    TEXT.then((all) => {
        const lang = (document.documentElement.lang || "en").split("-")[0];
        window.customCards = window.customCards || [];
        const say = (key) => (all[lang] || all.en)[key] || all.en[key];
        window.customCards.push({ type: "lumilang-card", name: say("card_name"), description: say("card_description"), preview: true,
            getEntitySuggestion: (hass, id) => fit?.suggest(hass, id, "custom:lumilang-card", say) ?? null });
    });
})();
