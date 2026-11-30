// Problems: what went wrong with a code, its explanation and what to do (hub/app/problems.py, docs/errors.md), and
// the diagnostics file to send to whoever helps.
import { useState } from "react";

import { Button, Info, Page, Pill } from "@ui/components";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { ago, call, getKey } from "../api";

export type Problem = { code: string; source: string; area: string; title: string; fix: string; detail: string;
  first: number; last: number; count: number };

const DOCS = "https://github.com/kemkum53/project-aurora/blob/main/docs/errors.md";

export default function Problems() {
  const t = useT();
  const { problems, loadProblems } = useApp();
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<string | null>(null);

  const download = async () => {
    setBusy(true);
    try {
      const r = await fetch("/api/hub/diagnostics", { headers: { Authorization: "Bearer " + getKey() } });
      const blob = await r.blob();
      const name = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") || "")?.[1] || "aurora-diagnostics.txt";
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    } finally { setBusy(false); }
  };
  const dismiss = async (code?: string) => { await call("/api/hub/problems/dismiss", code ? { code } : {}); await loadProblems(); };

  return (
    <Page title={t("Problems")} desc={t("What went wrong, with a code: each one says what to do. The diagnostics file has everything someone helping you needs to see.")}
      actions={<>
        {problems.length > 1 ? <Button kind="ghost" onClick={() => dismiss()}>{t("Dismiss all")}</Button> : null}
        <Button onClick={download} disabled={busy}>{busy ? t("Preparing...") : t("Download diagnostics")}</Button>
      </>}>
      {!problems.length ? (
        <div className="list"><div className="row"><span className="dot ok" /><div className="grow"><div className="t">{t("No problems.")}</div>
          <div className="s">{t("When something goes wrong it shows up here with a code and what to do.")}</div></div></div></div>
      ) : (
        <div className="list">
          {problems.map((p) => {
            const id = p.code + p.source;
            return (
              <div className={`row problem ${open === id ? "open" : ""}`} key={id} style={{ alignItems: "flex-start", flexWrap: "wrap" }}>
                <Pill tone={p.area === "model" || p.area === "hub" ? "bad" : "warn"}>{p.code}</Pill>
                <div className="grow" style={{ minWidth: 220 }}>
                  <div className="t">{t(p.title)}{p.source ? <span className="s"> · {p.source}</span> : null}</div>
                  <div className="s">{p.count > 1 ? t("{n} times, last {when}", { n: p.count, when: ago(p.last, t) }) : ago(p.last, t)}</div>
                  <div style={{ marginTop: 8 }}>{t(p.fix)}</div>
                  {p.detail ? <>
                    <button className="btn ghost sm" style={{ marginTop: 8 }} onClick={() => setOpen(open === id ? null : id)}>
                      {open === id ? t("Hide the detail") : t("Show the detail")}</button>
                    {open === id ? <pre style={{ whiteSpace: "pre-wrap", wordBreak: "break-word", fontSize: 12, opacity: 0.85, marginTop: 8,
                      maxHeight: 260, overflow: "auto" }}>{p.detail.split(" | ").join("\n")}</pre> : null}
                  </> : null}
                </div>
                <Button kind="ghost" small onClick={() => dismiss(p.code)}>{t("Dismiss")}</Button>
              </div>);
          })}
        </div>
      )}
      <p className="s" style={{ marginTop: 16 }}>
        {t("Every code is explained in the documentation.")}<Info>{t("The diagnostics file has no keys or passwords (they are masked); it has your home network's addresses.")}</Info>{" "}
        <a href={DOCS} target="_blank" rel="noreferrer">docs/errors.md</a>
      </p>
    </Page>
  );
}
