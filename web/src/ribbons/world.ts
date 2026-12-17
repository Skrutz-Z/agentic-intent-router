/* eslint-disable @typescript-eslint/no-explicit-any */
/**
 * Ribbon world: a port of the Momentuum blue reference scene (design/reference/index.html,
 * `createWorld`): nine glass ribbons whose centre lines are blended on the CPU and skinned on the
 * GPU, over a deep-water backdrop with light shafts, three points of light with wakes, and dust.
 *
 * Kept verbatim from the reference: the backdrop node, the ribbon skinning and glass shading, the
 * orb/trail and dust sprites, the forms (soar / tangle / ring / calm / braid / strata), the
 * parallel-transport framing, the colour grade and the camera orbit.
 *
 * Changed for the app:
 *   - Scroll choreography is replaced by app states. `setForm` blends from what is on screen to the
 *     next form with the reference's per-strand, per-vertex stagger:
 *       soar = idle/welcome (leans toward the cursor), calm = typing, tangle = understanding
 *       (colours drained via setDrain), ring = understood/streaming, braid = multi-intent,
 *       setOrbs(true) = HITL pending (three points of light ride the ribbons).
 *   - Performance limits for integrated GPUs: no depth of field, bloom at reduced resolution, a
 *     pixel budget, a governor driven by the measured frame interval, an fps cap, a pause when the
 *     tab is hidden, and WebGPU with WebGL2 fallback (`forceWebGL`).
 *   - Deterministic still frames (`frame`) for screenshots, reduced motion and static fallbacks.
 *   - No CDN: three.js is bundled (pinned 0.187.0).
 */
import * as THREE from "three/webgpu";
import * as TSL from "three/tsl";
import { bloom } from "three/addons/tsl/display/BloomNode.js";

export type Form = "soar" | "calm" | "tangle" | "ring" | "braid";
export const FORMS: Form[] = ["soar", "calm", "tangle", "ring", "braid"];

export interface WorldOptions {
  /** Max frames per second (30 while chatting, 60 on the welcome screen). */
  fps?: number;
  /** Overall intensity: 1 = full, ~0.45 = "subtle". */
  intensity?: number;
  /** Render one deterministic frame at this frame number and stop (screenshots, reduced motion). */
  frame?: number | null;
  /** Force the WebGL2 backend (the Streamlit hero uses this: WebGL2-first). */
  forceWebGL?: boolean;
  /** Pixel budget (device pixels) for the canvas. */
  pixelBudget?: number;
  /** Bloom on/off (the governor may turn it off). */
  bloom?: boolean;
  /** Frame for a short, wide banner (the Streamlit hero): subject shifted right, copy space on the left. */
  banner?: boolean;
  onFallback?: (reason: string) => void;
}

export interface World {
  setForm(form: Form): void;
  setOrbs(on: boolean): void;
  setDrain(amount: number): void;
  setFps(fps: number): void;
  setIntensity(v: number): void;
  renderFrame(frame: number): Promise<void>;
  /** Data URL of the current frame (used as a still fallback). */
  snapshot(): string | null;
  dispose(): void;
  readonly backend: string;
}

const clamp = (x: number, a = 0, b = 1) => (x < a ? a : x > b ? b : x);
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
const ss = (a: number, b: number, x: number) => {
  x = clamp((x - a) / (b - a));
  return x * x * (3 - 2 * x);
};
const TAU = Math.PI * 2;

/** Object framing and lighting per state, taken from the reference's story keys for the same form. */
interface Framing {
  objW: number; // 0 = full-width form, 1 = framed object
  py: number;
  s: number;
  sway: number;
  glow: number;
  beam: number;
  deep: number;
  dist: number;
  az: number;
  el: number;
}
const FRAMING: Record<Form, Framing> = {
  soar: { objW: 0, py: 0, s: 1, sway: 0, glow: -0.7, beam: 0.7, deep: 1, dist: 9.4, az: -0.16, el: 0.03 },
  tangle: { objW: 1, py: 0.12, s: 1.02, sway: 1, glow: 0, beam: 0.15, deep: 0.35, dist: 7.5, az: -0.24, el: 0.07 },
  ring: { objW: 1, py: 0.06, s: 0.93, sway: 0, glow: 1, beam: 0.9, deep: 1, dist: 10.4, az: 0, el: 0 },
  calm: { objW: 0, py: 0, s: 1, sway: 0, glow: -0.45, beam: 0.45, deep: 1, dist: 9, az: 0, el: 0 },
  braid: { objW: 0, py: 0, s: 1, sway: 0, glow: -0.25, beam: 0.45, deep: 1, dist: 9.2, az: 0.1, el: 0 },
};
const FRAMING_KEYS = Object.keys(FRAMING.soar) as (keyof Framing)[];
const TRANSITION_S = 1.6;

export async function createWorld(canvas: HTMLCanvasElement, opts: WorldOptions = {}): Promise<World> {
  const T: any = TSL;
  const {
    Fn, vec2, vec3, vec4, float, int, ivec2, attribute, textureLoad, instanceIndex, uniform, varying, mix, smoothstep, normalize, cross, dot,
    reflect, refract, exp, sin, cos, pow, abs, max, min, length, fract, select, cameraPosition, positionWorld, screenUV, screenCoordinate, uv,
    interleavedGradientNoise, instancedBufferAttribute, instancedDynamicBufferAttribute, pass, renderOutput, Loop,
  } = T;

  const deterministic = opts.frame != null;
  let Wpx = Math.max(1, canvas.clientWidth || innerWidth);
  let Hpx = Math.max(1, canvas.clientHeight || innerHeight);
  const small = () => Wpx < 768;
  const mobile = small();
  const wantPost = opts.bloom !== false && !mobile;
  let fps = opts.fps ?? 30;

  const renderer = new THREE.WebGPURenderer({ canvas, antialias: !wantPost, forceWebGL: !!opts.forceWebGL, powerPreference: "low-power" } as any);
  await renderer.init();
  renderer.toneMapping = THREE.NoToneMapping;
  const backendName = (renderer.backend as { isWebGPUBackend?: boolean }).isWebGPUBackend ? "webgpu" : "webgl2";

  const D0 = 9;
  const scene = new THREE.Scene();
  const cam = new THREE.PerspectiveCamera(35, 1, 0.1, 60);
  cam.position.z = D0;
  const C = (h: string) => {
    const c = new THREE.Color(h);
    return vec3(c.r, c.g, c.b);
  };
  const navy9 = C("#071629"), navy7 = C("#0a2745"), navy6 = C("#123457"), orange = C("#ed7134"), orangeL = C("#f0a27d"), purple = C("#a76ad0"), purpleL = C("#c99be8");

  /* ---- deep water backdrop, with a soft volumetric shaft of light ---- */
  const uDeep = uniform(1), uAspect = uniform(1.6), uT = uniform(0), uBeam = uniform(0.5), uPan = uniform(0), uInt = uniform(opts.intensity ?? 1);
  (scene as any).backgroundNode = Fn(() => {
    const p = screenUV, x = p.x.sub(0.5).mul(uAspect).sub(uPan.mul(0.35)), y = p.y; // y: 0 top, 1 bottom
    const col = mix(navy6.mul(0.82), navy9, smoothstep(-0.15, 0.75, y)).toVar();
    col.assign(mix(col, navy7, smoothstep(0.2, 1.1, length(vec2(x.mul(0.8), y.sub(0.45)))).oneMinus().mul(0.35)));
    // shafts of light falling from the surface
    const a = x.div(y.add(0.55)), ray = sin(a.mul(9).add(uT.mul(0.11))).mul(sin(a.mul(17).sub(uT.mul(0.07)))).mul(0.5).add(0.5).clamp(0, 1);
    col.addAssign(navy6.mul(pow(ray, 3)).mul(smoothstep(0, 0.85, y).oneMinus()).mul(0.75).mul(uDeep));
    // one broad beam, slightly off centre, that breathes with the state
    const bx = x.sub(float(-0.18).add(y.mul(0.24))), beam = exp(bx.mul(bx).mul(-9)).mul(smoothstep(1.05, 0.05, y)).mul(ray.mul(0.35).add(0.65));
    col.addAssign(mix(navy6, vec3(0.82, 0.86, 0.95), 0.22).mul(beam).mul(uBeam).mul(0.42));
    // the surface seen from below
    const d = y.add(0.1), q = vec2(x.div(d).mul(1.7), float(0.9).div(d)).toVar(), s = float(0).toVar(), w = q.toVar();
    Loop(3, ({ i }: any) => {
      const k = float(i).add(1);
      w.assign(q.add(vec2(cos(uT.mul(0.22).mul(k).sub(w.x)).add(sin(uT.mul(0.3).add(w.y))), sin(uT.mul(0.2).sub(w.y)).add(cos(uT.mul(0.25).mul(k).add(w.x))))));
      s.addAssign(float(0.045).div(length(vec2(sin(w.x.mul(1.7)), cos(w.y.mul(1.7)))).add(0.05)));
    });
    col.addAssign(mix(navy6, purpleL, 0.12).mul(min(s, 1.6)).mul(smoothstep(0, 0.3, y).oneMinus()).mul(0.34).mul(uDeep));
    return col.add(interleavedGradientNoise(screenCoordinate.xy).sub(0.5).mul(0.0022)).max(0);
  })();

  /* ---- ribbons ---- */
  const NK = mobile ? 6 : 9, NU = mobile ? 150 : 240, NA = mobile ? 12 : 20, PER = NK / 3;
  const data = new Float32Array(NU * NK * 3 * 4);
  const tex = new THREE.DataTexture(data, NU, NK * 3, THREE.RGBAFormat, THREE.FloatType);
  tex.minFilter = tex.magFilter = THREE.NearestFilter;
  tex.generateMipmaps = false;
  const geo = new THREE.InstancedBufferGeometry();
  geo.instanceCount = NK;
  {
    const p: number[] = [], ix: number[] = [];
    for (let i = 0; i < NU; i++)
      for (let j = 0; j <= NA; j++) {
        const a = (j / NA) * Math.PI * 2;
        p.push(i, Math.cos(a), Math.sin(a));
        if (i < NU - 1 && j < NA) {
          const q = i * (NA + 1) + j, r = q + NA + 1;
          ix.push(q, r, q + 1, q + 1, r, r + 1);
        }
      }
    geo.setAttribute("position", new THREE.Float32BufferAttribute(p, 3));
    geo.setIndex(ix);
  }

  const vN = varying(vec3(0), "vN"), vU = varying(float(0), "vU"), vE = varying(float(0), "vE"), vK = varying(float(0), "vK"), vA = varying(float(0), "vA");
  const skin = Fn(() => {
    const a = attribute("position", "vec3"), iu = int(a.x.add(0.5)), row = int(instanceIndex).mul(3);
    const c = textureLoad(tex, ivec2(iu, row)).toVar(), s = textureLoad(tex, ivec2(iu, row.add(1))).toVar(), n = textureLoad(tex, ivec2(iu, row.add(2))).toVar();
    const W = c.w, th = s.w, curl = float(0.55);
    const tg = normalize(cross(s.xyz, n.xyz));
    const dP = s.xyz.mul(a.z.negate().mul(W)).add(n.xyz.mul(a.y.mul(th).sub(curl.mul(W).mul(2).mul(a.y).mul(a.z))));
    vN.assign(cross(dP, tg).mul(60).add(n.xyz.mul(1e-4)));
    vU.assign(a.x.div(NU - 1));
    vE.assign(n.w);
    vK.assign(float(instanceIndex));
    vA.assign(a.y);
    return c.xyz.add(s.xyz.mul(a.y.mul(W))).add(n.xyz.mul(a.z.mul(th).add(curl.mul(W).mul(a.y).mul(a.y))));
  });

  const orbP = [0, 1, 2].map(() => uniform(new THREE.Vector3(0, 0, 20))), orbI = [0, 1, 2].map(() => uniform(0)), orbC = [orangeL, vec3(1), purpleL];
  const env = (d: any) => {
    // analytic studio: overhead soft box, a thin tube, one warm and one violet side light
    const up = smoothstep(0.72, 0.98, dot(d, normalize(vec3(0.3, 0.82, 0.5))));
    const ty = d.y.sub(0.12).mul(15), tube = exp(ty.mul(ty).negate()).mul(smoothstep(-0.3, 0.7, d.z));
    const warm = smoothstep(0.45, 1, dot(d, normalize(vec3(-1, 0.15, 0.35)))), cool = smoothstep(0.45, 1, dot(d, normalize(vec3(1, -0.1, 0.3))));
    return mix(navy9, navy6, d.y.mul(0.5).add(0.5))
      .mul(0.7)
      .add(vec3(1, 0.97, 0.94).mul(up).mul(2.3))
      .add(vec3(0.95, 0.96, 1).mul(tube).mul(1.1))
      .add(orangeL.mul(warm).mul(1.1))
      .add(purpleL.mul(cool).mul(1.1));
  };
  const uGlow = uniform(0), uForm = uniform(new THREE.Vector3(0, 4, 0.1)), uDense = uniform(0.5);
  const glass = Fn(() => {
    const P = positionWorld, V = normalize(cameraPosition.sub(P)).toVar(), N0 = normalize(vN).toVar();
    const Nn = N0.mul(select(dot(N0, V).lessThan(0), float(-1), float(1))).toVar();
    const nv = dot(Nn, V).clamp(0.03, 1).toVar();
    // brand gradient by position across the form: orange hands over to purple, strand by strand
    const gx = P.x.sub(uForm.x).div(uForm.y).add(sin(vK.mul(2.4).add(0.6)).mul(uForm.z)).add(sin(vU.mul(6.283).add(vK)).mul(0.05));
    const g = smoothstep(-0.11, 0.11, gx).toVar();
    const tint = mix(orange, purple.mul(vec3(0.86, 0.8, 1)), g).toVar(), deep = mix(orange.mul(vec3(0.42, 0.2, 0.16)), purple.mul(vec3(0.3, 0.24, 0.46)), g), hi = mix(orangeL, purpleL, g).toVar();
    const L = normalize(vec3(0.3, 0.85, 0.55)), ndl = dot(Nn, L), lam = ndl.mul(0.5).add(0.5).clamp(0, 1).toVar(), back = lam.oneMinus();
    const lit = vE.clamp(0, 1).toVar();
    const body = mix(deep, tint, smoothstep(0.3, 0.98, lam)).add(tint.mul(pow(back, 2.5)).mul(0.4));
    const fres = pow(nv.oneMinus(), 3.5).toVar();
    const rim = smoothstep(0.86, 1, abs(vA)).toVar(); // light gathers at the ribbon edge
    const trans = env(refract(V.negate(), Nn, float(0.72)).toVar()).mul(tint).mul(0.5);
    const spec = env(reflect(V.negate(), Nn).toVar()).mul(fres.mul(0.8).add(0.1));
    const cold = mix(navy6.mul(1.15), tint, 0.1); // stalled: colour drains out
    const col = mix(cold.mul(lam.mul(0.8).add(0.15)), body.add(trans), lit).toVar();
    col.addAssign(hi.mul(rim).mul(0.6).mul(lit.mul(0.92).add(0.07)));
    // thin-film sheen: grazing angles shift between the two light brand tints and white
    const film = sin(nv.mul(9).add(vU.mul(5)).add(vK.mul(1.3)).add(uT.mul(0.15))).mul(0.5).add(0.5).toVar();
    col.addAssign(mix(mix(orangeL, purpleL, film), vec3(1), pow(film, 6).mul(0.6)).mul(fres).mul(0.42).mul(lit.mul(0.85).add(0.15)));
    // a filament of light caught along the middle of each ribbon
    col.addAssign(hi.mul(exp(vA.mul(vA).mul(-70))).mul(0.16).mul(lit));
    for (let i = 0; i < 3; i++) {
      const d = orbP[i].sub(P), r2 = dot(d, d), w = dot(Nn, d).div(max(r2, 1e-5).sqrt()).mul(0.35).add(0.65);
      col.addAssign(mix(tint, orbC[i], 0.4).mul(orbI[i]).mul(w).div(r2.mul(6).add(0.25)).mul(0.4));
    }
    const alpha = exp(uDense.negate().div(nv)).oneMinus().add(rim.mul(0.25)).min(0.96).toVar();
    col.mulAssign(uGlow.mul(0.25).add(1));
    return vec4(col.mul(alpha).add(spec.mul(lit.mul(0.8).add(0.22)).mul(uGlow.mul(0.15).add(1).max(0.35))).clamp(0, 12), alpha).mul(uInt);
  });
  const mat = new THREE.MeshBasicNodeMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide, fog: false } as any);
  (mat as any).forceSinglePass = false;
  mat.blending = THREE.CustomBlending;
  mat.blendSrc = THREE.OneFactor;
  mat.blendDst = THREE.OneMinusSrcAlphaFactor;
  mat.blendEquation = THREE.AddEquation;
  (mat as any).positionNode = skin();
  (mat as any).fragmentNode = glass();
  const ribbons = new THREE.Mesh(geo, mat);
  ribbons.frustumCulled = false;
  ribbons.renderOrder = 2;
  scene.add(ribbons);

  /* ---- points of light, their wakes, and drifting particles ---- */
  const spriteMat = (pos: any, scale: any, col: any, soft: (r: any) => any) => {
    const m = new THREE.SpriteNodeMaterial({ transparent: true, depthWrite: false, blending: THREE.AdditiveBlending } as any);
    (m as any).positionNode = pos;
    (m as any).scaleNode = scale;
    const r = length(uv().sub(0.5)).mul(2);
    (m as any).colorNode = vec4(col.mul(soft(r)).mul(uInt), 1);
    return m;
  };
  const TR = mobile ? 10 : 26;
  const tp = new THREE.InstancedBufferAttribute(new Float32Array(3 * TR * 3), 3), tq = new THREE.InstancedBufferAttribute(new Float32Array(3 * TR * 4), 4);
  tp.setUsage(THREE.DynamicDrawUsage);
  tq.setUsage(THREE.DynamicDrawUsage);
  const q4 = instancedDynamicBufferAttribute(tq, "vec4");
  const orbM = spriteMat(instancedDynamicBufferAttribute(tp, "vec3"), q4.w, q4.xyz, (r) =>
    exp(r.mul(r).mul(-9)).mul(0.5).add(exp(r.mul(r).mul(-90)).mul(1.6)).mul(smoothstep(0.7, 1, r).oneMinus()),
  );
  const orbs = new THREE.Sprite(orbM);
  (orbs as any).count = 3 * TR;
  orbs.frustumCulled = false;
  orbs.renderOrder = 3;
  scene.add(orbs);

  const ND = mobile ? 60 : 170, dp = new Float32Array(ND * 4);
  let sd = 7;
  const rnd = () => (sd = (sd * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < ND; i++) dp.set([(rnd() - 0.5) * 15, rnd() * 9, -5 + rnd() * 11.5, rnd()], i * 4);
  const d4 = instancedBufferAttribute(new THREE.InstancedBufferAttribute(dp, 4), "vec4");
  const uDrift = uniform(0);
  const dpos = vec3(
    d4.x.add(sin(uT.mul(0.13).add(d4.w.mul(40))).mul(0.35)),
    fract(d4.y.div(9).add(uT.mul(d4.w.mul(0.004).add(0.002))).add(uDrift.mul(d4.w.mul(0.5).add(0.5)))).mul(9).sub(4.5),
    d4.z,
  );
  const coc = abs(d4.z).div(6.5); // out of focus motes become wide, faint discs
  const dustM = spriteMat(
    dpos,
    mix(float(0.011), float(0.15), pow(coc, 2)).mul(d4.w.add(0.5)),
    mix(vec3(0.55, 0.66, 0.8), mix(orangeL, purpleL, smoothstep(-5, 5, d4.x)), smoothstep(0.6, 0.95, d4.w)).mul(mix(float(0.6), float(0.028), smoothstep(0.05, 0.6, coc))),
    (r) => smoothstep(0.6, 1, r).oneMinus(),
  );
  const dust = new THREE.Sprite(dustM);
  (dust as any).count = ND;
  dust.frustumCulled = false;
  dust.renderOrder = 0;
  scene.add(dust);

  /* ---- lens: bloom at reduced resolution and the reference grade (depth of field is off) ---- */
  let pipeline: any = null, scenePass: any = null, bloomN: any = null;
  if (wantPost) {
    pipeline = new (THREE as any).RenderPipeline(renderer);
    pipeline.outputColorTransform = false;
    scenePass = pass(scene, cam, { samples: 4 });
    const c = scenePass.getTextureNode();
    bloomN = bloom(c, 0.34, 0.6, 0.78) as any;
    bloomN.setResolutionScale?.(0.35);
    const grade = (x: any) => {
      const m = max(x.r, max(x.g, x.b)), k = float(0.8), n = select(m.greaterThan(k), float(1).sub(float(0.04).div(m.sub(k).add(0.2))), m); // soft shoulder, keeps brand hues
      const y = x.mul(n.div(max(m, 1e-4)));
      return mix(y, vec3(n), smoothstep(1, 4, m).mul(0.6));
    };
    const fin = (x: any) => vec4(renderOutput(vec4(grade(x), 1), THREE.NoToneMapping, THREE.SRGBColorSpace).rgb.add(interleavedGradientNoise(screenCoordinate.xy).sub(0.5).div(200)), 1);
    pipeline.outputNode = fin(c.rgb.add(bloomN.rgb));
  }

  /* ---------- sizing + pixel budget ---------- */
  let vw = 9, vh = 5.67, dprScale = 1;
  const maxDpr = Math.min(devicePixelRatio || 1, mobile ? 1.5 : 2);
  function size() {
    Wpx = Math.max(1, canvas.clientWidth || innerWidth);
    Hpx = Math.max(1, canvas.clientHeight || innerHeight);
    cam.aspect = Wpx / Hpx;
    cam.updateProjectionMatrix();
    vh = 2 * D0 * Math.tan((35 * Math.PI) / 360);
    vw = vh * cam.aspect;
    uAspect.value = cam.aspect;
    const budget = opts.pixelBudget ?? 1.75e6; // device pixels that integrated GPUs hold at the target rate
    const dpr = Math.min(maxDpr, Math.max(0.6, Math.sqrt(budget / (Wpx * Hpx)))) * dprScale;
    renderer.setPixelRatio(dpr);
    renderer.setSize(Wpx, Hpx, false);
  }

  /* ---------- forms (verbatim from the reference) ---------- */
  // seeded tangle: every strand is its own closed, knotted loop
  const R: number[][] = [];
  for (let k = 0; k < NK; k++) {
    const a: number[] = [];
    for (let d = 0; d < 3; d++) for (let h = 1; h <= 4; h++) a.push((rnd() * 0.7 + 0.5) * [0.5, 0.62, 0.5, 0.3][h - 1], rnd() * 6.283);
    R.push(a);
  }
  type FormFn = (u: number, k: number, o: Float32Array, t: number) => void;
  // every form writes: centre xyz, across-vector xyz, half width, thickness
  const F: Record<Form | "strata", FormFn> = {
    soar(u, k, o, t) {
      const q = k / (NK - 1) - 0.5, w = Math.max(vw, 5.2), s = t * 0.16, X = (u - 0.5) * 2.7, d = X + (small() ? 0.42 : 0.66), sp = (v: number) => Math.log(1 + Math.exp(v * 6)) / 6;
      const up = small() ? 1.25 : 1.95, y = (small() ? -0.62 : -1.35) + up * Math.pow(sp(d), 1.45) + 0.75 * Math.pow(sp(-d), 1.5) + 0.12 * Math.sin(u * 5 + s * 2);
      const fan = (1.75 * Math.cos(u * 5.3 + 0.25 + s * 0.35) + 0.2) * (small() ? 0.72 : 1);
      o[0] = X * w * 0.5 + q * 0.5 * Math.sin(u * 4);
      o[1] = y + q * fan;
      o[2] = q * 2.4 * Math.sin(u * 5.3 + 0.6) - 0.2;
      const a = q * 2.1 + Math.sin(u * 6.4 + q * 3.4 + s) * 1.15 + 0.35;
      o[3] = 0.15;
      o[4] = Math.cos(a);
      o[5] = Math.sin(a);
      o[6] = (0.4 + 0.24 * Math.sin(u * 4.6 + k * 1.7)) * (small() ? 0.55 : 1);
      o[7] = 0.014;
    },
    tangle(u, k, o, t) {
      const a = R[k];
      let x = 0, y = 0, z = 0;
      for (let h = 0; h < 4; h++) {
        const w = TAU * (h + 1) * u + t * 0.025 * (h % 2 ? -1 : 1);
        x += a[h * 2] * Math.sin(w + a[h * 2 + 1]);
        y += a[8 + h * 2] * Math.sin(w + a[8 + h * 2 + 1]);
        z += a[16 + h * 2] * Math.sin(w + a[16 + h * 2 + 1]);
      }
      const r = Math.hypot(x, y, z) || 1, m = ((1.5 + 0.16 * Math.sin(TAU * u * 2 + k)) * Math.tanh(r * 1.9)) / r;
      o[0] = x * m;
      o[1] = y * m;
      o[2] = z * m;
      const b = TAU * 2 * u + k;
      o[3] = Math.sin(b);
      o[4] = Math.cos(b);
      o[5] = Math.sin(b * 0.5 + 1);
      o[6] = 0.1 + 0.06 * Math.sin(u * TAU * 3 + k);
      o[7] = 0.016;
    },
    ring(u, k, o, t) {
      const R0 = 2.02, r = 0.36, th = TAU * u + t * 0.05 + 0.6, ph = 3 * TAU * u + (k / NK) * TAU + t * 0.1, c = Math.cos(ph), s = Math.sin(ph), ct = Math.cos(th), st = Math.sin(th);
      o[0] = (R0 + r * c) * ct;
      o[1] = (R0 + r * c) * st;
      o[2] = r * s;
      o[3] = -s * ct;
      o[4] = -s * st;
      o[5] = c;
      o[6] = small() ? 0.115 : 0.082;
      o[7] = 0.022;
    },
    calm(u, k, o, t) {
      const q = k / (NK - 1) - 0.5, w = Math.max(vw, 5), s = t * 0.2;
      o[0] = (u - 0.5) * w * 1.36;
      o[1] = -1.75 + 0.5 * Math.sin(u * 6.1 + 2.2 + q * 1.6 + s) + 0.28 * Math.sin(u * 3 + s * 0.6 + q * 3) + q * 0.8;
      o[2] = q * 2.4;
      const a = q * 1.3 + Math.sin(u * 5 + q * 3 + s) * 0.8 + 0.4;
      o[3] = 0.1;
      o[4] = Math.cos(a);
      o[5] = Math.sin(a);
      o[6] = 0.3 + 0.14 * Math.sin(u * 5 + k * 1.9);
      o[7] = 0.02;
    },
    // the strands settle into level, stacked floors (kept from the reference; not mapped to a state yet)
    strata(u, k, o, t) {
      const q = k / (NK - 1) - 0.5, w = Math.max(vw, 5), s = t * 0.12, X = u - 0.5;
      o[0] = small() ? X * w * 1.3 : w * 0.3 + X * w * 0.78;
      o[1] = q * (small() ? 3.4 : 2.9) + 0.16 * Math.sin(u * 4.2 + k * 0.7 + s) + 0.1;
      o[2] = -0.8 - Math.abs(q) * 1.2 + 0.25 * Math.sin(u * 3 + k);
      const a = 0.25 + 0.18 * Math.sin(u * 5 + k + s);
      o[3] = 0;
      o[4] = Math.cos(a);
      o[5] = Math.sin(a);
      o[6] = (0.13 + 0.04 * Math.sin(u * 6 + k * 1.3)) * (1 - Math.pow(Math.abs(X) * 2, 6) * 0.6);
      o[7] = 0.016;
    },
    // three groups of strands braid into one
    braid(u, k, o, t) {
      const g = k % 3, m = Math.floor(k / 3) - (PER - 1) / 2, w = Math.max(vw, 5), x = (u - 0.5) * w * 1.4, fr = small() ? 2.3 : 1.35, A = small() ? 0.32 : 0.5, th = x * fr + (g * TAU) / 3 - t * 0.07;
      o[0] = x;
      o[1] = -0.55 + A * Math.sin(th) + m * 0.07 + 0.12 * Math.sin(x * 0.5 + t * 0.1);
      o[2] = (small() ? 0.5 : 0.75) * Math.sin(2 * th) + m * 0.05;
      const dy = A * fr * Math.cos(th), l = Math.hypot(1, dy);
      o[3] = -dy / l;
      o[4] = 1 / l;
      o[5] = 0;
      o[6] = small() ? 0.09 : 0.11;
      o[7] = 0.018;
    },
  };

  /* ---------- state: form blend, framing, energy, orbs, pointer ---------- */
  const OUT = 9; // the 8 form outputs + the end-taper amount
  const src = new Float32Array(NK * NU * OUT); // shape we are blending away from (frozen at the last change)
  const cur = new Float32Array(NK * NU * OUT); // last blended shape
  let target: Form = "soar";
  let prog = 1; // 0..1 through the current transition
  let hasSrc = false;
  const fr: Framing = { ...FRAMING.soar };
  let drainT = 0, drainS = 0, orbT = 0, orbS = 0, velS = 0, enter = deterministic ? 1 : 0, enterClock = 0;
  const S = { mx: 0, my: 0, ptr: 0, touch: 0 };
  let smx = 0, smy = 0, clock = 0;
  const onPointer = (e: PointerEvent) => {
    S.mx = (e.clientX / innerWidth) * 2 - 1;
    S.my = (e.clientY / innerHeight) * 2 - 1;
    if (e.pointerType === "mouse") {
      S.ptr = 1;
      S.touch = 0;
    } else S.touch = clock || 1e-3;
  };
  const onLeave = () => {
    if (!S.touch) S.ptr = 0;
  };
  if (!deterministic) {
    window.addEventListener("pointermove", onPointer, { passive: true });
    document.addEventListener("pointerleave", onLeave);
  }

  const o = new Float32Array(8), gA = new Float32Array(8), gB = new Float32Array(8);
  const cx = new Float32Array(NU * 3), sx = new Float32Array(NU * 3), wd = new Float32Array(NU), thk = new Float32Array(NU);
  const orbPos = [0, 1, 2].map(() => new THREE.Vector3(0, 0, 20)), hist = new Float32Array(3 * TR * 3), sample = new THREE.Vector3(), tmp = new THREE.Vector3();
  const trailC = [[0.871, 0.361, 0.205], [0.85, 0.9, 1], [0.584, 0.328, 0.807]];
  let first = true;

  function update(t: number, dt: number) {
    uT.value = t;
    const mob = small();
    // ease framing toward the target state; deterministic frames (dt = 0) settle at once
    const ef = dt > 0 ? 1 - Math.exp(-dt * 2.2) : 1;
    for (const key of FRAMING_KEYS) fr[key] = lerp(fr[key], FRAMING[target][key], ef);
    if (dt > 0) {
      prog = Math.min(1, prog + dt / TRANSITION_S);
      drainS += (drainT - drainS) * (1 - Math.exp(-dt * 3));
      orbS += (orbT - orbS) * (1 - Math.exp(-dt * 2));
      velS *= Math.exp(-dt * 1.6);
      if (enter < 1) {
        enterClock += dt;
        const k = clamp(enterClock / 2.6);
        enter = k * k * (3 - 2 * k);
      }
      if (S.touch) S.ptr = Math.max(0, 1 - (clock - S.touch) / 1.4);
      const e4 = 1 - Math.exp(-dt * 4);
      smx += (S.mx - smx) * e4;
      smy += (S.my - smy) * e4;
    }
    const objW = fr.objW, sway = fr.sway, py = fr.py;
    const s = fr.s * (mob ? clamp(vw / 5.1, 0.4, 0.78) : Math.min(1, vw / 8.2));
    const look = deterministic ? 0 : enter, ptr = S.ptr * look;
    const ry = sway * 0.55 * Math.sin(t * 0.17) + smx * 0.12 * objW, rx = sway * 0.2 * Math.sin(t * 0.13 + 1) + smy * 0.08 * objW;
    const cyy = Math.cos(ry), syy = Math.sin(ry), cxx = Math.cos(rx), sxx = Math.sin(rx);
    const scaleAll = lerp(1, s, objW);
    const rot = (a: Float32Array, j: number) => {
      const x = a[j], y = a[j + 1], z = a[j + 2], x1 = x * cyy + z * syy, z1 = -x * syy + z * cyy;
      a[j] = x1;
      a[j + 1] = y * cxx - z1 * sxx;
      a[j + 2] = y * sxx + z1 * cxx;
    };
    const ptrX = smx * vw * 0.5, ptrY = -smy * vh * 0.5;
    const follow = target === "soar" ? prog : 0; // the cursor lean belongs to the opening (soar) form
    const energy = clamp(1 - drainS * 1.55, 0.07, 1); // understanding drains the colour, like the reference's stall
    const formFn = F[target];

    for (let k = 0; k < NK; k++) {
      const q = k / (NK - 1);
      const pk = hasSrc ? clamp((prog - q * 0.12) / 0.88) : 1;
      for (let i = 0; i < NU; i++) {
        const u = i / (NU - 1);
        const f = hasSrc ? ss(0, 1, clamp(pk * 1.5 - u * 0.5)) : 1;
        const base = (k * NU + i) * OUT;
        let endsA = 0;
        const endsB = target === "ring" ? 1 : 0;
        if (f < 1) {
          for (let j = 0; j < 8; j++) gA[j] = src[base + j];
          endsA = src[base + 8];
        }
        if (f > 0) formFn(u, k, gB, t);
        for (let j = 0; j < 8; j++) o[j] = f <= 0 ? gA[j] : f >= 1 ? gB[j] : lerp(gA[j], gB[j], f);
        const endsFull = lerp(endsA, endsB, f);
        for (let j = 0; j < 8; j++) cur[base + j] = o[j];
        cur[base + 8] = endsFull;
        // a state change sends a ripple down the ribbon
        const rp = velS * 0.17 * Math.sin(u * 15 - t * 5 + k * 0.5);
        o[1] += rp * (1 - objW * 0.55);
        o[2] += rp * 0.8;
        // at the opening, the ribbon leans gently towards the cursor
        if (follow > 0 && ptr > 0) {
          const dx = o[0] - ptrX, w = Math.exp((-dx * dx) / 2.4) * 0.32 * follow * ptr;
          o[1] += (ptrY - o[1]) * w;
          o[2] += w * 0.9;
        }
        const j = i * 3;
        cx[j] = o[0];
        cx[j + 1] = o[1];
        cx[j + 2] = o[2];
        sx[j] = o[3];
        sx[j + 1] = o[4];
        sx[j + 2] = o[5];
        rot(cx, j);
        rot(sx, j);
        cx[j] = cx[j] * scaleAll;
        cx[j + 1] = cx[j + 1] * scaleAll + py * objW;
        cx[j + 2] *= scaleAll;
        if (enter < 1) cx[j + 1] -= (1 - ss(0, 0.8, enter * 1.3 - u * 0.3)) * 1.2; // the sweep-in rises from below
        if (ptr > 0 && follow < 1) {
          const dx = cx[j] - ptrX, dy = cx[j + 1] - ptrY, e = Math.exp(-(dx * dx + dy * dy) / 0.9) * 0.2 * ptr * (1 - follow);
          cx[j] += dx * e;
          cx[j + 1] += dy * e;
          cx[j + 2] += e * 1.6;
        }
        const ends = lerp(Math.pow(Math.max(0, Math.sin(Math.PI * u)), 0.35), 1, endsFull), rv = ss(0, 0.12, enter * 1.12 - u);
        wd[i] = o[6] * scaleAll * ends * rv;
        thk[i] = o[7] * Math.min(1, rv * ends + 0.05) * (rv > 0 ? 1 : 0);
      }
      let p0 = 0, p1 = 1, p2 = 0;
      for (let i = 0; i < NU; i++) {
        const j = i * 3, a = Math.max(0, i - 1) * 3, b = Math.min(NU - 1, i + 1) * 3;
        let tx = cx[b] - cx[a], ty = cx[b + 1] - cx[a + 1], tz = cx[b + 2] - cx[a + 2], l = Math.hypot(tx, ty, tz) || 1e-5;
        tx /= l;
        ty /= l;
        tz /= l;
        let x = sx[j] + p0 * 0.35, y = sx[j + 1] + p1 * 0.35, z = sx[j + 2] + p2 * 0.35;
        const d = x * tx + y * ty + z * tz;
        x -= d * tx;
        y -= d * ty;
        z -= d * tz;
        l = Math.hypot(x, y, z);
        if (l < 1e-3) {
          x = p0;
          y = p1;
          z = p2;
          l = Math.hypot(x, y, z) || 1;
        }
        x /= l;
        y /= l;
        z /= l;
        p0 = x;
        p1 = y;
        p2 = z;
        const r0 = (k * 3 * NU + i) * 4, r1 = r0 + NU * 4, r2 = r1 + NU * 4;
        data[r0] = cx[j];
        data[r0 + 1] = cx[j + 1];
        data[r0 + 2] = cx[j + 2];
        data[r0 + 3] = wd[i] + 0.0002;
        data[r1] = x;
        data[r1 + 1] = y;
        data[r1 + 2] = z;
        data[r1 + 3] = thk[i];
        data[r2] = ty * z - tz * y;
        data[r2 + 1] = tz * x - tx * z;
        data[r2 + 2] = tx * y - ty * x;
        // stalled work flickers; delivered work holds steady
        const fl = deterministic ? 0 : clamp(drainS / 0.6) * 0.1 * Math.max(0, Math.sin((i / (NU - 1)) * 31 + t * 1.7 + k * 2) * Math.sin(t * 0.9 + k));
        data[r2 + 3] = energy + fl;
      }
    }
    tex.needsUpdate = true;

    /* three points of light (HITL pending): enter from the sides, then ride their strands */
    for (let n = 0; n < 3; n++) {
      const inn = ss(n * 0.12, 0.64 + n * 0.12, orbS);
      const side = n === 1 ? 1 : -1, an = t * (0.35 + 0.08 * n) + n * 2.1;
      tmp.set(Math.cos(an) * 0.62, Math.sin(an * 1.3) * 0.5, Math.sin(an) * 0.62).multiplyScalar(s);
      tmp.y += py * objW;
      const sw = Math.sin(inn * Math.PI);
      orbPos[n].set(lerp(side * vw * 0.62, tmp.x, inn), lerp(1.7 - n * 0.5, tmp.y, inn) + sw * 0.7, lerp(2.5, tmp.z, inn) + sw * 0.6);
      if (inn > 0) {
        const k = n * PER + Math.floor(PER / 2), u = (t * 0.03 + n * 0.33) % 1, fi = u * (NU - 1), i = Math.floor(fi), f = fi - i;
        const r = (k * 3 * NU + i) * 4, r_ = (k * 3 * NU + Math.min(NU - 1, i + 1)) * 4;
        sample.set(lerp(data[r], data[r_], f), lerp(data[r + 1], data[r_ + 1], f), lerp(data[r + 2], data[r_ + 2], f) + 0.05);
        orbPos[n].lerp(sample, inn);
      }
      const I = inn;
      orbP[n].value.copy(orbPos[n]);
      orbI[n].value = I;
      for (let j = TR - 1; j >= 0; j--) {
        const a = (n * TR + j) * 3, e = first || !j || dt <= 0 ? 1 : 1 - Math.exp(-dt * 38);
        for (let d = 0; d < 3; d++) {
          const tg = j ? hist[a - 3 + d] : orbPos[n].getComponent(d);
          hist[a + d] += (tg - hist[a + d]) * e;
          tp.array[a + d] = hist[a + d];
        }
        const fj = 1 - j / TR, b = (n * TR + j) * 4, c = trailC[n], m = (j ? 0.16 * fj * fj : 1.1) * I;
        tq.array[b] = c[0] * m;
        tq.array[b + 1] = c[1] * m;
        tq.array[b + 2] = c[2] * m;
        tq.array[b + 3] = I > 0.001 ? (j ? 0.12 + 0.22 * fj : 0.85) * (mob ? 0.75 : 1) : 0;
      }
    }
    first = false;
    tp.needsUpdate = true;
    tq.needsUpdate = true;
    uForm.value.set(0, lerp(vw, 4.6 * s, objW), lerp(0.16, 0.34, objW));
    uDense.value = lerp(0.62, 0.34, objW);
    uGlow.value = fr.glow;
    uBeam.value = fr.beam;
    uDeep.value = fr.deep;
    uDrift.value = 0;
    if (bloomN) bloomN.strength.value = 0.34 + 0.2 * clamp(fr.glow);

    // camera: orbit the subject; a view offset keeps the subject where a straight-on lens would place it
    const cyo = py * objW, dist = fr.dist, az = fr.az * (mob ? 0.6 : 1) + smx * 0.06 * look, el = fr.el - smy * 0.04 * look;
    cam.position.set(dist * Math.sin(az) * Math.cos(el), cyo + dist * Math.sin(el), dist * Math.cos(az) * Math.cos(el));
    cam.lookAt(0, cyo, 0);
    const bannerX = opts.banner ? -Wpx * 0.16 : 0, bannerY = opts.banner ? Hpx * 0.22 : 0; // banner: subject right and up into the strip
    cam.setViewOffset(Wpx, Hpx, bannerX, (cyo / (vh / 2)) * (Hpx / 2) + bannerY, Wpx, Hpx);
    uPan.value = az;
  }

  const draw = () => (pipeline ? pipeline.render() : renderer.render(scene, cam));

  /* ---------- governor: step quality down if frames run long ---------- */
  let tier = 0, govAcc = 0, govN = -40;
  function govern(ms: number) {
    if (ms > 250 || ++govN <= 0) return; // ignore warm-up and the recompile after each change
    govAcc += ms;
    if (govN < 45) return;
    const avg = govAcc / govN, budget = 1000 / fps;
    govAcc = 0;
    govN = 0;
    if (avg > budget * 1.3 && tier < 3) {
      tier++;
      govN = -40;
      if (tier === 1 && pipeline) {
        pipeline = null; // bloom first: dearest on integrated GPUs
        return;
      }
      dprScale = tier === 2 ? 0.8 : 0.65;
      size();
    }
  }

  /* ---------- loop: fps cap, pause when hidden ---------- */
  let running = false, last = 0, acc = 0;
  function loop(now: number) {
    if (!last) last = now;
    const dt = (now - last) / 1000;
    last = now;
    acc += dt;
    if (acc < (1 / fps) * 0.98) return;
    const frameDt = Math.min(acc, 0.05);
    const interval = acc;
    acc = 0;
    clock += frameDt;
    update(clock, frameDt);
    draw();
    govern(interval * 1000); // real interval between drawn frames: catches GPU-bound slowdowns too
  }
  function start() {
    if (running || deterministic) return;
    running = true;
    last = 0;
    renderer.setAnimationLoop(loop);
  }
  function stop() {
    running = false;
    renderer.setAnimationLoop(null);
  }
  const onVis = () => (document.hidden ? stop() : start());
  document.addEventListener("visibilitychange", onVis);
  const ro = new ResizeObserver(() => {
    size();
    if (deterministic) draw();
  });
  ro.observe(canvas);

  async function renderFrame(frame: number) {
    // Deterministic: settle every blend, then draw at t = frame / 30.
    prog = 1;
    hasSrc = false;
    drainS = drainT;
    orbS = orbT;
    velS = 0;
    enter = 1;
    S.ptr = 0;
    smx = smy = 0;
    first = true;
    update(frame / 30, 0);
    await renderer.compileAsync(scene, cam); // WebGPU compiles pipelines asynchronously; the first draw would be empty
    for (let k = 0; k < 3; k++) {
      draw();
      await new Promise((r) => requestAnimationFrame(() => r(null)));
    }
  }

  size();
  if (deterministic) await renderFrame(opts.frame!);
  else {
    update(0, 1 / 60);
    start();
  }

  return {
    backend: backendName,
    setForm(f) {
      if (f === target) return;
      src.set(cur); // blend from exactly what is on screen, even mid-transition
      hasSrc = true;
      target = f;
      prog = 0;
      velS = 0.8;
    },
    setOrbs(on) {
      orbT = on ? 1 : 0;
    },
    setDrain(v) {
      drainT = v;
    },
    setFps(v) {
      fps = v;
    },
    setIntensity(v) {
      uInt.value = v;
    },
    renderFrame,
    snapshot() {
      try {
        return canvas.toDataURL("image/webp", 0.85);
      } catch {
        return null;
      }
    },
    dispose() {
      stop();
      ro.disconnect();
      document.removeEventListener("visibilitychange", onVis);
      window.removeEventListener("pointermove", onPointer);
      document.removeEventListener("pointerleave", onLeave);
      [geo, mat, orbM, dustM, tex].forEach((x) => x.dispose());
      [bloomN, scenePass, pipeline].forEach((x) => x?.dispose?.());
      renderer.dispose();
    },
  };
}
