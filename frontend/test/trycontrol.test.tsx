/* Try it on real devices (HA-34): the question, the choice that is kept, and that only a finger's emit leaves the glass. */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { useRef } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/context";
import { ARMED_MS, forgetChoices, readChoice, TAP_MS, TryBar, TrySay, useTryControl, type TryControl } from "../src/editor/tryControl";
import { translator } from "../src/i18n";

const t = translator("en");
const hass: any = { user: { id: "u1" } };
const board: any = { id: "b" }, design: any = { pages: [] };
let clock = 0;
beforeEach(() => { localStorage.clear(); forgetChoices(); clock = 10_000; vi.spyOn(performance, "now").mockImplementation(() => clock); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

async function mount(over: Record<string, unknown> = {}, who = hass) {
  let c!: TryControl, relay!: (leaf: string, payload: string) => void;
  const remote = { emit: vi.fn(async () => {}), act: vi.fn(async () => {}), confirm: vi.fn(async () => {}), decline: vi.fn(async () => {}), stop: vi.fn(), ...over };
  const tryIt = vi.fn(async (_i: any, on: any) => { relay = on; return remote; });
  const confirm = vi.fn(async () => { clock += ARMED_MS; return true; });
  function Page() {
    const stage = useRef<HTMLDivElement>(null);
    c = useTryControl(stage, true);
    return <><div ref={stage}><div class="glass" data-testid="glass" /><TrySay control={c} /></div><TryBar control={c} more="" /></>;
  }
  render(<App.Provider value={{ api: { tryIt }, t, hass: who, confirm, toast: vi.fn() } as any}><Page /></App.Provider>);
  const out: [string, string][] = [];
  const session = await c.session(design, board, 0).start((l, p) => out.push([l, p]));
  const glass = screen.getByTestId("glass");
  const tap = async (payload = '{"v":"t0.tap"}') => { fireEvent.pointerDown(glass); await session.emit("up/lumilang/emit", payload); fireEvent.pointerUp(glass); };
  return { get c() { return c; }, remote, tryIt, confirm, session, out, tap, glass, relay: (l: string, p: string) => relay(l, p) };
}
const pressed = () => screen.getByRole("button", { name: "Control" }).getAttribute("aria-pressed");

describe("Try it on real devices", () => {
  it("asks at the first tap, not on opening, and lets nothing act before the yes", async () => {
    const m = await mount();
    expect(m.tryIt.mock.calls[0]![0].acts).toBeUndefined();
    expect(screen.queryByRole("dialog")).toBeNull();
    m.c.onWouldRun(["light.toggle · Lamp"]);
    await screen.findByRole("dialog");
    expect(m.remote.act).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Yes, control devices" })); // the rest of a double tap
    expect(m.remote.act).not.toHaveBeenCalled();
    clock += ARMED_MS;
    fireEvent.click(screen.getByRole("button", { name: "Yes, control devices" }));
    await waitFor(() => expect(m.remote.act).toHaveBeenCalledWith(true));
    expect(m.remote.emit).not.toHaveBeenCalled(); // the tap that asked is not sent again
    expect(await screen.findByText(/Tap again/)).toBeTruthy();
    expect(pressed()).toBe("true");
    expect(readChoice(hass)).toBe("on");
  });

  it("keeps the yes for this person only", async () => {
    localStorage.setItem("df-try-devices:u1", "on");
    expect((await mount()).tryIt.mock.calls[0]![0].acts).toBe(true);
    cleanup();
    expect((await mount({}, { user: { id: "u2" } })).tryIt.mock.calls[0]![0].acts).toBeUndefined();
  });

  it("closing the question decides nothing: the next tap asks again", async () => {
    const m = await mount();
    m.c.onWouldRun(["x"]);
    const dialog = await screen.findByRole("dialog");
    clock += ARMED_MS;
    fireEvent.keyDown(dialog, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(readChoice(hass)).toBeNull();
    m.c.onWouldRun(["x"]);
    await screen.findByRole("dialog");
  });

  it("looking only says so at every tap, with the way to turn control on", async () => {
    const m = await mount();
    fireEvent.click(screen.getByRole("button", { name: "Look only" }));
    expect(screen.getByText("Look only: taps switch nothing.")).toBeTruthy();
    m.c.onWouldRun(["light.toggle · Lamp"]);
    expect(await screen.findByText("This tap would run light.toggle · Lamp.")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Control real devices" }));
    await waitFor(() => expect(m.remote.act).toHaveBeenLastCalledWith(true));
    expect(screen.getByText("Taps control your real devices.")).toBeTruthy();
  });

  it("sends only what a finger did: not on load, not by a timer", async () => {
    const m = await mount();
    await m.session.emit("up/lumilang/emit", '{"v":"t0.tap"}');
    expect(m.remote.emit).not.toHaveBeenCalled();
    await m.tap();
    expect(m.remote.emit).toHaveBeenCalledTimes(1);
    clock += TAP_MS + 1;
    await m.session.emit("up/lumilang/emit", '{"v":"t0.tap"}');
    expect(m.remote.emit).toHaveBeenCalledTimes(1);
    await m.session.emit("up/lumilang/emit", '{"v":"page.next"}'); // the glass turned its own page
    expect(m.remote.emit).toHaveBeenCalledTimes(2);
  });

  it("a lock still asks after the yes, and a no is told to Home Assistant", async () => {
    localStorage.setItem("df-try-devices:u1", "on");
    const m = await mount(), ask = { token: "k", device: "Front lock", action: "lock.unlock", also: [], opens: "unlock" };
    await m.c.onNote("ask", ask, m.session);
    expect(m.remote.confirm).toHaveBeenCalledWith("k");
    m.confirm.mockImplementation(async () => false);
    await m.c.onNote("ask", ask, m.session);
    expect(m.remote.decline).toHaveBeenCalledWith("k");
    m.confirm.mockImplementation(async () => true); // at once: the rest of a double tap
    await m.c.onNote("ask", ask, m.session);
    expect(m.remote.confirm).toHaveBeenCalledTimes(1);
  });

  it("says why a tap failed, and shows the device's own values once the finger is off", async () => {
    localStorage.setItem("df-try-devices:u1", "on");
    const m = await mount();
    void m.c.onNote("say", { key: "press_failed", with: { why: "no answer" } }, null);
    expect(await screen.findByText("That did not work: no answer")).toBeTruthy();
    fireEvent.pointerDown(m.glass);
    m.relay("true", '{"t0.on":1}');
    expect(m.out).toEqual([]);
    fireEvent.pointerUp(m.glass);
    await waitFor(() => expect(m.out).toEqual([["dn/lumilang/patch", '{"t0.on":1}']]));
  });

  it("does not claim control that Home Assistant did not take", async () => {
    const m = await mount({ act: vi.fn(async () => { throw new Error("gone"); }) });
    fireEvent.click(screen.getByRole("button", { name: "Control" }));
    await screen.findByText("That did not work: gone");
    expect(pressed()).toBe("false");
    expect(readChoice(hass)).toBe("look");
  });
});
