import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import type { Form, World } from "./world";

export type RibbonState = "welcome" | "typing" | "understanding" | "streaming" | "multi" | "chat";
export type BackgroundMode = "animated" | "subtle" | "off";

/** App state → ribbon form. "streaming" untangles into a ring, then settles to calm. */
export function formFor(state: RibbonState): Form {
  switch (state) {
    case "welcome":
      return "soar";
    case "typing":
      return "calm";
    case "understanding":
      return "tangle";
    case "streaming":
      return "ring";
    case "multi":
      return "braid";
    default:
      return "calm";
  }
}

function debugParams() {
  const q = new URLSearchParams(window.location.search);
  const frame = q.get("frame");
  const form = q.get("form") as Form | null;
  return { frame: frame != null && /^\d+$/.test(frame) ? Number(frame) : null, form, orbs: q.get("orbs") === "1", gl: q.get("gl") === "1", bloom: q.get("bloom") !== "0" };
}

declare global {
  interface Window {
    __mb?: { world: World | null; setForm: (f: Form) => void; setOrbs: (v: boolean) => void; renderFrame: (n: number) => Promise<void>; ready: boolean; backend?: string; error?: string };
  }
}

interface Props {
  state: RibbonState;
  approval?: boolean;
  mode: BackgroundMode;
  /** Active chat: dim to ~25% behind a navy scrim so text keeps AA contrast. */
  dimmed?: boolean;
}

export function RibbonBackground({ state, approval = false, mode, dimmed = false }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const world = useRef<World | null>(null);
  const [failed, setFailed] = useState(false);
  const [ready, setReady] = useState(false);
  const settleTimer = useRef<number | undefined>(undefined);
  const dbg = useRef(debugParams());

  // Create / dispose the world when the mode changes.
  useEffect(() => {
    if (mode === "off" || !canvas.current) return;
    let disposed = false;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const { frame, form, orbs, gl, bloom } = dbg.current;
    const still = frame ?? (reduced ? 90 : null);
    window.__mb = { world: null, ready: false, setForm: () => {}, setOrbs: () => {}, renderFrame: async () => {} };
    import("./world")
      .then(async ({ createWorld }) => {
        const w = await createWorld(canvas.current!, {
          fps: 30,
          intensity: mode === "subtle" ? 0.45 : 1,
          frame: still,
          bloom: mode === "animated" && bloom,
          forceWebGL: gl,
          pixelBudget: mode === "subtle" ? 900_000 : 1_600_000,
        });
        if (disposed) return w.dispose();
        world.current = w;
        if (still != null) {
          w.setForm(form ?? formFor(state));
          w.setOrbs(orbs || approval);
          if (form === "tangle") w.setDrain(0.6);
          await w.renderFrame(still);
        }
        window.__mb = {
          world: w,
          ready: true,
          backend: w.backend,
          setForm: (f) => w.setForm(f),
          setOrbs: (v) => w.setOrbs(v),
          renderFrame: (n) => w.renderFrame(n),
        };
        setReady(true);
      })
      .catch((e: unknown) => {
        // 3D unavailable: the CSS gradient below is the static fallback.
        window.__mb = { world: null, ready: true, error: String(e), setForm: () => {}, setOrbs: () => {}, renderFrame: async () => {} };
        if (!disposed) setFailed(true);
      });
    return () => {
      disposed = true;
      world.current?.dispose();
      world.current = null;
      setReady(false);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode]);

  // App state → form, orbs, colour drain and fps.
  useEffect(() => {
    const w = world.current;
    if (!w || dbg.current.frame != null) return;
    window.clearTimeout(settleTimer.current);
    w.setForm(formFor(state));
    w.setDrain(state === "understanding" ? 0.6 : 0);
    w.setFps(state === "welcome" ? 60 : 30);
    if (state === "streaming") settleTimer.current = window.setTimeout(() => w.setForm("calm"), 2600);
  }, [state, ready]);

  useEffect(() => {
    if (dbg.current.frame == null) world.current?.setOrbs(approval);
  }, [approval, ready]);

  useEffect(() => {
    world.current?.setIntensity(mode === "subtle" ? 0.45 : 1);
  }, [mode, ready]);

  const showCanvas = mode !== "off" && !failed;
  return (
    <div aria-hidden className="pointer-events-none fixed inset-0 -z-10 overflow-hidden bg-background">
      {/* static gradient: background when off, fallback when 3D fails, and what shows while loading */}
      <div className="mb-static-bg absolute inset-0" />
      {showCanvas && (
        <canvas
          ref={canvas}
          data-testid="ribbon-canvas"
          className={cn("absolute inset-0 size-full transition-opacity duration-700", ready ? "opacity-100" : "opacity-0", dimmed && "opacity-25", mode === "subtle" && !dimmed && "opacity-70")}
        />
      )}
      <div className="absolute inset-0 transition-[background-color] duration-700" style={{ backgroundColor: dimmed ? "var(--scrim)" : "var(--scrim-idle)" }} />
    </div>
  );
}
