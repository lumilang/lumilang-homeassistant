import { createServer } from "node:http"; import { readFileSync, existsSync } from "node:fs"; import { extname, join } from "node:path"; import { chromium } from "playwright-core";
import { idleWork } from "./cpu.mjs";
const H=new URL(".",import.meta.url).pathname, T={".html":"text/html",".js":"text/javascript",".wasm":"application/wasm",".json":"application/json",".css":"text/css"};
const s=createServer((q,r)=>{const u=new URL(q.url,"http://x").pathname; const f=u.startsWith("/bundle/")?join(H,"bundle",u.slice(8)):join(H,"dist",u==="/"?"index.html":u); if(!existsSync(f)){r.writeHead(404).end();return;} r.writeHead(200,{"content-type":T[extname(f)]??"application/octet-stream"}).end(readFileSync(f));});
await new Promise(ok=>s.listen(0,"127.0.0.1",ok));
const b=await chromium.launch({executablePath:process.env.CHROMIUM||undefined});
// Temporary: ten idle measurements a screen on a runner, of the editor as it is and with its idle CPU time doubled.
for (const d of ["stress30","kitchen"]) for (const twice of [false,true]) { const got=[]; let r1=0; for (let k=0;k<10;k++) {
 const p=await b.newPage({viewport:{width:1440,height:900}});
 await p.goto(`http://127.0.0.1:${s.address().port}/?design=${d}`); await p.locator("lumilang-displays >> .glass .tile.hit").first().waitFor({timeout:60000}); await p.waitForTimeout(2500);
 if (twice) await p.evaluate((n)=>{const r=requestAnimationFrame.bind(window),m=new Int32Array(16384);window.requestAnimationFrame=(fn)=>r(fn.name==="calibrate"?fn:(t)=>{let x=1;for(let i=0;i<n;i++){x=(Math.imul(x,1103515245)+12345)|0;m[(x>>>8)&16383]+=x;}fn(t)})}, Math.round(300000*Number(globalThis.R[d])));
 const w=await idleWork(p); got.push(`${w.work.toFixed(2)}/${w.extra}/${w.loop_ms.toFixed(2)}`); r1+=w.work; await p.close(); }
 if(!twice)(globalThis.R??={})[d]=r1/10;
 console.log("IDLE10",d,twice?"doubled":"as it is",got.join(" "),"mean",(r1/10).toFixed(2)); }
await b.close(); s.close();
