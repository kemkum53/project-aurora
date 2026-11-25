// Bottom right: hush while Aurora speaks, the keyboard (opens a text field: Enter sends, Shift+Enter is a new line,
// an image can be attached or pasted) and the microphone (records until a pause, sends, plays the reply).
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { api, MY_SAT } from "./api";
import { CAN_RECORD, hush, playWav, recording, startRec, stopRec, unlockAudio, type MicState } from "./audio";
import { Icon } from "./panels/icons";
import { useTx } from "./tx";

// A picture with the message: attached or pasted (ctrl+v), sent as a JPEG of at most 1600 px.
function shrink(file: File): Promise<string> {
  return new Promise((ok, bad) => {
    const img = new Image(), url = URL.createObjectURL(file);
    img.onload = () => {
      const k = Math.min(1, 1600 / Math.max(img.width, img.height));
      const c = document.createElement("canvas");
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
      c.getContext("2d")!.drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url);
      ok(c.toDataURL("image/jpeg", 0.85));
    };
    img.onerror = bad;
    img.src = url;
  });
}

/** Sends a typed request (and plays the reply when it comes with its audio). */
export async function say(text: string, image?: string | null): Promise<void> {
  // unlocked inside the tap: a reply asked for aloud comes back with its audio
  try { unlockAudio(); } catch { /* no audio here */ }
  try {
    const r = await api("ask", { sat: MY_SAT, text, ...(image ? { image } : {}) });
    if (r && r.audio) await playWav(r.audio);
  } catch { /* the words on the screen show what came back */ }
}

/** The microphone button (and Space): starts recording, or stops it and sends. */
export function talk(mic: MicState, setMic: (m: MicState) => void): void {
  if (!CAN_RECORD || mic === "busy") return;
  if (recording()) stopRec(false); else startRec(setMic).catch(() => setMic(""));
}

export function Ask({ speaking, mic, setMic, typing, setTyping }: {
  speaking: boolean; mic: MicState; setMic: (m: MicState) => void; typing: boolean; setTyping: (on: boolean) => void;
}) {
  const { t } = useTx();
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [image, setImage] = useState<string | null>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  const file = useRef<HTMLInputElement>(null);
  useLayoutEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    if (text) el.style.height = Math.min(el.scrollHeight + 2, 200) + "px";
  }, [text, typing]);
  useEffect(() => { if (typing && !sending) area.current?.focus({ preventScroll: true }); }, [typing, sending]);
  const attach = async (f?: File | null) => {
    if (!f || !f.type.startsWith("image/")) return;
    setImage(await shrink(f));
    setTyping(true);
    area.current?.focus();
  };
  const send = async () => {
    const msg = text.trim(), img = image;
    if (!msg && !img) return;
    setText(""); setImage(null); setSending(true);
    await say(msg, img);
    setSending(false);
  };
  return (
    <div className={`ask${typing ? " typing" : ""}`}>
      {speaking ? <button type="button" className="abtn hush" aria-label={t("Hush")} title={t("Hush (Esc)")} onClick={() => void hush()}>
        <Icon name="stop" /></button> : null}
      {typing ? (
        <form className="field" autoComplete="off" onSubmit={(e) => { e.preventDefault(); void send(); }}>
          {image ? <span className="attached"><img src={image} alt="" />
            <button type="button" aria-label={t("Remove")} onClick={() => setImage(null)}><Icon name="close" /></button></span> : null}
          <textarea ref={area} className={text ? "" : "blank"} placeholder={t("Type to Aurora")} maxLength={2000} rows={1} value={text} disabled={sending}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(); }
              if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); if (!text && !image) setTyping(false); else area.current?.blur(); }
            }}
            onPaste={(e) => {
              const item = [...(e.clipboardData?.items || [])].find((i) => i.type.startsWith("image/"));
              if (item) { e.preventDefault(); void attach(item.getAsFile()); }
            }} />
          <button type="button" className="fbtn" aria-label={t("Add image")} title={t("Add image (or paste)")} onClick={() => file.current?.click()}>
            <Icon name="clip" /></button>
          <button type="submit" className="fbtn send" aria-label={t("Send")} disabled={sending || (!text.trim() && !image)}><Icon name="send" /></button>
          <input type="file" ref={file} accept="image/*" hidden onChange={(e) => { void attach(e.target.files?.[0]); e.target.value = ""; }} />
        </form>
      ) : (
        <button type="button" className="abtn kb" aria-label={t("Write")} title={t("Write (T)")} onClick={() => setTyping(true)}><Icon name="keyboard" /></button>
      )}
      {typing ? <button type="button" className="abtn kb" aria-label={t("Close")} onClick={() => { setTyping(false); setText(""); setImage(null); }}>
        <Icon name="close" /></button> : null}
      {CAN_RECORD ? (
        <button type="button" className={`abtn talk ${mic}`} aria-label={t("Talk")} title={t("Talk (Space)")}
          onClick={() => talk(mic, setMic)}>
          <Icon name="mic" /></button>
      ) : null}
    </div>
  );
}
