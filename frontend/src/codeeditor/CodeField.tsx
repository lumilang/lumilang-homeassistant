/* One JSON field of the screen editor: the code editor (editor.js) once it has loaded, a plain text box until then
 * and where it cannot load. */
import { useEffect, useRef, useState } from "preact/hooks";
import type { Finding, Handle, Options } from "./index";

/** editor.js beside this module; the build writes its hash here, so a new one is not served from the browser's cache. */
declare const __EDITOR_SHA__: string | undefined;

export function loadEditor(): Promise<{ mount(o: Options): Handle }> {
  const sha = typeof __EDITOR_SHA__ === "string" ? __EDITOR_SHA__ : "";
  if (!sha) return Promise.reject(new Error("no editor in this build"));
  const name = `./editor.js?v=${sha}`;
  return import(/* @vite-ignore */ new URL(name, import.meta.url).href);
}

export function CodeField(props: { kind: Options["kind"]; label: string; value: string; findings?: Finding[]; state: () => Record<string, unknown>; onInput: (text: string) => void; onBlur: () => void; onMarks?: (errors: number) => void }) {
  const host = useRef<HTMLDivElement>(null);
  const handle = useRef<Handle | null>(null);
  const [ready, setReady] = useState(false);
  const now = useRef(props);
  now.current = props;
  useEffect(() => {
    let on = true;
    loadEditor().then((m) => {
      if (!on || !host.current) return;
      handle.current = m.mount({ parent: host.current, text: now.current.value, label: now.current.label, kind: now.current.kind, state: () => now.current.state(), onChange: (s) => now.current.onInput(s), onMarks: (n) => now.current.onMarks?.(n) });
      handle.current.findings(now.current.findings ?? []);
      setReady(true);
    }).catch(() => {});
    return () => { on = false; handle.current?.destroy(); handle.current = null; };
  }, []);
  useEffect(() => handle.current?.set(props.value), [props.value]);
  useEffect(() => handle.current?.findings(props.findings ?? []), [props.findings]);
  return (
    <div onFocusOut={ready ? props.onBlur : undefined}>
      <div ref={host} class="code-host" />
      {!ready && <textarea class="inp code" spellcheck={false} aria-label={props.label} rows={22} value={props.value} onInput={(e) => props.onInput((e.currentTarget as HTMLTextAreaElement).value)} onBlur={props.onBlur} />}
    </div>
  );
}
