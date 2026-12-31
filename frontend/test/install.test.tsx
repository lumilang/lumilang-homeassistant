/* The install dialog says that panels are installed on lumilang.ai and opens it (HA-84), with one link for help (HA-86). */
import { cleanup, fireEvent, render, screen, within } from "@testing-library/preact";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { useState } from "preact/hooks";
import { DisplaysApp } from "../src/App";
import { mockApi } from "../src/api/mock";
import type { Design } from "../src/api/types";
import { fakeHass } from "./fixtures";

beforeEach(() => localStorage.clear());
afterEach(cleanup);

const kitchen: Design = { id: "k1", name: "Kitchen", board: "dlc35010r", rev: 1, pages: [{ title: "Kitchen", tiles: [] }], panels: [] };

function Harness({ designs }: { designs: Design[] }) {
  const [path, setPath] = useState("");
  return <DisplaysApp hass={fakeHass()} api={mockApi({ designs })} narrow={false} path={path} navigate={setPath} />;
}

async function open(designs: Design[] = []) {
  render(<Harness designs={designs} />);
  fireEvent.click((await screen.findAllByRole("button", { name: /I already have a panel|Add a panel/ }))[0]);
  fireEvent.click(await screen.findByRole("button", { name: "No, install it" }));
  return within(await screen.findByRole("dialog", { name: "Panels are installed on lumilang.ai" }));
}

describe("the install dialog (HA-84)", () => {
  it.each([["no design", []], ["a design", [kitchen]]])("opens the plain install page in a new tab, with %s", async (_name, designs) => {
    const link = (await open(designs)).getByRole("link", { name: "Open lumilang.ai" });
    expect(link.getAttribute("href")).toBe("https://lumilang.ai/install/");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
    expect(link.querySelector("svg, ha-icon, ha-svg-icon")).toBeTruthy();
  });

  it("says how the panel comes back and what is needed, and asks nothing", async () => {
    const dialog = await open();
    expect(dialog.getByText(/appears in Home Assistant, where you add it with the code it shows/)).toBeTruthy();
    expect(dialog.getByText(/USB data cable.*Chrome or Edge/)).toBeTruthy();
    for (const role of ["radio", "textbox", "searchbox", "combobox"]) expect(dialog.queryAllByRole(role)).toEqual([]);
  });

  it("links the forum for help (HA-86)", async () => {
    const link = (await open()).getByRole("link", { name: "Get help in the Home Assistant community" });
    expect(link.getAttribute("href")).toBe("https://community.home-assistant.io/c/third-party/15");
  });
});
