import type { Box } from "../model/layout";

/** A finger's target (TOUCH.md), in CSS px whatever the preview's scale. */
export const FINGER = 44;

/** The page a tap at `x` turns to, none where there is none that way: the dot nearest it, and past a finger's half width
 * from the row's ends one page back or on. `dots`: the drawn dots' middles; one alone is a count ("3 / 12"), whose
 * halves step. */
export function pageAt(x: number, dots: number[], at: number, pages: number): number | null {
  const step = dots.length < pages ? (x < dots[0] ? -1 : 1) : x < dots[0] - FINGER / 2 ? -1 : x > dots[dots.length - 1] + FINGER / 2 ? 1 : 0;
  const to = step ? at + step : dots.reduce((best, d, i) => (Math.abs(d - x) < Math.abs(dots[best] - x) ? i : best), 0);
  return to < 0 || to >= pages ? null : to;
}

export interface PageDotsProps {
  /** Where the renderer drew them on the glass, in CSS px, and the glass's width. */
  dots: Box[];
  width: number;
  at: number;
  pages: number;
  /** What a page is called ("Page 2 of 3: Lights"). */
  label: (page: number) => string;
  name: string;
  onPage: (page: number) => void;
}

/**
 * The page dots of Edit layout as targets (HA-60): the panel's renderer draws them, a few pixels each; this is a finger's
 * height over the glass's whole width, under the tiles, which keep their own taps, and a control per page for the keyboard
 * and a screen reader. Turning a page is no edit.
 */
export function PageDots(p: PageDotsProps) {
  const cy = p.dots[0].y + p.dots[0].h / 2, all = p.dots.length === p.pages;
  const middles = p.dots.map((d) => d.x + d.w / 2);
  const go = (to: number | null) => { if (to !== null && to !== p.at) p.onPage(to); };
  return (
    <div class="page-dots" role="group" aria-label={p.name} style={{ top: cy - FINGER / 2, height: FINGER }}
      onClick={(e) => {
        e.stopPropagation();
        const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
        go(pageAt(((e.clientX - r.left) / (r.width || 1)) * p.width, middles, p.at, p.pages));
      }}
      onKeyDown={(e) => {
        const to = e.key === "ArrowLeft" ? p.at - 1 : e.key === "ArrowRight" ? p.at + 1 : e.key === "Home" ? 0 : e.key === "End" ? p.pages - 1 : null;
        if (to === null) return;
        e.preventDefault();
        e.stopPropagation();
        if (to < 0 || to >= p.pages) return;
        go(to);
        ((e.currentTarget as HTMLElement).children[to] as HTMLElement | undefined)?.focus();
      }}>
      {Array.from({ length: p.pages }, (_, k) => {
        const d = all ? p.dots[k] : p.dots[0];
        return <button key={k} type="button" tabIndex={k === p.at ? 0 : -1} aria-label={p.label(k)} aria-current={k === p.at ? "page" : undefined}
          style={{ left: d.x, top: FINGER / 2 - d.h / 2, width: d.w, height: d.h, pointerEvents: all ? undefined : "none" }}
          // The keyboard's press is this page; a pointer's is read by where it is, above. A count has one place for all: no pointer.
          onClick={(e) => { if (!all || e.detail === 0) { e.stopPropagation(); go(k); } }} />;
      })}
    </div>
  );
}

/** The part of the dots' area below the glass's edge, which cuts everything on it: the row is drawn a few pixels above it. */
export function PageDotsBelow(p: Pick<PageDotsProps, "dots" | "width" | "at" | "pages" | "onPage"> & { height: number }) {
  const cy = p.dots[0].y + p.dots[0].h / 2, below = cy + FINGER / 2 - p.height;
  if (below <= 0) return null;
  return (
    <div class="page-dots" aria-hidden="true" style={{ top: p.height, height: below }}
      onClick={(e) => {
        e.stopPropagation();
        const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
        const to = pageAt(((e.clientX - r.left) / (r.width || 1)) * p.width, p.dots.map((d) => d.x + d.w / 2), p.at, p.pages);
        if (to !== null && to !== p.at) p.onPage(to);
      }} />
  );
}
