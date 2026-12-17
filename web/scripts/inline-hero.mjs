// Fold the hero build (one JS file + one CSS file) into a single self-contained static/hero.html.
import { readFileSync, writeFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

const dir = "../.cache/hero-build";
let html = readFileSync(join(dir, "hero.html"), "utf8");
const assets = join(dir, "assets");
for (const f of readdirSync(assets)) {
  const body = readFileSync(join(assets, f), "utf8");
  if (f.endsWith(".js")) {
    html = html.replace(new RegExp(`<script[^>]*src="\\./assets/${f.replace(".", "\\.")}"[^>]*></script>`), () => `<script type="module">${body.replace(/<\/script/gi, "<\\/script")}</script>`);
  } else if (f.endsWith(".css")) {
    html = html.replace(new RegExp(`<link[^>]*href="\\./assets/${f.replace(".", "\\.")}"[^>]*>`), () => `<style>${body}</style>`);
  }
}
if (/src="\.\/assets|href="\.\/assets/.test(html)) throw new Error("hero: an asset was not inlined");
writeFileSync("../static/hero.html", html);
console.log(`static/hero.html: ${(html.length / 1024).toFixed(0)} KB`);
