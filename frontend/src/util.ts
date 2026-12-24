import { useEffect } from "preact/hooks";

export const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v));

/**
 * Subscribe while mounted. The unsubscribe is called even when the component unmounts before `subscribe`
 * resolves, so a slow subscription never outlives its page.
 */
export function useSubscription(subscribe: () => Promise<() => void>, onError: (() => void) | null, deps: unknown[]) {
  useEffect(() => {
    let cancelled = false, off: (() => void) | undefined;
    subscribe()
      .then((u) => (cancelled ? u() : (off = u)))
      .catch(() => { if (!cancelled) onError?.(); });
    return () => {
      cancelled = true;
      off?.();
    };
  }, deps);
}
