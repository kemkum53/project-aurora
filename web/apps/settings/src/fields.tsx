// Fields bound to the page's form (App: val/set): a change shows in the unsaved-changes bar until saved.
import type { CSSProperties, ReactNode } from "react";

import { Select } from "@ui/components";

import { isSecret, useApp } from "./App";

export function KInput({ k, label, placeholder, style, sub, password }: {
  k: string; label: ReactNode; placeholder?: string; style?: CSSProperties; sub?: ReactNode; password?: boolean;
}) {
  const a = useApp();
  const secret = isSecret(k);
  return (
    <label className="f" style={style}>{label}
      <input type={secret || password ? "password" : "text"} value={a.val(k)} placeholder={secret ? a.placeholder(k) || placeholder : placeholder}
        onChange={(e) => a.set(k, e.target.value)} autoComplete={secret ? "new-password" : undefined} />
      {sub}
    </label>
  );
}

export function KSelect({ k, label, options, sub, onPicked }: {
  k: string; label: ReactNode; options: [string, string][]; sub?: ReactNode; onPicked?: (v: string) => void;
}) {
  const a = useApp();
  return (
    <div className="f"><span>{label}</span>
      <Select value={a.val(k)} options={options} onChange={(v) => { a.set(k, v); onPicked?.(v); }} />
      {sub}
    </div>
  );
}

/** A live setting (saved with /api/hub/settings) as a dropdown. */
export function LSelect({ k, label, options, sub }: { k: string; label: ReactNode; options: [string, string][]; sub?: ReactNode }) {
  const a = useApp();
  return (
    <div className="f"><span>{label}</span>
      <Select value={a.lval(k)} options={options} onChange={(v) => a.lset(k, v)} />
      {sub}
    </div>
  );
}
