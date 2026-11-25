// Texts that are not written in this page but come from the hub (a capability's title, a device's state, a tool's
// label) were translated by the old page's DOM walker. L() looks them up the same way: whole, then as a pattern with
// {placeholders} ("{n} of {m} on"), then piece by piece around " · ". What people said, Aurora's replies and the
// notes are content and never go through it.
import i18next from "i18next";
import { useTranslation } from "react-i18next";

import { locale, useT } from "@ui/i18n";

type Pat = [RegExp, string[], string];
let packRef: object | null = null, UI: Record<string, string> = {}, PATS: Pat[] = [];

function pack(): Record<string, string> {
  const b = (i18next.getResourceBundle(i18next.language, "translation") || {}) as Record<string, string>;
  if (b !== packRef) {
    packRef = b; UI = b;
    // longest first ("{n} of {m} on" before "{n} on"); a placeholder never spans a " · " (each piece is its own)
    PATS = Object.keys(UI).filter((k) => /\{\w+\}/.test(k)).sort((a, b2) => b2.length - a.length).map((k) => {
      const names = [...k.matchAll(/\{(\w+)\}/g)].map((m) => m[1]);
      const re = new RegExp("^" + k.replace(/[.*+?^$()|[\]\\]/g, "\\$&").replace(/\{\w+\}/g, "([^·]+?)") + "$");
      return [re, names, UI[k]] as Pat;
    });
  }
  return UI;
}

function L1(s: string): string | null {
  if (UI[s] != null) return UI[s];
  for (const [re, names, out] of PATS) {
    const m = re.exec(s);
    if (m) return names.reduce((o, n, i) => o.replaceAll(`{${n}}`, L1(m[i + 1]) ?? m[i + 1]), out);
  }
  return null;
}

/** A text from the hub in the interface language (as it is when the pack has nothing for it). */
export function L(s: unknown): string {
  const raw = String(s ?? "");
  const t = raw.replace(/\s+/g, " ").trim();
  if (!t || !Object.keys(pack()).length) return raw;
  let out = L1(t);
  if (out == null && t.includes(" · ")) {
    const parts = t.split(" · ").map((p) => L1(p));
    if (parts.some((p) => p != null)) out = t.split(" · ").map((p, i) => parts[i] ?? p).join(" · ");
  }
  return out == null ? raw : out;
}

/** Upper case in the interface language (Turkish i -> İ). */
export const upper = (s: string) => s.toLocaleUpperCase(locale());

/** t() for the page's own texts, L() for the hub's; both re-render on a new pack. */
export function useTx() {
  useTranslation();
  const t = useT();
  return { t, L };
}
