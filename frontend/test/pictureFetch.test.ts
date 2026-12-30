import { afterEach, describe, expect, it, vi } from "vitest";
import { missingWords, pictureFaults, pictureFetch, pictureWords, previewFetch, unnamed } from "../src/editor/pictures";
import { translator } from "../src/i18n";

afterEach(() => vi.unstubAllGlobals());

describe("the pictures the renderer's page fetches (HA-170)", () => {
  it("fetches a camera link through the address the page was loaded from, and any other link as it is", async () => {
    const asked: string[] = [];
    vi.stubGlobal("fetch", async (url: string) => (asked.push(url), new Response("x")));
    await pictureFetch("http://panel.local:8123/api/lumilang/camera/abc_-123?w=10&h=5&fmt=raw", {});
    await pictureFetch("https://icons.example/a/mdi:x.a8", {});
    expect(asked).toEqual([`${location.origin}/api/lumilang/camera/abc_-123?w=10&h=5&fmt=raw`, "https://icons.example/a/mdi:x.a8"]);
  });

  it("asks no other link of the person's own machine or a link-local address, wherever the document came from", async () => {
    const asked: string[] = [];
    vi.stubGlobal("fetch", async (url: string) => (asked.push(url), new Response("x")));
    for (const url of ["http://localhost:9/a.png", "http://127.0.0.1:9/a", "http://169.254.169.254/latest", "http://[::1]:9/a"]) await expect(pictureFetch(url)).rejects.toThrow(TypeError);
    expect(asked).toEqual([]);
    await pictureFetch(`${location.origin}/lumilang_panel/icons/x.a8`); // a page on localhost still loads its own files
    await pictureFetch("http://192.168.1.5/a.png");
    expect(asked).toHaveLength(2);
  });

  it("fetches no linked picture for a preview, nor for the picture an AI looks at", async () => {
    const asked: string[] = [];
    vi.stubGlobal("fetch", async (url: string) => (asked.push(url), new Response("x")));
    await expect(previewFetch("http://panel.local:8123/api/lumilang/camera/abc_-123?w=10&h=5&fmt=raw")).rejects.toThrow("no linked picture");
    await expect(previewFetch("http://192.168.1.5/a.png?w=10&h=5&fmt=raw")).rejects.toThrow("no linked picture");
    expect(asked).toEqual([]);
    await previewFetch("https://icons.example/a/mdi:x.a8");
    expect(asked).toHaveLength(1);
  });

  it("says why a picture is missing in the person's words, the feed's reason too, and counts only the failed", () => {
    const failed = { slot: 1, state: "failed" as const, code: "source", reason: "source timed out" };
    expect(pictureFaults([{ slot: 0, state: "ok" }, failed, { slot: 2, state: "waiting" }])).toEqual([failed]);
    expect(pictureWords(failed, translator("en"))).toBe("No picture: the camera could not make one (the camera took too long).");
    expect(pictureWords(failed, translator("de"))).toBe("Kein Bild: Die Kamera konnte keins liefern (die Kamera brauchte zu lange).");
    expect(pictureWords({ slot: 1, state: "failed", code: "nonsense", reason: "odd" }, translator("en"))).toContain("odd");
  });
});

describe("what the glass says beyond the cameras that are named", () => {
  const source = (slot: number) => ({ slot, state: "failed" as const, code: "source", reason: "source unreachable" });
  const blocked = { slot: 2, state: "failed" as const, code: "insecure" };
  it("leaves out as many as are named, and never what went wrong in the browser", () => {
    expect(unnamed([source(0), blocked, source(1)], 2)).toEqual([blocked]);
    expect(unnamed([source(0), source(1)], 1)).toEqual([source(1)]);
    expect(unnamed([blocked], 3)).toEqual([blocked]);
  });
  it("says a camera's own reason and a missing link differently", () => {
    const t = translator("en");
    expect(missingWords("source timed out", t)).toBe("No picture: the camera could not make one (the camera took too long).");
    expect(missingWords("no address", t)).toContain("Home Assistant refused it (it has no address of its own");
  });
});
