// Render the deterministic ribbon stills from the self-contained hero bundle (system Chrome, no server):
//   static/ribbon-bg@1x.webp / @2x.webp  (Streamlit background, scrim is added in CSS)
//   public/ribbon-still.png               (React static fallback)
import { chromium } from "@playwright/test";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";

const hero = pathToFileURL(resolve("../static/hero.html")).href;
const out = resolve("../.cache/stills");
const b = await chromium.launch({ channel: "chrome", args: ["--use-angle=d3d11"] });
for (const [name, w, h, dpr] of [["bg@1x", 1600, 900, 1], ["bg@2x", 1600, 900, 2], ["hero", 1200, 280, 1]]) {
  const p = await b.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: dpr });
  await p.goto(`${hero}?frame=90${name.startsWith("bg") ? "&bare=1" : ""}`);
  await p.waitForFunction(() => window.__hero && window.__hero.ready, null, { timeout: 60000 });
  await p.waitForTimeout(500);
  await p.screenshot({ path: `${out}/${name}.png` });
  console.log(name, "ok");
  await p.close();
}
await b.close();
