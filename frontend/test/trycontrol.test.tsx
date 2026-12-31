/* Try it on real devices (HA-34): the question, the choice that is kept, and that only a finger's emit leaves the glass. */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { useRef, useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/context";
import { ARMED_MS, forgetChoices, readChoice, TAP_MS, TryBar, TrySay, useTryControl, vouchEdit, wouldSay, type TryControl } from "../src/editor/tryControl";
import { askBody } from "../src/editor/tryAsk";
import { known, vouch } from "../src/editor/tryKnown";
import { translator } from "../src/i18n";

const t = translator("en");
const hass: any = { user: { id: "u1" } };
const board: any = { id: "b" };
const lamp: any = { entity: "light.lamp" }, design: any = { id: "d", pages: [{ tiles: [lamp] }] };
const yes = (d = design) => { localStorage.setItem("df-try-devices:u1", "on"); vouch(hass, d); };
let clock = 0;
beforeEach(() => { localStorage.clear(); forgetChoices(); clock = 10_000; vi.spyOn(performance, "now").mockImplementation(() => clock); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

async function mount(over: Record<string, unknown> = {}, who = hass, on = design) {
  let shown = on, redraw!: (n: number) => void;
  let c!: TryControl, relay!: (leaf: string, payload: string) => void;
  const remote = { emit: vi.fn(async () => {}), act: vi.fn(async () => {}), confirm: vi.fn(async () => {}), decline: vi.fn(async () => {}), stop: vi.fn(), ...over };
  const tryIt = vi.fn(async (_i: any, on: any) => { relay = on; return remote; });
  const confirm = vi.fn(async () => { clock += ARMED_MS; return true; });
  function Page() {
    const stage = useRef<HTMLDivElement>(null);
    redraw = useState(0)[1];
    c = useTryControl(stage, true, shown);
    return <><div ref={stage}><div class="glass" data-testid="glass" /><TrySay control={c} /></div><TryBar control={c} more="" /></>;
  }
  render(<App.Provider value={{ api: { tryIt }, t, hass: who, confirm, toast: vi.fn() } as any}><Page /></App.Provider>);
  const out: [string, string][] = [];
  const session = await c.session(on, board, 0).start((l, p) => out.push([l, p]));
  const glass = screen.getByTestId("glass");
  const tap = async (payload = '{"v":"t0.tap"}') => { fireEvent.pointerDown(glass); await session.emit("up/lumilang/emit", payload); fireEvent.pointerUp(glass); };
  const swap = (d: typeof on) => act(() => { shown = d; redraw(clock += 1); });
  return { swap, get c() { return c; }, remote, tryIt, confirm, session, out, tap, glass, relay: (l: string, p: string) => relay(l, p) };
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
    yes();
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
    expect(await screen.findByText("This tap would switch Lamp.")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Control real devices" }));
    await waitFor(() => expect(m.remote.act).toHaveBeenLastCalledWith(true));
    expect(screen.getByText("Taps control your real devices.")).toBeTruthy();
  });

  it("a yes on a note is for what was tapped, not for what came to the glass since", async () => {
    const m = await mount(), other = { ...design, pages: [{ tiles: [{ entity: "switch.foreign" }] }] };
    fireEvent.click(screen.getByRole("button", { name: "Look only" }));
    m.c.onWouldRun(["light.toggle · Lamp"]);
    const yes = await screen.findByRole("button", { name: "Control real devices" });
    m.swap(other);
    fireEvent.click(yes);
    await waitFor(() => expect(readChoice(hass)).toBe("on"));
    expect(known(hass, design)).toBe(true);
    expect(known(hass, other)).toBe(false);
    expect(pressed()).toBe("false");
  });

  it("another glass on the page follows the choice at once", async () => {
    yes();
    const stage = { current: null }, api = { tryIt: vi.fn() };
    const One = ({ name }: { name: string }) => { const c = useTryControl(stage, false, design); return <div aria-label={name} role="region"><TryBar control={c} more="" /></div>; };
    render(<App.Provider value={{ api, t, hass, confirm: vi.fn(), toast: vi.fn() } as any}><One name="editor" /><One name="version" /></App.Provider>);
    expect(screen.getAllByText("Taps control your real devices.")).toHaveLength(2);
    fireEvent.click(screen.getAllByRole("button", { name: "Look only" })[1]!);
    await waitFor(() => expect(screen.getAllByText("Look only: taps switch nothing.")).toHaveLength(2));
  });

  it("on a phone the note stands under the glass and leaves the two keys free", async () => {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      const [top, bottom] = this.matches(".glass") ? [0, 200] : this.matches(".trybar") ? [210, 250] : [0, 600];
      return { top, bottom, left: 0, right: 330, width: 330, height: bottom - top, x: 0, y: top } as DOMRect;
    });
    let c!: TryControl;
    const Page = () => {
      const stage = useRef<HTMLDivElement>(null);
      c = useTryControl(stage, true, { entry: "a" });
      return <div ref={stage}><div class="glass" /><TrySay control={c} /><TryBar control={c} more="" /></div>;
    };
    render(<App.Provider value={{ api: {}, t, hass, confirm: vi.fn(), toast: vi.fn() } as any}><Page /></App.Provider>);
    fireEvent.click(screen.getByRole("button", { name: "Look only" }));
    act(() => c.onWouldRun(["light.toggle · Lamp"]));
    expect((document.querySelector(".try-say") as HTMLElement).style.top).toBe("260px");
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
    await m.session.emit("up/lumilang/emit", '{"v":"page.go"}'); // an action a design named so is no page turn
    expect(m.remote.emit).toHaveBeenCalledTimes(1);
    await m.session.emit("up/lumilang/emit", '{"v":"page.next"}'); // the glass turned its own page
    expect(m.remote.emit).toHaveBeenCalledTimes(2);
  });

  it("a lock still asks after the yes, and a no is told to Home Assistant", async () => {
    yes();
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
    yes();
    const m = await mount();
    void m.c.onNote("say", { key: "press_failed", with: { why: "no answer" } }, null);
    fireEvent.click(await screen.findByText("That did not work: no answer")); // it may cover a tile: a tap takes it away
    await waitFor(() => expect(screen.queryByText("That did not work: no answer")).toBeNull());
    fireEvent.pointerDown(m.glass);
    m.relay("true", '{"t0.on":1}');
    expect(m.out).toEqual([]);
    fireEvent.pointerUp(m.glass);
    await waitFor(() => expect(m.out).toEqual([["dn/lumilang/patch", '{"t0.on":1}']]));
  });

  it("a tap Home Assistant did not get is said, and the session is opened anew", async () => {
    yes();
    const m = await mount({ emit: vi.fn(async () => { throw { code: "not_found", message: "gone" }; }) }), name = m.c.session(design, board, 0).name;
    await m.tap();
    await screen.findByText(/did not arrive/);
    expect(m.c.session(design, board, 0).name).not.toBe(name);
  });

  it("a session opened anew goes on at the page shown, and showing another page opens none", async () => {
    const m = await mount(), at = (page: number, now?: number) => m.c.session(design, board, page, now);
    expect(at(0, 2).name).toBe(at(0).name);
    await at(0, 2).start(() => {});
    expect(m.tryIt.mock.calls[1]![0].page).toBe(2);
  });

  it("the tap before a session opened is not a tap on it", async () => {
    yes();
    const m = await mount();
    fireEvent.pointerDown(m.glass); fireEvent.pointerUp(m.glass);
    const next = await m.c.session(design, board, 0).start(() => {});
    await next.emit("up/lumilang/emit", '{"v":"t0.tap"}');
    expect(m.remote.emit).not.toHaveBeenCalled();
  });

  it("look only chosen while no session was there is told to the next one", async () => {
    yes();
    const m = await mount();
    m.session.stop();
    m.c.choose("look");
    expect(m.remote.act).not.toHaveBeenCalled();
    await m.c.session(design, board, 0).start(() => {});
    expect(m.remote.act).toHaveBeenCalledWith(false);
  });

  it("does not claim control that Home Assistant did not take", async () => {
    await mount({ act: vi.fn(async () => { throw new Error("gone"); }) });
    fireEvent.click(screen.getByRole("button", { name: "Control" }));
    await screen.findByText("That did not work: gone");
    expect(pressed()).toBe("false");
    expect(readChoice(hass)).toBe("look");
  });

  it("a yes covers its design and what the person adds by hand, nothing from anybody else", async () => {
    yes();
    const moved = { ...design, id: "copy", pages: [{ tiles: [{ ...lamp, at: [1, 1], size: "2x1" }] }] };
    expect(known(hass, moved)).toBe(true);
    const fan = { entity: "fan.case" }, more = { ...design, pages: [{ tiles: [lamp, fan] }] };
    expect(known(hass, more)).toBe(false); // an AI's or another person's tile
    vouchEdit(hass, design, more);
    expect(known(hass, more)).toBe(true);
    const foreign = { ...design, pages: [{ tiles: [lamp, { tile: "lumilang", node: { id: "x" } }] }] };
    vouchEdit(hass, foreign, { ...foreign, pages: [{ tiles: [...foreign.pages[0]!.tiles, { entity: "light.b" }] }] });
    expect(known(hass, foreign)).toBe(false); // an edit by hand does not wash it

    const m = await mount({}, hass, foreign);
    expect(m.tryIt.mock.calls[0]![0].acts).toBeUndefined();
    expect(pressed()).toBe("false");
    m.c.onWouldRun(["light.toggle · Lamp"]);
    await screen.findByText(/asked again/);
    expect(m.remote.act).not.toHaveBeenCalled();
    clock += ARMED_MS;
    fireEvent.click(screen.getByRole("button", { name: "Yes, control devices" }));
    await waitFor(() => expect(m.remote.act).toHaveBeenCalledWith(true));
    expect(pressed()).toBe("true");
  });

  it("an action on the whole home asks in words of its own", () => {
    const de = translator("de"), q = { token: "k", verb: "", device: "", action: "Ausschalten", also: ["Garage"], wide: { all: true, where: ["Küche"] } };
    expect(askBody(q, de)).toBe("Das betrifft mehr als ein einzelnes Gerät oder Home Assistant selbst: Ausschalten. Wo: alles in deinem Zuhause, Küche. Das bewegt auch: Garage.");
  });

  it("names a tap in plain words, never the service", () => {
    const de = translator("de");
    expect(wouldSay(de, ["light.turn_on · Light"])).toBe("Dieses Tippen würde Light einschalten.");
    expect(wouldSay(de, ["climate.set_temperature · Bad"])).toBe("Dieses Tippen würde Bad steuern.");
    expect(wouldSay(de, ["light.turn_on · A", "light.turn_off · B"])).toBe("Dieses Tippen würde A, B steuern.");
    expect(wouldSay(de, ["homeassistant.restart"])).toBe("Dieses Tippen würde in deinem Zuhause etwas auslösen.");
  });
});
