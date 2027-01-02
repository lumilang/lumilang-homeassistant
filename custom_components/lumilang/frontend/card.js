/* A LumiLang screen as a dashboard card (HA-110): the picture, its presses and what is said when there is none.
 * lumilang.js loads this file when the first such card is on a page. Everything runs as the signed-in person
 * (card.py); this side draws, asks Home Assistant's own question where told to, and sends a press back. */
const WS = { renderer: "lumilang/card/renderer", open: "lumilang/card/open", press: "lumilang/card/press" };
const NEAR = "200px";          // a card this close to the page's edge is drawn already
const SETTLE_MS = 1500;        // drawing goes on this long after the last change, press or moving frame
const IDLE_MS = 1000;          // then once a second, for a clock
const RESIZE_MS = 300;         // the size has to rest this long before the screen is made anew
const PRESS_MS = 90;           // a finger that scrolls has moved by then: its touch never reaches the screen
const MOVE_PX = 8;
const VARS = ["primary-color", "lovelace-background", "primary-background-color", "ha-card-background", "card-background-color",
    "secondary-background-color", "ha-card-border-color", "divider-color", "primary-text-color", "secondary-text-color", "success-color",
    "warning-color", "error-color", "state-light-active-color", "state-climate-heat-color", "state-climate-cool-color",
    "state-fan-active-color", "state-cover-active-color"];

const LOOK_MS = 250;           // where a mouse's pointer changes is asked of the engine this often at most
const TRIPS = 3;               // an engine that fails this often in a row is started again, once
const renderers = new WeakMap();   // connection -> the engine's folder and version
const modules = new Map();

/* The engine, fetched and compiled once a page however many cards draw with it. */
async function engine(conn) {
    if (!renderers.has(conn)) {
        const asked = conn.sendMessagePromise({ type: WS.renderer });
        renderers.set(conn, asked);
        asked.catch(() => renderers.delete(conn));
    }
    const { url, fw } = await renderers.get(conn);
    if (!modules.has(url)) {
        const wasm = fetch(`${url}render.wasm`).then((r) => { if (!r.ok) throw new Error(`render.wasm ${r.status}`); return r.arrayBuffer(); })
            .then((b) => WebAssembly.compile(b));
        modules.set(url, Promise.all([import(`${url}panel.js`), wasm]));
        modules.get(url).catch(() => modules.delete(url));
    }
    const [{ startPanel }, module] = await modules.get(url);
    return { startPanel, module, fw };
}

/* A CSS colour as #rrggbb over `under`; null for what is no colour (a gradient, a picture) or lets nearly all through. */
const pixel = Object.assign(document.createElement("canvas"), { width: 1, height: 1 }).getContext("2d", { willReadFrequently: true });
function solid(colour, under) {
    if (!colour) return null;
    const read = () => { const d = pixel.getImageData(0, 0, 1, 1).data; return d; };
    pixel.clearRect(0, 0, 1, 1);
    pixel.fillStyle = "rgba(0,0,0,0)";
    pixel.fillStyle = colour;
    pixel.fillRect(0, 0, 1, 1);
    if (read()[3] < 26) return null;
    pixel.clearRect(0, 0, 1, 1);
    if (under) { pixel.fillStyle = under; pixel.fillRect(0, 0, 1, 1); }
    pixel.fillStyle = colour;
    pixel.fillRect(0, 0, 1, 1);
    return `#${[...read().slice(0, 3)].map((v) => v.toString(16).padStart(2, "0")).join("")}`;
}

const heightOf = (n) => 64 * n - 8;   // Home Assistant's grid: rows of 56 px, 8 px apart

export class CardView {
    /* `host`: the card's element; `root`: where this draws; `say(key, vars)`: its texts in the person's language; `links`: picture_links.js. */
    constructor(host, root, say, links) {
        this.host = host;
        this.say = say;
        this.links = links;
        this.gate = links.pictureGate(() => { this.showNote(); this.wake(); });   // the pictures the browser asks for (HA-170)
        this.session = crypto.randomUUID?.() ?? `card-${Date.now()}-${Math.random()}`;
        root.innerHTML = `<style>
            :host { display: block; height: 100%; }
            /* No easing: the engine draws in the colour the card has now, not in one on the way to it. */
            ha-card { transition: none; display: block; position: relative; height: 100%; min-height: var(--least, 0); overflow: hidden; box-sizing: border-box; }
            canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; touch-action: pan-y; outline: none; }
            .whole canvas { object-fit: contain; }
            .whole::before { content: ""; position: absolute; inset: 0; background: var(--ground, none); }
            canvas[hidden] { display: none; }
            canvas:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
            .off canvas { opacity: .4; }
            .over { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; padding: 12px 16px;
                box-sizing: border-box; text-align: center; color: var(--secondary-text-color); font-size: 14px; line-height: 1.4; }
            .over:empty { display: none; }
            .note { position: absolute; left: 0; right: 0; bottom: 0; padding: 6px 12px; font-size: 12px; line-height: 1.35; color: var(--primary-text-color);
                background: var(--card-background-color); border-top: 1px solid var(--divider-color); }
            .note:empty { display: none; }
            .held { display: block; overflow-wrap: anywhere; }
            .held .btn { min-height: 36px; padding: 0 12px; border: 0; background: none; font: inherit; font-weight: 500; color: var(--primary-color); cursor: pointer; }
            ul { list-style: none; margin: 0; padding: 0; width: 100%; overflow: auto; }
            li button { display: flex; justify-content: space-between; gap: 12px; width: 100%; min-height: 44px; align-items: center; border: 0; background: none; font: inherit;
                color: var(--primary-text-color); cursor: pointer; text-align: left; }
            .probe { display: none; }
        </style><ha-card><canvas tabindex="0" role="group" hidden></canvas><div class="over" role="status"></div><div class="note" role="status"></div><span class="probe"></span></ha-card>`;
        const $ = (q) => root.querySelector(q);
        [this.card, this.canvas, this.over, this.note, this.probe] = ["ha-card", "canvas", ".over", ".note", ".probe"].map($);
        this.config = {};
        this.panel = null;
        this.seen = false;
        this.gen = 0;
        this.caps = [];
        this.devices = [];   // the devices on the card, as the server says
        this.said = null;  // their states as they were last said
        this.draws = 0;   // engine calls, for the tests
        this.sizes = new ResizeObserver(() => this.resized());
        this.near = new IntersectionObserver((es) => this.visible(es.at(-1).isIntersecting), { rootMargin: NEAR });
        this.onTab = () => this.wake();
        this.onLost = () => this.lost(true);
        this.onReady = () => { this.lost(false); this.open(); };
        this.pointers();
    }

    // --- the card's life ------------------------------------------------------------------

    configure(config) {
        const was = this.config, same = JSON.stringify(was) === JSON.stringify(config);
        if (was.file !== config.file) this.madeFor(null);
        this.config = config;
        this.least();
        if (this.live && !same) this.open();
    }

    /* Outside a grid the card is as tall as its screen; in one, as its place. Home Assistant says which after setConfig. */
    least() {
        const grid = this.host.layout === "grid", auto = this.config.grid_options?.rows === "auto", own = this.made && (auto || !grid);
        this.card.style.setProperty("--least", own || (grid && !auto) ? "0" : auto ? "120px" : `${heightOf(this.host.getGridOptions().rows)}px`);
        // A kept screen whose place sets no height is as high as its proportions make it (HA-305).
        Object.assign(this.card.style, own ? { height: "auto", aspectRatio: `${this.made.w} / ${this.made.h}` } : { height: "", aspectRatio: "" });
    }

    hass(hass) {
        const first = !this.h;
        this.least();
        this.h = hass;
        if (this.live && (first || this.themes !== hass.themes || this.dark !== hass.themes?.darkMode)) {
            this.themes = hass.themes;
            this.dark = hass.themes?.darkMode;
            // The theme's variables are on the page once Home Assistant has painted it.
            requestAnimationFrame(() => (first ? this.open() : this.repaint()));
        }
        // What is said beside the picture says what the devices do now, too.
        if (this.said && this.shown.some((id) => this.said[id] !== hass.states[id])) this.tell();
    }

    connect() {
        this.live = true;
        this.least();
        this.sizes.observe(this.card);
        this.near.observe(this.host);
        document.addEventListener("visibilitychange", this.onTab);
        this.styled = new MutationObserver(() => this.repaint());
        this.styled.observe(document.documentElement, { attributes: true, attributeFilter: ["style", "class"] });
        if (this.h) this.open();
    }

    disconnect() {
        this.live = false;
        this.gen += 1;
        this.sizes.disconnect();
        this.near.disconnect();
        this.styled?.disconnect();
        document.removeEventListener("visibilitychange", this.onTab);
        this.listen(null);
        this.close();
        this.panel?.close();
        this.panel = null;
        clearTimeout(this.resting);
        clearTimeout(this.idle);
        cancelAnimationFrame(this.raf);
        this.raf = 0;
    }

    listen(conn) {
        if (this.conn === conn) return;
        this.conn?.removeEventListener("disconnected", this.onLost);
        this.conn?.removeEventListener("ready", this.onReady);
        this.conn = conn;
        conn?.addEventListener("disconnected", this.onLost);
        conn?.addEventListener("ready", this.onReady);
    }

    lost(lost) {
        this.away = lost;
        this.card.classList.toggle("off", lost);
        if (lost) this.unsub = null;   // the subscription went with the connection
        this.showNote();
    }

    // --- the screen -----------------------------------------------------------------------

    madeFor(glass) {
        this.made = glass;
        this.card.classList.toggle("whole", !!glass);
        this.least();
        this.card.style.removeProperty("--ground");
    }

    /* The glass the engine draws on; a kept screen's is the one it was made for (HA-305), shown whole at the card's size. */
    get size() {
        return this.made ?? { w: Math.max(120, Math.min(2400, this.card.clientWidth)), h: Math.max(48, Math.min(2400, this.card.clientHeight)), dpi: 119 };
    }

    resized() {
        clearTimeout(this.resting);
        this.resting = setTimeout(() => {
            const now = this.size;
            const glass = this.opening ?? this.glass;
            if (this.live && this.card.clientWidth && (now.w !== glass?.w || now.h !== glass?.h)) this.open();
        }, this.glass ? RESIZE_MS : 0);
    }

    theme() {
        const read = (name) => { this.probe.style.color = ""; this.probe.style.color = `var(--${name}, transparent)`; return getComputedStyle(this.probe).color; };
        const vars = {};
        const page = solid(read("primary-background-color")) || "#ffffff";
        for (const name of VARS) { const c = solid(read(name), page); if (c) vars[name] = c; }
        // What the card really stands on, a theme's own card background included, however it is written.
        const card = solid(getComputedStyle(this.card).backgroundColor, page);
        if (card) vars["ha-card-background"] = card;
        return { mode: this.h.themes?.darkMode ? "dark" : "light", vars };
    }

    repaint() {
        clearTimeout(this.painting);
        this.painting = setTimeout(() => {
            if (this.live && this.shownTheme && JSON.stringify(this.theme()) !== this.shownTheme) this.open();
        }, 100);
    }

    close() {
        const u = this.unsub;
        this.unsub = null;
        u?.().catch?.(() => {});
    }

    text(key, vars) { this.over.replaceChildren(document.createTextNode(key ? this.say(key, vars) : "")); }

    async open() {
        // A question stands: another size or colour can wait for its answer, which would count for nothing after it.
        if (this.asking && this.unsub) { this.late = true; return; }
        const gen = ++this.gen, c = this.config, h = this.h;
        if (!this.live || !h) return;
        this.listen(h.connection);
        if (!c.screen && !c.file && !(c.ready && c.entities?.length)) { this.close(); this.canvas.hidden = true; this.ended = true; return this.text("card_empty"); }
        if (this.canvas.hidden) this.text("card_loading");
        if (!this.card.clientWidth) { this.glass = this.opening = null; return; }   // not laid out yet: resized() opens it
        let glass = this.opening = this.size;   // what is being opened, until `glass` holds it
        let made;
        try {
            made = await engine(h.connection);
        } catch (e) {
            if (gen === this.gen) { this.opening = null; this.plain(e); }
            return;
        }
        if (gen !== this.gen) return;
        glass = this.opening = this.size;   // as it is now: fetching the engine took a while
        const same = this.panel && this.glass?.w === glass.w && this.glass?.h === glass.h;
        const old = same ? null : this.panel;
        try {
            const panel = same ? this.panel : await this.start(made, glass);
            if (gen !== this.gen) { if (panel !== this.panel) panel.close(); return; }
            this.panel = panel;
            this.glass = glass;   // the size this engine draws at
            old?.close();
            const theme = this.theme();
            this.shownTheme = JSON.stringify(theme);
            this.shownCard = theme.vars["ha-card-background"];
            this.close();
            const unsub = await h.connection.subscribeMessage((ev) => { if (gen === this.gen) this.event(ev); }, {
                type: WS.open, session: this.session, glass: { w: glass.w, h: glass.h }, theme, caps: this.caps, own_colours: c.colours === "own",
                ...(c.screen ? { screen: c.screen } : c.file ? { file: c.file } : { ready: c.ready, entities: c.entities }),
            }, { resubscribe: false });
            if (gen !== this.gen) return unsub().catch(() => {});
            this.unsub = unsub;
        } catch (e) {
            if (gen === this.gen) this.text("card_failed", { error: e?.message || e?.code || String(e) });
        } finally {
            if (gen === this.gen) this.opening = null;
        }
    }

    /* One engine for this card. The page's shared engine (WEB-23) takes this place behind the same calls once released. */
    async start({ startPanel, module, fw }, { w, h, dpi }) {
        let told = null;
        const transport = {
            connect: async ({ onConnect }) => { onConnect(); },
            publish: (leaf, payload) => {
                if (leaf === "announce") this.caps = JSON.parse(payload).caps;
                if (leaf === "lumilang/emit" && told === this.panel) this.emit(payload);
                if (leaf === "lumilang/report") this.reported(JSON.parse(payload));
                return true;
            },
            close() {},
        };
        const panel = await startPanel({ module, transport, id: "card", fw, display: { w, h, dpi, shape: "rect" }, fetcher: this.gate.fetch });
        told = panel;
        return panel;
    }

    /* What the engine says of a document it was given: one it will not draw is said, not left as the picture before it. */
    reported(said) {
        if (said.t === "refused" && said.what === "doc") { this.refused = true; this.canvas.hidden = true; this.text("card_failed", { error: said.why }); }
        if (said.t === "built") { this.refused = false; }
    }

    event(ev) {
        if (ev.leaf) {
            if (ev.leaf === "dn/lumilang/theme" && !(this.config.file && this.caps.includes("theme"))) return;   // its colours are in the document
            if (ev.leaf === "dn/lumilang/doc") { this.ended = false; this.gate.of(ev.payload); }
            this.panel?.receive(ev.leaf.slice(3), ev.payload);
            this.wake();
        } else if (ev.glass) {
            const was = this.size;
            this.madeFor(ev.glass);
            if (this.size.w !== was.w || this.size.h !== was.h) this.open();
        } else if (ev.deleted) {
            this.canvas.hidden = this.ended = true;   // until another document comes
            this.text("card_deleted");
        } else if (ev.gone) {
            this.gone = ev.gone;
            this.devices = ev.shows;
            this.tell();
            this.none = ev.all;
            if (ev.all) { this.canvas.hidden = true; this.text("card_gone", { name: ev.gone.join(", ") }); }
            this.showNote();
        } else if (ev.confirm) {
            this.ask(ev.confirm);
        } else if (ev.more) {
            this.fire("hass-more-info", { entityId: ev.more });
        } else if (ev.true) {
            this.again(ev.true);
        } else if (ev.say) {
            this.toast(this.say(`say_${ev.say}`, ev.with));
        } else if (ev.error) {
            this.canvas.hidden = this.ended = true;
            this.text("card_failed", { error: ev.error });
        }
    }

    showNote() {
        this.note.textContent = this.away ? this.say("card_reconnecting") : this.gone?.length && !this.none ? this.say("card_gone", { name: this.gone.join(", ") }) : "";
        const held = this.gate.held();
        if (held.length && !this.away) this.note.append(this.links.heldNote(held, this.say, this.gate));
    }

    /* A screen reader and the keyboard get the devices' names and states, and Home Assistant's own dialog for them. */
    tell() {
        const each = this.shown.map((id) => [id, this.h.states[id]]), name = (id, s) => s?.attributes.friendly_name || id;
        const does = (s) => (s ? this.h.formatEntityState?.(s) ?? s.state : "");
        this.said = Object.fromEntries(each);
        this.canvas.setAttribute("aria-label", each.map(([id, s]) => (s ? `${name(id, s)}: ${does(s)}` : id)).join(", ") || "LumiLang");
        for (const b of this.over.querySelectorAll("button")) b.lastChild.textContent = does(this.h.states[b.dataset.id]);
    }

    get shown() { return this.devices.length ? this.devices : this.config.entities || []; }

    toast(message) { this.fire("hass-notification", { message }); }
    fire(type, detail) { this.host.dispatchEvent(new CustomEvent(type, { bubbles: true, composed: true, detail })); }

    /* The devices as they are, over what a finger left on the glass; not while one is on it. */
    again(state) {
        clearTimeout(this.settling);
        if (this.held) this.settling = setTimeout(() => this.again(state), RESIZE_MS);
        else { this.panel?.receive("lumilang/patch", state); this.wake(); }
    }

    /* Home Assistant's own dialog. A yes counts for this question only; card.py keeps the time. While the card is edited it also says that it is real (HA-174). */
    async ask({ id, does, what, name, also, n, seconds, opens }) {
        const title = this.say(`ask_${does}`, { name, n }), text = askText(this.say, this.host.preview, { what, name, also, opens }) || undefined;
        const helpers = await window.loadCardHelpers?.();
        let yes = false;
        const until = performance.now() + seconds * 1000;
        this.asking = id;
        if (helpers?.showConfirmationDialog) yes = await helpers.showConfirmationDialog(this.host, { title, text, confirmText: this.say(`yes_${does}`), dismissText: this.say("cancel") });
        else yes = window.confirm([title, text].filter(Boolean).join("\n"));
        if (!yes) this.send({ decline: id });
        else if (performance.now() < until) this.send({ confirm: id });
        else this.toast(this.say("say_too_late"));
        if (this.asking !== id) return;   // the press asked for another device meanwhile
        this.asking = null;
        // Not at once: a press may have a second question, and opening anew ends it.
        if (this.late) setTimeout(() => { if (this.late && !this.asking) { this.late = false; this.open(); } }, RESIZE_MS);
    }

    emit(payload) {
        if (this.muted || this.away) return;
        this.send({ payload });
    }

    send(what) {
        this.conn?.sendMessagePromise({ type: WS.press, session: this.session, ...what }).catch(() => this.toast(this.say("say_press_failed")));
    }

    /* No engine: the devices by name, each opening Home Assistant's own dialog. */
    plain(error, why = "card_no_engine") {
        console.warn("LumiLang: no engine", error);
        this.canvas.hidden = true;
        this.text(why);
        const list = document.createElement("ul");
        for (const entityId of this.shown) {
            const s = this.h.states[entityId], li = document.createElement("li"), b = document.createElement("button");
            b.dataset.id = entityId;
            b.append(s?.attributes.friendly_name || entityId, document.createElement("span"));
            b.onclick = () => this.fire("hass-more-info", { entityId });
            li.append(b);
            list.append(li);
        }
        if (list.children.length) this.over.append(list);
        this.tell();
    }

    // --- drawing: nothing while out of sight, once a second while at rest ----------------------

    visible(seen) {
        this.seen = seen;
        this.wake();
    }

    get shows() { return this.live && this.seen && !document.hidden && this.panel; }

    wake() {
        this.until = performance.now() + SETTLE_MS;
        clearTimeout(this.idle);
        if (this.shows && !this.raf) this.raf = requestAnimationFrame((t) => this.step(t));
    }

    async step(now) {
        const panel = this.panel;
        if (!this.shows) { this.raf = 0; this.last = null; return; }
        try {
            this.draws += 1;
            // A press begins now, however long nothing was drawn: the pause before it is no part of how long it is held.
            const most = now - (this.touched ?? -1e9) < 500 ? 50 : 1000;
            const f = await panel.frame(Math.max(1, Math.min(most, now - (this.last ?? now - 16))));
            this.last = now;
            this.trips = 0;
            if (f && panel === this.panel) {
                this.paint(f);
                this.until = Math.max(this.until, performance.now() + 250);
            }
        } catch (e) {
            console.warn("LumiLang: frame", e);
            this.trips = (this.trips ?? 0) + 1;
            if (panel === this.panel && (this.trips >= TRIPS || e instanceof WebAssembly.RuntimeError)) { this.raf = 0; this.broke(e); return; }
        }
        if (performance.now() < this.until) { this.raf = requestAnimationFrame((t) => this.step(t)); return; }
        this.raf = 0;
        this.idle = setTimeout(() => { if (this.shows && !this.raf) this.raf = requestAnimationFrame((t) => this.step(t)); }, IDLE_MS);
    }

    /* The engine is gone: a new one takes the card once; after that the devices by name do. */
    broke(error) {
        const panel = this.panel;
        this.panel = this.glass = null;
        this.trips = 0;
        try { panel?.close(); } catch { /* it is gone already */ }
        this.close();
        if (this.restarted) return this.plain(error, "card_stopped");
        this.restarted = true;
        this.open();
    }

    paint({ image, dirty, w, h }) {
        const c = this.canvas;
        if (c.width !== w || c.height !== h) [c.width, c.height] = [w, h];
        const [x, y, dw, dh] = c.hidden ? [0, 0, w, h] : dirty;
        // Beside a drawing in its own proportions the card goes on in the drawing's ground.
        if (this.made && this.config.colours === "own") this.card.style.setProperty("--ground", `rgb(${image.data.slice(0, 3).join(" ")})`);
        c.getContext("2d").putImageData(this.clear(image, x, y, dw, dh), x, y);
        if (c.hidden && !this.none && !this.refused && !this.ended) { c.hidden = false; this.text(""); }
    }

    /* The drawn part, clear wherever the engine drew nothing but the card's own colour: the card shows through, in the
     * theme's exact colour (the engine draws in 16 bits) or its picture. A copy: the engine goes on drawing over its own. */
    clear(image, x, y, dw, dh) {
        const from = new Uint32Array(image.data.buffer, image.data.byteOffset, image.width * image.height), out = new ImageData(dw, dh);
        const to = new Uint32Array(out.data.buffer), ground = this.ground(from[0]);
        for (let r = 0; r < dh; r++) {
            const at = (y + r) * image.width + x;
            for (let i = 0; i < dw; i++) { const p = from[at + i]; to[r * dw + i] = p === ground ? 0 : p; }
        }
        return out;
    }

    /* The colour in the picture's corner, where it is the card's (each channel within what 16 bits round off), else none. */
    ground(corner) {
        const want = this.config.colours !== "own" && this.shownCard;
        if (!want) return null;
        const near = [0, 8, 16].every((s, i) => Math.abs(((corner >>> s) & 255) - parseInt(want.slice(1 + 2 * i, 3 + 2 * i), 16)) <= 8);
        return near ? corner : null;
    }

    // --- a finger -----------------------------------------------------------------------------

    pointers() {
        const c = this.canvas;
        const at = (e) => {
            const r = c.getBoundingClientRect(), x = c.width / r.width, y = c.height / r.height, by = this.made ? Math.max(x, y) : 0;   // `contain`: as large as fits, in the middle
            return [(e.clientX - r.left - r.width / 2) * (by || x) + c.width / 2, (e.clientY - r.top - r.height / 2) * (by || y) + c.height / 2];
        };
        const touch = (xy, down) => { if (this.panel) { this.touched = performance.now(); this.panel.touch(...xy, down); this.wake(); } };
        let held = null;   // {id, from, now, down, timer}
        this.held = null;
        const over = (e) => {
            const now = performance.now(), [x, y] = at(e);
            if (this.panel && (!this.spots || now - this.spotted > LOOK_MS)) {
                this.spotted = now;
                try { this.spots = pressable(this.panel.tree()); } catch { this.spots = []; }
            }
            c.style.cursor = (this.spots || []).some((n) => x >= n.x && x < n.x + n.w && y >= n.y && y < n.y + n.h) ? "pointer" : "";
        };
        const press = () => { if (held && !held.down) { held.down = true; touch(held.from, true); if (held.now !== held.from) touch(held.now, true); } };
        c.addEventListener("pointerdown", (e) => {
            if (e.button || held || this.away) return;
            const xy = at(e);
            this.muted = false;
            held = this.held = { id: e.pointerId, from: xy, now: xy, x: e.clientX, down: false };
            c.setPointerCapture(e.pointerId);
            if (e.pointerType === "mouse") press(); else held.timer = setTimeout(press, PRESS_MS);
        });
        c.addEventListener("pointermove", (e) => {
            if (!held && e.pointerType === "mouse") over(e);
            if (held?.id !== e.pointerId) return;
            held.now = at(e);
            if (Math.abs(e.clientX - held.x) > MOVE_PX) press();
            if (held.down) touch(held.now, true);
        });
        const end = (e) => {
            if (held?.id !== e.pointerId) return;
            clearTimeout(held.timer);
            const was = held;
            if (e.type === "pointerup") { press(); touch(at(e), false); } else if (was.down) {   // the browser scrolls: nothing was pressed, and a slider goes back to its device
                this.muted = true;
                touch([-1000, -1000], true);
                touch([-1000, -1000], false);
                setTimeout(() => this.send({ again: true }), RESIZE_MS);
            }
            held = this.held = null;
        };
        c.addEventListener("pointerup", end);
        c.addEventListener("pointercancel", end);
        c.addEventListener("keydown", (e) => {
            const first = this.shown[0];
            if (first && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); this.fire("hass-more-info", { entityId: first }); }
        });
    }
}

/* Under the question's title: while the card is edited, that this is no preview
 * (HA-174); then the action where the title does not say it, and what else the press reaches. */
export function askText(say, editing, { what, name, also, opens }) {
    const real = editing && say(`real_${opens || "other"}`, { name });
    return [real, what, also.length && say("ask_also", { names: also.join(", ") })].filter(Boolean).join(" · ");
}

/* What a finger acts on, of the engine's tree: a mouse's pointer is a hand over it. A drawing's tile ("t1") is only swiped. */
const acts = (n) => n.emit || n.emit_change || (n.clickable && !/^t\d+$/.test(n.name || ""));
export const pressable = (tree) => tree.filter((n) => !n.hidden && n.w > 0 && n.h > 0 && acts(n));

/* How many of the grid's rows a drawn screen needs: what it draws and 16 px above and below. The page's own nodes lie
 * above depth 4: its head, its dots, the tile and the drawing's root. */
export function rowsOf(tree) {
    const ends = tree.filter((n, i) => !n.hidden && n.depth > 3 && n.w > 0 && n.h > 0 && (acts(n) || !(tree[i + 1]?.depth > n.depth)));
    if (!ends.length) return 2;
    const high = Math.max(...ends.map((n) => n.y + n.h)) - Math.min(...ends.map((n) => n.y));
    return Math.min(10, Math.max(2, Math.ceil((high + 40) / 64)));
}

/* What a drawn screen (HA-117) does wrong at the size it stands at, said for the AI that drew it: `tree` is the engine's.
 * A drawn text stands apart from its sentence ([0], [1]), since it may show what the AI is not told (draft.py `told`).
 * `least`: the smallest side of a pressed thing in px; the page of a panel gives its own, 6.5 mm there (@req HA-270). */
export function faultsOf(all, w, h, least = 42) {
    // A whole device's own controls ("t1.power" and what is in it) are ours, not the AI's to mend.
    let inside = Infinity;
    const tree = all.filter((n) => {
        if (n.depth <= inside) inside = /^t\d+\./.test(n.name || n.emit || "") ? n.depth : Infinity;
        return inside === Infinity;
    });
    const out = new Map(), at = `at ${w} by ${h} px`, edge = least === 42 ? "card" : "glass", seen = tree.filter((n) => !n.hidden && n.w > 0 && n.h > 0);
    const add = (say, ...texts) => out.set(JSON.stringify([say, texts]), { say, texts: texts.map((t) => String(t).slice(0, 400)) });
    const over = (a, b) => [Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x), Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y)];
    // A key and a row carry their label's text too: only what holds nothing further is a text on the glass.
    const leaf = (n) => { const next = tree[tree.indexOf(n) + 1]; return !(next && next.depth > n.depth); };
    const name = (n) => n.name || n.emit || n.emit_change || "";
    const texts = seen.filter((n) => n.text && leaf(n) && !n.emit_change), keys = seen.filter(acts);
    for (const n of texts) {
        if (n.text.startsWith("{") || /\{[^{}]*(==|!=|\?|\|\||&&|\()/.test(n.text)) add("the text [0] shows its own expression: the panel cannot read it. Choices are \"a ? 'x' : 'y'\" with single quotes, at most 5 in a row and at most 8 comparisons", n.text);
        if (n.x < -1 || n.y < -1 || n.x + n.w > w + 1 || n.y + n.h > h + 1) add(`the text [0] runs off the ${edge} ${at}`, n.text);
    }
    // Cut off by a row that is too low or too narrow for it.
    const around = [];
    for (const n of tree) {
        around.length = Math.min(around.length, n.depth);
        const by = around.find((p) => p && p.depth > 1 && (n.y + n.h > p.y + p.h + 2 || n.x + n.w > p.x + p.w + 2));
        if (by && !n.hidden && n.text && leaf(n) && !n.emit_change) add(`the text [0] is cut off: what it stands in is ${by.w} by ${by.h} px ${at}`, n.text);
        around[n.depth] = n;
    }
    for (const n of keys) {
        if (n.x < -1 || n.y < -1 || n.x + n.w > w + 1 || n.y + n.h > h + 1) add(`the control [0] runs off the ${edge} ${at}`, name(n));
        if (n.w < least - 2 || n.h < least - 2) add(`the control [0] is ${n.w} by ${n.h} px ${at}; at least ${least} by ${least}`, name(n));
    }
    keys.forEach((a, i) => keys.slice(i + 1).forEach((b) => { const [x, y] = over(a, b); if (x > 2 && y > 2) add(`the controls [0] and [1] overlap ${at}`, name(a), name(b)); }));
    texts.forEach((a, i) => texts.slice(i + 1).forEach((b) => { const [x, y] = over(a, b); if (x > 4 && y > 5) add(`the texts [0] and [1] lie on each other ${at}`, a.text, b.text); }));
    if (!texts.length && !keys.length && tree.length === all.length) add(`nothing readable is drawn ${at}`);
    return [...out.values()].slice(0, 6);
}

// --- what fits a home ---------------------------------------------------------------------------

const OPENS = ["garage", "gate", "door", "window"];
const READY_OF = { light: "lights", cover: "blinds", climate: "heating", media_player: "music" };
const WIDE = 800;   // px: made for a panel this wide, a screen is too small to read in one column of a dashboard

/* A kept screen's file as a card (HA-305): in the colours it was drawn in, in the shape of the glass it was drawn for. */
export const fileName = (file) => file.replace(/\.(lumi\.json|lumi\.xml|yaml)$/, "");
export const fileCard = ({ file, glass }) => ({ file, colours: "own", ...(glass && { grid_options: glass.w >= WIDE ? { columns: "full", rows: "auto" } : { columns: 12, rows: Math.max(2, Math.min(12, Math.round((500 * glass.h / glass.w + 8) / 64))) } }) });

export const READY = { lights: ["light", 3], blinds: ["cover", 3], heating: ["climate", 1], music: ["media_player", 1] };

const areaOf = (hass, id) => { const e = hass.entities?.[id]; return e?.area_id || hass.devices?.[e?.device_id]?.area_id || null; };
const shown = (hass, id) => { const e = hass.entities?.[id]; return !e?.hidden && !e?.entity_category; };

// The integrations whose devices are 3D printers (printer.py's BRANDS): the server finds the printer's parts.
const PRINTERS = ["ha_creality_ws", "creality", "bambu_lab", "moonraker", "octoprint", "prusalink"];

/* The home's 3D printers as cards; one without a camera is lower (HA-307). */
export async function printersOf(hass) {
    if (!Object.values(hass.entities ?? {}).some((e) => PRINTERS.includes(e.platform))) return [];
    const { printers } = await hass.callWS({ type: "lumilang/card/printers" });
    return printers.map((p) => ({ ...p, config: { ready: "printer", entities: [p.entity], ...(p.camera ? {} : { grid_options: { columns: 12, rows: 3 } }) } }));
}

/* Whether a ready screen may offer this device by itself: never what opens the home. */
export function suits(hass, id) {
    const s = hass.states[id];
    return Boolean(s && READY_OF[id.split(".")[0]] && shown(hass, id) && !OPENS.includes(s.attributes.device_class));
}

/* A room's devices, a few of each kind, in the order a hand reaches for them. */
export function roomOf(hass, area) {
    const all = Object.keys(hass.states).filter((id) => suits(hass, id) && areaOf(hass, id) === area);
    const of = (d, n) => all.filter((id) => id.startsWith(`${d}.`)).slice(0, n);
    return [...of("light", 2), ...of("cover", 1), ...of("climate", 1), ...of("media_player", 1)];
}

export function bestRoom(hass) {
    const areas = Object.keys(hass.areas || {}).map((id) => ({ id, name: hass.areas[id].name, has: roomOf(hass, id) }));
    return areas.filter((a) => a.has.length >= 3).sort((a, b) => b.has.length - a.has.length || a.name.localeCompare(b.name))[0] || null;
}

/* The devices a ready screen starts with: `first`, then others of its kind in its room, then at home. */
export function devicesFor(hass, ready, first = null) {
    if (ready === "printer") return [];   // printersOf asks the server
    if (ready === "room") return (first ? roomOf(hass, areaOf(hass, first)) : bestRoom(hass)?.has) || [];
    const [domain, most] = READY[ready];
    const all = Object.keys(hass.states).filter((id) => id.startsWith(`${domain}.`) && suits(hass, id)).sort();
    if (first) return [first];
    const room = bestRoom(hass)?.id, here = all.filter((id) => areaOf(hass, id) === room);
    return (here.length ? here : all).slice(0, most);
}

export function suggest(hass, entityId, type, say) {
    if (PRINTERS.includes(hass.entities?.[entityId]?.platform)) return [{ label: say("ready_printer"), config: { type, ready: "printer", entities: [entityId] } }];
    if (!suits(hass, entityId)) return null;
    const ready = READY_OF[entityId.split(".")[0]], out = [{ label: say(`ready_${ready}`), config: { type, ready, entities: [entityId] } }];
    const room = roomOf(hass, areaOf(hass, entityId));
    if (room.length >= 3) {
        const mine = room.includes(entityId) ? room : [entityId, ...room].slice(0, 6);
        out.push({ label: hass.areas?.[areaOf(hass, entityId)]?.name || say("ready_room"), config: { type, ready: "room", entities: mine } });
    }
    return out;
}
