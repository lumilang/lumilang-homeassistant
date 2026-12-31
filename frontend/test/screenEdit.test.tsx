// @req HA-150
import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "../src/context";
import { ScreenEdit } from "../src/home/ScreenEdit";
import { translator } from "../src/i18n";

afterEach(cleanup);

it("a parts change after typing in the code tab can still be saved and is shown in the code", async () => {
  const draft = (text: string, extra = {}) => ({ text, added: { values: {}, controls: {} }, parts: [{ path: "r/0", depth: 1, type: "label", text: null, clock: false, devices: [], removable: true }], document: null, state: {}, problem: null, can_add: true, ...extra });
  const api: any = {
    editScreen: vi.fn(async (i: any) => (i.text === undefined ? draft("ONE", { base: "b", versions: [] }) : draft(i.op ? "THREE" : i.text))),
    previewBundle: vi.fn(async () => { throw new Error("none"); }),
  };
  const ctx: any = { api, t: translator("en"), toast: vi.fn(), confirm: vi.fn(), boards: [{ id: "x", name: "x", w: 480, h: 480, dpi: 170, shape: "rect" }], hass: { language: "en", states: {} } };
  render(<App.Provider value={ctx}><ScreenEdit file="a.lumi.xml" panels={[]} onClose={() => {}} /></App.Provider>);
  fireEvent.click(await screen.findByRole("tab", { name: /code/i }));
  fireEvent.input(screen.getByRole("textbox"), { target: { value: "TWO" } });
  await new Promise((r) => setTimeout(r, 900));
  fireEvent.click(screen.getByRole("tab", { name: /parts/i }));
  fireEvent.click(screen.getByRole("button", { name: /remove/i }));
  await new Promise((r) => setTimeout(r, 100));
  const save = screen.getByRole("button", { name: /^save/i }) as HTMLButtonElement;
  expect(save.disabled).toBe(false);
  fireEvent.click(screen.getByRole("tab", { name: /code/i }));
  expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("THREE");
});

it("says after saving how many buttons still need allowing, and goes there (HA-144)", async () => {
  const draft = (text: string, extra = {}) => ({ text, base: "b", versions: [], added: { values: {}, controls: {} }, parts: [], document: null, state: {}, problem: null, can_add: true, ...extra });
  const api: any = {
    editScreen: vi.fn(async (i: any) => draft(i.text ?? "ONE")),
    saveScreen: vi.fn(async (i: any) => draft(i.text, { idle: 2 })),
    previewBundle: vi.fn(async () => { throw new Error("none"); }),
  };
  const toast = vi.fn(), connect = vi.fn();
  const ctx: any = { api, t: translator("en"), toast, confirm: vi.fn(), boards: [{ id: "x", name: "x", w: 480, h: 480, dpi: 170, shape: "rect" }], hass: { language: "en", states: {} } };
  render(<App.Provider value={ctx}><ScreenEdit file="a.lumi.xml" panels={[]} onClose={() => {}} onConnect={connect} /></App.Provider>);
  fireEvent.click(await screen.findByRole("tab", { name: /code/i }));
  expect(screen.queryByRole("button", { name: "Allow buttons" })).toBeNull();
  fireEvent.input(screen.getByRole("textbox"), { target: { value: "TWO" } });
  await new Promise((r) => setTimeout(r, 900));
  fireEvent.click(screen.getByRole("button", { name: /^save/i }));
  fireEvent.click(await screen.findByRole("button", { name: "Allow buttons" }));
  expect(connect).toHaveBeenCalled();
  expect(toast.mock.calls[0][0]).toContain("2 buttons still need your OK");
  expect(screen.getByText("2 buttons are not allowed yet and do nothing.")).toBeTruthy();
});
