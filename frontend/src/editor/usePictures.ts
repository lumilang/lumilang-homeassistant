import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { Api, Design, Screen } from "../api/types";

/** A camera without a picture: the tile it is on where its key says so, and why. `camera` null: no links at all. */
export interface Missing { index: number | null; camera: string | null; reason: string }

/**
 * The camera pictures of the page the canvas draws (HA-170). The canvas draws a document and its values, and holds no
 * link of its own: while the shown screen binds a camera, the integration makes links for it and sends a new one at
 * each rotation; the renderer's page fetches them through its own address (pictures.ts). `overlay` puts them into the screen
 * the canvas draws; it returns the same object while neither the screen nor a link changed, so the canvas is not
 * redrawn for nothing. `missing` are the camera tiles without a picture with the
 * reason Home Assistant gives (camera_feed.py), until one arrives; without a tile: why it gave no links at all.
 */
export function usePictures(api: Api, design: Design | null, board: string | undefined, page: number, bindings: Record<string, unknown> | undefined) {
  const cameras = useMemo(
    () => Object.entries(bindings ?? {}).filter(([, b]) => !!b && typeof b === "object" && "camera" in (b as object)),
    [bindings],
  );
  const want = cameras.length && board ? JSON.stringify([cameras, board, page]) : "";
  const [got, setGot] = useState<{ want: string; values: Record<string, unknown> }>({ want: "", values: {} });
  const latest = useRef(design);
  latest.current = design;
  const [missing, setMissing] = useState<Record<string, string>>({});
  useEffect(() => {
    setMissing({});
    if (!want || !board || !api.subscribePictures || !latest.current) return;
    let off: (() => void) | null = null;
    let gone = false;
    api
      .subscribePictures({ design: latest.current, board, page }, (values, reasons) => {
        if (gone) return;
        if (Object.keys(values).length) setGot((p) => ({ want, values: { ...(p.want === want ? p.values : {}), ...values } }));
        if (reasons && Object.keys(reasons).length) setMissing((p) => {
          const next = { ...p };
          for (const [key, why] of Object.entries(reasons)) if (why) next[key] = why; else delete next[key];
          return next;
        });
      })
      .then((stop) => (gone ? stop() : (off = stop)), (err: unknown) => { if (!gone) setMissing({ "": err instanceof Error ? err.message : String((err as { message?: unknown } | null)?.message ?? err) }); });
    return () => {
      gone = true;
      off?.();
    };
  }, [want]);
  const kept = useRef<{ s: Screen; values: unknown; out: Screen } | null>(null);
  const values = got.want === want && want ? got.values : null;
  const overlay = (s: Screen): Screen => {
    if (!values || !Object.keys(values).length) return s;
    if (kept.current?.s === s && kept.current.values === values) return kept.current.out;
    const out = { ...s, values: { ...s.values, ...values } };
    kept.current = { s, values, out };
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
