// Voice: a natural voice for Aurora made on this PC's graphics card (pc/tts_engine.py, engines in pc/engines/tts).
// The engine is installed on request, here or from Aurora's settings; which voice speaks each language is chosen in
// Aurora's settings (hub Settings > Voice). The user's own recordings are added here, where the microphone is.
import { useEffect, useRef, useState } from "react";

import { Box, Button, H2, List, Modal, Page, Pill, Row, Select, Switch, useToast } from "@ui/components";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { api, type Tts, type TtsVoice } from "../api";

let player: HTMLAudioElement | null = null;
function play(src: string, done?: () => void) {
  if (player) { player.pause(); player.onended = null; }
  player = new Audio(src);
  player.onended = () => done && done();
  player.onerror = () => done && done();
  void player.play();
}

/** Any audio the browser can decode -> 24 kHz mono 16-bit WAV, base64 (what the engines take). */
async function toWav(blob: Blob): Promise<{ b64: string; secs: number }> {
  const ctx = new AudioContext();
  const buf = await ctx.decodeAudioData(await blob.arrayBuffer());
  void ctx.close();
  const rate = 24000, n = Math.floor(buf.duration * rate);
  const off = new OfflineAudioContext(1, n, rate);
  const src = off.createBufferSource(); src.buffer = buf; src.connect(off.destination); src.start();
  const data = (await off.startRendering()).getChannelData(0);
  let peak = 0; for (const v of data) peak = Math.max(peak, Math.abs(v));
  const g = peak > 0 ? 0.9 / peak : 1;
  const out = new DataView(new ArrayBuffer(44 + n * 2));
  const w = (o: number, s: string) => [...s].forEach((c, i) => out.setUint8(o + i, c.charCodeAt(0)));
  w(0, "RIFF"); out.setUint32(4, 36 + n * 2, true); w(8, "WAVEfmt "); out.setUint32(16, 16, true);
  out.setUint16(20, 1, true); out.setUint16(22, 1, true); out.setUint32(24, rate, true); out.setUint32(28, rate * 2, true);
  out.setUint16(32, 2, true); out.setUint16(34, 16, true); w(36, "data"); out.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) out.setInt16(44 + i * 2, Math.max(-1, Math.min(1, data[i] * g)) * 32767, true);
  const bytes = new Uint8Array(out.buffer);
  let s = ""; for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return { b64: btoa(s), secs: buf.duration };
}

function AddVoice({ onClose, onAdded }: { onClose: () => void; onAdded: (s: Tts) => void }) {
  const t = useT();
  const toast = useToast();
  const [name, setName] = useState("");
  const [gender, setGender] = useState("female");
  const [clip, setClip] = useState<{ b64: string; secs: number; url: string } | null>(null);
  const [rec, setRec] = useState<MediaRecorder | null>(null);
  const [secs, setSecs] = useState(0);
  const timer = useRef<number | undefined>(undefined);
  const take = async (blob: Blob) => {
    try {
      const w = await toWav(blob);
      setClip({ ...w, url: URL.createObjectURL(blob) });
    } catch { toast(t("This file could not be read as audio"), true); }
  };
  const start = async () => {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: true } });
    const r = new MediaRecorder(stream); const parts: Blob[] = [];
    r.ondataavailable = (e) => parts.push(e.data);
    r.onstop = () => { stream.getTracks().forEach((x) => x.stop()); window.clearInterval(timer.current); void take(new Blob(parts, { type: r.mimeType })); };
    r.start(); setRec(r); setSecs(0);
    const t0 = Date.now(); timer.current = window.setInterval(() => setSecs(Math.round((Date.now() - t0) / 1000)), 250);
  };
  const stop = () => { rec?.stop(); setRec(null); };
  const save = async () => {
    const r = await api<{ ok?: boolean; error?: string; tts?: Tts }>("/api/tts", { add_voice: { name: name.trim() || t("My voice"), gender, audio: clip!.b64 } });
    if (!r.ok) return toast(r.error || t("Could not save"), true);
    toast(t("Voice added")); onAdded(r.tts!); onClose();
  };
  return (
    <Modal head={<div className="t">{t("Add your own voice")}</div>} onClose={onClose} width={560}
      foot={<><Button kind="ghost" onClick={onClose}>{t("Cancel")}</Button><Button disabled={!clip || clip.secs < 4 || !!rec} onClick={save}>{t("Save voice")}</Button></>}>
      <p className="note">{t("Read anything for 10–20 seconds in a quiet room, close to the microphone, in your normal voice. Aurora will speak like this recording, so it should be clean: no music, no echo, one person.")}</p>
      <div className="grid" style={{ marginTop: 14 }}>
        <label className="f">{t("Name")}<input type="text" value={name} placeholder={t("My voice")} onChange={(e) => setName(e.target.value)} /></label>
        <div className="f">{t("Voice")}<Select value={gender} onChange={setGender} options={[["female", t("Woman")], ["male", t("Man")], ["", t("Other")]]} /></div>
      </div>
      <div className="actions" style={{ justifyContent: "flex-start", gap: 10, marginTop: 14 }}>
        {rec ? <Button kind="danger" onClick={stop}>{t("Stop ({s} s)", { s: secs })}</Button> : <Button kind="ghost" onClick={start}>{t("Record")}</Button>}
        <label className="btn ghost">{t("Choose a file")}<input type="file" accept="audio/*" hidden onChange={(e) => e.target.files?.[0] && take(e.target.files[0])} /></label>
        {clip ? <><Button kind="ghost" onClick={() => play(clip.url)}>{t("Listen")}</Button>
          <span className={clip.secs < 4 ? "bad" : "faint"}>{clip.secs < 4 ? t("Too short: at least 4 seconds") : t("{s} seconds", { s: Math.round(clip.secs) })}</span></> : null}
      </div>
    </Modal>
  );
}

export default function Voice() {
  const t = useT();
  const toast = useToast();
  const { S, reload } = useApp();
  const [st, setSt] = useState<Tts | undefined>(S.tts);
  const [accept, setAccept] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [playing, setPlaying] = useState("");
  useEffect(() => { setSt(S.tts); }, [S.tts]);
  // while an engine installs or loads, ask more often than the app does
  useEffect(() => {
    if (!st || !(st.installing || st.state === "loading")) return;
    const id = window.setInterval(async () => setSt((await reload()).tts), 2500);
    return () => window.clearInterval(id);
  }, [st?.installing, st?.state, reload]);
  const engine = st?.engine || st?.cfg.engine || "";
  const hubHost = (S.adp.hub_addr || "").split(":")[0];
  const settingsUrl = hubHost ? `http://${hubHost}:8090/settings#voice` : "";
  if (!st) return <Page title={t("Voice")}><p className="note">{t("The voice is not available in this version.")}</p></Page>;

  const set = async (body: Record<string, unknown>) => {
    const r = await api<{ ok?: boolean; error?: string; tts?: Tts }>("/api/tts", body);
    if (!r.ok) { toast(r.error || t("Could not save"), true); return false; }
    setSt(r.tts); void reload(); return true;
  };
  const ready = st.state === "ready";
  const mine = st.voices.filter((v) => v.kind === "user");
  const listen = async (v: TtsVoice) => {
    if (playing === v.id) { player?.pause(); setPlaying(""); return; }
    setPlaying(v.id);
    const r = await api<{ audio?: string; error?: string }>("/api/tts/try", { voice: v.id, language: st.language || "tr" });
    if (!r.audio) { setPlaying(""); return toast(r.error || t("No sound"), true); }
    play(`data:audio/wav;base64,${r.audio}`, () => setPlaying(""));
  };
  const state = st.installing ? t("Installing {e}: {s}", { e: st.engines.find((e) => e.id === st.installing)?.name || "", s: t(st.step || "") })
    : st.state === "ready" ? t("Ready: {e} on {d}", { e: st.engines.find((e) => e.id === engine)?.name || engine, d: st.device === "cuda" ? st.gpu || "GPU" : t("the processor") }) + (st.last_ms != null ? ` · ${t("last sentence {t}", { t: `${(st.last_ms / 1000).toFixed(1)} s` })}` : "")
    : st.state === "loading" ? t("Loading the model (the first time it is downloaded)")
    : st.state === "error" ? t("Could not start: {e}", { e: st.error || "" })
    : engine ? t("Off") : t("No engine installed: Aurora speaks with Piper on the hub");
  const ae = accept ? st.engines.find((e) => e.id === accept) : null;

  return (
    <Page title={t("Voice")} desc={t("A more natural voice for Aurora, made on this PC's graphics card while it is on. When the PC is off, Piper on the hub speaks.")}>
      <div style={{ display: "flex", flexDirection: "column", gap: 22 }}>
        <div>
          <H2>{t("Engine")}</H2>
          <List>
            <Row title={t("Status")} sub={st.error && st.state !== "error" ? `${state} · ${st.error}` : state} />
            <Row title={t("Graphics card")} sub={st.gpu ? `${st.gpu} · ${Math.round(st.vram_mb / 1024)} GB · ${t("about {n} GB free for a voice", { n: (st.free_mb / 1024).toFixed(1) })}` : t("No graphics card: the engines need one to be fast enough")} />
            {st.engines.map((e) => (
              <Row key={e.id} title={<>{e.name} {e.default ? <Pill tone="ok">{t("Recommended")}</Pill> : null} {e.installed && engine === e.id ? <Pill>{t("In use")}</Pill> : null}</>}
                sub={<>{t(e.license)} · {t("needs {n} GB of graphics memory", { n: (e.vram_mb / 1024).toFixed(1) })} · {t("download {d}", { d: e.download })}{!e.fits && st.cuda ? ` · ${t("may not fit next to speech recognition")}` : ""}</>}>
                {e.installed
                  ? <>{engine !== e.id ? <Button small onClick={async () => { await set({ engine: e.id }); }}>{t("Use")}</Button> : null}
                      <Button small kind="ghost" onClick={async () => { await set({ remove: e.id }); }}>{t("Remove")}</Button></>
                  : <Button small kind={e.default ? "primary" : "ghost"} disabled={!!st.installing}
                      onClick={() => (e.accept ? setAccept(e.id) : set({ install: e.id }).then(() => undefined))}>{t("Install")}</Button>}
              </Row>
            ))}
            <Row title={t("Speak for Aurora")} sub={t("While this PC is on, the hub sends it Aurora's replies to speak on its graphics card; when it is off, Piper on the hub speaks")}>
              <Switch checked={st.cfg.offer} onChange={(v) => set({ offer: v })} />
            </Row>
          </List>
        </div>
        <Box icon="speaker" title={t("Aurora's voice")}
          action={settingsUrl ? <a className="btn ghost sm" href={settingsUrl} target="_blank" rel="noreferrer">{t("Open Aurora's settings")}</a> : null}>
          <p className="note" style={{ padding: "14px 18px 16px", margin: 0 }}>
            {t("Which voice Aurora speaks with, for each language, is chosen in Aurora's settings under Voice, with every voice heard before it is chosen. The wake word and speech recognition are there too.")}</p>
        </Box>
        <Box icon="wave" title={t("Your recordings")}
          action={<Button small kind="ghost" onClick={() => setAdding(true)}>{t("Add your own")}</Button>}>
          {mine.length ? <List>{mine.map((v) => (
            <Row key={v.id} title={v.name} sub={v.gender === "female" ? t("Woman") : v.gender === "male" ? t("Man") : ""}>
              <Button small kind="ghost" disabled={!ready} onClick={() => void listen(v)}>{playing === v.id ? "■" : "▶"} {t("Listen")}</Button>
              <Button small kind="ghost" onClick={async () => { await set({ remove_voice: v.id }); }}>{t("Remove")}</Button>
            </Row>))}</List>
            : <p className="note" style={{ padding: "14px 18px 16px", margin: 0 }}>{t("A recording of your own voice (or anyone's, with their consent) becomes a voice Aurora can speak with. It is then chosen in Aurora's settings.")}</p>}
        </Box>
      </div>
      {ae ? (
        <Modal head={<div className="t">{t("Install {e}", { e: ae.name })}</div>} onClose={() => setAccept(null)} width={520}
          foot={<><Button kind="ghost" onClick={() => setAccept(null)}>{t("Cancel")}</Button>
            <Button onClick={async () => { if (await set({ install: ae.id, accept: true })) setAccept(null); }}>{t("Accept and install")}</Button></>}>
          <p>{t("{e} is free for personal, non-commercial use. By installing it you accept its licence:", { e: ae.name })} <a href={ae.license_url} target="_blank" rel="noreferrer">{t(ae.license)}</a></p>
          <p className="note">{t("About {d} is downloaded (PyTorch and the model). It goes into Aurora's folder and can be removed here at any time.", { d: ae.download })}</p>
        </Modal>) : null}
      {adding ? <AddVoice onClose={() => setAdding(false)} onAdded={setSt} /> : null}
    </Page>
  );
}
