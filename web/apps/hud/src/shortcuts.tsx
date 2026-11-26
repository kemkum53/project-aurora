// The home screen's keyboard shortcuts: one table (the keys, what they do, the line in the help), read by the
// key handler and by the help overlay (?). While typing in a field only Esc goes through.
import { useEffect, useRef } from "react";

import { Icon } from "./panels/icons";
import { useTx } from "./tx";

export type Act = "talk" | "esc" | "type" | "mute" | "sheet" | "tab" | "pin" | "close" | "full" | "edit" | "stage" | "help";

/** keys: KeyboardEvent.key values (letters in lower case); show: how the help writes them; what: the help's line. */
export const SHORTCUTS: { act: Act; keys: string[]; show: string[]; what: string }[] = [
  { act: "talk", keys: [" "], show: ["Space"], what: "Talk: start or stop the microphone" },
  { act: "esc", keys: ["Escape"], show: ["Esc"], what: "Close the stage and hush; close the menu or the text field" },
  { act: "stage", keys: ["c"], show: ["C"], what: "Close the stage (back to the home screen)" },
  { act: "type", keys: ["t", "/"], show: ["T", "/"], what: "Write to Aurora" },
  { act: "mute", keys: ["m"], show: ["M"], what: "Listening on or off on all devices" },
  { act: "sheet", keys: ["s", "ContextMenu"], show: ["S", "Menu key"], what: "Open or close the menu" },
  { act: "tab", keys: ["1", "2", "3", "4", "5", "6", "7", "8", "9"], show: ["1-9"], what: "A tab of the menu, while it is open" },
  { act: "pin", keys: ["p"], show: ["P"], what: "Pin or unpin the newest panel" },
  { act: "close", keys: ["x"], show: ["X"], what: "Close the newest notice, else the stage" },
  { act: "full", keys: ["f"], show: ["F"], what: "Full screen: the stage's picture, else the page" },
  { act: "edit", keys: ["e"], show: ["E"], what: "Edit the home screen (arrows move a widget, + and - resize it)" },
  { act: "help", keys: ["?"], show: ["?"], what: "These shortcuts" },
];

const BY_KEY = new Map(SHORTCUTS.flatMap((s) => s.keys.map((k) => [k, s.act] as const)));

function inField(el: EventTarget | null): boolean {
  const e = el as HTMLElement | null;
  if (!e || !e.tagName) return false;
  return e.tagName === "INPUT" || e.tagName === "TEXTAREA" || e.tagName === "SELECT" || e.isContentEditable;
}

/** Runs a handler per action; a handler returns false when it did nothing (the key then does what it does anyway). */
export function useShortcuts(run: Record<Act, (key: string) => boolean | void>): void {
  const ref = useRef(run);
  ref.current = run;
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
      const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
      const act = BY_KEY.get(key);
      if (!act || (act !== "esc" && inField(e.target))) return;
      if (e.repeat && act !== "esc") { e.preventDefault(); return; }
      if (ref.current[act](key) !== false) e.preventDefault();
    };
    // Space on a focused button would click it as well
    const up = (e: KeyboardEvent) => { if (e.key === " " && !inField(e.target)) e.preventDefault(); };
    document.addEventListener("keydown", down);
    document.addEventListener("keyup", up);
    return () => { document.removeEventListener("keydown", down); document.removeEventListener("keyup", up); };
  }, []);
}

export function toggleFullscreen(): void {
  if (document.fullscreenElement) void document.exitFullscreen?.().catch(() => {});
  else void document.documentElement.requestFullscreen?.().catch(() => {});
}

/** The help overlay: the table above, translated. */
export function ShortcutHelp({ onClose }: { onClose: () => void }) {
  const { t } = useTx();
  return (
    <div className="keyhelp" onClick={onClose}>
      <section className="kh" role="dialog" aria-label={t("Keyboard shortcuts")} onClick={(e) => e.stopPropagation()}>
        <header><b>{t("Keyboard shortcuts")}</b>
          <button type="button" className="sclose" aria-label={t("Close")} onClick={onClose}><Icon name="close" /></button></header>
        <dl>
          {SHORTCUTS.map((s) => (
            <div key={s.act}><dt>{s.show.map((k) => <kbd key={k}>{t(k)}</kbd>)}</dt><dd>{t(s.what)}</dd></div>
          ))}
        </dl>
        <small>{t("Not while typing in a field, except Esc.")}</small>
      </section>
    </div>
  );
}
