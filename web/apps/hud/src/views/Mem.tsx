// MEMORY: Aurora's notes (Basic Memory), searched, read and edited; the documents about the user first.
import { useCallback, useEffect, useRef, useState } from "react";

import { Modal, useToast } from "@ui/components";
import { locale } from "@ui/i18n";

import { api, auth } from "../api";
import { flashSaved, Frame, useLiveWhen } from "../common";
import { renderMd } from "../markdown";
import { upper, useTx } from "../tx";

type Note = { path: string; title: string; folder: string; modified: number; user?: boolean };
type Open = { path: string; title: string; body: string; html: string };

const FOLD: Record<string, string> = { "": "GENERAL", People: "PEOPLE", Projects: "PROJECTS", HowTo: "HOW-TO", Journal: "JOURNAL", Tasks: "TASKS" };
const USER_GROUP = "\u0000user";     // the documents about the user, listed first (Aurora knows exactly these)
const escHtml = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);

export default function Mem({ active }: { active: boolean }) {
  const { t } = useTx();
  const toast = useToast();
  useLiveWhen(active);
  const [notes, setNotes] = useState<Note[]>([]);
  const [user, setUser] = useState({ user: "", profile: "" });
  const [shown, setShown] = useState<{ list: Note[]; hits?: Record<string, string> } | null>(null);
  const [open, setOpen] = useState<Open | null>(null);
  const [edit, setEdit] = useState(false);
  const [text, setText] = useState("");
  const [armed, setArmed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [q, setQ] = useState("");
  const [newDoc, setNewDoc] = useState<string | null>(null);
  const dirty = useRef(false), leaveArmed = useRef(0), area = useRef<HTMLTextAreaElement>(null);
  const openRef = useRef<Open | null>(null); openRef.current = open;
  const notesRef = useRef<Note[]>([]); notesRef.current = notes;

  const editMode = (on: boolean) => { setEdit(on); dirty.current = false; if (on) setTimeout(() => area.current?.focus(), 0); };
  // Unsaved text: the first click only arms (no browser dialog), the second one discards.
  const leaveEdit = () => {
    if (!dirty.current || Date.now() < leaveArmed.current) { editMode(false); return true; }
    leaveArmed.current = Date.now() + 4000;
    setArmed(true); setTimeout(() => setArmed(false), 4000);
    return false;
  };
  const openNote = useCallback(async (path: string, force?: boolean) => {
    if (!force && dirty.current && !leaveEdit()) return;
    let n: { error?: string; meta: { title?: string }; body: string };
    try { n = await api("memory/note?path=" + encodeURIComponent(path)); } catch { return; }
    if (n.error) return;
    const title = (n.meta.title || path.split("/").pop()!.replace(/\.md$/, "")).replace(/^['"]|['"]$/g, "");
    setOpen({ path, title, body: n.body, html: `<div class="meta">${escHtml(path)}</div>` + renderMd(n.body) });
    setText(n.body);
    editMode(false);
  }, []);

  const load = useCallback(async () => {
    if (!auth.token) return;
    let r: { notes?: Note[]; user?: string; profile?: string };
    try { r = await api("memory/notes"); } catch { return; }
    const list = r.notes || [], u = { user: r.user || "", profile: r.profile || "" };
    setNotes(list); setUser(u); setShown(null);
    if (!openRef.current && list.length) void openNote((list.find((x) => x.path === u.profile) || list[0]).path);
  }, [openNote]);
  useEffect(() => { if (active) void load(); }, [active, load]);
  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => {
      api("memory/notes").then((r) => {
        if (r.notes && r.notes.length !== notesRef.current.length) setNotes(r.notes);
      }).catch(() => {});
    }, 15000);
    return () => clearInterval(id);
  }, [active]);
  // Esc while editing: leave the editor (asks once when there are changes)
  useEffect(() => {
    if (!active || !edit) return;
    const key = (e: KeyboardEvent) => { if (e.key === "Escape" && leaveEdit() && openRef.current) void openNote(openRef.current.path, true); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [active, edit, openNote]);

  // search, 300 ms after the last key
  useEffect(() => {
    const query = q.trim();
    if (!query) { setShown(null); return; }
    const id = setTimeout(async () => {
      try {
        const r = await api("memory/search?q=" + encodeURIComponent(query));
        let rows: any = [];
        try { const j = JSON.parse(r.text); rows = j.results || j.items || j; } catch { /* no results */ }
        const hits: Record<string, string> = {}, list: Note[] = [];
        (Array.isArray(rows) ? rows : []).forEach((x: any) => {
          const path = String(x.file_path || x.path || "").replace(/^.*?basic-memory\//, "");
          const n = notesRef.current.find((m) => m.path === path || m.title === x.title);
          if (n && !hits[n.path]) { hits[n.path] = String(x.content || x.matched_chunk || x.snippet || "").replace(/\s+/g, " ").slice(0, 80); list.push(n); }
        });
        setShown({ list, hits });
      } catch { /* offline */ }
    }, 300);
    return () => clearTimeout(id);
  }, [q]);

  const list = shown ? shown.list : notes, hits = shown?.hits;
  const groups: Record<string, Note[]> = {};
  list.forEach((n) => { const g = n.user ? USER_GROUP : n.folder; (groups[g] = groups[g] || []).push(n); });
  const rank = (f: string) => (f === USER_GROUP ? 0 : f === "" ? 1 : 2);
  const order = Object.keys(groups).sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  if (groups[USER_GROUP]) groups[USER_GROUP].sort((a, b) => Number(b.path === user.profile) - Number(a.path === user.profile));
  const label = (f: string) => (f === USER_GROUP ? `${t("USER")} · ${upper(user.user)}` : FOLD[f] ? t(FOLD[f]) : upper(f));

  const save = async () => {
    if (!open) return;
    setSaving(true);
    try {
      const r = await api("memory/save", { path: open.path, title: open.title, body: text });
      if (!r.error) { dirty.current = false; await openNote(open.path, true); flashSaved(); }
      else toast(r.error, true);
    } catch { /* offline */ }
    setSaving(false);
  };
  const create = async () => {
    const title = (newDoc || "").trim();
    setNewDoc(null);
    if (!title) return;
    try {
      const r = await api("memory/new", { title });
      if (r.error) { toast(r.error, true); return; }
      await new Promise((res) => setTimeout(res, 800));
      const all: Note[] = (await api("memory/notes")).notes || [];
      setNotes(all); setShown(null);
      const n = all.find((x) => x.user && x.title === title); if (n) void openNote(n.path);
    } catch { /* offline */ }
  };

  return (
    <div className={`view v-mem${active ? " on" : ""}`}>
      <Frame title={<>{t("NOTES")} <small>{notes.length || ""}</small></>}>
        <input type="text" className="memq" placeholder={t("Search memory")} autoComplete="off" value={q} onChange={(e) => setQ(e.target.value)} />
        <div className="scroll">
          {list.length ? order.map((f) => (
            <div key={f}>
              <div className="mfold">{label(f)}</div>
              {groups[f].map((n) => (
                <div key={n.path} className={`mrow${open?.path === n.path ? " on" : ""}`} onClick={() => void openNote(n.path)}>{n.title}
                  <small>{hits && hits[n.path] ? hits[n.path] : new Date(n.modified * 1000).toLocaleString(locale(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</small></div>
              ))}
            </div>
          )) : <div className="empty">{t("NO NOTES")}</div>}
        </div>
      </Frame>
      <Frame title={<><span className="memtitle">{open ? upper(open.title) : t("MEMORY")}</span>
        <span className="memtools">
          <button className="mini" title={t("New document about the user")} onClick={() => setNewDoc("")}>{t("NEW DOCUMENT")}</button>
          {!edit && open ? <button className="mini" onClick={() => editMode(true)}>{t("EDIT")}</button> : null}
          {edit ? <button className="mini" disabled={saving} onClick={() => void save()}>{t("SAVE")}</button> : null}
          {edit ? <button className="mini" onClick={() => { if (leaveEdit() && open) void openNote(open.path, true); }}>
            {armed ? t("LEAVE WITHOUT SAVING?") : t("CANCEL")}</button> : null}
        </span></>}>
        {edit ? <textarea ref={area} className="memtext" spellCheck={false} value={text}
          onChange={(e) => { setText(e.target.value); dirty.current = true; }} />
          : open ? <div className="scroll md" dangerouslySetInnerHTML={{ __html: open.html }} onClick={(e) => {
            const a = (e.target as HTMLElement).closest("a[data-wl]") as HTMLElement | null; if (!a) return;
            e.preventDefault();
            const w = (a.dataset.wl || "").toLowerCase();
            const n = notes.find((x) => x.title.toLowerCase() === w || x.path.toLowerCase().replace(/\.md$/, "").endsWith(w));
            if (n) void openNote(n.path);
          }} />
          : <div className="scroll md"><div className="empty">{t("PICK A NOTE")}</div></div>}
      </Frame>
      {newDoc !== null ? (
        <Modal width={460} onClose={() => setNewDoc(null)} head={<div className="t">{t("NEW DOCUMENT")}</div>}
          foot={<><button className="btn ghost" onClick={() => setNewDoc(null)}>{t("CANCEL")}</button>
            <button className="btn" disabled={!newDoc.trim()} onClick={() => void create()}>{t("ADD")}</button></>}>
          <label className="f" style={{ paddingTop: 14 }}>{t("Name of the new document about the user (for example: Writing Style, Accounts):")}
            <input type="text" autoFocus value={newDoc} onChange={(e) => setNewDoc(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") void create(); }} /></label>
        </Modal>
      ) : null}
    </div>
  );
}
