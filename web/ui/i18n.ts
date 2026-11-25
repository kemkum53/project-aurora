// The interfaces' language (i18next). Keys are the English texts themselves, the same as in Aurora's language
// packs (packages/lang/locales/<code>/*ui.json): a text without a translation shows in English. Placeholders are
// {name}, as in the packs.
//
// The pack comes from the backend (Aurora PC: /api/state `ui`; the hub: /api/hub/ui) and is kept in
// localStorage, so the page starts in the right language before the first answer.
import i18next from "i18next";
import { initReactI18next, useTranslation } from "react-i18next";

export type UiPack = {
  language: string;                       // the language the texts are in
  strings: Record<string, string>;        // {English: translation}
  choice?: string;                        // the user's interface-language setting ("" = Aurora's language)
  languages?: Record<string, string>;     // the packs to choose from {code: native name}
};

let storageKey = "aurora_ui";

/** Starts i18next with the pack kept from last time (call once, before rendering). */
export function initI18n(key: string): void {
  storageKey = key;
  let cached: UiPack | null = null;
  try {
    cached = JSON.parse(localStorage.getItem(key) || "null");
  } catch {
    cached = null;
  }
  void i18next.use(initReactI18next).init({
    lng: cached?.language || "en",
    resources: cached ? { [cached.language]: { translation: cached.strings } } : {},
    fallbackLng: false,
    keySeparator: false,
    nsSeparator: false,
    returnEmptyString: false,
    interpolation: { prefix: "{", suffix: "}", escapeValue: false },
    react: { useSuspense: false },
  });
  document.documentElement.lang = cached?.language || "en";
}

/** A pack from the backend: used at once (the page re-renders), kept for the next start. */
export function applyPack(pack: UiPack | undefined): void {
  if (!pack) return;
  const now = JSON.stringify(pack);
  if (localStorage.getItem(storageKey) === now) return;
  localStorage.setItem(storageKey, now);
  i18next.addResourceBundle(pack.language, "translation", pack.strings, false, true);
  void i18next.changeLanguage(pack.language);
  document.documentElement.lang = pack.language;
}

/** t("Text with {n}", { n }) in components; the English text when there is no translation. */
export function useT() {
  const { t } = useTranslation();
  return (key: string, vars?: Record<string, unknown>) => t(key, { ...vars, defaultValue: key }) as string;
}

/** The same outside React (toasts, callbacks). */
export function tr(key: string, vars?: Record<string, unknown>): string {
  return i18next.t(key, { ...vars, defaultValue: key }) as string;
}

/** Dates and times in the interface language. */
export function locale(): string {
  const l = i18next.language;
  return l && l !== "en" ? l : "en-GB";
}
