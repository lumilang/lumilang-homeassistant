/* photos.js itself: a file too large to open is never opened, and said so; the others are still looked at. @req HA-320 */
import { afterEach, expect, it, vi } from "vitest";
import { FILE_MB, withFiles } from "../../custom_components/lumilang/frontend/photos.js";

afterEach(() => vi.unstubAllGlobals());

it("does not open a file over the limit", async () => {
  const opened = vi.fn(async () => { throw new Error("no picture"); });
  vi.stubGlobal("createImageBitmap", opened);
  vi.stubGlobal("Image", class { decode() { return Promise.reject(new Error("no picture")); } });
  const file = (name: string, size: number) => Object.defineProperty(new File(["x"], name), "size", { value: size });
  const huge = file("huge.jpg", FILE_MB * 1024 * 1024 + 1), fits = file("fits.jpg", FILE_MB * 1024 * 1024);
  expect(await withFiles([], [huge])).toEqual({ photos: [], problem: "big" });
  expect(opened).not.toHaveBeenCalled();
  await withFiles([], [huge, fits]);
  expect(opened).toHaveBeenCalledTimes(1);
});
