// Streamlit hero: the same ribbon world, WebGL2-first, capped at 30 fps, still frame for reduced motion.
import "./hero.css";
import { createWorld } from "../ribbons/world";

const cfg = (window as unknown as { __HERO__: { title?: string; kicker?: string } }).__HERO__ || {};
document.getElementById("title")!.textContent = cfg.title || "Intent Router";
document.getElementById("kicker")!.textContent = cfg.kicker || "Momentuum blue";

const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
const q = new URLSearchParams(location.search);
const frame = q.get("frame");
if (q.get("bare") === "1") document.body.classList.add("bare"); // still-background export: ribbons only
const w0 = { ready: false };
(window as unknown as { __hero: typeof w0 }).__hero = w0;
createWorld(document.getElementById("ribbons") as HTMLCanvasElement, {
  forceWebGL: true,
  banner: q.get("bare") !== "1",
  fps: 30,
  bloom: false,
  pixelBudget: 700_000,
  frame: frame ? Number(frame) : reduced ? 90 : null,
})
  .then(async (w) => {
    w.setForm("soar");
    if (frame) await w.renderFrame(Number(frame));
    w0.ready = true;
  })
  .catch(() => {
    /* the CSS gradient stays as the static fallback */
  });
