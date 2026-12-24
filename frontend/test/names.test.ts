// A name is never refused for being taken (display-fleet HA-56): the frontend's rule is designs.py `free_name`.
import { describe, expect, it } from "vitest";
import { MAX_NAME, freeName, isTaken } from "../src/model/names";

describe("freeName", () => {
  it("keeps a free name and numbers a taken one, ignoring case and spaces around it", () => {
    expect(freeName("Kitchen", ["Hall"])).toBe("Kitchen");
    expect(freeName(" kitchen ", ["Kitchen"])).toBe("kitchen 2");
    expect(freeName("Kitchen", ["Kitchen", "kitchen 2"])).toBe("Kitchen 3");
  });
  it("numbers a built-in screen's name", () => {
    expect(isTaken("Room", [])).toBe(true);
    expect(freeName("Configured", [])).toBe("Configured 2");
  });
  it("stays within the longest name, cutting the base for the number", () => {
    const long = "x".repeat(MAX_NAME);
    expect(freeName(long, [long])).toBe(`${"x".repeat(MAX_NAME - 2)} 2`);
    expect(freeName(long, [long]).length).toBe(MAX_NAME);
  });
});
