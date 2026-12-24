/* A stand-in for the virtual-panel bundle's panel.js (WEB-17): records what it is sent and touched; a frame is drawn once per
 * document or state (null after: nothing changed), and tree() is that frame's widget tree: the sent document's
 * `boxes` when it has them (test/fixtures.ts nativeApi), else two tiles and their grid. At `density` 2 (display-fleet
 * PR 1189) every box is in twice the pixels; `started` and `trees` say which renderers ran and whose tree was read. */
export const sent = [];
export const touches = [];
export const started = [];
/** The colour format each renderer was started in (display.color), by id. */
export const colours = {};
/** Renderers closed, by id and density. */
export const closed = [];
export const trees = {};
/** Set by a test: `frame` makes every frame throw, `refuse` refuses every document as the renderer does. */
export const faults = { frame: null, refuse: false };
/** Every leaf each renderer was sent, by its id, at any density; `payloads` the same with what each said. */
export const received = {};
export const payloads = {};
export async function startPanel({ transport, display, id, density = 1 }) {
    let dirty = false, boxes = null;
    started.push({ id, density });
    colours[id] = display.color;
    await transport.connect({ onMessage: (leaf, text) => {
        if (density === 1) sent.push([leaf, text]);
        (received[id] ??= []).push(leaf);
        (payloads[id] ??= []).push([leaf, text]);
        dirty = true;
        if (leaf === "lumilang/doc") boxes = JSON.parse(text).boxes ?? null;
        if (leaf === "lumilang/doc" && faults.refuse) { dirty = false; transport.publish("lumilang/report", JSON.stringify({ t: "refused", what: "doc", why: "render" })); }
    }, onConnect() {} });
    const at = (b) => ({ ...b, x: b.x * density, y: b.y * density, w: b.w * density, h: b.h * density });
    return {
        frame: async () => {
            if (faults.frame) throw new Error(faults.frame);
            if (!dirty || faults.refuse) return null; // a refused document leaves a panel with none drawing nothing
            dirty = false;
            return { image: null, rgb: new Uint8Array(display.w * display.h * 3), rgba: new Uint8ClampedArray(display.w * display.h * 4 * density * density), dirty: [0, 0, display.w * density, display.h * density] };
        },
        tree: () => {
            trees[id] = (trees[id] ?? 0) + 1;
            return (boxes ?? [{ name: "grid", x: 17, y: 76, w: 446, h: 204 }, { name: "t0", x: 17, y: 76, w: 208, h: 78 },
                { name: "t1", x: 238, y: 76, w: 208, h: 78 }, { name: "t1.more", x: 250, y: 90, w: 49, h: 49 }]).map(at);
        },
        touch: (x, y, down) => { if (density === 1) touches.push([x, y, down]); }, close() { closed.push({ id, density, w: display.w }); },
    };
}
