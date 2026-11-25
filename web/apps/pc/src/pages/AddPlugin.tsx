import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { Button, Dot, Field, Modal, useToast } from "@ui/components";
import { Icon } from "@ui/icons";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { api } from "../api";

// Plugins > Add plugin: a window that goes step by step. First the way (an MCP server's settings, the MCP servers
// other apps on this PC have, a zip file, a Git address), then that way's one form, then what came of it.

type Installed = { ok?: boolean; error?: string; exists?: boolean; id?: string; plugin?: { name: string } };
type McpAdded = { id: string; state: string; tools?: number; missing?: string[]; error?: string };
type McpResult = { error?: string; added?: McpAdded[]; skipped?: { name: string; why: string }[] };
type Found = { i: number; name: string; source: string; added?: boolean; remote?: boolean; url?: string; command?: string;
  args: string[]; env: string[]; headers: string[]; headers_helper?: boolean };
type Way = "paste" | "found" | "zip" | "git";
type Done = (node: ReactNode, openId?: string) => void;
/** A step's main button, shown in the window's footer. */
type Action = { label: string; run: () => void; disabled?: boolean } | null;
type StepProps = { done: Done; setAction: (a: Action) => void };

const WAYS: { id: Way; icon: string; title: string; sub: string }[] = [
  { id: "paste", icon: "plug", title: "An MCP server", sub: "Paste the settings from the MCP's page, or its command" },
  { id: "found", icon: "see", title: "MCP servers on this PC", sub: "The ones already set up in Claude, Cursor, VS Code or Windsurf" },
  { id: "zip", icon: "zip", title: "A zip file", sub: "A plugin someone sent you, as a .zip" },
  { id: "git", icon: "git", title: "A Git address", sub: "A plugin on GitHub or another Git server" },
];

/** What a zip or Git install did: added (off, someone else's code), "exists" (offer to replace) or an error. */
function useInstall(done: Done) {
  const t = useT();
  const { reload } = useApp();
  const [err, setErr] = useState<ReactNode>(null);
  const show = useCallback((r: Installed, retry?: () => void) => {
    if (r.ok && r.plugin) {
      void reload();
      done(<><Dot tone="ok" /> {t("{x} added, off. Look it over and turn it on in Plugins.", { x: r.plugin.name })}</>, r.id);
    } else if (r.exists && retry) {
      setErr(<span className="confirm">{r.error}. <Button kind="danger" small onClick={retry}>{t("Replace")}</Button></span>);
    } else {
      setErr(<span className="err">{r.error}</span>);
    }
  }, [t, reload, done]);
  return [err, show, setErr] as const;
}

function ZipStep({ done, setAction }: StepProps) {
  const t = useT();
  const [over, setOver] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const [res, show, setRes] = useInstall(done);
  const send = async (f?: File, replace = false) => {
    if (!f) return;
    setRes(<span>{t("Uploading {x}…", { x: f.name })}</span>);
    const r = await api<Installed>(`/api/install/zip${replace ? "?replace=1" : ""}`, await f.arrayBuffer(), true);
    show(r, () => send(f, true));
  };
  useEffect(() => { setAction({ label: "Choose a file", run: () => file.current?.click() }); }, [setAction]);
  return (
    <>
      <div className={`drop${over ? " over" : ""}`} onClick={() => file.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); void send(e.dataTransfer.files[0]); }}>
        <span className="wiz-dropico"><Icon name="zip" size={22} /></span>
        <div className="t">{t("Drop a zip file here or choose one")}</div>
        <div className="s">{t("The folder inside needs a plugin.json")}</div>
      </div>
      <input ref={file} type="file" accept=".zip" hidden onChange={(e) => send(e.target.files?.[0])} />
      <div className="result">{res}</div>
    </>
  );
}

function GitStep({ done, setAction }: StepProps) {
  const t = useT();
  const [url, setUrl] = useState("");
  const [res, show, setRes] = useInstall(done);
  const go = async (replace = false) => {
    if (!url.trim()) return;
    setRes(<span>{t("Downloading…")}</span>);
    show(await api<Installed>("/api/install/git", { url: url.trim(), replace }), () => void go(true));
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { setAction({ label: "Install", run: () => void go(), disabled: !url.trim() }); }, [url, setAction]);
  return (
    <>
      <Field label={t("Repository address")}>
        <input type="text" className="wiz-input" value={url} autoFocus placeholder="https://github.com/user/plugin" onChange={(e) => setUrl(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") void go(); }} />
      </Field>
      <div className="result">{res}</div>
    </>
  );
}

/** The MCP servers added: running, a key needed, or did not start. */
function McpResultView({ r }: { r: McpResult }) {
  const t = useT();
  if (r.error) return <span className="err">{r.error}</span>;
  const ok = (r.added || []).map((a) => a.state === "running"
    ? <div key={a.id}><Dot tone="ok" /> {t("{x}: {n} tools, running", { x: a.id, n: a.tools })}</div>
    : (a.missing || []).length
      ? <div key={a.id}><Dot tone="warn" /> {t("{x}: key needed ({k}). Enter it in the plugin's settings.", { x: a.id, k: (a.missing || []).join(", ") })}</div>
      : <div key={a.id}><Dot tone="bad" /> {t("{x}: did not start", { x: a.id })}{a.error ? ` (${a.error})` : ""}</div>);
  const no = (r.skipped || []).map((x) => <div key={x.name} className="s">{x.name}: {x.why}</div>);
  return ok.length || no.length ? <>{ok}{no}</> : <span className="s">{t("Nothing to add")}</span>;
}

function FoundStep({ done, setAction }: StepProps) {
  const t = useT();
  const { reload } = useApp();
  const [list, setList] = useState<Found[] | null>(null);
  const [pick, setPick] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  useEffect(() => { void api<{ servers?: Found[] }>("/api/mcp/found").then((r) => setList(r.servers || [])); }, []);
  const add = async () => {
    if (!pick.size) return;
    setBusy(true);
    const r = await api<McpResult>("/api/mcp/add", { found: [...pick] });
    setBusy(false);
    await reload();
    done(<McpResultView r={r} />, (r.added || [])[0]?.id);
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { setAction({ label: busy ? "Adding…" : "Add selected", run: () => void add(), disabled: !pick.size || busy }); }, [pick, busy, setAction]);
  return (
    <>
      {list === null ? <div className="s">{t("Searching…")}</div> : !list.length ? <div className="s">{t("No MCP server found in another app.")}</div>
        : <div style={{ maxHeight: 340, overflow: "auto" }}>{list.map((m) => (
          <label key={m.i} className="row" style={{ gap: 12, padding: "8px 0", opacity: m.added ? .55 : 1 }}>
            <input type="checkbox" disabled={m.added} checked={pick.has(m.i)}
              onChange={(e) => setPick((s) => { const n = new Set(s); if (e.target.checked) n.add(m.i); else n.delete(m.i); return n; })} />
            <div className="grow">
              <div className="t">{m.name} <span className="badge">{m.source}</span></div>
              <div className="s path">
                {m.remote ? `${m.url} · ${t("remote")}` : [m.command, ...m.args].join(" ")}
                {[...m.env, ...m.headers].length ? ` · ${t("keys: {k}", { k: [...m.env, ...m.headers].join(", ") })}` : ""}
                {m.headers_helper ? ` · ${t("gets its headers from a command")}` : ""}
              </div>
            </div>
            {m.added ? <span className="badge">{t("added")}</span> : null}
          </label>
        ))}</div>}
    </>
  );
}

function PasteStep({ done, setAction }: StepProps) {
  const t = useT();
  const { reload } = useApp();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const add = async () => {
    if (!text.trim()) return;
    setBusy(true);
    const r = await api<McpResult>("/api/mcp/add", { text: text.trim() });
    setBusy(false);
    if (r.error) return done(<McpResultView r={r} />);
    await reload();
    done(<McpResultView r={r} />, (r.added || [])[0]?.id);
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { setAction({ label: busy ? "Adding; the first start can take a few seconds…" : "Add", run: () => void add(), disabled: !text.trim() || busy }); }, [text, busy, setAction]);
  return (
    <>
      <textarea rows={8} spellCheck={false} value={text} autoFocus onChange={(e) => setText(e.target.value)}
        className="wiz-code"
        placeholder={'{"mcpServers": {"filesystem": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:\\\\Users\\\\me\\\\Desktop"]}}}\n\n'
          + t("or:") + "  npx -y @modelcontextprotocol/server-filesystem C:\\Users\\me\\Desktop"} />
    </>
  );
}

const STEPS = ["Way", "Details", "Result"];

export function AddPluginWindow({ onClose, onOpen }: { onClose: () => void; onOpen: (id: string) => void }) {
  const t = useT();
  const toast = useToast();
  const [way, setWay] = useState<Way | null>(null);
  const [result, setResult] = useState<{ node: ReactNode; id?: string } | null>(null);
  const [action, setAction] = useState<Action>(null);
  const done = useCallback<Done>((node, id) => { setResult({ node, id }); if (id) toast(t("Plugin added")); }, [toast, t]);
  const w = WAYS.find((x) => x.id === way);
  const step = result ? 3 : way ? 2 : 1;
  const pickWay = (x: Way | null) => { setAction(null); setWay(x); };
  const Body = { paste: PasteStep, found: FoundStep, zip: ZipStep, git: GitStep }[way || "paste"];
  return (
    <Modal onClose={onClose} width={680}
      head={<div className="wiz-head">
        <span className="wiz-badge"><Icon name={w ? w.icon : "add"} size={20} /></span>
        <div><div className="t">{t(w ? w.title : "Add plugin")}</div>
          <div className="meta">{t(step === 1 ? "How would you like to add it?" : step === 2 && w ? w.sub : "Done")}</div></div></div>}
      foot={<>
        {step === 2 ? <Button kind="ghost" onClick={() => pickWay(null)}>← {t("Back")}</Button> : null}
        {step === 3 ? <Button kind="ghost" onClick={() => { setResult(null); pickWay(null); }}>{t("Add another")}</Button> : null}
        <span style={{ flex: 1 }} />
        <Button kind="ghost" onClick={onClose}>{t("Close")}</Button>
        {step === 2 && action ? <Button onClick={action.run} disabled={action.disabled}>{t(action.label)}</Button> : null}
        {step === 3 && result?.id ? <Button onClick={() => onOpen(result.id || "")}>{t("Show the plugin")}</Button> : null}
      </>}>
      <div className="wiz">
        <ol className="wiz-steps">{STEPS.map((x, i) => (
          <li key={x} className={i + 1 < step ? "done" : i + 1 === step ? "on" : ""}><span>{i + 1 < step ? "✓" : i + 1}</span>{t(x)}</li>
        ))}</ol>
        {step === 1 ? <>
          <div className="wiz-ways">{WAYS.map((x) => (
            <button key={x.id} className="wiz-way" onClick={() => pickWay(x.id)}>
              <span className="wi"><Icon name={x.icon} size={20} /></span>
              <span className="t">{t(x.title)}</span>
              <span className="s">{t(x.sub)}</span>
            </button>
          ))}</div>
          <div className="wiz-note">{t("A plugin from a zip or Git is someone else's code: it is added turned off, so you can look it over first.")}</div>
        </> : step === 2 ? <div className="wiz-panel"><Body done={done} setAction={setAction} /></div>
          : <div className={`wiz-done ${result?.id ? "ok" : ""}`}>
              <span className="mark">{result?.id ? "✓" : "!"}</span>
              <div className="result">{result?.node}</div>
            </div>}
      </div>
    </Modal>
  );
}
