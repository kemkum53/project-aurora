import { tr } from "@ui/i18n";

import { api, type Adp } from "./api";

export const ADP_STATE: Record<Adp["state"], string> = {
  connected: "Connected", connecting: "Connecting", offline: "No connection", pairing: "Pairing", unpaired: "Not paired",
  hub_changed: "Aurora was set up again",
};

/** The hub's connection error in words. */
export function linkError(e?: string): string {
  if (!e) return "";
  if (/another home CA|CERTIFICATE_VERIFY_FAILED/i.test(e)) return tr("Aurora at this address was set up again (or it is another Aurora). Pair this PC again.");
  if (/10061|refused|timed out|10060|getaddrinfo/i.test(e)) return tr("Cannot reach the hub: it is off or the address is wrong");
  return e;
}

/** The hub was set up again: forget the old pairing, ask the same address again (a code to approve). */
export async function repairHub(): Promise<string> {
  return (await api<{ error?: string }>("/api/adp/repair", {})).error || "";
}

/** "482 913" */
export const code6 = (c?: string) => (c ? `${c.slice(0, 3)} ${c.slice(3)}` : "");

/** The graphics card line for speech recognition. */
export function gpuText(s: { gpu?: string; vram_mb?: number; cuda?: boolean }, none: string): string {
  if (!s.gpu) return tr(none);
  return `${s.gpu}${s.vram_mb ? ` · ${Math.round(s.vram_mb / 1024)} GB` : ""}${s.cuda ? "" : ` ${tr("(not usable)")}`}`;
}
