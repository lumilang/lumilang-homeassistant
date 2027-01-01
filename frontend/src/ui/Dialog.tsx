import type { ComponentChildren } from "preact";
import { useEffect, useRef } from "preact/hooks";
import { useApp } from "../context";
import { Icon } from "./Icon";

/** A modal in HA's dialog style: Esc and the scrim close it, focus stays inside, and returns where it came from. */
export function Dialog(props: { title: string; onClose: () => void; wide?: boolean; children: ComponentChildren; footer?: ComponentChildren; label?: string; /** The id of the sentence read with the title. */ describedBy?: string }) {
  const { t } = useApp();
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const back = (ref.current?.getRootNode() as Document | ShadowRoot | undefined)?.activeElement as HTMLElement | null;
    const first = ref.current?.querySelector<HTMLElement>("[autofocus]") ?? ref.current?.querySelector<HTMLElement>("input, select, button:not(.x)");
    (first ?? ref.current)?.focus({ preventScroll: true });
    return () => back?.focus?.();
  }, []);
  const key = (e: KeyboardEvent) => {
    if (e.defaultPrevented) return; // the code editor closed its completion list, or indented
    if (e.key === "Escape") {
      e.stopPropagation();
      props.onClose();
    }
    if (e.key === "Tab" && ref.current) {
      const f = [...ref.current.querySelectorAll<HTMLElement>("button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])")].filter((x) => !(x as any).disabled);
      if (!f.length) return;
      const root = ref.current.getRootNode() as ShadowRoot;
      const at = f.indexOf(root.activeElement as HTMLElement);
      if (e.shiftKey && at <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && at === f.length - 1) { e.preventDefault(); f[0].focus(); }
    }
  };
  return (
    <div class="scrim" onPointerDown={(e) => e.target === e.currentTarget && props.onClose()} onKeyDown={key}>
      <div class={`dlg${props.wide ? " wide" : ""}`} role="dialog" aria-modal="true" aria-label={props.label ?? props.title} aria-describedby={props.describedBy} ref={ref} tabIndex={-1}>
        <header>
          <h2>{props.title}</h2>
          <button type="button" class="icb x" aria-label={t("common.close")} onClick={props.onClose}><Icon name="close" /></button>
        </header>
        <div class="body">{props.children}</div>
        {props.footer && <footer>{props.footer}</footer>}
      </div>
    </div>
  );
}
