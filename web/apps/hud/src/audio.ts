// This page's own sound: the spoken reply to a typed or spoken request, the microphone, hush.
import { api, auth, MY_SAT } from "./api";
import { changed, live } from "./store";

/** Aurora speaks on some device now (the hub's phases). */
const speakingNow = () => Object.values(live.S?.phases || {}).some((p) => p.phase === "speaking");

type AC = typeof AudioContext;
let actx: AudioContext | null = null;
export let playing: AudioBufferSourceNode | null = null;

/** Made (and resumed) inside a tap: iOS plays the reply later only from an unlocked one. */
export function unlockAudio(): AudioContext {
  const C: AC = window.AudioContext || (window as unknown as { webkitAudioContext: AC }).webkitAudioContext;
  actx = actx || new C();
  void actx.resume();
  return actx;
}

export async function playWav(b64?: string): Promise<void> {
  if (!b64 || !actx) return;
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const buf = await actx.decodeAudioData(bytes.buffer);
  const src = actx.createBufferSource(); src.buffer = buf; src.connect(actx.destination); src.start();
  playing = src; changed();
  src.onended = () => { if (playing === src) { playing = null; changed(); } };
}

/** Stop speaking everywhere: this page's own reply, the PC and the camera (the hub drops what they still had to say). */
export async function hush(): Promise<void> {
  if (playing) { try { playing.stop(); } catch { /* already ended */ } playing = null; changed(); }
  try { await api("hush", { sat: MY_SAT }); } catch { /* offline */ }
}

// The phone's PWA talks to the assistant: record until a pause, send, play the spoken reply. Browsers give
// the microphone only on HTTPS (https://<hub>:8443/aurora with the home CA).
export const CAN_RECORD = !!(window.isSecureContext && navigator.mediaDevices && window.MediaRecorder);
export type MicState = "" | "rec" | "busy";
type Rec = { mr: MediaRecorder; stream: MediaStream; timer: number; cancel?: boolean };
let rec: Rec | null = null;

export function recording(): boolean { return !!rec; }

export async function startRec(set: (s: MicState) => void): Promise<void> {
  // Talking while Aurora speaks interrupts it (barge-in, adp-v1.md §6.3): its voice stops here and on every
  // device, then this page listens. It went on speaking into the recording before.
  if (playing || speakingNow()) void hush();
  // The AudioContext is made inside the tap: iOS plays the reply later only from an unlocked one.
  const ctx = unlockAudio();
  await ctx.resume();
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  const type = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm"].find((t) => MediaRecorder.isTypeSupported(t)) || "";
  const mr = new MediaRecorder(stream, type ? { mimeType: type } : undefined), chunks: Blob[] = [];
  const an = ctx.createAnalyser(); an.fftSize = 1024; ctx.createMediaStreamSource(stream).connect(an);
  const data = new Float32Array(an.fftSize), t0 = performance.now();
  let spoke = false, quietSince = 0;
  rec = { mr, stream, timer: window.setInterval(() => {
    an.getFloatTimeDomainData(data);
    const rms = Math.sqrt(data.reduce((s, v) => s + v * v, 0) / data.length), now = performance.now();
    if (rms > 0.02) { spoke = true; quietSince = 0; } else if (spoke && !quietSince) quietSince = now;
    if ((spoke && quietSince && now - quietSince > 1300) || now - t0 > 30000 || (!spoke && now - t0 > 7000)) stopRec(!spoke);
  }, 100) };
  mr.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
  mr.onstop = async () => {
    stream.getTracks().forEach((t) => t.stop());
    if (rec && rec.cancel) { rec = null; set(""); return; }
    rec = null; set("busy");
    try {
      const blob = new Blob(chunks, { type: mr.mimeType || "audio/webm" });
      const r = await fetch(`/api/hub/voice?sat=${MY_SAT}`, { method: "POST", body: blob,
        headers: { Authorization: `Bearer ${auth.token}`, "Content-Type": blob.type } }).then((x) => x.json());
      await playWav(r.audio);
    } catch { /* nothing to play */ }
    set("");
  };
  mr.start(); set("rec");
}

export function stopRec(cancel: boolean): void {
  if (!rec) return;
  clearInterval(rec.timer); rec.cancel = !!cancel;
  if (rec.mr.state !== "inactive") rec.mr.stop();
}
