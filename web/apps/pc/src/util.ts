import { tr } from "@ui/i18n";

import type { Adp } from "./api";

export const ADP_STATE: Record<Adp["state"], string> = {
  connected: "Connected", connecting: "Connecting", offline: "No connection", pairing: "Pairing", unpaired: "Not paired",
};

/** The hub's connection error in words. */
export function linkError(e?: string): string {
  if (!e) return "";
  if (/10061|refused|timed out|10060|getaddrinfo/i.test(e)) return tr("Cannot reach the hub: it is off or the address is wrong");
  return e;
}

/** "482 913" */
export const code6 = (c?: string) => (c ? `${c.slice(0, 3)} ${c.slice(3)}` : "");

/** The graphics card line for speech recognition. */
export function gpuText(s: { gpu?: string; vram_mb?: number; cuda?: boolean }, none: string): string {
  if (!s.gpu) return tr(none);
  return `${s.gpu}${s.vram_mb ? ` · ${Math.round(s.vram_mb / 1024)} GB` : ""}${s.cuda ? "" : ` ${tr("(not usable)")}`}`;
}
