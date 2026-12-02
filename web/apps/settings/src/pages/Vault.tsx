// Vault: the secrets Aurora keeps for the user (passwords, codes, keys) and the private zones it never reads
// (hub/app/vault.py). Every secret can be added, seen (the eye, only with the hub's own key), changed, renamed or
// removed here; before 2026-12-02 only the HUD listed the names, and nothing could be added or changed.
import { useCallback, useEffect, useState } from "react";

import { Button, Modal, Page, Pill, Select, useToast } from "@ui/components";
import { useT } from "@ui/i18n";

import { ago, call } from "../api";

type Secret = { name: string; kind: string; at: number; pc: string };
type Data = { secrets: Secret[]; zones: string[] };

const KINDS: [string, string][] = [["password", "Password"], ["code", "Code"], ["card", "Card"], ["iban", "IBAN"],
  ["id_number", "ID number"], ["key", "Key"], ["other", "Other"]];
const PC: [string, string][] = [["allow", "PC: allowed"], ["ask", "PC: ask first"], ["never", "PC: never"]];
const NAME = /^[\w.-]{1,40}$/;

type Edit = { old?: Secret; name: string; value: string; kind: string; pc: string };

export default function Vault() {
  const t = useT();
  const toast = useToast();
  const [d, setD] = useState<Data>({ secrets: [], zones: [] });
  const [shown, setShown] = useState<Record<string, string>>({});
  const [edit, setEdit] = useState<Edit | null>(null);
  const [busy, setBusy] = useState(false);
  const [zone, setZone] = useState("");
  const [q, setQ] = useState("");

  const load = useCallback(async () => {
    try { setD(await call<Data>("/api/hub/vault")); } catch { toast(t("Could not reach Aurora."), true); }
  }, [t, toast]);
  useEffect(() => { void load(); }, [load]);

  const op = async (body: Record<string, unknown>) => {
    const r = await call("/api/hub/vault", body);
    if (r?.error) { toast(t(r.error), true); return null; }
    return r;
  };
  const kindName = (k: string) => t(KINDS.find(([v]) => v === k)?.[1] || k);

  const reveal = async (s: Secret) => {
    if (shown[s.name] !== undefined) { setShown(({ [s.name]: _, ...rest }) => rest); return; }
    const r = await op({ op: "reveal", name: s.name });
    if (r && typeof r.value === "string") setShown((m) => ({ ...m, [s.name]: r.value }));
  };
  const copy = async (s: Secret) => {
    const r = shown[s.name] !== undefined ? { value: shown[s.name] } : await op({ op: "reveal", name: s.name });
    if (!r || typeof r.value !== "string") return;
    try { await navigator.clipboard.writeText(r.value); toast(t("Copied")); } catch { toast(t("Could not copy"), true); }
  };
  const remove = async (s: Secret) => {
    if (!window.confirm(t("Delete {x} from the vault?", { x: s.name }))) return;
    if (await op({ op: "delete", name: s.name })) { toast(t("Deleted")); await load(); }
  };
  const save = async () => {
    if (!edit) return;
    const name = edit.name.trim();
    if (!NAME.test(name)) { toast(t("Name: letters, digits, . _ - (at most 40)"), true); return; }
    setBusy(true);
    try {
      let cur = edit.old?.name;
      if (edit.old && name !== edit.old.name) {
        const r = await op({ op: "rename", name: edit.old.name, new_name: name });
        if (!r) return;
        cur = r.name;
      }
      if (edit.value) {
        if (!(await op({ op: edit.old ? "set" : "add", name: cur || name, value: edit.value, kind: edit.kind, pc: edit.pc }))) return;
      } else if (!edit.old) { toast(t("The value is empty"), true); return; }
      if (edit.old && edit.pc !== edit.old.pc && !(await op({ op: "policy", name: cur, pc: edit.pc }))) return;
      setShown({});
      setEdit(null);
      toast(t("Saved"));
      await load();
    } finally { setBusy(false); }
  };

  const list = d.secrets.filter((s) => !q || s.name.toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => a.name.localeCompare(b.name));

  return (
    <Page title={t("Vault")} desc={t("Passwords, codes and keys Aurora keeps encrypted on the hub. The language model never sees a value, only its name; a PC types it when a task needs it.")}
      actions={<Button onClick={() => setEdit({ name: "", value: "", kind: "password", pc: "ask" })}>{t("Add secret")}</Button>}>
      {d.secrets.length > 6 ? <input type="text" role="searchbox" className="vsearch" placeholder={t("Search")} value={q} onChange={(e) => setQ(e.target.value)} /> : null}
      <div className="list">
        {!list.length ? <div className="row"><div className="grow"><div className="t">{q ? t("Nothing found") : t("The vault is empty")}</div>
          <div className="s">{t("Add a secret here, or tell Aurora one: it is put here by itself.")}</div></div></div> : null}
        {list.map((s) => (
          <div className="row vault-row" key={s.name}>
            <div className="grow">
              <div className="t">{s.name} <Pill>{kindName(s.kind)}</Pill></div>
              <div className="s vval">{shown[s.name] !== undefined ? <code>{shown[s.name]}</code> : "••••••••"}
                <span className="when"> · {ago(s.at, t)}</span></div>
            </div>
            <div className="vacts">
              <Select value={s.pc || "allow"} options={PC.map(([k, n]) => [k, t(n)])} onChange={async (x) => {
                if (await op({ op: "policy", name: s.name, pc: x })) { toast(t("Saved")); await load(); }
              }} />
              <Button kind="ghost" small onClick={() => reveal(s)}>{shown[s.name] !== undefined ? t("Hide") : t("Show")}</Button>
              <Button kind="ghost" small onClick={() => copy(s)}>{t("Copy")}</Button>
              <Button kind="ghost" small onClick={() => setEdit({ old: s, name: s.name, value: "", kind: s.kind, pc: s.pc || "allow" })}>{t("Edit")}</Button>
              <Button kind="ghost" small onClick={() => remove(s)}>{t("Delete")}</Button>
            </div>
          </div>
        ))}
      </div>

      <h2>{t("Private zones")}</h2>
      <p className="s">{t("People, chats, mail senders or windows whose content Aurora never reads.")}</p>
      <div className="list">
        {d.zones.map((z) => (
          <div className="row" key={z}><div className="grow"><div className="t">{z}</div></div>
            <Button kind="ghost" small onClick={async () => { if (await op({ op: "zone_remove", name: z })) await load(); }}>{t("Remove")}</Button></div>
        ))}
        <form className="row" autoComplete="off" onSubmit={async (e) => {
          e.preventDefault();
          const name = zone.trim(); if (!name) return;
          if (await op({ op: "zone_add", name })) { setZone(""); await load(); }
        }}>
          <input type="text" className="grow" placeholder={t("Person, chat or window name")} maxLength={60} value={zone} onChange={(e) => setZone(e.target.value)} />
          <Button small disabled={!zone.trim()}>{t("Add")}</Button>
        </form>
      </div>

      {edit ? (
        <Modal head={<b>{edit.old ? t("Edit {x}", { x: edit.old.name }) : t("Add secret")}</b>} onClose={() => setEdit(null)} width={520}
          foot={<><Button kind="ghost" onClick={() => setEdit(null)}>{t("Cancel")}</Button>
            <Button onClick={save} disabled={busy}>{busy ? t("Saving...") : t("Save")}</Button></>}>
          <form className="vform" autoComplete="off" onSubmit={(e) => { e.preventDefault(); void save(); }}>
            <label className="f">{t("Name")}
              <input type="text" value={edit.name} maxLength={40} placeholder="wifi_password" autoFocus={!edit.old}
                onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></label>
            <label className="f">{t("Value")}
              <input type="password" value={edit.value} autoComplete="new-password" autoFocus={!!edit.old}
                placeholder={edit.old ? t("saved · type to change") : ""} onChange={(e) => setEdit({ ...edit, value: e.target.value })} /></label>
            {!edit.old ? <label className="f">{t("Kind")}
              <Select value={edit.kind} options={KINDS.map(([k, n]) => [k, t(n)])} onChange={(x) => setEdit({ ...edit, kind: x })} /></label> : null}
            <label className="f">{t("When a task on a PC wants to type it")}
              <Select value={edit.pc} options={PC.map(([k, n]) => [k, t(n)])} onChange={(x) => setEdit({ ...edit, pc: x })} /></label>
            <button type="submit" hidden />
          </form>
        </Modal>
      ) : null}
    </Page>
  );
}
