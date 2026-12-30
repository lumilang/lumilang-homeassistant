import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AssistEntry } from "../src/api/types";
import { App } from "../src/context";
import { AssistHistory, askBody, countsText } from "../src/editor/AssistHistory";
import { translator } from "../src/i18n";

afterEach(cleanup);
const t = translator("en");
const entry = (over: Partial<AssistEntry>): AssistEntry => ({ id: "e1", time: "2026-10-09T10:00:00+00:00", link: "l1", board: "480x320", errors: 0, warnings: 0, touch_errors: null, findings: [], pictures: 1, caught_up: false, ...over });

function mount(entries: AssistEntry[], confirm = vi.fn(async () => false)) {
  const api: any = {
    assistList: vi.fn(async () => entries),
    assistGet: vi.fn(async () => ({ renderings: [{ board: "480x320", png: "AAAA" }] })),
    assistDelete: vi.fn(async () => {}),
    assistPreview: vi.fn(async () => ({ stop: () => {} })),
  };
  const panels: any = [{ panel_id: "disp-b2", name: "Kitchen", virtual: false }];
  const ctx: any = { api, t, toast: vi.fn(), confirm };
  render(<App.Provider value={ctx}><AssistHistory board={{ id: "b", name: "B", w: 480, h: 320, dpi: 165 } as any} panels={panels} onClose={() => {}} /></App.Provider>);
  return { api, confirm };
}

describe("the assistant's history (HA-81)", () => {
  it("reads the counts the way the badge says them", () => {
    expect(countsText({ errors: 0, warnings: 3, touch_errors: null }, t)).toBe("3 warnings");
    expect(countsText({ errors: 1, warnings: 0, touch_errors: 2 }, t)).toBe("1 error · 2 touch problems");
    expect(countsText({ errors: 0, warnings: 0, touch_errors: null }, t)).toBe("Nothing to fix");
  });

  it("lists entries with their badge and marks one that was caught up", async () => {
    mount([entry({ id: "e1", warnings: 3 }), entry({ id: "e2", caught_up: true })]);
    await screen.findByText("3 warnings");
    expect(screen.getByText(/caught up: drawn here/)).toBeTruthy();
  });

  it("asks before showing an entry with errors, and shows it only when confirmed", async () => {
    const { api, confirm } = mount([entry({ errors: 1 })]);
    fireEvent.click(await screen.findByText("Show on a panel"));
    await waitFor(() => expect(confirm).toHaveBeenCalled());
    expect((confirm.mock.calls[0] as any)[0].title).toBe("This picture has 1 error");
    expect(api.assistPreview).not.toHaveBeenCalled();
    confirm.mockResolvedValue(true);
    fireEvent.click(screen.getByText("Show on a panel"));
    await waitFor(() => expect(api.assistPreview).toHaveBeenCalledWith(expect.objectContaining({ entry_id: "e1", panel_id: "disp-b2", confirm_errors: true }), expect.any(Function)));
  });

  it("deletes only after a confirm", async () => {
    const { api, confirm } = mount([entry({})]);
    fireEvent.click(await screen.findByText("Delete"));
    await waitFor(() => expect(confirm).toHaveBeenCalled());
    expect(api.assistDelete).not.toHaveBeenCalled();
    confirm.mockResolvedValue(true);
    fireEvent.click(screen.getByText("Delete"));
    await waitFor(() => expect(api.assistDelete).toHaveBeenCalledWith("e1"));
  });
});

describe("what a tap in Try it asks before it moves the real home (HA-174)", () => {
  const q = { token: "t", verb: "v", device: "Garage door", action: "cover.open_cover" };
  const say = (lang: string, more: object) => askBody({ ...q, ...more } as any, translator(lang));
  it("says that it is real, and that there is no way back where there is none", () => {
    expect(say("en", { opens: "open", stuck: true })).toBe("This opens the real Garage door now. You cannot close it from here.");
    expect(say("en", { opens: "open", stuck: false })).toBe("This opens the real Garage door now.");
    expect(say("de", { opens: "unlock", stuck: true })).toBe("Das schließt jetzt wirklich auf: Garage door. Von hier aus kannst du es nicht wieder abschließen.");
    expect(say("en", { opens: null, also: ["Gate"] })).toBe("This tap runs cover.open_cover on Garage door in your home now. It also moves: Gate.");
  });
});
