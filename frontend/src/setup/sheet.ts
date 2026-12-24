/* The catalogue's tiles drawn a screen at a time (display-fleet HA-48): the tiles wanted together are laid out as one
 * page in the layout a tile alone gets, each screen of it is compiled with only its own tiles and drawn once by the
 * shared renderer, and cut into one drawing per tile: one compile and one frame a screen, not one a tile. The cards in
 * view go first, then those within three views of it, so a scroll finds them drawn. @req HA-48 */
import type { Design, Tile } from "../api/types";
import { pagesOf } from "../model/layout";
import { worn, type Compiler } from "./draw";
import type { Live } from "./remix";
import type { Shot, Snapshots } from "./Snapshots";

/** `live`: the colours the tile is worn in (a remix, S8; part of `key`): only the theme differs, not what is compiled. */
interface Card { key: string; tile: Tile; live: Live | null; on: (s: Shot | null) => void; near: boolean; ahead: boolean; taken: boolean }

const idle = (f: () => void) => ((globalThis as { requestIdleCallback?: (f: () => void) => void }).requestIdleCallback ?? ((g: () => void) => setTimeout(g, 50)))(f);

/** Tiles laid out together at most, in view and ahead of it: the cards of a sheet show at once, and a card scrolled into
 * view waits for the sheet being drawn. */
const SHEET = { near: 48, ahead: 12 };

export class TileSheets {
  /** What the tiles are compiled with, and the design a tile alone is on (its page's tiles replaced): set each render. */
  compiler: Compiler | null = null;
  base: Design | null = null;
  private cards = new Map<Element, Card>();
  /** Where each card was last seen: a card watched again (its colours picked anew, S8) is drawn at once, in view first. */
  private where = new WeakMap<Element, { near: boolean; ahead: boolean }>();
  private io: IntersectionObserver[] = [];
  private running = false;
  private closed = false;

  constructor(readonly snaps: Snapshots) {}

  /**
   * `el`'s tile (`key` names what it shows) drawn once the card is in view or near it, and handed to `on` (null where
   * there is no drawing); returns the stop. Watched by the sheet itself, so a card coming into view starts its drawing
   * with no render of the card between.
   */
  watch(el: Element, key: string, tile: Tile, on: (s: Shot | null) => void, live: Live | null = null): () => void {
    const was = this.where.get(el);
    const card: Card = { key, tile, live, on, near: !!was?.near, ahead: !!was?.ahead, taken: false };
    this.cards.set(el, card);
    if (was?.near || was?.ahead) void this.run();
    if (typeof IntersectionObserver === "undefined") {
      card.near = true;
      void this.run();
    } else {
      if (!this.io.length) {
        // The setup's dialog scrolls, not the page: a margin counts only on the observer's own root. Found by its role,
        // not its computed overflow: that would lay out the new step before the frame does (40 ms for 100 cards).
        const root = el.closest('[role="dialog"]');
        const make = (which: "near" | "ahead", margin: string) => new IntersectionObserver((es) => {
          for (const e of es) {
            const c = this.cards.get(e.target), w = this.where.get(e.target) ?? { near: false, ahead: false };
            w[which] = e.isIntersecting;
            this.where.set(e.target, w);
            if (c) c[which] = e.isIntersecting;
          }
          void this.run();
        }, { root, rootMargin: margin });
        this.io = [make("near", "0px"), make("ahead", "300% 0px")];
      }
      this.io.forEach((o) => o.observe(el));
    }
    return () => {
      if (this.cards.get(el) !== card) return;
      this.cards.delete(el);
      this.io.forEach((o) => o.unobserve(el));
    };
  }

  private async run() {
    if (this.running) return;
    this.running = true;
    try {
      while (!this.closed && this.compiler && this.base) {
        const waiting = [...this.cards].filter(([, c]) => !c.taken && (c.near || c.ahead));
        if (!waiting.length) break;
        const near = waiting.filter(([, c]) => c.near);
        // Ahead of the view only once the renderer has drawn everything asked for in it (the page, the widgets).
        // One sheet is worn in one set of colours: those of the first card waiting.
        const pick = (near.length ? near : waiting).filter(([, c]) => c.live === (near.length ? near : waiting)[0][1].live).slice(0, near.length ? SHEET.near : SHEET.ahead);
        const todo: [Element, Card][] = [];
        for (const [el, c] of pick) {
          c.taken = true;
          const hit = await this.snaps.keptTile(c.key).catch(() => undefined); // no renderer: draw() says none
          if (hit) this.done(el, c, hit);
          else todo.push([el, c]);
        }
        if (todo.length) {
          const shots = await this.sheet(todo.map(([, c]) => c), this.compiler, this.base, todo[0][1].live, !near.length);
          todo.forEach(([el, c], i) => this.done(el, c, shots[i]));
          // A drawing can widen its card and move others into view: before going on ahead, the observers say what is in
          // view after the frame that shows it.
          const more = [...this.cards.values()].some((c) => !c.taken && c.near);
          if (near.length && !more && typeof requestAnimationFrame === "function") await new Promise((ok) => requestAnimationFrame(() => setTimeout(ok, 0)));
        }
      }
    } finally {
      this.running = false;
    }
  }

  private done(el: Element, c: Card, s: Shot | null) {
    if (this.cards.get(el) !== c) return; // gone, or watching what it shows now
    this.cards.delete(el); // still observed: where it is stays known for its next colours (until its stop)
    c.on(s);
  }

  /** `cards`' tiles laid out together, each screen drawn once; a tile its screen drew no drawing of is drawn alone. */
  private async sheet(cards: Card[], compiler: Compiler, base: Design, live: Live | null, ahead: boolean): Promise<(Shot | null)[]> {
    const keys = [...new Set(cards.map((c) => c.key))];
    const tiles = new Map(cards.map((c) => [c.key, c.tile]));
    const one = (ks: string[]): Design => ({ ...base, pages: [{ ...base.pages[0], tiles: ks.map((k) => tiles.get(k)!) }] });
    let screens: string[][];
    try {
      const all = one(keys);
      screens = pagesOf(compiler.layout(all), all, 0).map((lp) => lp.tiles.map((t) => keys[t.index]).filter((k) => k !== undefined));
    } catch {
      screens = keys.map((k) => [k]);
    }
    const placed = new Set(screens.flat());
    for (const k of keys) if (!placed.has(k)) screens.push([k]);
    const shots = new Map<string, Shot | null>();
    for (const ks of screens) {
      if (this.closed) break;
      // A screen of its own tiles: the page a tile alone is on, with no dots for the screens after it.
      const drawn = await this.draw(compiler, one(ks), ks, live, ahead);
      for (let i = 0; i < ks.length; i++) shots.set(ks[i], drawn[i] ?? (ks.length > 1 ? (await this.draw(compiler, one([ks[i]]), [ks[i]], live, ahead))[0] : null));
    }
    return cards.map((c) => shots.get(c.key) ?? null);
  }

  private async draw(compiler: Compiler, d: Design, keys: string[], live: Live | null, ahead: boolean): Promise<(Shot | null)[]> {
    try {
      const screen = worn(await compiler.screen(d, 0), live);
      // The same screen in the panel's look, compiled while the page is idle: the first colour picked (S8) compiles nothing.
      if (d.theme !== "panel") idle(() => void compiler.screen({ ...d, theme: "panel" }, 0).catch(() => {}));
      if (screen) return await this.snaps.drawTiles(screen, keys.map((_, i) => i), keys, ahead);
    } catch { /* no drawing */ }
    return keys.map(() => null);
  }

  close() {
    this.closed = true;
    this.io.forEach((o) => o.disconnect());
    this.cards.clear();
  }
}
