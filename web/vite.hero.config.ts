import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vite";

// Self-contained hero banner for Streamlit: one JS chunk, fonts inlined; scripts/inline-hero.mjs folds
// everything into static/hero.html (no CDN, no external requests).
export default defineConfig({
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  base: "./",
  build: {
    outDir: "../.cache/hero-build",
    emptyOutDir: true,
    assetsInlineLimit: 100_000_000,
    cssCodeSplit: false,
    modulePreload: false,
    rollupOptions: { input: "hero.html", output: { inlineDynamicImports: true } },
  },
});
