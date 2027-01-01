import { useEffect, useState } from "preact/hooks";

/** Whether the person has keys to steer with: a device with a mouse has, one held in the hand only once it was seen (a tablet
 * with a keyboard). An on-screen keyboard sends no Tab and no arrow. */
export function useKeyboard(): boolean {
  const [has, setHas] = useState(() => !window.matchMedia?.("(pointer: coarse)").matches);
  useEffect(() => {
    if (has) return;
    const seen = (e: KeyboardEvent) => { if (e.key === "Tab" || e.key.startsWith("Arrow")) setHas(true); };
    window.addEventListener("keydown", seen, true);
    return () => window.removeEventListener("keydown", seen, true);
  }, [has]);
  return has;
}
