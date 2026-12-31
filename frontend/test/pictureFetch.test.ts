import { afterEach, describe, expect, it, vi } from "vitest";
import { iconsHeld, pictureGate, PRUNE_MS, withoutIconAddress } from "../../custom_components/lumilang/frontend/picture_links.js";
import { lookFetch, missingWords, pictureFaults, pictureWords, previewFetch, unnamed } from "../src/editor/pictures";
import { translator } from "../src/i18n";

afterEach(() => vi.unstubAllGlobals());

describe("the pictures the renderer's page fetches (HA-170)", () => {
  const BOX = "?w=10&h=5&fmt=raw"; // what the renderer adds (pictures.js urlFor)
  const net = () => { const asked: string[] = []; vi.stubGlobal("fetch", async (url: string) => (asked.push(url), new Response("x"))); return asked; };

  it("fetches a camera link through the address the page was loaded from, and a link out on the internet as it is", async () => {
    const asked = net(), gate = pictureGate();
    await gate.fetch(`http://panel.local:8123/api/lumilang/camera/abc_-123${BOX}`, {});
    await gate.fetch(`https://pictures.example/a.png${BOX}`, {});
    await gate.fetch("https://icons.example/a/mdi:x.a8", {});
    expect(asked).toEqual([`${location.origin}/api/lumilang/camera/abc_-123${BOX}`, `https://pictures.example/a.png${BOX}`, "https://icons.example/a/mdi:x.a8"]);
    expect(gate.held()).toEqual([]);
  });

  // The parsed host decides, so an address written as a number, in capitals or behind "#" is the address it is.
  const HOME = ["http://10.0.0.9/a", "http://172.16.0.1/a", "http://172.31.255.1/a", "http://192.168.1.5/relay/0?turn=on", "http://192.168.1.5/on#", "http://192.168.1.5/on#x.a8",
    "http://192.168.1.5/x.a8", "http://3232235781/a", "http://0xc0a80105/a", "http://192.168.261/a", "http://100.64.0.1/a", "http://plug.local/on", "http://PLUG.LOCAL./on",
    "http://plug/on", "http://plug.lan/on", "http://plug.home.arpa/on", "http://plug.fritz.box/on", "http://[fd00::5]/a", "http://[2001:db8::5]/a", "http://plug.local../on", "http://plug../on", "http://speedport.ip/on", "http://nas.corp/on", "http://nas.intra/on"];
  it.each(HOME)("asks %s only once the person pressed for it, and answers that there is nothing new until then", async (src) => {
    const asked = net(), told: string[][] = [], gate = pictureGate((l: string[]) => told.push(l));
    const url = `${src}${src.includes("?") ? "&w=10&h=5&fmt=raw" : BOX}`;
    expect((await gate.fetch(url, {})).status).toBe(304);
    expect((await gate.fetch(url, {})).status).toBe(304);
    expect(asked).toEqual([]);
    expect(told).toEqual([[src]]);
    gate.load([src]);
    expect(told.at(-1)).toEqual([]);
    await gate.fetch(url, {});
    expect(asked).toEqual([url]);
  });

  it("holds Home Assistant's own other addresses too: a link there can start something", async () => {
    const asked = net(), gate = pictureGate();
    expect((await gate.fetch(`${location.origin}/api/webhook/abc${BOX}`)).status).toBe(304);
    expect((await gate.fetch(`${location.origin}/api/webhook/abc${BOX}&x=/api/lumilang/camera/abc`)).status).toBe(304);
    expect((await gate.fetch(`${location.origin}/api/webhook/abc?x=/api/lumilang/camera/abc`)).status).toBe(304);
    expect(asked).toEqual([]);
  });

  it("holds what else the host of Home Assistant serves, when it is opened by a public name", async () => {
    vi.stubGlobal("location", { origin: "https://ha.example", hostname: "ha.example", href: "https://ha.example/lumilang" });
    const asked = net(), gate = pictureGate();
    expect((await gate.fetch(`http://ha.example:8080/on${BOX}`)).status).toBe(304);
    await gate.fetch(`https://other.example/a.png${BOX}`);
    expect(asked).toEqual([`https://other.example/a.png${BOX}`]);
  });

  it("asks what was pressed for and nothing else, for this design only", async () => {
    const asked = net(), gate = pictureGate();
    gate.of("a");
    await gate.fetch(`http://192.168.1.5/a.png${BOX}`);
    gate.load(["http://192.168.1.5/a.png"]);
    expect((await gate.fetch(`http://192.168.1.5/on${BOX}`)).status).toBe(304);
    expect((await gate.fetch("http://192.168.1.5/a.png?turn=on&w=10&h=5&fmt=raw")).status).toBe(304);
    await gate.fetch("http://192.168.1.5/a.png?w=20&h=9&fmt=raw"); // the same picture in another box
    expect(asked).toHaveLength(1);
    gate.of("a"); // the same design again
    await gate.fetch(`http://192.168.1.5/a.png${BOX}`);
    expect(asked).toHaveLength(2);
    gate.of("b");
    expect((await gate.fetch(`http://192.168.1.5/a.png${BOX}`)).status).toBe(304);
    expect(asked).toHaveLength(2);
    gate.of("a"); // back on it, as a page turn sends the next page's document and then this one again
    await gate.fetch(`http://192.168.1.5/a.png${BOX}`);
    expect(asked).toHaveLength(3);
  });

  it("leaves a picture out when told to, and no longer asks about it", async () => {
    const asked = net(), gate = pictureGate();
    await gate.fetch(`http://192.168.1.5/a.png${BOX}`);
    gate.leave(["http://192.168.1.5/a.png"]);
    expect((await gate.fetch(`http://192.168.1.5/a.png${BOX}`)).status).toBe(304);
    expect(gate.held()).toEqual([]);
    expect(asked).toEqual([]);
    gate.of("another");
    gate.of(""); // left and come back to: it may be asked about again
    await gate.fetch(`http://192.168.1.5/a.png${BOX}`);
    expect(gate.held()).toEqual(["http://192.168.1.5/a.png"]);
  });

  it("keeps the press of a page that is shown again and again, however many others come between", async () => {
    const asked = net(), gate = pictureGate();
    gate.of("page");
    gate.load(["http://192.168.1.5/a.png"]);
    for (let i = 0; i < 40; i++) { gate.of(`other ${i}`); gate.of("page"); }
    await gate.fetch(`http://192.168.1.5/a.png${BOX}`);
    expect(asked).toHaveLength(1);
  });

  it("no longer names a link that is off the glass", async () => {
    vi.useFakeTimers();
    try {
      net();
      const told: string[][] = [], gate = pictureGate((l: string[]) => told.push(l));
      await gate.fetch(`http://192.168.1.5/a${BOX}`);
      vi.advanceTimersByTime(PRUNE_MS - 500);
      await gate.fetch(`http://192.168.1.6/b${BOX}`);
      vi.advanceTimersByTime(1000);
      expect(told.at(-1)).toEqual(["http://192.168.1.6/b"]);
      vi.advanceTimersByTime(PRUNE_MS);
      expect(told.at(-1)).toEqual([]);
    } finally { vi.useRealTimers(); }
  });

  it("asks no link of the person's own machine or a link-local address, whatever is pressed", async () => {
    const asked = net(), gate = pictureGate();
    for (const src of ["http://localhost:9/a.png", "http://x.localhost/a", "http://127.0.0.1:9/a", "http://2130706433/a", "http://0.0.0.0/a", "http://169.254.169.254/latest", "http://[::1]:9/a", "http://[::ffff:7f00:1]/a", "http://[::ffff:192.168.1.5]/a", "http://[fe80::1]/a", "http://localhost../a", "http://pictures.example@192.168.1.5/a"]) {
      gate.load([src]);
      await expect(gate.fetch(`${src}${BOX}`), src).rejects.toThrow(TypeError);
    }
    expect(gate.held()).toEqual([]);
    expect(asked).toEqual([]);
  });

  it("fetches no linked picture for a preview, nor for the picture an AI looks at, however the link is written", async () => {
    const asked = net();
    for (const src of ["http://panel.local:8123/api/lumilang/camera/abc_-123", "http://192.168.1.5/a.png", "http://192.168.1.5/on#", "http://192.168.1.5/on#x.a8", "http://192.168.1.5/x.a8", "https://pictures.example/a.png#"])
      await expect(previewFetch(`${src}${BOX}`), src).rejects.toThrow("nothing is fetched");
    await expect(previewFetch("https://icons.example/a/mdi:x.a8")).rejects.toThrow("nothing is fetched");
    expect(asked).toEqual([]);
  });

  it("asks for icons out on the internet and never at an address in the home, nor at one that is more than a folder", async () => {
    const asked = net(), told = vi.fn(), gate = pictureGate(told);
    for (const provider of ["http://192.168.1.5/i/", "http://192.168.1.5/relay/0?turn=on&x=/", "http://192.168.1.5/on#/", "http://3232235781/i/", "http://plug.local/i/", "http://plug/i/", "http://[fd00::5]/i/",
      "http://127.0.0.1/i/", "http://169.254.169.254/i/", `${location.origin}/api/webhook/`, "https://icons.example/set?of=/", "https://icons.example/#/", "https://icons.example/?/"])
      await expect(gate.fetch(`${provider}lamp.a8`, {}), provider).rejects.toThrow(TypeError);
    expect(asked).toEqual([]);
    expect(told).not.toHaveBeenCalled();
    await gate.fetch("https://icons.example/set/mdi:lamp.a8", {});
    expect(asked).toEqual(["https://icons.example/set/mdi:lamp.a8"]);
  });

  it("asks nothing but Home Assistant's cameras where a screen is only looked at", async () => {
    const asked = net();
    for (const url of [`http://192.168.1.5/a${BOX}`, `https://pictures.example/a${BOX}`, "https://icons.example/lamp.a8", `${location.origin}/api/webhook/x${BOX}`]) await expect(lookFetch(url), url).rejects.toThrow(TypeError);
    expect(asked).toEqual([]);
    await lookFetch(`http://panel.local:8123/api/lumilang/camera/abc${BOX}`);
    expect(asked).toHaveLength(1);
  });

  it("takes the icons' address out of a document that is only looked at, and nothing else", () => {
    const doc = { id: "a", icons: { provider: "https://icons.example/", pushed: { x: { data: "" } } }, root: {} };
    expect(withoutIconAddress(doc)).toEqual({ id: "a", icons: { pushed: { x: { data: "" } } }, root: {} });
    expect(doc.icons.provider).toBe("https://icons.example/");
    const plain = { id: "b" };
    expect(withoutIconAddress(plain)).toBe(plain);
    expect(withoutIconAddress(null)).toBe(null);
  });

  it("knows a document whose icons are left out", () => {
    expect(["http://192.168.1.5/i/", "http://plug.local/i/", "https://icons.example/i?a=/", "https://icons.example/#/", "https://icons.example/i/", undefined, 3].map((provider) => iconsHeld({ icons: { provider } }))).toEqual([true, true, true, true, false, false, false]);
    expect([iconsHeld(null), iconsHeld({})]).toEqual([false, false]);
  });

  it("says why a picture is missing in the person's words, the feed's reason too, and counts only the failed", () => {
    const failed = { slot: 1, state: "failed" as const, code: "source", reason: "source timed out" };
    expect(pictureFaults([{ slot: 0, state: "ok" }, failed, { slot: 2, state: "waiting" }])).toEqual([failed]);
    expect(pictureWords(failed, translator("en"))).toBe("The camera gives no picture right now: it takes too long.");
    expect(pictureWords(failed, translator("de"))).toBe("Die Kamera liefert gerade kein Bild: Sie braucht zu lange.");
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
    expect(missingWords("source timed out", t, "Hall")).toBe("Hall gives no picture right now: it takes too long.");
    expect(missingWords("no address", t)).toBe("The camera has no picture right now: Home Assistant has no address of its own. Set one under Settings, System, Network.");
    expect(missingWords("source unreachable", translator("de"), "K2 Drucker Camera")).toBe("K2 Drucker Camera liefert gerade kein Bild: Sie ist nicht erreichbar.");
    expect(missingWords("", t)).toBe("The camera gives no picture right now: the reason is not known.");
  });
});
