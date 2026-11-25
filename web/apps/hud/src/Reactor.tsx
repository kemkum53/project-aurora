// The reactor in the middle of LIVE (rings, ticks, the voice's bars, the logo breathing with the voice), the hex
// grid behind the page, and the page's colour (--c), which follows the state: idle, listening, thinking, speaking.
import { useEffect, useRef } from "react";

import { live } from "./store";

const COLORS: Record<string, number[]> = { idle: [181, 124, 255], listening: [143, 180, 255], thinking: [255, 184, 107], speaking: [204, 160, 255] };

export function HexGrid() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const bg = ref.current!, bx = bg.getContext("2d")!;
    const draw = () => {
      bg.width = innerWidth; bg.height = innerHeight;
      bx.strokeStyle = "rgba(181,124,255,0.035)"; bx.lineWidth = 1;
      const s = 26, h = s * Math.sqrt(3) / 2;
      for (let y = 0, row = 0; y < bg.height + s; y += h, row++) for (let x = (row % 2) * s * 0.75; x < bg.width + s; x += s * 1.5) {
        bx.beginPath(); for (let i = 0; i < 6; i++) { const a = Math.PI / 3 * i; bx.lineTo(x + s / 2 * Math.cos(a), y + s / 2 * Math.sin(a)); }
        bx.closePath(); bx.stroke();
      }
    };
    draw();
    addEventListener("resize", draw);
    return () => removeEventListener("resize", draw);
  }, []);
  return <canvas ref={ref} className="bgc" />;
}

export function Reactor() {
  const box = useRef<HTMLDivElement>(null);
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const cv = ref.current!, cx = cv.getContext("2d")!;
    let W = 0, H = 0, BLEED = 0;
    const size = () => {
      const r = cv.getBoundingClientRect(), dpr = Math.min(2, devicePixelRatio || 1);
      BLEED = parseFloat(getComputedStyle(box.current!).getPropertyValue("--bleed")) || 0;
      W = r.width; H = r.height; cv.width = W * dpr; cv.height = H * dpr; cx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    size();
    const ro = new ResizeObserver(size); ro.observe(box.current!);
    addEventListener("resize", size);
    // the scale (--z) changes the boxes: sized again a moment after (applyScale)
    const rescale = () => setTimeout(size, 50);
    addEventListener("aurora-scale", rescale);

    // the logo in the reactor's middle (the phone app's Reactor), breathing with the voice
    const LOGO = new Image(); LOGO.src = "/static/logo.png";
    const col = [...COLORS.idle];
    let level = 0, rot = 0, last = performance.now();
    const rgba = (a: number) => `rgba(${col[0] | 0},${col[1] | 0},${col[2] | 0},${a})`;
    const arc = (r: number, a0: number, a1: number, w: number, alpha: number) => {
      cx.beginPath(); cx.arc(0, 0, r, a0, a1); cx.lineWidth = w; cx.strokeStyle = rgba(alpha); cx.stroke();
    };
    const noise = (i: number, t: number) => Math.sin(i * 12.9898 + t * 3.1) * 0.5 + Math.sin(i * 4.1 + t * 5.7) * 0.3 + Math.sin(i * 1.7 - t * 2.3) * 0.2;
    const particles = Array.from({ length: 70 }, () => ({ a: Math.random() * 6.283, r: 1.8 + Math.random() * 1.4, s: 0.02 + Math.random() * 0.08, z: Math.random() }));
    const speechLevel = () => {
      const sp = live.S && live.S.speech;
      if (!sp || live.focus.phase !== "speaking") return null;
      const i = Math.floor(((Date.now() + live.skew) / 1000 - sp.at - 0.35) / sp.step);
      return i < 0 ? 0.15 : i >= sp.env.length ? 0.05 : sp.env[i];
    };
    // The page lagged on the 4K screen (2026-11-13): 33 ms per frame at 60 fps. Now 30 fps while
    // something happens and 15 fps when idle, the colour variable is only written when it changes (it
    // restyled the whole page every frame), and ticks and bars are drawn as one path each, without the
    // glow that blurred every one of them.
    let lastDraw = 0, lastCol = "", raf = 0;
    const glow = { c: document.createElement("canvas"), key: "" };
    const frame = (now: number) => {
      raf = requestAnimationFrame(frame);
      const ph = live.focus.phase;
      if (now - lastDraw < (ph === "idle" ? 66 : 33)) return;
      const dt = Math.min(0.1, (now - last) / 1000); last = now; lastDraw = now;
      const t = now / 1000, want = COLORS[ph] || COLORS.idle;
      for (let i = 0; i < 3; i++) col[i] += (want[i] - col[i]) * Math.min(1, dt * 4);
      const c = `${col[0] | 0}, ${col[1] | 0}, ${col[2] | 0}`;
      if (c !== lastCol) { lastCol = c; document.documentElement.style.setProperty("--c", c); }
      if (live.view !== "live" || !W || document.hidden) return;
      const sl = speechLevel();
      const target = sl != null ? 0.18 + sl * 0.95 : ph === "listening" ? 0.42 + 0.18 * Math.abs(Math.sin(t * 6.3) * Math.sin(t * 2.1))
        : ph === "thinking" ? 0.3 + 0.12 * Math.sin(t * 9) : 0.08 + 0.05 * Math.sin(t * 1.4);
      level += (target - level) * Math.min(1, dt * (sl != null ? 22 : 6));
      rot += dt * (ph === "thinking" ? 2.6 : ph === "listening" ? 1.1 : ph === "speaking" ? 0.8 : 0.25);

      cx.clearRect(0, 0, W, H);
      const R = Math.max(40, Math.min(W / 2 / 1.68, (H - 2 * BLEED) / 2 / 1.56)), X = W / 2, Y = H / 2;   // sized by the box, not the bleed
      // The glow behind the reactor cost 8.8 ms a frame at 4K: drawn once at a quarter size per colour
      // and canvas size, then scaled up with the level as opacity.
      const gkey = `${W}x${H}:${lastCol}`;
      if (glow.key !== gkey) {
        glow.key = gkey; glow.c.width = Math.ceil(W / 4); glow.c.height = Math.ceil(H / 4);
        const gx = glow.c.getContext("2d")!, q = R / 4, g = gx.createRadialGradient(X / 4, Y / 4, q * 0.2, X / 4, Y / 4, q * 2.6);
        g.addColorStop(0, rgba(0.38)); g.addColorStop(0.45, rgba(0.05 * 0.38 / 0.22)); g.addColorStop(1, "rgba(0,0,0,0)");
        gx.fillStyle = g; gx.fillRect(0, 0, glow.c.width, glow.c.height);
      }
      cx.globalAlpha = Math.min(1, (0.16 + level * 0.22) / 0.38); cx.drawImage(glow.c, 0, 0, W, H); cx.globalAlpha = 1;
      cx.save(); cx.translate(X, Y); cx.shadowColor = rgba(0.9); cx.shadowBlur = 0;
      for (const p of particles) {
        p.r += p.s * dt * (1 + level * 4); p.a += dt * 0.05 * (p.z - 0.5);
        if (p.r > 3.0) { p.r = 1.6; p.a = Math.random() * 6.283; }
        cx.fillStyle = rgba(Math.max(0, 0.55 - (p.r - 1.6) / 3) * (0.4 + p.z * 0.6)); cx.fillRect(Math.cos(p.a) * p.r * R, Math.sin(p.a) * p.r * R, 1.6, 1.6);
      }
      cx.save(); cx.rotate(rot * 0.15);
      for (const long of [false, true]) {
        cx.beginPath();
        for (let i = 0; i < 180; i++) {
          if ((i % 15 === 0) !== long) continue;
          const a = i / 180 * 6.283, r0 = R * 1.62, r1 = r0 + (long ? 14 : i % 5 === 0 ? 8 : 4);
          cx.moveTo(Math.cos(a) * r0, Math.sin(a) * r0); cx.lineTo(Math.cos(a) * r1, Math.sin(a) * r1);
        }
        cx.lineWidth = long ? 1.6 : 1; cx.strokeStyle = rgba(long ? 0.75 : 0.28); cx.stroke();
      }
      cx.restore();
      cx.save(); cx.rotate(-rot * 0.6);
      for (let i = 0; i < 8; i++) { const a = i / 8 * 6.283; arc(R * 1.45, a + 0.06, a + Math.PI / 4 - 0.06, i % 2 ? 2 : 5, i % 2 ? 0.35 : 0.85); }
      cx.restore();
      if (ph === "thinking") {
        cx.save(); cx.rotate(rot * 2.2); arc(R * 1.3, 0, Math.PI * 0.55, 3, 0.95);
        for (let i = 0; i < 3; i++) { const a = i * 2.094; cx.fillStyle = rgba(1); cx.beginPath(); cx.arc(Math.cos(a) * R * 1.3, Math.sin(a) * R * 1.3, 4, 0, 7); cx.fill(); }
        cx.restore();
      }
      cx.beginPath();
      for (let i = 0; i < 120; i++) {
        const a = i / 120 * 6.283 - Math.PI / 2;
        const k = ph === "speaking" ? 0.55 + 0.45 * Math.abs(noise(i, t * 1.8)) : 0.5 + 0.5 * Math.abs(noise(i, t));
        const len = 4 + R * 0.34 * level * k * (ph === "idle" ? 0.5 : 1), r0 = R * 1.08;
        cx.moveTo(Math.cos(a) * r0, Math.sin(a) * r0); cx.lineTo(Math.cos(a) * (r0 + len), Math.sin(a) * (r0 + len));
      }
      cx.lineWidth = 2.2; cx.strokeStyle = rgba(0.35 + level * 0.6); cx.stroke();
      arc(R, 0, 6.283, 1.4, 0.7);
      cx.save(); cx.rotate(rot * 0.9); cx.setLineDash([3, 7]); arc(R * 0.86, 0, 6.283, 2, 0.6); cx.setLineDash([]); cx.restore();
      cx.save(); cx.rotate(-rot * 1.3); for (let i = 0; i < 3; i++) { const a = i * 2.094; arc(R * 0.7, a, a + Math.PI / 2.4, 6, 0.85); } cx.restore();
      cx.save(); cx.rotate(rot * 0.4); for (let i = 0; i < 12; i++) { const a = i / 12 * 6.283; arc(R * 0.56, a + 0.08, a + Math.PI / 6 - 0.08, 2, 0.5); } cx.restore();
      const cr = R * (0.5 + level * 0.14), cg = cx.createRadialGradient(0, 0, 0, 0, 0, cr);
      cg.addColorStop(0, rgba(0.45)); cg.addColorStop(0.6, rgba(0.12)); cg.addColorStop(1, rgba(0));
      cx.fillStyle = cg; cx.beginPath(); cx.arc(0, 0, cr, 0, 6.283); cx.fill();
      if (LOGO.complete && LOGO.naturalWidth) {
        const s = R * 1.0 * (1 + level * 0.08);
        cx.drawImage(LOGO, -s / 2, -s / 2, s, s);
      }
      cx.restore();
    };
    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf); ro.disconnect();
      removeEventListener("resize", size); removeEventListener("aurora-scale", rescale);
    };
  }, []);
  return <div className="reactor" ref={box}><canvas ref={ref} /></div>;
}
