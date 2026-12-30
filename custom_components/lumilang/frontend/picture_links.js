/* Which of a document's linked pictures the browser asks for (HA-170), for every place that draws one: the editor's
 * canvas and Try it (editor/pictures.ts), the browser panel (lumilang.js) and a dashboard card (card.js).
 * A document can come from the store, from an AI or from another person, and in a home an address alone can switch a
 * thing on. So Home Assistant's own cameras load by themselves, a link into the home once the person pressed for it,
 * and one to the person's own machine never. What a public name resolves to is not seen here. */
export const CAMERA = /^\/api\/lumilang\/camera\/[\w-]+$/;
const HOME_NAME = /(^|\.)(local|lan|home|internal|intranet|intra|private|corp|localdomain|localnet|home\.arpa|fritz\.box|speedport\.ip)$/;
const DESIGNS = 32;   // as many keep their presses
export const PRUNE_MS = 4000;   // a link the glass has not asked for this long is not on it (an idle glass asks each second)

/** A camera's or a player's link is Home Assistant's own address for a panel: the page's own address serves it, which
 * the browser reaches and does not refuse as mixed content. The link to ask, or null for any other. */
const cameraLink = (u) => (CAMERA.test(u.pathname) ? `${location.origin}${u.pathname}${u.search}` : null);

/** An icon of the document's provider: the renderer asks `<provider><name>.a8` (wasi.js), and a picture's link always with
 * its box and `fmt=raw` at the end (pictures.js). */
const isIcon = (url) => url.endsWith(".a8");

/** Whether icons are asked from there: out on the internet, and an address as the format means it, a folder: no query and no "#". */
const iconsFrom = (u) => /^https?:$/.test(u.protocol) && !u.search && !u.href.includes("#") && !u.href.includes("?") && reach(u) === "ask";

/** Whether the document's icons come from an address this page does not ask: one in the home, or more than a folder. */
export function iconsHeld(doc) {
    try { return !iconsFrom(new URL(doc.icons.provider)); } catch { return false; }
}

/** The document as it is drawn where it is only looked at: no address is asked for its icons, and those built in stand for them. */
export function withoutIconAddress(doc) {
    if (!doc?.icons || !("provider" in doc.icons)) return doc;
    const { provider: _, ...icons } = doc.icons;
    return { ...doc, icons };
}

/** "ask", "press" (into the home) or "never" (this machine, link-local, not a host), by the host as the browser reads it. */
export function reach(u) {
    const host = u.hostname.toLowerCase().replace(/\.+$/, "");
    if (u.username || u.password) return "never";   // the browser would not ask it, and it reads as another host than it is
    if (u.origin === location.origin) return "press";
    if (host.startsWith("[")) return /^\[(::1?\]|::ffff:|fe[89ab]|ff)/.test(host) ? "never" : "press";
    const v4 = host.match(/^(\d+)\.(\d+)\.\d+\.\d+$/);
    if (v4) {
        const a = +v4[1], b = +v4[2];
        if (a === 0 || a === 127 || (a === 169 && b === 254) || a >= 224) return "never";
        return a === 10 || (a === 172 && b >> 4 === 1) || (a === 192 && b === 168) || (a === 100 && b >> 6 === 1) ? "press" : "ask";
    }
    if (!host || host === "localhost" || host.endsWith(".localhost")) return "never";
    return !host.includes(".") || HOME_NAME.test(host) || host === location.hostname.toLowerCase() ? "press" : "ask";
}

/** A link as the browser reads it: what is asked, not how it was written (a number for an address, say). */
export const asRead = (link) => { try { return new URL(link).href; } catch { return link; } };

/** The link as the document has it, without the box the renderer asks it at. */
const written = (url) => url.replace(/[?&](w=\d+&h=\d+&)?fmt=raw$/, "");

/** A design's pictures: `fetch` for the renderer, `held()` the links that wait for a press, which `tell(links)` hears of
 * whenever they change, `load(links)` the press and `leave(links)` the other key. `of(design)`: the design shown, by what no other one shares; each has presses of its own. */
export function pictureGate(tell = (_links) => {}) {
    const designs = new Map(), waiting = new Map();   // design -> what was pressed; link -> when the glass last asked for it
    const left = new Set();
    let design = "", pressed = new Set(), timer = 0, told = "[]";
    const held = () => [...waiting.keys()];
    const say = () => {
        const now = JSON.stringify(held());
        if (now !== told) { told = now; tell(held()); }
    };
    const prune = () => {
        clearTimeout(timer);
        const now = Date.now();
        for (const [link, at] of waiting) if (now - at >= PRUNE_MS) waiting.delete(link);
        if (waiting.size) timer = setTimeout(prune, PRUNE_MS - (now - Math.min(...waiting.values())));
        say();
    };
    return {
        held,
        async fetch(url, init) {
            let u;
            try { u = new URL(url, location.href); } catch { throw new TypeError("not a link"); }
            if (isIcon(url)) {
                if (!iconsFrom(u)) throw new TypeError("not an address this page asks for icons");
                return fetch(url, init);
            }
            const camera = cameraLink(u);
            if (camera) return fetch(camera, init);
            const how = reach(u);
            if (how === "never") throw new TypeError("not a link this page asks");
            if (how === "ask") return fetch(url, init);
            const link = written(url);
            if (pressed.has(link)) return fetch(url, init);
            if (!left.has(link)) { waiting.set(link, Date.now()); prune(); }
            return new Response(null, { status: 304 });   // nothing new: the renderer keeps its placeholder and asks again soon
        },
        load(links) {
            for (const link of links) { pressed.add(link); waiting.delete(link); }
            say();
        },
        /** Not loaded, and no longer asked about. */
        leave(links) {
            for (const link of links) { left.add(link); waiting.delete(link); }
            say();
        },
        of(id) {
            if (id === design) return;
            designs.delete(design);   // the one left last is the last to go
            designs.set(design, pressed);
            if (designs.size > DESIGNS) designs.delete(designs.keys().next().value);
            design = id;
            pressed = designs.get(id) ?? new Set();
            left.clear();   // for as long as the design is shown
            waiting.clear();
            say();
        },
    };
}

/** What is said of the links that wait, with their addresses in full, and its keys. `say(key, vars)`: the page's texts. */
export function heldNote(links, say, gate) {
    const key = (name, press) => {
        const b = Object.assign(document.createElement("button"), { type: "button", className: "btn text", textContent: say(name) });
        b.addEventListener("click", () => press(links));
        return b;
    };
    const box = Object.assign(document.createElement("span"), { className: "held", textContent: say("note_picture_held", { address: links.map(asRead).join(", ") }) });
    box.append(" ", key("picture_load", gate.load), " ", key("picture_leave", gate.leave));
    return box;
}

/** Said once where a document's icons are left out, with a key to close it. `live`: a panel shows the same, with its icons. */
export function iconNote(say, live, close) {
    const key = Object.assign(document.createElement("button"), { type: "button", className: "btn text", textContent: say("note_icons_ok") });
    key.addEventListener("click", close);
    const box = Object.assign(document.createElement("div"), { className: "held", textContent: say(live ? "note_icons_live" : "note_icons_held") });
    box.append(" ", key);
    return box;
}
