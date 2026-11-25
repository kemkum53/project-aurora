// Text scale. The layout is drawn for a 1920x1080 window: on the 4K screen above the desk a full-screen
// window is twice that and everything stayed 1920-sized (2026-11-13). So the scale follows the window
// size (and moving the window to another monitor), with a TV floor of 1.8; the slider is this device's
// own factor on top (localStorage), "?z=1.2" sets that factor too.
import { api, auth } from "./api";

const ZKEY = "aurora_ui_factor";
const UA = navigator.userAgent;
const IS_TV = /Android ?TV|GoogleTV|SmartTV|SMART-TV|BRAVIA|AFT[A-Z]|CrKey|Grundig|\bTV\b/i.test(UA)
  || (/Android/.test(UA) && !/Mobile/.test(UA) && Math.max(screen.width, innerWidth) >= 1280)
  || (screen.width >= 1900 && !matchMedia("(pointer: fine)").matches);

export const scale = { factor: +(localStorage.getItem(ZKEY) || 0) || 1, z: 1 };

function autoScale() {
  const fit = Math.min(innerWidth / 1920, innerHeight / 1040);
  return Math.max(IS_TV ? 1.8 : 1, Math.round(fit * 10) / 10);
}

export function applyScale(): number {
  const z = Math.max(0.6, Math.min(4, autoScale() * scale.factor));
  scale.z = z;
  document.documentElement.style.setProperty("--z", z.toFixed(2));
  dispatchEvent(new Event("aurora-scale"));
  return z;
}

export function setFactor(f: number): void {
  scale.factor = f || 1;
  localStorage.setItem(ZKEY, String(scale.factor));
  applyScale();
}

export function startScale(): void {
  const q = new URLSearchParams(location.search).get("z");
  if (q) { scale.factor = +q || 1; localStorage.setItem(ZKEY, String(scale.factor)); }
  const z = applyScale();
  setTimeout(() => {
    if (auth.token) api("ui_info", { sat: "ui", ua: UA.slice(0, 160), w: innerWidth, h: innerHeight, sw: screen.width,
      sh: screen.height, dpr: devicePixelRatio, fine: matchMedia("(pointer: fine)").matches, tv: IS_TV, z }).catch(() => {});
  }, 2000);
  let timer = 0;
  addEventListener("resize", () => { clearTimeout(timer); timer = window.setTimeout(applyScale, 150); });
}
