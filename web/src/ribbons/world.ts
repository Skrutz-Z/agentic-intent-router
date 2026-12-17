/**
 * Ribbon world: glass ribbons over deep water, with light shafts and drifting particles.
 *
 * An original implementation of the Momentuum blue "ribbon" look (the reference scene file was not
 * available). Framework-agnostic: the React app and the Streamlit hero bundle both use it.
 *
 * Forms are app states, blended smoothly:
 *   soar   – idle/welcome; ribbons rise and lean toward the cursor
 *   calm   – typing / settled
 *   tangle – understanding a message (colours slightly drained)
 *   ring   – intent understood / streaming (untangles into rings, then settles to calm)
 *   braid  – multi-intent message
 *   orbs   – a separate flag: three orbs appear while a human approval is pending
 *
 * Performance (target: integrated laptop GPU): WebGPU with WebGL2 fallback, a pixel budget, a
 * quality governor driven by measured frame time, bloom at reduced resolution, no depth of field,
 * an fps cap, and a pause when the tab is hidden. Deterministic still frames via `frame`.
 */
import * as THREE from "three/webgpu";
import { pass } from "three/tsl";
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

// ---------------------------------------------------------------- deterministic helpers
function mulberry32(seed: number) {
  return () => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const RIBBONS = 5;
const SEGMENTS_HIGH = 220;
const SEGMENTS_LOW = 120;

// Ribbon colour stops (orange → purple → blues), from the design tokens.
const STOPS = [
  new THREE.Color("#ed7134"),
  new THREE.Color("#a76ad0"),
  new THREE.Color("#3b91ce"),
  new THREE.Color("#72d7f6"),
  new THREE.Color("#c99be8"),
];
const GREY = new THREE.Color("#7f8fa3");

/** Position of ribbon i at parameter s∈[0,1], time t, in a given form. */
function formPoint(form: Form, i: number, s: number, t: number, lean: THREE.Vector2, out: THREE.Vector3) {
  const k = i / (RIBBONS - 1) - 0.5; // -0.5..0.5
  const x = (s - 0.5) * 16;
  switch (form) {
    case "calm": {
      out.set(x, k * 2.2 + Math.sin(s * 5 + t * 0.35 + i) * 0.35, Math.cos(s * 3 + t * 0.25 + i * 0.7) * 0.6 - 1);
      return;
    }
    case "soar": {
      const rise = Math.pow(s, 1.6) * 3.2;
      out.set(
        x + lean.x * s * 2.2,
        k * 1.5 - 2.9 + rise + Math.sin(s * 4 + t * 0.5 + i * 1.3) * 0.45 + lean.y * s * 1.6,
        Math.sin(s * 2.5 + t * 0.3 + i) * 0.9 - 0.5,
      );
      return;
    }
    case "tangle": {
      const a = s * Math.PI * 2;
      out.set(
        x * 0.55 + Math.sin(a * 3 + i * 2.1 + t * 0.9) * 1.6,
        Math.sin(a * 2 + i * 1.7 + t * 0.7) * 1.8 + Math.cos(a * 5 + i + t * 1.1) * 0.5,
        Math.cos(a * 3 + i * 2.6 + t * 0.8) * 1.6,
      );
      return;
    }
    case "ring": {
      const a = s * Math.PI * 2 + t * 0.25 * (i % 2 ? 1 : -1);
      const r = 2.1 + k * 1.6;
      const tilt = 0.5 + k * 0.6;
      out.set(Math.cos(a) * r * 1.35, Math.sin(a) * r * Math.cos(tilt) * 0.8, Math.sin(a) * r * Math.sin(tilt) - 0.5);
      return;
    }
    case "braid": {
      const strand = i % 3;
      const a = s * Math.PI * 7 + (strand * Math.PI * 2) / 3 + t * 0.9;
      const amp = 0.9 + (i >= 3 ? 0.55 : 0);
      out.set(x * 0.9, Math.sin(a) * amp, Math.cos(a) * amp * 0.7 - 0.6);
      return;
    }
  }
}

function gradientTexture(stops: [number, string][], w = 4, h = 256): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const g = c.getContext("2d")!;
  const lg = g.createLinearGradient(0, 0, 0, h);
  stops.forEach(([o, col]) => lg.addColorStop(o, col));
  g.fillStyle = lg;
  g.fillRect(0, 0, w, h);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

// ---------------------------------------------------------------- the world
export async function createWorld(canvas: HTMLCanvasElement, opts: WorldOptions = {}): Promise<World> {
  const rand = mulberry32(20261216);
  let fps = opts.fps ?? 60;
  let intensity = opts.intensity ?? 1;
  const pixelBudget = opts.pixelBudget ?? 1_600_000;
  const deterministic = opts.frame != null;

  const renderer = new THREE.WebGPURenderer({ canvas, antialias: false, alpha: false, forceWebGL: !!opts.forceWebGL, powerPreference: "low-power" });
  await renderer.init();
  const backendName = (renderer.backend as { isWebGPUBackend?: boolean }).isWebGPUBackend ? "webgpu" : "webgl2";
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;

  const scene = new THREE.Scene();
  scene.background = gradientTexture([
    [0, "#0d3157"],
    [0.45, "#082340"],
    [1, "#030b16"],
  ]);
  scene.fog = new THREE.Fog(0x071629, 9, 26);

  const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 60);
  camera.position.set(0, 0.4, 11);


  // Light shafts: a few soft additive planes from above, swaying slowly.
  const shaftTex = gradientTexture([
    [0, "rgba(114,215,246,0.55)"],
    [0.6, "rgba(114,215,246,0.08)"],
    [1, "rgba(114,215,246,0)"],
  ]);
  const shafts: THREE.Mesh[] = [];
  for (let i = 0; i < 4; i++) {
    const m = new THREE.Mesh(
      new THREE.PlaneGeometry(1.6 + rand() * 1.4, 18),
      new THREE.MeshBasicMaterial({ map: shaftTex, transparent: true, opacity: 0.18, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide }),
    );
    m.position.set(-6 + i * 4 + rand() * 1.5, 3, -6 - rand() * 3);
    m.rotation.z = -0.25 + rand() * 0.2;
    m.userData.phase = rand() * 10;
    scene.add(m);
    shafts.push(m);
  }

  // Particles: tiny instanced quads drifting upward (point size isn't portable to WebGPU).
  const PARTICLES = 260;
  const particleMat = new THREE.MeshBasicMaterial({ color: 0xbfe9fb, transparent: true, opacity: 0.55, depthWrite: false, blending: THREE.AdditiveBlending });
  const particles = new THREE.InstancedMesh(new THREE.PlaneGeometry(0.035, 0.035), particleMat, PARTICLES);
  const pData = Array.from({ length: PARTICLES }, () => ({ x: (rand() - 0.5) * 22, y: (rand() - 0.5) * 12, z: -8 + rand() * 10, v: 0.08 + rand() * 0.22, ph: rand() * 6.28 }));
  scene.add(particles);
  const dummy = new THREE.Object3D();

  // Ribbons: dynamic triangle strips, glass-like (physical material, partial transparency, vertex colours).
  let segments = SEGMENTS_HIGH;
  const ribbons: { mesh: THREE.Mesh; geo: THREE.BufferGeometry; width: number; twist: number }[] = [];
  const buildRibbon = (i: number) => {
    const geo = new THREE.BufferGeometry();
    const n = segments + 1;
    geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(n * 2 * 3), 3).setUsage(THREE.DynamicDrawUsage));
    geo.setAttribute("color", new THREE.BufferAttribute(new Float32Array(n * 2 * 3), 3).setUsage(THREE.DynamicDrawUsage));
    geo.setAttribute("normal", new THREE.BufferAttribute(new Float32Array(n * 2 * 3), 3).setUsage(THREE.DynamicDrawUsage));
    const idx: number[] = [];
    for (let j = 0; j < segments; j++) {
      const a = j * 2;
      idx.push(a, a + 1, a + 2, a + 1, a + 3, a + 2);
    }
    geo.setIndex(idx);
    // Unlit "glass": the sheen is baked into vertex colours (edge + twist), so it looks identical on
    // WebGPU and WebGL2 and costs no lighting work on integrated GPUs.
    const mat = new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.8, side: THREE.DoubleSide, depthWrite: false });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.frustumCulled = false;
    scene.add(mesh);
    return { mesh, geo, width: 0.2 + (i % 3) * 0.08, twist: 0.6 + i * 0.35 };
  };
  for (let i = 0; i < RIBBONS; i++) ribbons.push(buildRibbon(i));

  // Orbs (HITL pending).
  const orbs: THREE.Mesh[] = [];
  const orbColors = [0xed7134, 0xa76ad0, 0x72d7f6];
  for (let i = 0; i < 3; i++) {
    const m = new THREE.Mesh(new THREE.SphereGeometry(0.32, 32, 16), new THREE.MeshBasicMaterial({ color: new THREE.Color(orbColors[i]).multiplyScalar(1.6) }));
    m.scale.setScalar(0.0001);
    scene.add(m);
    orbs.push(m);
  }

  // Bloom at reduced resolution (no depth of field).
  let pipeline: THREE.RenderPipeline | null = null;
  let bloomOn = opts.bloom ?? true;
  const setupPipeline = () => {
    if (!bloomOn) {
      pipeline = null;
      return;
    }
    const scenePass = pass(scene, camera);
    const color = scenePass.getTextureNode("output");
    const b = bloom(color, 0.38, 0.3, 0.72);
    b.setResolutionScale(0.4);
    pipeline = new THREE.RenderPipeline(renderer);
    pipeline.outputNode = color.add(b);
  };
  setupPipeline();

  // ---------------------------------------------------------------- state
  const weights: Record<Form, number> = { soar: 1, calm: 0, tangle: 0, ring: 0, braid: 0 };
  let target: Form = "soar";
  let orbTarget = 0;
  let orbLevel = 0;
  let drainTarget = 0;
  let drain = 0;
  const lean = new THREE.Vector2();
  const leanTarget = new THREE.Vector2();
  const p = new THREE.Vector3();
  const q = new THREE.Vector3();
  const tangent = new THREE.Vector3();
  const side = new THREE.Vector3();
  const normal = new THREE.Vector3();
  const up = new THREE.Vector3(0, 0, 1);
  const col = new THREE.Color();

  const onPointer = (e: PointerEvent) => {
    leanTarget.set((e.clientX / window.innerWidth - 0.5) * 2, -(e.clientY / window.innerHeight - 0.5) * 2);
  };
  if (!deterministic) window.addEventListener("pointermove", onPointer, { passive: true });

  function blended(i: number, s: number, t: number, out: THREE.Vector3) {
    out.set(0, 0, 0);
    for (const f of FORMS) {
      const w = weights[f];
      if (w < 0.001) continue;
      formPoint(f, i, s, t, lean, q);
      out.addScaledVector(q, w);
    }
  }

  function update(t: number, dt: number) {
    // Blend weights toward the target form (critically damped feel).
    const rate = 1 - Math.exp(-dt * 1.8);
    let sum = 0;
    for (const f of FORMS) {
      weights[f] += ((f === target ? 1 : 0) - weights[f]) * rate;
      sum += weights[f];
    }
    for (const f of FORMS) weights[f] /= sum;
    lean.lerp(leanTarget, 1 - Math.exp(-dt * 2.5));
    orbLevel += (orbTarget - orbLevel) * (1 - Math.exp(-dt * 3));
    drain += (drainTarget - drain) * (1 - Math.exp(-dt * 2));

    ribbons.forEach((r, i) => {
      const pos = r.geo.getAttribute("position") as THREE.BufferAttribute;
      const cols = r.geo.getAttribute("color") as THREE.BufferAttribute;
      const nrm = r.geo.getAttribute("normal") as THREE.BufferAttribute;
      const n = segments + 1;
      for (let j = 0; j < n; j++) {
        const s = j / segments;
        blended(i, s, t, p);
        blended(i, Math.min(1, s + 1 / segments), t, tangent);
        if (j === segments) {
          blended(i, s - 1 / segments, t, tangent);
          tangent.subVectors(p, tangent);
        } else tangent.sub(p);
        tangent.normalize();
        const twist = Math.sin(s * Math.PI * 2 * r.twist + t * 0.4 + i) * 0.9;
        side.crossVectors(tangent, up).normalize();
        side.applyAxisAngle(tangent, twist);
        const taper = Math.sin(Math.PI * s);
        const w = r.width * (0.35 + 0.65 * taper);
        pos.setXYZ(j * 2, p.x + side.x * w, p.y + side.y * w, p.z + side.z * w);
        pos.setXYZ(j * 2 + 1, p.x - side.x * w, p.y - side.y * w, p.z - side.z * w);
        normal.crossVectors(side, tangent).normalize();
        nrm.setXYZ(j * 2, normal.x, normal.y, normal.z);
        nrm.setXYZ(j * 2 + 1, normal.x, normal.y, normal.z);
        const c0 = STOPS[i % STOPS.length];
        const c1 = STOPS[(i + 1) % STOPS.length];
        col.copy(c0).lerp(c1, s).lerp(GREY, drain * 0.55);
        const sheen = 0.75 + 0.55 * Math.pow(Math.abs(Math.cos(twist)), 6); // light catching the twisted glass
        const glow = (0.5 + 0.5 * taper) * sheen;
        const hi = glow * 1.18;
        const lo = glow * 0.62;
        cols.setXYZ(j * 2, Math.min(1, col.r * hi + 0.06 * sheen), Math.min(1, col.g * hi + 0.06 * sheen), Math.min(1, col.b * hi + 0.08 * sheen));
        cols.setXYZ(j * 2 + 1, col.r * lo, col.g * lo, col.b * lo);
      }
      pos.needsUpdate = true;
      cols.needsUpdate = true;
      nrm.needsUpdate = true;
      (r.mesh.material as THREE.MeshBasicMaterial).opacity = 0.8 * intensity;
    });

    shafts.forEach((m, i) => {
      m.rotation.z = -0.2 + Math.sin(t * 0.12 + m.userData.phase) * 0.08;
      (m.material as THREE.MeshBasicMaterial).opacity = (0.12 + Math.sin(t * 0.3 + i) * 0.04) * intensity;
    });

    pData.forEach((d, i) => {
      const y = ((d.y + t * d.v + 6) % 12) - 6;
      dummy.position.set(d.x + Math.sin(t * 0.3 + d.ph) * 0.3, y, d.z);
      dummy.quaternion.copy(camera.quaternion);
      dummy.updateMatrix();
      particles.setMatrixAt(i, dummy.matrix);
    });
    particles.instanceMatrix.needsUpdate = true;
    particleMat.opacity = 0.5 * intensity;

    orbs.forEach((o, i) => {
      const a = t * 0.6 + (i * Math.PI * 2) / 3;
      o.position.set(Math.cos(a) * 2.4, 1.1 + Math.sin(t * 1.2 + i) * 0.25, Math.sin(a) * 1.2 + 1);
      o.scale.setScalar(Math.max(0.0001, orbLevel * (0.9 + Math.sin(t * 2 + i) * 0.1)));
    });

    camera.position.x = lean.x * 0.35;
    camera.position.y = 0.4 + lean.y * 0.2;
    camera.lookAt(0, 0.2, 0);
  }

  // ---------------------------------------------------------------- sizing + governor
  let dprScale = 1;
  function resize() {
    const w = canvas.clientWidth || window.innerWidth;
    const h = canvas.clientHeight || window.innerHeight;
    const maxDpr = Math.sqrt(pixelBudget / Math.max(1, w * h));
    const dpr = Math.max(0.5, Math.min(window.devicePixelRatio || 1, maxDpr, 2)) * dprScale;
    renderer.setPixelRatio(dpr);
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    // Keep the composition framed on narrow (portrait) screens.
    camera.position.z = w / h < 1 ? 11 + (1 - w / h) * 9 : 11;
    camera.updateProjectionMatrix();
  }
  resize();
  const ro = new ResizeObserver(resize);
  ro.observe(canvas);

  const frameTimes: number[] = [];
  let governorCooldown = 0;
  function governor(ms: number) {
    frameTimes.push(ms);
    if (frameTimes.length < 45) return;
    const avg = frameTimes.reduce((a, b) => a + b, 0) / frameTimes.length;
    frameTimes.length = 0;
    if (governorCooldown-- > 0) return;
    const budget = 1000 / fps;
    if (avg > budget * 1.3) {
      // step down: bloom off → fewer segments → lower resolution
      if (bloomOn) {
        bloomOn = false;
        setupPipeline();
      } else if (segments > SEGMENTS_LOW) {
        segments = SEGMENTS_LOW;
        ribbons.forEach((r) => {
          scene.remove(r.mesh);
          r.geo.dispose();
        });
        ribbons.splice(0, ribbons.length, ...Array.from({ length: RIBBONS }, (_, i) => buildRibbon(i)));
      } else if (dprScale > 0.6) {
        dprScale -= 0.15;
        resize();
      }
      governorCooldown = 2;
    } else if (avg < budget * 1.08 && dprScale < 1) {
      dprScale = Math.min(1, dprScale + 0.1);
      resize();
      governorCooldown = 3;
    }
  }

  // ---------------------------------------------------------------- loop
  let running = false;
  let last = 0;
  let acc = 0;
  let clock = 0;
  const draw = () => (pipeline ? pipeline.render() : renderer.render(scene, camera));

  function loop(now: number) {
    if (!last) last = now;
    const dt = (now - last) / 1000;
    last = now;
    acc += dt;
    const step = 1 / fps;
    if (acc < step * 0.98) return;
    const frameDt = Math.min(acc, 0.1);
    acc = 0;
    clock += frameDt;
    update(clock, frameDt);
    draw();
    governor(frameDt * 1000); // real interval between drawn frames: catches GPU-bound slowdowns too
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

  async function renderFrame(frame: number) {
    // Deterministic: settle the blend fully, then draw at t = frame / 30.
    const t = frame / 30;
    for (const f of FORMS) weights[f] = f === target ? 1 : 0;
    orbLevel = orbTarget;
    drain = drainTarget;
    lean.set(0, 0);
    update(t, 0);
    await renderer.compileAsync(scene, camera); // WebGPU compiles pipelines asynchronously; the first draw would be empty
    for (let k = 0; k < 3; k++) {
      draw();
      await new Promise((r) => requestAnimationFrame(() => r(null)));
    }
  }

  if (deterministic) await renderFrame(opts.frame!);
  else start();

  return {
    backend: backendName,
    setForm(f) {
      target = f;
    },
    setOrbs(on) {
      orbTarget = on ? 1 : 0;
    },
    setDrain(v) {
      drainTarget = v;
    },
    setFps(v) {
      fps = v;
    },
    setIntensity(v) {
      intensity = v;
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
      scene.traverse((o) => {
        const m = o as THREE.Mesh;
        m.geometry?.dispose();
        const mat = m.material as THREE.Material | THREE.Material[] | undefined;
        (Array.isArray(mat) ? mat : mat ? [mat] : []).forEach((x) => x.dispose());
      });
      renderer.dispose();
    },
  };
}
