import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { Icon } from "./Icon";

export interface MenuItem {
  label: string;
  icon?: string;
  danger?: boolean;
  /** Greyed, with why; the press still runs, and says it where no pointer hovers. */
  off?: string;
  run: () => void;
}

/** An overflow menu: a ⋮ button that opens a list of actions, keyboard-navigable. */
export function Menu({ label, items, icon = "dots-vertical", class: cls }: { label: string; items: MenuItem[]; icon?: string; class?: string }) {
  const [at, setAt] = useState<{ x: number; y: number } | null>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!at) return;
    pop.current?.querySelector<HTMLButtonElement>("button")?.focus();
    const away = (e: PointerEvent) => {
      if (!e.composedPath().includes(pop.current!) && !e.composedPath().includes(btn.current!)) setAt(null);
    };
    window.addEventListener("pointerdown", away, true);
    return () => window.removeEventListener("pointerdown", away, true);
  }, [at]);
  // Wider than the room to its right: further left. No room below the button: above it; no room there either: as far
  // down as it still shows whole.
  useLayoutEffect(() => {
    if (!at) return;
    const { height, width } = pop.current!.getBoundingClientRect(), r = btn.current!.getBoundingClientRect();
    pop.current!.style.left = `${Math.max(8, Math.min(at.x, window.innerWidth - 8 - width))}px`;
    if (r.bottom + 4 + height <= window.innerHeight - 8) return;
    const y = r.top - 4 - height;
    pop.current!.style.top = `${Math.max(8, y >= 8 ? y : window.innerHeight - 8 - height)}px`;
  }, [at]);
  const open = () => {
    const r = btn.current!.getBoundingClientRect();
    setAt({ x: Math.min(r.right - 180, window.innerWidth - 196), y: r.bottom + 4 });
  };
  const key = (e: KeyboardEvent) => {
    const bs = [...pop.current!.querySelectorAll<HTMLButtonElement>("button")];
    const i = bs.indexOf((pop.current!.getRootNode() as ShadowRoot).activeElement as HTMLButtonElement);
    if (e.key === "ArrowDown") { e.preventDefault(); bs[(i + 1) % bs.length].focus(); }
    if (e.key === "ArrowUp") { e.preventDefault(); bs[(i - 1 + bs.length) % bs.length].focus(); }
    if (e.key === "Escape" || e.key === "Tab") { setAt(null); btn.current?.focus(); }
  };
  return (
    <>
      <button ref={btn} class={`icb ${cls ?? ""}`} aria-label={label} title={label} aria-haspopup="menu" aria-expanded={!!at} onClick={(e) => { e.stopPropagation(); at ? setAt(null) : open(); }}>
        <Icon name={icon} />
      </button>
      {at && (
        <div class="menu-pop" role="menu" ref={pop} style={{ left: Math.max(8, at.x), top: at.y }} onKeyDown={key}>
          {items.map((m) => (
            <button role="menuitem" class={m.danger ? "danger" : ""} aria-disabled={!!m.off || undefined} title={m.off} onClick={(e) => { e.stopPropagation(); setAt(null); m.run(); }}>
              {m.icon && <Icon name={m.icon} />}
              {m.label}
            </button>
          ))}
        </div>
      )}
    </>
  );
}
