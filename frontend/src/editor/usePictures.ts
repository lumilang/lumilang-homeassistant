import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { Api, Design, Screen } from "../api/types";

/**
 * The camera pictures of the page the canvas draws (HA-170). The canvas draws a document and its values, and holds no
 * link of its own: while the shown screen binds a camera, the integration makes links for it and sends a new one at
 * each rotation; the renderer's page fetches them through its own address (pictures.ts). `overlay` puts them into the screen
 * the canvas draws; it returns the same object while neither the screen nor a link changed, so the canvas is not
 * redrawn for nothing. `refused` is told why no link came at all, and null when that is over.
 */
export function usePictures(api: Api, design: Design | null, board: string | undefined, page: number, bindings: Record<string, unknown> | undefined, refused?: (why: string | null) => void) {
  const cameras = useMemo(
    () => Object.entries(bindings ?? {}).filter(([, b]) => !!b && typeof b === "object" && "camera" in (b as object)),
    [bindings],
  );
  const want = cameras.length && board ? JSON.stringify([cameras, board, page]) : "";
  const [got, setGot] = useState<{ want: string; values: Record<string, unknown> }>({ want: "", values: {} });
  const latest = useRef(design);
  latest.current = design;
  useEffect(() => {
    refused?.(null);
    if (!want || !board || !api.subscribePictures || !latest.current) return;
    let off: (() => void) | null = null;
    let gone = false;
    api
      .subscribePictures({ design: latest.current, board, page }, (values) =>
        setGot((p) => ({ want, values: { ...(p.want === want ? p.values : {}), ...values } })),
      )
      .then((stop) => (gone ? stop() : (off = stop)), (err: unknown) => { if (!gone) refused?.(err instanceof Error ? err.message : String((err as { message?: unknown } | null)?.message ?? err)); });
    return () => {
      gone = true;
      off?.();
    };
  }, [want]);
  const kept = useRef<{ s: Screen; values: unknown; out: Screen } | null>(null);
  const values = got.want === want && want ? got.values : null;
  return (s: Screen): Screen => {
    if (!values || !Object.keys(values).length) return s;
    if (kept.current?.s === s && kept.current.values === values) return kept.current.out;
    const out = { ...s, values: { ...s.values, ...values } };
    kept.current = { s, values, out };
    return out;
  };
}
