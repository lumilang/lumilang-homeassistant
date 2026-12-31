import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { Api, Design, Screen } from "../api/types";

/** A link the glass has just left may still be asked for once; ended at once, that would read as a fault. */
const AFTER_MS = 1000;

/** A camera without a picture: the tile it is on where its key says so, and why. `camera` null: no links at all. */
export interface Missing { index: number | null; camera: string | null; reason: string }

/**
 * The camera pictures of the page the canvas draws (HA-170). The canvas draws a document and its values, and holds no
 * link of its own: while the shown screen binds a camera, the integration makes links for it and sends a new one at
 * each rotation; the renderer's page fetches them through its own address (pictures.ts). `overlay` puts them into the screen
 * the canvas draws; it returns the same object while neither the screen nor a link changed, so the canvas is not
 * redrawn for nothing. An edit that asks for other links (a camera tile made larger) keeps those it has until the new
 * ones come, so a picture never goes from the glass for a moment. `missing` are the camera tiles without a picture with the
 * reason Home Assistant gives (camera_feed.py), until one arrives; without a tile: why it gave no links at all.
 */
export function usePictures(api: Api, design: Design | null, board: string | undefined, page: number, bindings: Record<string, unknown> | undefined) {
  const cameras = useMemo(
    () => Object.entries(bindings ?? {}).filter(([, b]) => !!b && typeof b === "object" && "camera" in (b as object)),
    [bindings],
  );
  const want = cameras.length && board ? JSON.stringify([cameras, board, page]) : "";
  // The links that came, under what was asked for them (`of`: the key's camera).
  const [got, setGot] = useState<{ want: string; values: Record<string, unknown>; of: Record<string, string> }>({ want: "", values: {}, of: {} });
  const before = useRef<(() => void) | null>(null); // the subscription before this one, ended once this one's links are here
  const latest = useRef(design);
  latest.current = design;
  const [missing, setMissing] = useState<Record<string, string>>({});
  useEffect(() => {
    setMissing({});
    const endBefore = () => { before.current?.(); before.current = null; };
    if (!want || !board || !api.subscribePictures || !latest.current) return endBefore();
    let off: (() => void) | null = null;
    let gone = false, gave = false;
    const of = Object.fromEntries(cameras.map(([key, b]) => [key, String((b as { camera: unknown }).camera)]));
    api
      .subscribePictures({ design: latest.current, board, page }, (values, reasons) => {
        if (gone) return;
        if (Object.keys(values).length) {
          gave = true;
          const old = before.current;
          before.current = null;
          if (old) setTimeout(old, AFTER_MS);
          setGot((p) => ({ want, of, values: { ...(p.want === want ? p.values : {}), ...values } }));
        }
        if (reasons && Object.keys(reasons).length) setMissing((p) => {
          const next = { ...p };
          for (const [key, why] of Object.entries(reasons)) if (why) next[key] = why; else delete next[key];
          return next;
        });
      })
      .then((stop) => (gone ? stop() : (off = stop)), (err: unknown) => { if (gone) return; endBefore(); setGot({ want: "", values: {}, of: {} }); setMissing({ "": err instanceof Error ? err.message : String((err as { message?: unknown } | null)?.message ?? err) }); });
    return () => {
      gone = true;
      if (!gave) return off?.(); // no link of it is on the glass: the one before it stays until the next
      before.current?.();
      before.current = off;
    };
  }, [want]);
  useEffect(() => () => { before.current?.(); before.current = null; }, []);
  const kept = useRef<{ s: Screen; values: unknown; out: Screen } | null>(null);
  const overlay = (s: Screen): Screen => {
    if (!want || !Object.keys(got.values).length) return s;
    if (kept.current?.s === s && kept.current.values === got.values) return kept.current.out;
    // Of links asked for another screen, only those whose key is the same camera's here.
    const now = (s as { bindings?: Record<string, { camera?: string } | undefined> }).bindings;
    const values = got.want === want && !now ? got.values : Object.fromEntries(Object.entries(got.values).filter(([key]) => now?.[key.replace(/_since$/, "")]?.camera === got.of[key.replace(/_since$/, "")]));
    if (!Object.keys(values).length) return s;
    const out = { ...s, values: { ...s.values, ...values } };
    kept.current = { s, values: got.values, out };
    return out;
  };
  // A tile's keys start with its place ("t0.pic"); a drawing's are its own ("cam"), so the camera is said too. A tile has two
  // pictures, its own and the full-screen one: one reason each. Without a camera: the command itself was refused.
  const said = new Map<string, Missing>();
  const camera = new Map(cameras.map(([key, b]) => [key, String((b as { camera: unknown }).camera)]));
  for (const [key, reason] of Object.entries(missing)) {
    const at = /^t(\d+)\./.exec(key), index = at ? Number(at[1]) : null;
    if (key && !camera.has(key)) continue; // the screen has changed since
    said.set(`${index}|${camera.get(key) ?? ""}`, { index, camera: camera.get(key) ?? null, reason });
  }
  return { overlay, missing: [...said.values()] };
}
