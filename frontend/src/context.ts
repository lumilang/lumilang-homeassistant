import { createContext } from "preact";
import { useContext } from "preact/hooks";
import type { Api, Board } from "./api/types";
import type { Hass } from "./hass";
import type { T } from "./i18n";

export interface AppCtx {
  hass: Hass;
  api: Api;
  t: T;
  boards: Board[];
  narrow: boolean;
  navigate: (path: string, opts?: { replace?: boolean }) => void;
  toast: (message: string, action?: { label: string; run: () => void }) => void;
  /** An in-page question in HA's dialog style; resolves true for `ok`. */
  confirm: (q: Confirm) => Promise<boolean>;
}

export interface Confirm {
  title: string;
  body: string;
  ok: string;
  cancel: string;
  /** Which button has focus: the safe one by default. */
  focusOk?: boolean;
  danger?: boolean;
}

/**
 * The editor's "Leave without saving?" guard, read by every way out: the in-app back button (App's navigate),
 * browser Back and in-panel links (main.tsx's location listener). Resolves false to stay. Null when nothing to lose.
 */
export const leave: { guard: (() => Promise<boolean>) | null } = { guard: null };

export const App = createContext<AppCtx | null>(null);

export function useApp(): AppCtx {
  const ctx = useContext(App);
  if (!ctx) throw new Error("outside the Displays app");
  return ctx;
}
