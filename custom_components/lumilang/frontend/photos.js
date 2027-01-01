/* The photos a person adds to a request to their AI (HA-320), for the editor and the dashboard card's editor: each is drawn
 * anew and smaller here, so the file's place and camera data never leave this browser. `photos.py` holds the same limits. */
export const MOST = 3;
export const FILE_MB = 50;   // a larger file is not opened: unpacked it can take all the memory of a small tablet
const LONG = 1568, BYTES = 900_000;   // what an AI looks at, and what fits in one message to Home Assistant
const SMALL = 200, SMALL_BYTES = 20_000;   // the little picture beside the request, which stays in the conversation

/* What can be drawn: most browsers read more formats from an <img> than from a file's bytes. */
async function opened(file) {
    try { return await createImageBitmap(file, { imageOrientation: "from-image" }); } catch {
        const img = new Image(), url = URL.createObjectURL(file);
        try { img.src = url; await img.decode(); return img; } finally { setTimeout(() => URL.revokeObjectURL(url), 10_000); }
    }
}

async function jpeg(picture, long, most) {
    const w = picture.naturalWidth || picture.width, h = picture.naturalHeight || picture.height, k = Math.min(1, long / Math.max(w, h));
    const canvas = Object.assign(document.createElement("canvas"), { width: Math.max(1, Math.round(w * k)), height: Math.max(1, Math.round(h * k)) });
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#fff";   // a JPEG has no see-through parts
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(picture, 0, 0, canvas.width, canvas.height);
    for (const quality of [0.85, 0.7, 0.5, 0.3, 0.1]) {
        const blob = await new Promise((done) => canvas.toBlob(done, "image/jpeg", quality));
        if (blob && blob.type === "image/jpeg" && blob.size <= most) {
            const bytes = new Uint8Array(await blob.arrayBuffer());
            let text = "";
            for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
            return btoa(text);
        }
    }
    throw new Error("too large");
}

/* The pictures of what was dropped or pasted; anything else in it is not taken. */
export const filesOf = (data) => [...(data?.files ?? [])];

/* `photos` with these files added: each `{ id, name, full, small }`, base64 JPEGs. `problem`: "many" where one found no
 * place, "kind" where one is no picture this browser can open, "big" where one is over FILE_MB; what fitted is added all the same. */
export async function withFiles(photos, files) {
    const out = [...photos];
    let problem = null;
    for (const file of files) {
        if (out.length >= MOST) { problem = "many"; break; }
        if (file.size > FILE_MB * 1024 * 1024) { problem = "big"; continue; }
        try {
            const picture = await opened(file);
            out.push({ id: `${Date.now()}-${Math.random()}`, name: file.name || "", full: await jpeg(picture, LONG, BYTES), small: await jpeg(picture, SMALL, SMALL_BYTES) });
            picture.close?.();
        } catch { problem = "kind"; }
    }
    return { photos: out, problem };
}

export const src = (base64) => `data:image/jpeg;base64,${base64}`;
