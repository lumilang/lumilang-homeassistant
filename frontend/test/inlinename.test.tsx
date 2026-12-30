/* The field that edits a name on the glass (HA-213): what is typed stays when the glass redraws. */
import { cleanup, fireEvent, render } from "@testing-library/preact";
import { render as draw } from "preact";
import { afterEach, expect, it, vi } from "vitest";
import { InlineName } from "../src/editor/InlineName";

afterEach(cleanup);
const box = { left: 0, top: 0, width: 100, height: 34 };

it("keeps the typed text through a redraw of its parent, and keeps it on Enter, throws it away on Escape", () => {
  const done = vi.fn();
  const view = render(<InlineName box={box} value="Ceiling" placeholder="Ceiling" label="Rename" onDone={done} />);
  const input = view.container.querySelector("input") as HTMLInputElement;
  expect(input.value).toBe("Ceiling");
  fireEvent.input(input, { target: { value: "Ceiling light" } });
  view.rerender(<InlineName box={{ ...box, top: 1 }} value="Ceiling" placeholder="Ceiling" label="Rename" onDone={done} />);
  expect(input.value).toBe("Ceiling light");
  fireEvent.keyDown(input, { key: "Enter" });
  expect(done).toHaveBeenCalledWith("Ceiling light", true);
  fireEvent.keyDown(input, { key: "Escape" });
  expect(done).toHaveBeenCalledTimes(1); // one answer only
});

it("has the focus the moment it is drawn, so the first letters typed after F2 are not lost", () => {
  const host = document.body.appendChild(document.createElement("div"));
  draw(<InlineName box={box} value="Ceiling" placeholder="Ceiling" label="Rename" onDone={() => {}} />, host); // no act(): effects that wait for a paint have not run
  expect(document.activeElement).toBe(host.querySelector("input"));
  draw(null, host);
  host.remove();
});
