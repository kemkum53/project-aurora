// What the home screen shows for the hub's raw data: a tool call in words, times, a reply without its tool note.
// The words are English (the keys of the language pack); the components translate them with t() or L().
import { locale } from "@ui/i18n";

import type { Activity } from "./api";

export const PHASE: Record<string, string> = { idle: "Standby", listening: "Listening", thinking: "Thinking", speaking: "Speaking" };
const MON: Record<string, string> = { left: "left", middle: "middle", right: "right", all: "all", active: "active window" };
const PCACT: Record<string, string> = { tabs: "Tabs read", switch_tab: "Switched tab", open_url: "Site opened", search: "Search opened",
  youtube: "YouTube search", launch: "App opened", lock: "Screen locked", sleep: "Sleep", shutdown: "Shutdown",
  cancel_shutdown: "Shutdown cancelled", volume_up: "Volume up", volume_down: "Volume down", mute: "Sound muted",
  play_pause: "Play / pause", next: "Next", previous: "Previous", notify: "Notification" };
const CTRL: Record<string, string> = { click: "Click", double_click: "Double click", right_click: "Right click", move: "Cursor",
  type: "Typing", key: "Key", scroll: "Scroll" };
export const FAST: Record<string, string> = { turn: "Camera turned", preset: "Camera position", find_me: "Looking for you",
  privacy: "Privacy mode", setting: "Camera setting", home: "Home device", weather: "Weather", pc: "Computer", vision: "Camera look" };

const WEBOP: Record<string, string> = { tabs: "Tabs read", open: "Page opened", read: "Page read", script: "Page script",
  shot: "Page picture", show: "Tab brought forward", close: "Tab closed" };
const WEBACT: Record<string, string> = { click: "Click on the page", press: "Key on the page", select: "Chosen on the page",
  scroll: "Page scrolled", hover: "Pointed on the page" };
const DESK: Record<string, string> = { wait: "Waiting for", find: "Looking on the screen", click: "Click", type: "Typing",
  key: "Key pressed", focus: "Window brought forward", tab: "Switched tab", read: "Screen read", hover: "Pointed at", tray: "Tray" };
const host = (u: unknown) => { try { return new URL(String(u)).hostname; } catch { return ""; } };

/** A tool call as [what, detail]: "Web search", "weather in Rize". */
export function describe(a: Pick<Activity, "tool" | "args">): [string, string] {
  const g = (a.args || {}) as Record<string, any>;
  // MCP tools are "<server>__<tool>"; a PC's plugin tools are "<pc>__<plugin>_<tool>".
  const ALIAS: Record<string, string> = { windows_action: "pc", windows_screen: "pc_screen", windows_control: "pc_control", agents_task: "pc_task" };
  const name = a.tool || "";
  const last = name.includes("__") ? name.split("__").pop()! : name;
  const tool = ALIAS[last] || last.replace(/^agents_/, "");
  const s = (v: unknown) => (v == null ? "" : String(v));
  switch (tool) {
    case "skill": return ["Skill", s(g.name)];
    case "notes": return ["Memory", s(g.query || g.note || g.title || g.op)];
    case "locate": return ["Location", ""];
    case "routines": return ["Schedule", s(g.title || g.op)];
    case "secret": return ["Vault", s(g.op)];
    case "note": return ["Correction", s(g.text)];
    case "stop": return ["Stop", s(g.task || "")];
    case "task_steps": return ["Agent's steps", s(g.query || g.task || "last job")];
    case "tasks": return ["Agent jobs", ""];
    case "fast_save": return ["Fast way saved", s((g.script && (g.script.title || g.script.name)) || "")];
    case "task_run": return [g.dry ? "Trial of a saved task" : "Saved task", s(g.name)];
    case "fast_list": return ["Saved tasks", ""];
    case "fast_show": return ["Fast way", s(g.name)];
    case "control": return ["Home device", `${s(g.entity_id).split(".").pop()} · ${s(g.action)}`];
    case "search": return ["Web search", s(g.query)];
    case "read_page": return ["Page read", host(g.url)];
    case "web_search": return ["Web search", s(g.query)];
    case "open_url": return ["Page read", host(g.url)];
    case "weather": return ["Weather", ""];
    case "look": return ["Camera look", ""];
    case "find_me": return ["Looking for you", ""];
    case "turn": return ["Camera turned", `${g.degrees || 15}° ${({ left: "left", right: "right", up: "up", down: "down" } as Record<string, string>)[g.direction] || ""}`];
    case "preset": return ["Camera position", s(g.name)];
    case "privacy": return ["Privacy mode", g.on ? "on" : "off"];
    case "setting": return [g.key === "tracking" ? "Tracking" : "Event recording", g.on ? "on" : "off"];
    case "home_control": return ["Home device", `${s(g.entity_id).split(".").pop()} · ${s(g.action)}`];
    case "pc": return [PCACT[g.action] || "Computer", s(g.value || "")];
    case "pc_screen": return ["Screen look", MON[g.which || "all"] || s(g.which)];
    case "pc_control": return [CTRL[g.op] || "Control", g.op === "key" ? s(g.key) : g.op === "type" ? s(g.text || "")
      : (g.x != null ? `${Math.round(g.x)}, ${Math.round(g.y)}` : "")];
    case "pc_task": return ["Agent task", s(g.prompt || g.goal)];
    // the browser extension (pc/plugins/browser) and the fast desk tools (pc/plugins/windows): their steps by name,
    // not "pc__browser_web" (2026-11-26)
    case "browser_web": {
      const op = s(g.op);
      if (op === "act") {
        const what = s(g.text || g.selector);
        if (g.action === "fill") return ["Typing on the page", s(g.value).slice(0, 60)];
        return [WEBACT[s(g.action)] || "On the page", what];
      }
      return [WEBOP[op] || "Browser", op === "open" ? host(g.url) : op === "tabs" ? s(g.query) : ""];
    }
    case "windows_desk": return [DESK[s(g.op)] || "Screen", s(g.text || g.app || g.window || g.match || g.url || "")];
    default: return [name, ""];
  }
}

export const hm = (t: number) => new Date(t * 1000).toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" });
export const hms = (t?: number) => (t ? new Date(t).toLocaleTimeString(locale()) : "");
export const clean = (s?: string) => String(s || "").replace(/^\[tools used:[^\]]*\]\s*/, "");

/** A finished task as the hub files it: "[pc task result] <summary cut at 400>" then the whole report: the report. */
export function fullReply(s?: string): string {
  let out = String(s || "");
  const m = /^\[pc task result\]\s*([^\n]*)\n?([\s\S]*)$/.exec(out);
  if (m) { const a = m[1].trim(), b = m[2].trim(); out = b.length > a.length ? b : a; }
  return clean(out).replace(/[*_`#>]+/g, "").replace(/\s+\n/g, "\n").trim();
}

/** "(Background task finished: X — do: …)" is the hub's note filed as the user's turn: a quiet line, not "you said".
 *  Returns the task's name (or "" for one without a name), or null for a turn that is not such a note. */
export function taskNote(u?: string): string | null {
  const m = /^\(Background task finished:?\s*([\s\S]*?)\)?$/.exec(String(u || "").trim());
  if (!m) return null;
  // a fast task started by an older Aurora PC: "script <name>: {inputs}" -> its name
  let l = m[1].split(" — ")[0].split(" - do:")[0].replace(/^script\s+(\S+):\s*\{[\s\S]*$/, "$1").trim();
  if (l.length > 50) l = l.slice(0, 47) + "…";
  return l;
}

export const okState = (s?: string) => /^(connected|ready|\d+ devices?|computer)/.test(s || "");
export const shortGoal = (g?: string) => {
  const w = String(g || "").replace(/\s+/g, " ").trim().split(" ");
  return w.slice(0, 7).join(" ") + (w.length > 7 ? "…" : "");
};
export const KIND: Record<string, string> = { do: "Do", project: "Project", research: "Research", script: "Fast task" };
export const AST: Record<string, string> = { running: "Running", done: "Done", stopped: "Stopped", timeout: "Timed out", error: "Error" };
export const WAITK: Record<string, string> = { question: "Question", secret: "Secret", approval: "Approval" };

/** The device and tool icons (24x24 line drawings), by the kind or icon name the hub gives. */
const P = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6">';
export const ICON: Record<string, string> = {
  camera: P + '<circle cx="12" cy="10" r="6"/><circle cx="12" cy="10" r="2.2"/><path d="M8 20h8M12 16v4"/></svg>',
  pc: P + '<rect x="3" y="4" width="18" height="12" rx="1.5"/><path d="M8 20h8M12 16v4"/></svg>',
  phone: P + '<rect x="7" y="2.5" width="10" height="19" rx="2"/><path d="M11 18.5h2"/></svg>',
  satellite: P + '<rect x="6" y="3" width="12" height="18" rx="6"/><circle cx="12" cy="14" r="3"/><path d="M12 7h0"/></svg>',
  eye: P + '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
  shield: P + '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/></svg>',
  home: P + '<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z"/></svg>',
  globe: P + '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3.5 3 14.5 0 18M12 3c-3 3.5-3 14.5 0 18"/></svg>',
  cloud: P + '<path d="M7 18h10a4 4 0 0 0 .5-8A6 6 0 0 0 6 9a4.5 4.5 0 0 0 1 9z"/></svg>',
  screen: P + '<rect x="2" y="5" width="8" height="10"/><rect x="14" y="5" width="8" height="10"/><path d="M6 19h12"/></svg>',
  mouse: P + '<rect x="6" y="3" width="12" height="18" rx="6"/><path d="M12 7v4"/></svg>',
  rec: P + '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3.5" fill="currentColor"/></svg>',
  bolt: P + '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/></svg>',
  plug: P + '<path d="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4"/></svg>',
  brain: P + '<path d="M9 4a3 3 0 0 0-3 3 3 3 0 0 0-2 5 3 3 0 0 0 2 5 3 3 0 0 0 6 1V5a3 3 0 0 0-3-1zM15 4a3 3 0 0 1 3 3 3 3 0 0 1 2 5 3 3 0 0 1-2 5 3 3 0 0 1-6 1"/></svg>',
  box: P + '<path d="M3 7l9-4 9 4v10l-9 4-9-4zM3 7l9 4 9-4M12 11v10"/></svg>',
  pin: P + '<path d="M12 21s7-6.5 7-12a7 7 0 0 0-14 0c0 5.5 7 12 7 12z"/><circle cx="12" cy="9" r="2.5"/></svg>',
  clock: P + '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  power: P + '<path d="M12 3v8M6.3 6.3a8 8 0 1 0 11.4 0"/></svg>',
  mail: P + '<rect x="3" y="5" width="18" height="14" rx="1.5"/><path d="M3.5 6l8.5 7 8.5-7"/></svg>',
};
export const MIC_ON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>';
export const MIC_OFF = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M15 9.5V6a3 3 0 0 0-5.7-1.3M9 9v2a3 3 0 0 0 4.9 2.3M5 11a7 7 0 0 0 11.5 5.4M19 11a7 7 0 0 1-.6 2.8M12 18v3M3 3l18 18"/></svg>';

/** A fixed SVG from the tables above (never data from the hub). */
export const Svg = ({ html }: { html: string }) => <span style={{ display: "contents" }} dangerouslySetInnerHTML={{ __html: html }} />;
