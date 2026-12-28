import { act, cleanup, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useState } from "preact/hooks";
import { DisplaysApp } from "../src/App";
import { mockApi } from "../src/api/mock";
import type { AssistEntry } from "../src/api/types";
import { arrived, FRESH_MS } from "../src/connect/arrivals";
import { fakeHass } from "./fixtures";

afterEach(cleanup);
const entry = (id: string, over: Partial<AssistEntry> = {}): AssistEntry => ({ id, time: new Date(Date.now() - 3 * FRESH_MS).toISOString(), link: "l1", board: "480x320", errors: 0, warnings: 0, touch_errors: null, findings: [], pictures: 0, caught_up: false, ...over });

describe("what the assistant draws", () => {
  it("counts a version not seen before, and on opening only a fresh one; never the person's own edit", () => {
    expect(arrived([entry("a")], null)).toBeNull();
    expect(arrived([entry("a", { time: new Date().toISOString() })], null)).toMatchObject({ live: false });
    expect(arrived([entry("b"), entry("a")], new Set(["a"]))).toMatchObject({ live: true, entry: { id: "b" } });
    expect(arrived([entry("a")], new Set(["a"]))).toBeNull();
    expect(arrived([entry("b", { edited: true }), entry("a")], new Set(["a"]))).toBeNull();
  });

  it("opens its page from the list of displays as the version lands", async () => {
    let push: (e: AssistEntry[]) => void = () => {};
    const api = Object.assign(mockApi(), { subscribeAssist: vi.fn(async (cb: (e: AssistEntry[]) => void) => { push = cb; cb([]); return () => {}; }) });
    const went: string[] = [];
    function Page() {
      const [path, setPath] = useState("");
      return <DisplaysApp hass={fakeHass()} api={api} narrow={false} path={path} navigate={(p) => { went.push(p); setPath(p); }} />;
    }
    render(<Page />);
    await screen.findByText("Add a display");
    await act(async () => push([entry("n1")]));
    expect(went).toEqual(["/ai"]);
  });
});
