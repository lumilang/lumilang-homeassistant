import { createServer } from "node:http"; import { readFileSync, existsSync } from "node:fs"; import { extname, join } from "node:path"; import { chromium } from "playwright-core";
import { idleWork } from "./cpu.mjs";
const H=new URL(".",import.meta.url).pathname, T={".html":"text/html",".js":"text/javascript",".wasm":"application/wasm",".json":"application/json",".css":"text/css"};
const s=createServer((q,r)=>{const u=new URL(q.url,"http://x").pathname; const f=u.startsWith("/bundle/")?join(H,"bundle",u.slice(8)):join(H,"dist",u==="/"?"index.html":u); if(!existsSync(f)){r.writeHead(404).end();return;} r.writeHead(200,{"content-type":T[extname(f)]??"application/octet-stream"}).end(readFileSync(f));});
await new Promise(ok=>s.listen(0,"127.0.0.1",ok));
const b=await chromium.launch({executablePath:process.env.CHROMIUM||undefined});
// The spread perf/limits.json's idle margins are read against, and the proof that an idle glass doing work again is
// still caught (#23): the editor as it is, then with a burn on every frame it runs. Three runs of the heavier screen,
// not ten of both: each page holds 6 s of fixed waits, and a wider sweep belongs to a recalibration, run by hand.
for (const d of ["stress30"]) for (const twice of [false,true]) { const got=[]; let sum=0; for (let k=0;k<3;k++) {
 const p=await b.newPage({viewport:{width:1440,height:900}});
 await p.goto(`http://127.0.0.1:${s.address().port}/?design=${d}`); await p.locator("lumilang-displays >> .glass .tile.hit").first().waitFor({timeout:60000}); await p.waitForTimeout(2500);
 // The burn stands for an idle glass that works again. It rides both ways the glass can be driven -- an animation
 // frame and a timer -- because a glass with nothing moving asks for no animation frame at all, and a burn on that
 // one alone would never run (the fix would then measure as clean as the fault).
 if (twice) await p.evaluate(()=>{const m=new Int32Array(16384),burn=()=>{let x=1;for(let i=0;i<300000;i++){x=(Math.imul(x,1103515245)+12345)|0;m[(x>>>8)&16383]+=x;}};
  const r=requestAnimationFrame.bind(window),s=setTimeout.bind(window);
  window.requestAnimationFrame=(fn)=>r((t)=>{burn();fn(t)});
  window.setTimeout=(fn,ms,...a)=>s(typeof fn==="function"?(...b)=>{burn();fn(...b)}:fn,ms,...a);});
 const w=await idleWork(p); got.push(`${w.renders}r of ${w.steps}/${w.glass_ms.toFixed(1)}ms/${w.extra}x/parked ${w.settle_ms}ms${w.settled?"":"(never)"}`); sum+=w.glass_ms; await p.close(); }
 console.log("IDLE10",d,twice?"with a burn a frame":"as it is",got.join(" "),"mean glass CPU",(sum/3).toFixed(1),"ms"); }
await b.close(); s.close();
