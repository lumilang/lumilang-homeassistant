import { cleanup, fireEvent, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StorePage } from "../src/store/StorePage";
import { mountWith } from "./storeHelpers";

afterEach(cleanup);
const titles = () => screen.getAllByRole("heading", { level: 4 }).map((h) => h.textContent);

describe("the store page", () => {
  it("asks the store only after typing stops, with the words typed", async () => {
    const { api } = mountWith(<StorePage />);
    const list = vi.spyOn(api, "storeList");
    await screen.findByText("Weather (e-paper)");
    fireEvent.input(screen.getByLabelText("Search designs"), { target: { value: "w" } });
    fireEvent.input(screen.getByLabelText("Search designs"), { target: { value: "weather" } });
    expect(list).not.toHaveBeenCalledWith(expect.objectContaining({ q: "w" }));
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ q: "weather" })));
    expect(list.mock.calls.filter(([q]) => q.q)).toHaveLength(1);
    await waitFor(() => expect(titles()).toEqual(["Weather (e-paper)"]));
  });

  it("sorts by rating first, then by installs or newest as chosen", async () => {
    const { api } = mountWith(<StorePage />);
    const list = vi.spyOn(api, "storeList");
    await screen.findByText("Weather (e-paper)");
    expect(titles()[0]).toBe("Weather (e-paper)");
    fireEvent.click(screen.getByRole("button", { name: "Newest" }));
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ sort: "new" })));
    await waitFor(() => expect(titles()[0]).toBe("Weather (e-paper)"));
    fireEvent.click(screen.getByRole("button", { name: "Most installed" }));
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ sort: "installs" })));
    await waitFor(() => expect(titles()).toEqual(["Weather (e-paper)", "Room climate", "Front door"]));
  });

  it("loads the next page with the cursor and keeps the first", async () => {
    const { api } = mountWith(<StorePage />);
    const list = vi.spyOn(api, "storeList");
    await screen.findByText("Weather (e-paper)");
    expect(titles()).toHaveLength(3);
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    await waitFor(() => expect(titles()).toHaveLength(4));
    expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ cursor: "3" }));
    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
  });

  it("shows ratings, installs, ports and the update waiting for a pinned design, and opens it in update mode", async () => {
    mountWith(<StorePage />);
    await screen.findByText("Weather (e-paper)");
    expect(screen.getByText("★ 4.5 (4)")).toBeTruthy();
    expect(screen.getByText("· 41 installs")).toBeTruthy();
    expect(screen.getByRole("group", { name: "Room climate" }).textContent).toContain("sensor");
    expect(screen.getByRole("group", { name: "Front door" }).textContent).toMatch(/lock.*Details/);
    fireEvent.click(screen.getByRole("button", { name: "Update available: 1.2.0" }));
    expect(await screen.findByRole("dialog", { name: "Update “Weather (e-paper)” to 1.2.0" })).toBeTruthy();
    expect(screen.getByText(/only new or changed ports need you/)).toBeTruthy();
    expect(await screen.findByText("New")).toBeTruthy(); // humidity came with 1.2.0
  });

  it("says when the home lacks what a design needs, and can show only what it can bind", async () => {
    const { api } = mountWith(<StorePage />);
    const list = vi.spyOn(api, "storeList");
    await screen.findByText("Weather (e-paper)");
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(await screen.findByText("This home has no valve")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Only what I can bind"));
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ bindable_only: true })));
    await waitFor(() => expect(screen.queryByText("Garden irrigation")).toBeNull());
  });
});
