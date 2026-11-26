// The sky behind the home screen: soft blobs of light that rise, merge and part like a lava lamp (hud.css).
// The motion is CSS only; the state sets the pace once per change (playbackRate), so speeding up or slowing down
// never jumps. Each blob has three layers: the blob (state: place, brightness), the sway (thinking: sideways flow),
// and the light itself (the lava motion; one blob also pulses while speaking).
// A background theme (the home layout's theme) reshapes the same blobs: bands at the top (aurora), a glow low on
// the horizon under stars, fog layers (mist), a twilight gradient (dusk), or one faint glow (plain). So every theme
// still shows the state the same way.
const BLOBS = ["v1", "v2", "v3", "v4", "v5", "v6"];
export const THEMES = ["lava", "aurora", "stars", "mist", "dusk", "plain"];

export function Sky({ theme = "lava" }: { theme?: string }) {
  const th = THEMES.includes(theme) ? theme : "lava";
  return (
    <div className={`sky th-${th}`} aria-hidden="true">
      {th === "dusk" || th === "stars" ? <span className="tint" /> : null}
      {th === "stars" ? <><span className="stars a" /><span className="stars b" /></> : null}
      {BLOBS.map((c) => (
        <span key={c} className={`blob ${c}`}><span className="sway">{c === "v5" ? <span className="pulse"><i /></span> : <i />}</span></span>
      ))}
    </div>
  );
}

// the pace of each kind of motion per state; a kind missing for a state holds still where it is
const RATE: Record<string, Record<string, number>> = {
  lava: { idle: 1, listening: 1.7, thinking: 2.2, speaking: 1.4, ask: 0.6, offline: 0.3 },
  sway: { thinking: 1 },
  pulse: { speaking: 1 },
};

/** Sets the sky's pace for a state (called when the state or the theme changes, not per frame). */
export function paceSky(state: string): void {
  const sky = document.querySelector(".sky");
  if (!sky || typeof sky.getAnimations !== "function") return;
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  for (const a of sky.getAnimations({ subtree: true })) {
    const kind = String((a as CSSAnimation).animationName || "").split("-")[0];
    const r = RATE[kind];
    if (!r) continue;
    let rate = r[state] || 0;
    if (still) rate = Math.min(rate, 1);
    if (!rate) { if (a.playState !== "paused") a.pause(); continue; }
    if (a.playbackRate !== rate) a.updatePlaybackRate(rate);
    if (a.playState === "paused") a.play();
  }
}
