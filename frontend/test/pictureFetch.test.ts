import { afterEach, describe, expect, it, vi } from "vitest";
import { pictureFaults, pictureFetch, pictureWords } from "../src/editor/pictures";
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

  it("says why a picture is missing in the person's words, the feed's reason too, and counts only the failed", () => {
    const failed = { slot: 1, state: "failed" as const, code: "source", reason: "source timed out" };
    expect(pictureFaults([{ slot: 0, state: "ok" }, failed, { slot: 2, state: "waiting" }])).toEqual([failed]);
    expect(pictureWords(failed, translator("en"))).toBe("No picture: the camera could not make one (the camera took too long).");
    expect(pictureWords(failed, translator("de"))).toBe("Kein Bild: Die Kamera konnte keins liefern (die Kamera brauchte zu lange).");
    expect(pictureWords({ slot: 1, state: "failed", code: "nonsense", reason: "odd" }, translator("en"))).toContain("odd");
  });
});
